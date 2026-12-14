"""Expand benchmark by +1,000 brand-new zero-overlap A-shares -> 2,211 stocks (~45% of SH/SZ A-share market)
and execute a comprehensive Red-Team Anomaly Hunt on Fundamental Forensics v2.7.
"""

from __future__ import annotations

import csv
import json
import os
import random
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adapters.financial_fetcher import ForensicsFinancialFetcher, assemble_forensics_input
from engine import (
    apply_cross_sectional_peer_normalization,
    build_forensics_gate,
    canonical_peer_group,
    compute_fragility_score,
)

UA = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
DC_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"


def sample_next_1000(existing_codes: set[str]) -> list[dict]:
    sess = requests.Session()
    sess.headers.update({"User-Agent": UA})
    all_rows = []
    for page in range(1, 13):
        params = {
            "reportName": "RPT_LICO_FN_CPD",
            "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_MARKET,PUBLISHNAME,TOTAL_OPERATE_INCOME,PARENT_NETPROFIT,REPORTDATE",
            "filter": "(REPORTDATE='2026-09-30')",
            "pageNumber": page,
            "pageSize": 500,
            "sortColumns": "TOTAL_OPERATE_INCOME",
            "sortTypes": "-1",
            "source": "WEB",
            "client": "WEB",
        }
        resp = sess.get(DC_URL, params=params, timeout=15)
        data = (resp.json().get("result") or {}).get("data") or []
        if not data:
            break
        all_rows.extend(data)
        if len(data) < 500:
            break

    candidates = []
    seen = set()
    for row in all_rows:
        code = str(row.get("SECURITY_CODE") or "").strip()
        name = str(row.get("SECURITY_NAME_ABBR") or "").strip()
        ind = str(row.get("PUBLISHNAME") or "").strip()
        rev = row.get("TOTAL_OPERATE_INCOME")
        if len(code) != 6 or not code.isdigit() or code in existing_codes or code in seen:
            continue
        if code.startswith(("60", "68")):
            secucode = f"{code}.SH"
        elif code.startswith(("00", "30")):
            secucode = f"{code}.SZ"
        else:
            continue
        seen.add(code)
        rev_b = (float(rev) / 1e8) if rev is not None else 0.0
        is_st = ("ST" in name.upper()) or ("退" in name)
        if is_st:
            tier = "ST_distressed"
        elif code.startswith("688"):
            tier = "STAR_688"
        elif code.startswith(("300", "301")):
            tier = "ChiNext_300"
        elif rev_b >= 150.0:
            tier = "Main_Large"
        elif rev_b >= 30.0:
            tier = "Main_Mid"
        elif rev_b >= 8.0:
            tier = "Main_Small"
        else:
            tier = "Main_Micro"
        candidates.append({
            "symbol": secucode,
            "name": name,
            "sw_ind": ind,
            "tier": tier,
            "cohort": f"batch4_1000_{tier}",
        })

    rng = random.Random(20261216)
    quotas = {
        "ST_distressed": 50,
        "STAR_688": 170,
        "ChiNext_300": 250,
        "Main_Large": 70,
        "Main_Mid": 180,
        "Main_Small": 180,
        "Main_Micro": 100,
    }
    by_tier = defaultdict(list)
    for c in candidates:
        by_tier[c["tier"]].append(c)

    selected = []
    for tier, q in quotas.items():
        by_ind = defaultdict(list)
        for c in by_tier[tier]:
            by_ind[c["sw_ind"] or "其他"].append(c)
        for lst in by_ind.values():
            rng.shuffle(lst)
        keys = sorted(by_ind.keys())
        rng.shuffle(keys)
        picked = []
        while len(picked) < q:
            added = False
            for k in keys:
                if by_ind[k] and len(picked) < q:
                    picked.append(by_ind[k].pop())
                    added = True
            if not added:
                break
        selected.extend(picked)
    return selected


def main() -> None:
    t0 = time.time()
    out_dir = Path(os.environ.get("FF_OUT_DIR", str(ROOT / "output")))
    out_dir.mkdir(parents=True, exist_ok=True)
    inter_dir = Path(os.environ.get("FF_INTER_DIR", str(ROOT / "intermediate")))
    inter_dir.mkdir(parents=True, exist_ok=True)

    prev_csv = out_dir / "batch_1211_v27_peer_forensics.csv"
    prev_rows = list(csv.DictReader(prev_csv.open(encoding="utf-8-sig")))
    existing_codes = {r["symbol"].split(".")[0] for r in prev_rows}

    next_1000 = sample_next_1000(existing_codes)
    print(f"Sampled {len(next_1000)} brand-new zero-overlap A-shares (total={len(prev_rows)+len(next_1000)})", flush=True)

    tasks = []
    for r in prev_rows:
        tasks.append({
            "symbol": r["symbol"],
            "name": r["name"],
            "cohort": r["cohort"],
            "tier": r["tier"],
            "sw_ind": r["industry_name"],
        })
    tasks.extend(next_1000)

    fetcher = ForensicsFinancialFetcher(cache_dir="/tmp/ff_v24_cache", timeout=12, retries=3)

    def eval_one(item):
        sym = item["symbol"]
        bundle = fetcher.fetch_bundle(sym, name_hint=item["name"], industry_hint=item["sw_ind"])
        if not bundle.get("industry_name") and item["sw_ind"]:
            bundle["industry_name"] = item["sw_ind"]
        inp = assemble_forensics_input(bundle, blind_name=False)
        pts, sc, det = compute_fragility_score(inp)
        gate = build_forensics_gate(inp, sc, det)
        return {
            "symbol": sym,
            "name": inp["name"],
            "cohort": item["cohort"],
            "tier": item["tier"],
            "sw_ind": item["sw_ind"],
            "industry_name": inp["industry_name"],
            "raw_peer_group": canonical_peer_group(inp["industry_name"], det["sector_profile"]),
            "sector_profile": det["sector_profile"],
            "report_period": inp["report_period"],
            "signals": inp["signals"],
            "point_scores": pts,
            "fragility_score": sc,
            "gate_action": gate["gate_action"],
            "is_blacklisted": gate["is_blacklisted"],
            "combo_triggers": det["combo_triggers"],
            "fq_score": det["subscores"].get("FQ"),
            "bs_score": det["subscores"].get("BS"),
            "delta_1y": (inp.get("trend") or {}).get("delta_1y"),
            "fragility_trend": (inp.get("trend") or {}).get("fragility_trend"),
            "top_drivers": [k for k, v in sorted(pts.items(), key=lambda kv: -kv[1])[:3] if v > 0],
            "veto_reasons": gate.get("veto_reasons") or [],
            "missing_ratio": det.get("missing_ratio"),
        }

    results = []
    errors = []
    done = 0
    with ThreadPoolExecutor(max_workers=16) as ex:
        futs = {ex.submit(eval_one, it): it for it in tasks}
        for f in as_completed(futs):
            it = futs[f]
            done += 1
            try:
                results.append(f.result())
            except Exception as e:
                errors.append((it["symbol"], it["name"], str(e)))
            if done % 300 == 0 or done == len(tasks):
                print(f"  Progress: {done}/{len(tasks)} ({len(errors)} errors) [{time.time()-t0:.1f}s]", flush=True)

    print(f"Completed: {len(results)}/{len(tasks)} OK, errors={len(errors)} in {time.time()-t0:.1f}s")
    if errors:
        print("Sample errors:", errors[:10])

    apply_cross_sectional_peer_normalization(results, min_peers=5, preset="standard")
    results.sort(key=lambda x: (-x["peer_adjusted_score"], x["symbol"]))

    # Save CSV + JSON for fast follow-up analysis
    cols = [
        "symbol", "name", "cohort", "tier", "industry_name", "peer_group", "peer_count",
        "sector_profile", "report_period", "fragility_score", "gate_action",
        "peer_rank_cleanest", "peer_risk_index", "peer_delta", "peer_adjusted_score",
        "peer_adjusted_band", "peer_adjusted_gate", "gate_changed", "fq_score", "bs_score",
        "delta_1y", "fragility_trend", "combo_triggers", "top_drivers", "veto_reasons",
        "missing_ratio",
    ]
    out_csv = out_dir / "batch_2211_v27_peer_forensics.csv"
    with out_csv.open("w", encoding="utf-8-sig", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=cols)
        w.writeheader()
        for it in results:
            pc = it["peer_context"]
            w.writerow({
                "symbol": it["symbol"],
                "name": it["name"],
                "cohort": it["cohort"],
                "tier": it["tier"],
                "industry_name": it["industry_name"],
                "peer_group": pc["peer_group"],
                "peer_count": pc["peer_count"],
                "sector_profile": it["sector_profile"],
                "report_period": it["report_period"],
                "fragility_score": it["fragility_score"],
                "gate_action": it["gate_action"],
                "peer_rank_cleanest": pc["peer_rank_cleanest"],
                "peer_risk_index": pc["peer_risk_index"],
                "peer_delta": pc["peer_delta"],
                "peer_adjusted_score": it["peer_adjusted_score"],
                "peer_adjusted_band": it["peer_adjusted_band"],
                "peer_adjusted_gate": it["peer_adjusted_gate"],
                "gate_changed": it["gate_action"] != it["peer_adjusted_gate"],
                "fq_score": it["fq_score"],
                "bs_score": it["bs_score"],
                "delta_1y": it["delta_1y"],
                "fragility_trend": it["fragility_trend"],
                "combo_triggers": "|".join(it["combo_triggers"]),
                "top_drivers": "|".join(it["top_drivers"]),
                "veto_reasons": "|".join(it["veto_reasons"]),
                "missing_ratio": it["missing_ratio"],
            })

    (inter_dir / "batch_2211_v27_full.json").write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")

    # ==================== 2,211-STOCK RED-TEAM ANOMALY HUNT ====================
    print("\n" + "=" * 105)
    print(f"2,211-STOCK v2.7 RED-TEAM ANOMALY HUNT (~45% OF SH/SZ A-SHARE MARKET)")
    print("=" * 105)
    print("Absolute Gate     :", dict(Counter(r["gate_action"] for r in results)))
    print("Peer-Adjusted Gate:", dict(Counter(r["peer_adjusted_gate"] for r in results)))

    unmapped = Counter(r["industry_name"] for r in results if r["raw_peer_group"] == "综合制造与服务" or r["peer_context"]["peer_fallback_used"])
    peer_prom = sum(1 for r in results if r["gate_action"] != "VETO" and r["peer_adjusted_gate"] == "VETO")
    st_all = [r for r in results if r["tier"] == "ST_distressed"]
    st_veto = sum(1 for r in st_all if r["peer_adjusted_gate"] == "VETO")
    fin_all = [r for r in results if r["sector_profile"] == "FINANCIAL"]
    fin_rv = [r for r in fin_all if r["peer_adjusted_gate"] in ("REDUCE", "VETO")]
    high_miss = [r for r in results if (r.get("missing_ratio") or 0) >= 0.35]
    non_st_vetos = [r for r in results if r["tier"] != "ST_distressed" and "ST" not in r["name"].upper() and r["peer_adjusted_gate"] == "VETO"]

    print(f"Unmapped/fallback: {sum(unmapped.values())}/{len(results)} {dict(unmapped)}")
    print(f"Peer-promoted VETOs: {peer_prom} | ST recall: {st_veto}/{len(st_all)} | Financials R+V: {len(fin_rv)}/{len(fin_all)} | High-missing: {len(high_miss)}")
    print(f"Non-ST VETOs: {len(non_st_vetos)}/{len(results)-len(st_all)} ({len(non_st_vetos)/(len(results)-len(st_all))*100:.2f}%)")

    # Hunt 1: Suspicious Non-ST VETOs (Debt < 50% OR Cash/SD >= 1.5 OR OCF > 0 & NI > 0)
    print("\n--- HUNT 1: SUSPICIOUS NON-ST VETOs (Debt < 50% OR Cash/SD >= 1.5 OR NI>0 & OCF>0) ---")
    susp_vetos = []
    for r in non_st_vetos:
        s = r["signals"]
        debt = s.get("debt_to_assets_pct") or 0
        csd = s.get("cash_to_short_debt") or 0
        ni = s.get("net_income_ltm") or 0
        ocf = s.get("ocf_ltm") or 0
        if debt < 50.0 or csd >= 1.5 or (ni > 0 and ocf > 0):
            susp_vetos.append(r)
    print(f"Found {len(susp_vetos)} suspicious Non-ST VETOs:")
    for r in susp_vetos:
        s = r["signals"]
        print(f"  {r['symbol']} {r['name']:<6} [{r['tier']}/{r['peer_context']['peer_group']}] abs={r['fragility_score']} adj={r['peer_adjusted_score']} | NI={(s.get('net_income_ltm') or 0)/1e8:.1f}亿 OCF={(s.get('ocf_ltm') or 0)/1e8:.1f}亿 C/SD={s.get('cash_to_short_debt')} Debt={s.get('debt_to_assets_pct')}% GW={s.get('goodwill_to_equity_pct')}% Spread={s.get('interest_yield_spread_pct')}% | veto={r['veto_reasons']} | combos={r['combo_triggers']}")

    # Hunt 2: Remaining Severe False Negatives in PASS/WATCH
    print("\n--- HUNT 2: SEVERE FALSE NEGATIVES IN PASS/WATCH ---")
    fn = []
    for r in results:
        if r["peer_adjusted_gate"] not in ("PASS", "WATCH") or r["sector_profile"] == "FINANCIAL":
            continue
        s = r["signals"]
        debt = s.get("debt_to_assets_pct") or 0
        ni = s.get("net_income_ltm")
        gw = s.get("goodwill_to_equity_pct") or 0
        oth = s.get("other_receivables_to_assets_pct") or 0
        reasons = []
        if debt >= 90 and ni is not None and ni < 0 and r["sector_profile"] not in ("AIRLINE_LEASE", "DEFENSE_SEASONAL"):
            reasons.append(f"DEBT={debt:.1f}%+LOSS")
        if gw >= 80 and debt >= 75:
            reasons.append(f"GW={gw:.1f}%+DEBT={debt:.1f}%")
        if oth >= 15:
            reasons.append(f"OTH_AR={oth:.1f}%")
        if reasons:
            fn.append((reasons, r))
    print(f"Found {len(fn)} severe FN candidates:")
    for reasons, r in fn[:15]:
        s = r["signals"]
        print(f"  [{','.join(reasons)}] {r['symbol']} {r['name']:<6} [{r['sector_profile']}/{r['peer_context']['peer_group']}] score={r['peer_adjusted_score']}({r['peer_adjusted_gate']}) | NI={(s.get('net_income_ltm') or 0)/1e8:.1f}亿 OCF={(s.get('ocf_ltm') or 0)/1e8:.1f}亿 C/SD={s.get('cash_to_short_debt')}")

    # Hunt 3: Financials R+V or high missing
    if fin_rv:
        print("\n--- HUNT 3: FINANCIALS FLAGGED ---")
        for r in fin_rv:
            print(f"  {r['symbol']} {r['name']} score={r['peer_adjusted_score']}({r['peer_adjusted_gate']}) top={r['top_drivers']}")
    if high_miss:
        print("\n--- HUNT 4: HIGH MISSING RATIO (>=0.35) ---")
        for r in high_miss[:10]:
            print(f"  {r['symbol']} {r['name']} miss={r['missing_ratio']} prof={r['sector_profile']} score={r['fragility_score']}")

    print("\n--- TIER DISTRIBUTION (2,211 STOCKS, v2.7) ---")
    by_tier = defaultdict(list)
    for r in results:
        by_tier[r["tier"]].append(r)
    for t in ["Prior_211", "Main_Large", "Main_Mid", "Main_Small", "Main_Micro", "ChiNext_300", "STAR_688", "ST_distressed"]:
        grp = by_tier.get(t, [])
        c = Counter(r["peer_adjusted_gate"] for r in grp)
        print(f"  {t:<15} N={len(grp):3d} | PASS={c['PASS']:3d} ({c['PASS']/max(len(grp),1)*100:4.1f}%) | WATCH={c['WATCH']:3d} | REDUCE={c['REDUCE']:3d} | VETO={c['VETO']:3d}")

    print("\n--- 15 INDUSTRY PEER GROUPS (2,211 STOCKS, v2.7) ---")
    by_pg = defaultdict(list)
    for r in results:
        by_pg[r["peer_context"]["peer_group"]].append(r)
    for pg, grp in sorted(by_pg.items(), key=lambda x: -len(x[1])):
        gs = sorted(grp, key=lambda x: x["peer_adjusted_score"])
        c, k = gs[0], gs[-1]
        rv = sum(1 for x in grp if x["peer_adjusted_gate"] in ("REDUCE", "VETO"))
        print(f"  [{pg:<12}] N={len(grp):3d} | Cleanest: {c['name']}({c['peer_adjusted_score']}) | Riskiest: {k['name']}({k['peer_adjusted_score']} {k['peer_adjusted_gate']}) | R+V={rv}")


if __name__ == "__main__":
    main()
