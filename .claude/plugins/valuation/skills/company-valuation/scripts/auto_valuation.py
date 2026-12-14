#!/usr/bin/env python3
"""
Backward-compatible entry point for company-valuation skill.
Delegates all calculations to core.engine and automatically includes Reverse DCF,
2D sensitivity matrices, historical valuation anchors, and Football Field charts.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(_PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_ROOT))

from core.engine import *  # noqa: F401, F403
from core.engine import load_input, run_valuation


def main() -> None:
    parser = argparse.ArgumentParser(description="Automated Company Valuation Engine (Upgraded)")
    parser.add_argument("--input", required=True, help="Path to valuation input JSON")
    parser.add_argument("--outdir", default=".", help="Directory to write outputs")
    parser.add_argument("--no-charts", action="store_true", help="Skip Football Field & Heatmap PNG generation")
    parser.add_argument("--archive-cases", default=None, help="Optional root directory to archive snapshot under cases/<symbol>/<date>/")
    args = parser.parse_args()

    data = load_input(Path(args.input))
    outdir = Path(args.outdir)
    archive_root = Path(args.archive_cases) if args.archive_cases else None
    summary, _ = run_valuation(
        data,
        outdir=outdir,
        generate_charts=not args.no_charts,
        archive_cases_root=archive_root,
    )
    print(f"Wrote: {outdir / 'valuation_summary.json'}")
    print(f"Wrote: {outdir / 'valuation_report.md'}")
    if not args.no_charts and (outdir / "football_field.png").exists():
        print(f"Wrote: {outdir / 'football_field.png'}")
    if not args.no_charts and (outdir / "sensitivity_heatmap.png").exists():
        print(f"Wrote: {outdir / 'sensitivity_heatmap.png'}")
    print(f"Status: {summary['qc_status']}")


if __name__ == "__main__":
    main()
