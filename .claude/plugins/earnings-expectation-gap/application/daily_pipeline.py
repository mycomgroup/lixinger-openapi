from __future__ import annotations
from datetime import date
from typing import List
from domain.models import ScoredCandidate
from domain.scorer import ExpectationGapScorer
from storage.providers import MarketDataProvider
from storage.snapshot_store import SnapshotStore


class DailyEarningsGapPipeline:
    def __init__(
        self,
        provider: MarketDataProvider,
        store: SnapshotStore,
        top_n: int = 10,
    ):
        self.provider = provider
        self.store = store
        self.scorer = ExpectationGapScorer(enable_forensics=True)
        self.top_n = top_n

    def run(self, trade_date: date) -> List[ScoredCandidate]:
        events = self.provider.fetch_daily_events(trade_date)
        if not events:
            return []
        self.store.save_daily_snapshots(trade_date, events)
        ranked = self.scorer.rank(events)
        top_candidates = ranked[: self.top_n]
        self.store.save_daily_signals(trade_date, top_candidates)
        return top_candidates
