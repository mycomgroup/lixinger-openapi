from __future__ import annotations
from dataclasses import dataclass
from typing import List
from .models import EarningsEventSnapshot, GateAction, GateResult


@dataclass
class GateConfig:
    enable_distribution_gate: bool = True    # 高开低走派发
    enable_lhb_gate: bool = True             # 龙虎榜一日游
    enable_stale_consensus_gate: bool = True # 一致预期滞后
    enable_overbought_gate: bool = True      # 涨幅透支保护

    max_open_gap_for_drop: float = 0.05
    min_intraday_drop: float = -0.03
    max_upper_shadow: float = 2.0
    max_vol_ratio_on_shadow: float = 2.5
    min_analyst_count: int = 3
    max_consensus_age_days: int = 90
    max_pre_10d_return: float = 0.20


class FailureModeGates:
    def __init__(self, config: GateConfig | None = None):
        self.cfg = config or GateConfig()

    def evaluate(self, ev: EarningsEventSnapshot) -> GateResult:
        reasons: List[str] = []
        action = GateAction.PASS
        multiplier = 1.0

        # 1. 涨幅透支保护 (Hard Veto)
        if self.cfg.enable_overbought_gate:
            if ev.t0_is_limit_up_one_word:
                return GateResult(GateAction.HARD_VETO, 0.0, ["T0 一字涨停无法建仓"])
            if ev.pre_10d_return > self.cfg.max_pre_10d_return:
                return GateResult(
                    GateAction.HARD_VETO,
                    0.0,
                    [f"公告前10日涨幅透支({ev.pre_10d_return:.1%})"],
                )

        # 2. 高开低走派发 (Hard Veto)
        if self.cfg.enable_distribution_gate:
            cond_gap_drop = (
                ev.t0_open_gap > self.cfg.max_open_gap_for_drop
                and ev.t0_intraday_return < self.cfg.min_intraday_drop
            )
            cond_shadow_vol = (
                ev.t0_upper_shadow_ratio > self.cfg.max_upper_shadow
                and ev.t0_vol_ratio_20d > self.cfg.max_vol_ratio_on_shadow
            )
            if cond_gap_drop or cond_shadow_vol:
                return GateResult(
                    GateAction.HARD_VETO,
                    0.0,
                    [
                        f"高开低走派发(gap={ev.t0_open_gap:.1%}, "
                        f"intraday={ev.t0_intraday_return:.1%}, "
                        f"shadow={ev.t0_upper_shadow_ratio:.1f})"
                    ],
                )

        # 3. 龙虎榜一日游 (Hard Veto)
        if self.cfg.enable_lhb_gate and ev.on_lhb:
            inst_dump = (not ev.lhb_inst_buy_exists) and ev.lhb_inst_sell_exists
            hot_money_net_sell = (not ev.lhb_inst_buy_exists) and (ev.lhb_net_buy_amount < 0)
            if inst_dump or hot_money_net_sell:
                return GateResult(
                    GateAction.HARD_VETO,
                    0.0,
                    ["龙虎榜一日游(无机构接盘且净卖出/机构派发)"],
                )

        # 4. 一致预期滞后 (Soft Downgrade)
        if self.cfg.enable_stale_consensus_gate:
            is_stale = (
                ev.analyst_count < self.cfg.min_analyst_count
                or ev.days_since_consensus_update > self.cfg.max_consensus_age_days
            )
            if is_stale:
                action = GateAction.SOFT_DOWNGRADE
                multiplier *= 0.60
                reasons.append(
                    f"一致预期滞后(覆盖={ev.analyst_count}家, 更新={ev.days_since_consensus_update}天前)"
                )

        return GateResult(action=action, multiplier=multiplier, reasons=reasons)
