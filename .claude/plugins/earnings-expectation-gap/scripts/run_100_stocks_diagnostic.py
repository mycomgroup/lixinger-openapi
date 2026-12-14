from __future__ import annotations
from collections import Counter
import pandas as pd
from domain.forensics_adapter import ForensicsAdapter
from domain.gates import FailureModeGates
from domain.models import GateAction
from domain.scorer import ExpectationGapScorer
from storage.tushare_akshare_provider import TushareAkshareProvider


def run_diagnostic(period: str = "20251231", limit: int = 100):
    print(f"=== 开始实跑 {limit} 股业绩预告诊断 (报告期: {period}) ===")
    provider = TushareAkshareProvider()
    events = provider.fetch_forecast_batch(period=period, limit=limit)
    print(f"[1/4] 成功组装有效 PIT 快照: {len(events)} / {limit}")

    if not events:
        print("未拉取到有效事件，请检查 TUSHARE_TOKEN 或报告期。")
        return

    cons_hit = sum(1 for e in events if e.consensus_np is not None)
    ocf_hit = sum(1 for e in events if e.ttm_ocf_to_np is not None)
    gw_hit = sum(1 for e in events if e.goodwill_to_equity is not None)
    lhb_hit = sum(1 for e in events if e.on_lhb)
    print(
        f"[2/4] 字段覆盖率 -> 一致预期: {cons_hit}/{len(events)}, "
        f"现金流: {ocf_hit}/{len(events)}, 商誉: {gw_hit}/{len(events)}, 登龙虎榜: {lhb_hit}"
    )

    forensics = ForensicsAdapter()
    gates = FailureModeGates()
    veto_reasons = Counter()
    downgrade_reasons = Counter()

    for ev in events:
        fg, _, _ = forensics.evaluate(ev)
        if fg.action == GateAction.HARD_VETO:
            veto_reasons[fg.reasons[0].split(":")[0]] += 1
            continue
        mg = gates.evaluate(ev)
        if mg.action == GateAction.HARD_VETO:
            veto_reasons[mg.reasons[0].split("(")[0]] += 1
        elif mg.action == GateAction.SOFT_DOWNGRADE:
            downgrade_reasons[mg.reasons[0].split("(")[0]] += 1

    print(f"[3/4] Hard Veto 拦截分布: {dict(veto_reasons)}")
    print(f"      Soft Downgrade 降权分布: {dict(downgrade_reasons)}")

    scorer = ExpectationGapScorer(enable_forensics=True)
    ranked = scorer.rank(events)
    print(f"[4/4] 最终通过全部门禁且超预期 >5% 的候选数: {len(ranked)}")

    rows = []
    for c in ranked[:15]:
        fwd = provider.fetch_forward_returns(c.snapshot.stock_code, c.snapshot.t0_trade_date)
        rows.append(
            {
                "code": c.snapshot.stock_code,
                "t0": c.snapshot.t0_trade_date.isoformat(),
                "score": c.final_score,
                "gap": f"{c.gap_magnitude_raw:.1%}",
                "t0_ret": f"{c.snapshot.t0_close_return:.1%}",
                "gate": c.gate_result.action.value,
                "5D": fwd.get(5),
                "10D": fwd.get(10),
                "20D": fwd.get(20),
            }
        )
    if rows:
        df_res = pd.DataFrame(rows)
        print("\n--- Top 15 候选池及样本外收益 ---")
        print(df_res.to_string(index=False))


if __name__ == "__main__":
    run_diagnostic(period="20251231", limit=100)
