from __future__ import annotations
import json
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from typing import List
import pandas as pd
from domain.models import EarningsEventSnapshot, ScoredCandidate


class SnapshotStore:
    def __init__(self, base_dir: str = "data/snapshots/earnings_gap"):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def save_daily_snapshots(self, trade_date: date, events: List[EarningsEventSnapshot]) -> Path:
        rows = [asdict(e) for e in events]
        df = pd.DataFrame(rows)
        parquet_path = self.base_dir / f"events_{trade_date.isoformat()}.parquet"
        try:
            df.to_parquet(parquet_path, index=False)
            return parquet_path
        except ImportError:
            csv_path = self.base_dir / f"events_{trade_date.isoformat()}.csv"
            df.to_csv(csv_path, index=False, encoding="utf-8-sig")
            return csv_path

    def save_daily_signals(self, trade_date: date, candidates: List[ScoredCandidate]) -> Path:
        out_path = self.base_dir / f"signals_{trade_date.isoformat()}.json"
        payload = {
            "trade_date": trade_date.isoformat(),
            "generated_at": datetime.now().isoformat(),
            "count": len(candidates),
            "candidates": [
                {
                    "stock_code": c.snapshot.stock_code,
                    "stock_name": c.snapshot.stock_name,
                    "final_score": c.final_score,
                    "gap_magnitude": round(c.gap_magnitude_raw, 4),
                    "forensics_score": c.forensics_score,
                    "weight_cap": c.weight_cap,
                    "gate_action": c.gate_result.action.value,
                    "gate_reasons": c.gate_result.reasons,
                    "risk_tags": c.gate_result.risk_tags,
                    "details": c.details,
                }
                for c in candidates
            ],
        }
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return out_path
