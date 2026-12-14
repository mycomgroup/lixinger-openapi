from __future__ import annotations
from typing import List
import numpy as np
from .models import EarningsEventSnapshot, GateAction, GateResult, ScoredCandidate
from .forensics_adapter import ForensicsAdapter
from .gates import FailureModeGates, GateConfig


class ExpectationGapScorer:
    def __init__(
        self,
        enable_forensics: bool = True,
        gate_config: GateConfig | None = None,
    ):
        self.enable_forensics = enable_forensics
        self.forensics = ForensicsAdapter()
        self.gates = FailureModeGates(gate_config)

    @staticmethod
    def _calc_gap_magnitude(ev: EarningsEventSnapshot) -> float:
        anchor = ev.consensus_np if ev.consensus_np is not None else ev.implied_anchor_np
        if anchor is None or np.isnan(anchor) or abs(anchor) < 1e-6:
            return 0.0
        gap = (ev.forecast_np_mid - anchor) / abs(anchor)
        if not np.isfinite(gap):
            return 0.0
        return float(np.clip(gap, -1.0, 3.0))

    @staticmethod
    def _calc_under_traded_score(ev: EarningsEventSnapshot) -> float:
        ret = ev.t0_close_return
        vol = ev.t0_vol_ratio_20d
        ret_score = max(0.0, 1.0 - abs(ret - 0.045) / 0.075)
        vol_score = max(0.0, 1.0 - abs(vol - 1.7) / 1.5)
        return 0.6 * ret_score + 0.4 * vol_score

    @staticmethod
    def _zscore(values: List[float]) -> List[float]:
        arr = np.array(values, dtype=float)
        if len(arr) <= 1 or np.std(arr) < 1e-8:
            return [0.0] * len(arr)
        return ((arr - np.mean(arr)) / np.std(arr)).tolist()

    def rank(self, events: List[EarningsEventSnapshot]) -> List[ScoredCandidate]:
        passed_items = []

        for ev in events:
            if self.enable_forensics:
                f_gate, f_score, w_cap = self.forensics.evaluate(ev)
                if f_gate.action == GateAction.HARD_VETO:
                    continue
            else:
                f_gate, f_score, w_cap = GateResult(GateAction.PASS), 50.0, 0.10

            m_gate = self.gates.evaluate(ev)
            if m_gate.action == GateAction.HARD_VETO:
                continue

            combined_gate = GateResult(
                action=(
                    GateAction.SOFT_DOWNGRADE
                    if (f_gate.action == GateAction.SOFT_DOWNGRADE or m_gate.action == GateAction.SOFT_DOWNGRADE)
                    else GateAction.PASS
                ),
                multiplier=f_gate.multiplier * m_gate.multiplier,
                reasons=f_gate.reasons + m_gate.reasons,
                risk_tags=f_gate.risk_tags,
            )

            gap_raw = self._calc_gap_magnitude(ev)
            if gap_raw <= 0.05:
                continue

            ut_raw = self._calc_under_traded_score(ev)
            passed_items.append((ev, combined_gate, f_score, w_cap, gap_raw, ut_raw))

        if not passed_items:
            return []

        z_gap = self._zscore([x[4] for x in passed_items])
        z_ut = self._zscore([x[5] for x in passed_items])
        z_for = self._zscore([x[2] for x in passed_items])

        candidates: List[ScoredCandidate] = []
        for idx, (ev, gate, f_score, w_cap, gap_raw, ut_raw) in enumerate(passed_items):
            raw_z = 0.45 * z_gap[idx] + 0.35 * z_ut[idx] + 0.20 * z_for[idx]
            # 映射到正区间 [10, 100]，确保 Soft Downgrade 乘数在任何截面下都严格生效
            base_score = float(np.clip(50.0 + 15.0 * raw_z, 10.0, 100.0))
            final_score = base_score * gate.multiplier

            candidates.append(
                ScoredCandidate(
                    snapshot=ev,
                    gate_result=gate,
                    forensics_score=f_score,
                    gap_magnitude_raw=gap_raw,
                    under_traded_raw=ut_raw,
                    final_score=round(final_score, 4),
                    weight_cap=w_cap,
                    details={
                        "z_gap": round(z_gap[idx], 3),
                        "z_under_traded": round(z_ut[idx], 3),
                        "z_forensics": round(z_for[idx], 3),
                        "base_score": round(base_score, 2),
                    },
                )
            )

        candidates.sort(key=lambda c: c.final_score, reverse=True)
        return candidates
