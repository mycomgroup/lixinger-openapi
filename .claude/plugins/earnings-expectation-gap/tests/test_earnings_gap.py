from __future__ import annotations
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from application.daily_pipeline import DailyEarningsGapPipeline
from application.oos_backtester import OOSBacktester
from domain.forensics_adapter import ForensicsAdapter
from domain.gates import FailureModeGates, GateConfig
from domain.models import EarningsEventSnapshot, GateAction
from domain.scorer import ExpectationGapScorer
from storage.providers import MarketDataProvider, map_notice_to_t0
from storage.snapshot_store import SnapshotStore


def _make_event(**overrides) -> EarningsEventSnapshot:
    base = dict(
        stock_code="000001.SZ",
        stock_name="测试股",
        notice_datetime=datetime(2026, 1, 15, 18, 0),
        t0_trade_date=date(2026, 1, 16),
        report_period="20251231",
        forecast_np_mid=15000.0,
        forecast_np_yoy=0.50,
        forecast_deducted_np_yoy=0.48,
        consensus_np=10000.0,
        analyst_count=8,
        days_since_consensus_update=15,
        pre_10d_return=0.05,
        t0_open_gap=0.02,
        t0_intraday_return=0.025,
        t0_close_return=0.045,
        t0_upper_shadow_ratio=0.3,
        t0_vol_ratio_20d=1.6,
        t0_is_limit_up_one_word=False,
        on_lhb=False,
        ttm_ocf_to_np=1.1,
        goodwill_to_equity=0.05,
    )
    base.update(overrides)
    return EarningsEventSnapshot(**base)


class TestEarningsExpectationGap(unittest.TestCase):
    def test_pit_mapping_boundaries(self):
        cal = [date(2026, 1, 15), date(2026, 1, 16), date(2026, 1, 19)]
        self.assertEqual(map_notice_to_t0(datetime(2026, 1, 15, 9, 14, 59), cal), date(2026, 1, 15))
        self.assertEqual(map_notice_to_t0(datetime(2026, 1, 15, 9, 15, 0), cal), date(2026, 1, 16))
        self.assertEqual(map_notice_to_t0(datetime(2026, 1, 16, 19, 0), cal), date(2026, 1, 19))
        self.assertEqual(map_notice_to_t0(datetime(2026, 1, 17, 10, 0), cal), date(2026, 1, 19))

    def test_forensics_vetoes_non_recurring_and_missing_safe(self):
        adapter = ForensicsAdapter()
        # 扣非缺失时不误杀
        g_none, s_none, w_none = adapter.evaluate(_make_event(forecast_deducted_np_yoy=None))
        self.assertEqual(g_none.action, GateAction.PASS)
        self.assertEqual(s_none, 80.0)
        self.assertEqual(w_none, 0.10)

        # 剪刀差 > 30% -> Hard Veto
        g_veto, s_veto, w_veto = adapter.evaluate(_make_event(forecast_np_yoy=0.80, forecast_deducted_np_yoy=0.10))
        self.assertEqual(g_veto.action, GateAction.HARD_VETO)
        self.assertEqual(s_veto, 0.0)
        self.assertEqual(w_veto, 0.0)

        # 扣非增速 <= 0 -> Hard Veto
        g_neg, _, _ = adapter.evaluate(_make_event(forecast_np_yoy=0.25, forecast_deducted_np_yoy=0.0))
        self.assertEqual(g_neg.action, GateAction.HARD_VETO)

    def test_forensics_cashflow_goodwill_inventory(self):
        adapter = ForensicsAdapter()
        ev = _make_event(
            forecast_deducted_np_yoy=None,
            ttm_ocf_to_np=0.20,
            ar_yoy_minus_rev_yoy=0.30,
            goodwill_to_equity=0.38,
            inventory_days_yoy=0.25,
        )
        gate, score, w_cap = adapter.evaluate(ev)
        self.assertEqual(gate.action, GateAction.SOFT_DOWNGRADE)
        self.assertAlmostEqual(gate.multiplier, 0.70)
        self.assertEqual(w_cap, 0.05)
        self.assertEqual(score, 30.0)
        self.assertEqual(len(gate.risk_tags), 2)

    def test_gates_all_failure_modes(self):
        gates = FailureModeGates()
        self.assertEqual(gates.evaluate(_make_event(t0_is_limit_up_one_word=True)).action, GateAction.HARD_VETO)
        self.assertEqual(gates.evaluate(_make_event(pre_10d_return=0.25)).action, GateAction.HARD_VETO)
        self.assertEqual(
            gates.evaluate(_make_event(t0_open_gap=0.07, t0_intraday_return=-0.04)).action,
            GateAction.HARD_VETO,
        )
        self.assertEqual(
            gates.evaluate(_make_event(t0_upper_shadow_ratio=2.5, t0_vol_ratio_20d=3.0)).action,
            GateAction.HARD_VETO,
        )
        self.assertEqual(
            gates.evaluate(_make_event(on_lhb=True, lhb_inst_buy_exists=False, lhb_inst_sell_exists=True)).action,
            GateAction.HARD_VETO,
        )
        self.assertEqual(
            gates.evaluate(_make_event(on_lhb=True, lhb_inst_buy_exists=False, lhb_net_buy_amount=-100.0)).action,
            GateAction.HARD_VETO,
        )
        self.assertEqual(
            gates.evaluate(_make_event(on_lhb=True, lhb_inst_buy_exists=True, lhb_inst_sell_exists=True)).action,
            GateAction.PASS,
        )
        res_stale = gates.evaluate(_make_event(analyst_count=1, days_since_consensus_update=120))
        self.assertEqual(res_stale.action, GateAction.SOFT_DOWNGRADE)
        self.assertAlmostEqual(res_stale.multiplier, 0.60)

        gates_off = FailureModeGates(GateConfig(enable_stale_consensus_gate=False))
        self.assertEqual(gates_off.evaluate(_make_event(analyst_count=0, days_since_consensus_update=300)).action, GateAction.PASS)

    def test_scorer_edge_cases_and_ranking(self):
        scorer = ExpectationGapScorer(enable_forensics=True)
        self.assertEqual(scorer.rank([]), [])
        self.assertEqual(scorer.rank([_make_event(forecast_np_mid=10400.0, consensus_np=10000.0)]), [])
        self.assertEqual(scorer.rank([_make_event(consensus_np=0.0, implied_anchor_np=None)]), [])
        self.assertEqual(scorer.rank([_make_event(consensus_np=float("nan"), implied_anchor_np=None)]), [])

        # 扭亏场景缩尾保护
        turnaround = scorer.rank([_make_event(forecast_np_mid=5000.0, consensus_np=-1000.0)])
        self.assertEqual(len(turnaround), 1)
        self.assertEqual(turnaround[0].gap_magnitude_raw, 3.0)

        # 同预期差下，正常覆盖标的必须排在滞后一致预期标的之前
        strong = _make_event(stock_code="000001.SZ", forecast_np_mid=18000.0, analyst_count=10)
        stale = _make_event(stock_code="000002.SZ", forecast_np_mid=18000.0, analyst_count=1, days_since_consensus_update=150)
        ranked = scorer.rank([stale, strong])
        self.assertEqual([c.snapshot.stock_code for c in ranked], ["000001.SZ", "000002.SZ"])
        self.assertGreater(ranked[0].final_score, ranked[1].final_score)

    def test_daily_pipeline_snapshot_and_ablation_e2e(self):
        class MockProvider(MarketDataProvider):
            def fetch_daily_events(self, trade_date: date):
                return [
                    _make_event(stock_code="000001.SZ", t0_trade_date=trade_date, forecast_np_mid=18000.0),
                    _make_event(stock_code="000002.SZ", t0_trade_date=trade_date, forecast_np_mid=18000.0, analyst_count=1, days_since_consensus_update=120),
                    _make_event(stock_code="000003.SZ", t0_trade_date=trade_date, forecast_np_yoy=0.90, forecast_deducted_np_yoy=0.05),
                    _make_event(stock_code="000004.SZ", t0_trade_date=trade_date, t0_open_gap=0.08, t0_intraday_return=-0.05),
                ]

            def fetch_forward_returns(self, stock_code: str, t0_date: date, horizons=[5, 10, 20]):
                return {
                    "000001.SZ": {5: 0.04, 10: 0.08, 20: 0.12},
                    "000002.SZ": {5: 0.01, 10: 0.02, 20: 0.01},
                    "000003.SZ": {5: -0.05, 10: -0.08, 20: -0.10},
                    "000004.SZ": {5: -0.06, 10: -0.09, 20: -0.12},
                }[stock_code]

        provider = MockProvider()
        with tempfile.TemporaryDirectory() as tmpdir:
            store = SnapshotStore(base_dir=tmpdir)
            pipe = DailyEarningsGapPipeline(provider=provider, store=store, top_n=5)
            picks = pipe.run(date(2026, 1, 16))
            self.assertEqual([p.snapshot.stock_code for p in picks], ["000001.SZ", "000002.SZ"])

            pq_path = Path(tmpdir) / "events_2026-01-16.parquet"
            csv_path = Path(tmpdir) / "events_2026-01-16.csv"
            js_path = Path(tmpdir) / "signals_2026-01-16.json"
            self.assertTrue(pq_path.exists() or csv_path.exists())
            self.assertTrue(js_path.exists())
            df_snap = pd.read_parquet(pq_path) if pq_path.exists() else pd.read_csv(csv_path)
            self.assertEqual(len(df_snap), 4)
            self.assertEqual(json.loads(js_path.read_text(encoding="utf-8"))["count"], 2)

        bt = OOSBacktester(provider=provider)
        df_ab = bt.run_ablation_study([date(2026, 1, 16), date(2026, 1, 19)], top_n_per_day=5)
        self.assertEqual(len(df_ab), 3)
        base_10d = df_ab.loc[df_ab["Experiment"] == "1_Baseline", "10D_Mean"].values[0]
        full_10d = df_ab.loc[df_ab["Experiment"] == "3_+Full_Gates", "10D_Mean"].values[0]
        self.assertGreater(full_10d, base_10d)


if __name__ == "__main__":
    unittest.main()
