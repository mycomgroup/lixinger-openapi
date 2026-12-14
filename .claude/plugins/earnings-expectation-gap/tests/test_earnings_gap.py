from datetime import date, datetime
import pytest

from domain.forensics_adapter import ForensicsAdapter
from domain.gates import FailureModeGates
from domain.models import EarningsEventSnapshot, GateAction
from domain.scorer import ExpectationGapScorer
from storage.providers import map_notice_to_t0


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


def test_pit_mapping_pre_and_post_market():
    cal = [date(2026, 1, 15), date(2026, 1, 16), date(2026, 1, 19)]
    assert map_notice_to_t0(datetime(2026, 1, 15, 8, 30), cal) == date(2026, 1, 15)
    assert map_notice_to_t0(datetime(2026, 1, 15, 16, 30), cal) == date(2026, 1, 16)
    assert map_notice_to_t0(datetime(2026, 1, 16, 19, 0), cal) == date(2026, 1, 19)


def test_forensics_vetoes_non_recurring_fake_beat():
    adapter = ForensicsAdapter()
    ev = _make_event(forecast_np_yoy=0.80, forecast_deducted_np_yoy=0.10)
    gate, score, w_cap = adapter.evaluate(ev)
    assert gate.action == GateAction.HARD_VETO
    assert score == 0.0 and w_cap == 0.0


def test_forensics_downgrades_cashflow_divergence_and_caps_goodwill():
    adapter = ForensicsAdapter()
    ev = _make_event(
        ttm_ocf_to_np=0.20,
        ar_yoy_minus_rev_yoy=0.30,
        goodwill_to_equity=0.38,
    )
    gate, _, w_cap = adapter.evaluate(ev)
    assert gate.action == GateAction.SOFT_DOWNGRADE
    assert gate.multiplier == pytest.approx(0.70)
    assert w_cap == 0.05
    assert any("高商誉" in tag for tag in gate.risk_tags)


def test_gates_veto_distribution_and_lhb_one_day_trip():
    gates = FailureModeGates()
    ev_dist = _make_event(t0_open_gap=0.07, t0_intraday_return=-0.04)
    assert gates.evaluate(ev_dist).action == GateAction.HARD_VETO

    ev_lhb = _make_event(on_lhb=True, lhb_inst_buy_exists=False, lhb_inst_sell_exists=True)
    assert gates.evaluate(ev_lhb).action == GateAction.HARD_VETO


def test_gates_soft_downgrade_stale_consensus():
    gates = FailureModeGates()
    ev_stale = _make_event(analyst_count=1, days_since_consensus_update=120)
    res = gates.evaluate(ev_stale)
    assert res.action == GateAction.SOFT_DOWNGRADE
    assert res.multiplier == pytest.approx(0.60)


def test_scorer_handles_single_candidate_and_ranking_order():
    scorer = ExpectationGapScorer(enable_forensics=True)
    single = scorer.rank([_make_event(stock_code="000001.SZ")])
    assert len(single) == 1

    strong = _make_event(stock_code="000001.SZ", forecast_np_mid=18000.0, analyst_count=10)
    stale = _make_event(stock_code="000002.SZ", forecast_np_mid=18000.0, analyst_count=1, days_since_consensus_update=150)
    ranked = scorer.rank([stale, strong])
    assert [c.snapshot.stock_code for c in ranked] == ["000001.SZ", "000002.SZ"]
