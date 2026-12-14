"""Regression tests for Fundamental Forensics v2.8 (2,211-stock scale edge-case polish)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import build_forensics_gate, canonical_peer_group, compute_fragility_score


def test_v28_strong_ocf_low_score_cash_debt_paradox_stays_reduce_not_veto():
    # Company with strong real cash flow (OCF = 2.3x NI, ocf_ni_risk=0) and low score (20.5)
    # should NOT jump to hard VETO even if spread >= 2.0%; stays REDUCE for review.
    bohui_like = {
        "symbol": "300839.SZ",
        "name": "博汇股份",
        "industry_name": "化工-化学制品",
        "signals": {
            "ocf_ltm": 1.6e8,
            "net_income_ltm": 0.7e8,
            "ocf_to_net_income": 2.28,
            "receivables_to_revenue_pct": 5.0,
            "sloan_accrual_ratio_pct": -5.0,
            "inventory_growth_yoy_pct": 5.0,
            "goodwill_to_equity_pct": 0.0,
            "other_receivables_to_assets_pct": 0.5,
            "cash_to_short_debt": 0.665,
            "cash_to_assets_pct": 30.0,
            "interest_debt_to_assets_pct": 48.0,
            "interest_yield_spread_pct": 2.3,
            "debt_to_assets_pct": 64.6,
            "st_delist_risk_score": 0.0,
        },
    }
    _, sc, det = compute_fragility_score(bohui_like)
    g = build_forensics_gate(bohui_like, sc, det)
    assert "cash_debt_paradox_combo" in det["combo_triggers"]
    assert sc < 40.0
    assert g["gate_action"] == "REDUCE"


def test_v28_conglomerate_industry_maps_to_service_group():
    assert canonical_peer_group("综合-综合-综合", "STANDARD") == "商贸传媒与综合服务"
