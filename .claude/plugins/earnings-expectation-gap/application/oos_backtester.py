from __future__ import annotations
from datetime import date
from typing import Dict, List
import numpy as np
import pandas as pd
from domain.gates import GateConfig
from domain.scorer import ExpectationGapScorer
from storage.providers import MarketDataProvider


class OOSBacktester:
    def __init__(self, provider: MarketDataProvider):
        self.provider = provider

    def run_ablation_study(
        self,
        trade_dates: List[date],
        top_n_per_day: int = 5,
        horizons: List[int] = [5, 10, 20],
    ) -> pd.DataFrame:
        configs = {
            "1_Baseline": ExpectationGapScorer(
                enable_forensics=False,
                gate_config=GateConfig(
                    enable_distribution_gate=False,
                    enable_lhb_gate=False,
                    enable_stale_consensus_gate=False,
                    enable_overbought_gate=False,
                ),
            ),
            "2_+Forensics": ExpectationGapScorer(
                enable_forensics=True,
                gate_config=GateConfig(
                    enable_distribution_gate=False,
                    enable_lhb_gate=False,
                    enable_stale_consensus_gate=False,
                    enable_overbought_gate=False,
                ),
            ),
            "3_+Full_Gates": ExpectationGapScorer(
                enable_forensics=True,
                gate_config=GateConfig(),
            ),
        }

        daily_events_cache = {d: self.provider.fetch_daily_events(d) for d in trade_dates}
        summary_rows = []

        for exp_name, scorer in configs.items():
            returns_by_h: Dict[int, List[float]] = {h: [] for h in horizons}

            for d, events in daily_events_cache.items():
                if not events:
                    continue
                picks = scorer.rank(events)[:top_n_per_day]
                for p in picks:
                    fwd = self.provider.fetch_forward_returns(p.snapshot.stock_code, d, horizons)
                    for h in horizons:
                        if h in fwd and not np.isnan(fwd[h]):
                            returns_by_h[h].append(fwd[h])

            row = {"Experiment": exp_name, "Total_Trades": len(returns_by_h[horizons[0]])}
            for h in horizons:
                arr = np.array(returns_by_h[h], dtype=float)
                if len(arr) == 0:
                    row[f"{h}D_Mean"] = 0.0
                    row[f"{h}D_WinRate"] = 0.0
                else:
                    row[f"{h}D_Mean"] = round(float(np.mean(arr)), 4)
                    row[f"{h}D_WinRate"] = round(float(np.mean(arr > 0)), 4)
            summary_rows.append(row)

        return pd.DataFrame(summary_rows)
