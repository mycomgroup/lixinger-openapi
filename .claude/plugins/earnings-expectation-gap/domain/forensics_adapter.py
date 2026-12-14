from __future__ import annotations
from typing import Tuple, List
from .models import EarningsEventSnapshot, GateAction, GateResult


class ForensicsAdapter:
    """对接仓内 fundamental-forensics 的排雷适配层"""

    def evaluate(self, ev: EarningsEventSnapshot) -> Tuple[GateResult, float, float]:
        """
        返回: (GateResult, forensics_health_score[0-100], weight_cap)
        """
        reasons: List[str] = []
        risk_tags: List[str] = []
        action = GateAction.PASS
        multiplier = 1.0
        health_score = 80.0
        weight_cap = 0.10

        # 1. 扣非剪刀差拦截（剔除非经常性损益伪超预期）
        if ev.forecast_deducted_np_yoy is not None:
            scissors = ev.forecast_np_yoy - ev.forecast_deducted_np_yoy
            if scissors > 0.30 or ev.forecast_deducted_np_yoy <= 0:
                return (
                    GateResult(
                        action=GateAction.HARD_VETO,
                        multiplier=0.0,
                        reasons=[
                            f"非经常性损益伪超预期: 归母增速({ev.forecast_np_yoy:.1%}) "
                            f"vs 扣非增速({ev.forecast_deducted_np_yoy:.1%})"
                        ],
                    ),
                    0.0,
                    0.0,
                )
            elif scissors < 0.05:
                health_score += 10.0  # 主业驱动加分

        # 2. 现金流背离降权
        if (
            ev.ttm_ocf_to_np is not None
            and ev.ttm_ocf_to_np < 0.50
            and (ev.ar_yoy_minus_rev_yoy or 0.0) > 0.15
        ):
            action = GateAction.SOFT_DOWNGRADE
            multiplier *= 0.70
            health_score -= 25.0
            reasons.append(f"现金流背离: OCF/NP={ev.ttm_ocf_to_np:.2f}")

        # 3. 商誉/存货地雷标红与权重限制
        if ev.goodwill_to_equity is not None and ev.goodwill_to_equity > 0.30:
            risk_tags.append(f"高商誉({ev.goodwill_to_equity:.1%})")
            health_score -= 15.0
            weight_cap = min(weight_cap, 0.05)

        if ev.inventory_days_yoy is not None and ev.inventory_days_yoy > 0.20:
            risk_tags.append(f"存货周转恶化(+{ev.inventory_days_yoy:.1%})")
            health_score -= 10.0
            weight_cap = min(weight_cap, 0.05)

        health_score = max(0.0, min(100.0, health_score))
        return (
            GateResult(
                action=action,
                multiplier=multiplier,
                reasons=reasons,
                risk_tags=risk_tags,
            ),
            health_score,
            weight_cap,
        )
