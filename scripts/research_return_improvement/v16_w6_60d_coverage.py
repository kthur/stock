"""V16 60-day (2026-06-09..2026-08-31) Real-Instrument Orderability Coverage for A00 & R3 (SHADOW_ONLY)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement.instrument_map import (  # noqa: E402
    ETF_LIKE_SIGNALS,
    INDEX_TO_DOCUMENTED_ETF_PROXY,
    NON_CASH_OR_SYNTH_INDEX_SIGNALS,
    RAW_INDEX_SIGNALS,
)

TARGETS_DIR = ROOT / "scratch" / "return_improvement_v5" / "review_3f2ed72a"
ETF_DIR = ROOT / "scratch" / "return_improvement_v16" / "recovered_data" / "etfs"
OUT_DIR = ROOT / "scratch" / "return_improvement_v16" / "w6_60d_coverage"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Load recovered ETF date ranges
    etf_first: Dict[str, str] = {}
    for sig_id, tk in INDEX_TO_DOCUMENTED_ETF_PROXY.items():
        p = ETF_DIR / (tk.replace(".", "_").replace("=", "_") + ".parquet")
        if p.is_file():
            df = pd.read_parquet(p, columns=["date"])
            etf_first[sig_id] = str(pd.to_datetime(df["date"]).min().date())

    summary_rows: List[Dict[str, Any]] = []
    for name, fn in (("A00", "A00_targets.json"), ("R3", "R3_targets.json")):
        tgts = json.loads((TARGETS_DIR / fn).read_text(encoding="utf-8"))
        # Filter to the 60-day W6 evaluation window
        dts = sorted(d for d in tgts.keys() if "2026-06-09" <= d <= "2026-08-31")
        if not dts:
            summary_rows.append({"model": name, "dates": 0})
            continue
        tot_w = legacy_ok_w = v16_ok_w = deriv_w = unmapped_w = 0.0
        for d in dts:
            for sym, w in tgts[d].items():
                aw = abs(float(w))
                tot_w += aw
                if sym in RAW_INDEX_SIGNALS:
                    if sym in etf_first and etf_first[sym] <= d:
                        v16_ok_w += aw
                    else:
                        unmapped_w += aw
                elif sym in NON_CASH_OR_SYNTH_INDEX_SIGNALS:
                    deriv_w += aw
                elif sym in ETF_LIKE_SIGNALS:
                    legacy_ok_w += aw
                    v16_ok_w += aw
                else:
                    # Individual cash equity
                    legacy_ok_w += aw
                    v16_ok_w += aw
        n = len(dts)
        rec = {
            "model": name,
            "rebalance_dates": n,
            "first_date": dts[0],
            "last_date": dts[-1],
            "avg_gross_target_pct": round(tot_w / n * 100.0, 2),
            "legacy_orderable_pct_of_gross": round(legacy_ok_w / max(tot_w, 1e-9) * 100.0, 2),
            "v16_orderable_pct_of_gross": round(v16_ok_w / max(tot_w, 1e-9) * 100.0, 2),
            "gain_pp_of_gross": round((v16_ok_w - legacy_ok_w) / max(tot_w, 1e-9) * 100.0, 2),
            "legacy_orderable_nav_pct": round(legacy_ok_w / n * 100.0, 2),
            "v16_orderable_nav_pct": round(v16_ok_w / n * 100.0, 2),
            "remaining_deriv_spot_nav_pct": round(deriv_w / n * 100.0, 2),
            "remaining_unmapped_nav_pct": round(unmapped_w / n * 100.0, 2),
        }
        summary_rows.append(rec)
        print(
            f"  {name}: dates={n} ({dts[0]}..{dts[-1]}) gross={rec['avg_gross_target_pct']:.2f}% | "
            f"orderable {rec['legacy_orderable_pct_of_gross']:.2f}% -> {rec['v16_orderable_pct_of_gross']:.2f}% "
            f"(+{rec['gain_pp_of_gross']:.2f}%p of gross) | deriv/futures={rec['remaining_deriv_spot_nav_pct']:.2f}%p | unmapped={rec['remaining_unmapped_nav_pct']:.2f}%p",
            flush=True,
        )

    pd.DataFrame(summary_rows).to_csv(OUT_DIR / "w6_60d_orderable_coverage.csv", index=False)
    # Also report which derivatives/spot signals remain unmapped (need futures/GLD/USO/TLT-type mapping next!)
    r3_tgts = json.loads((TARGETS_DIR / "R3_targets.json").read_text(encoding="utf-8"))
    dts = sorted(d for d in r3_tgts.keys() if "2026-06-09" <= d <= "2026-08-31")
    deriv_avg: Dict[str, float] = {}
    for d in dts:
        for sym, w in r3_tgts[d].items():
            if sym in NON_CASH_OR_SYNTH_INDEX_SIGNALS:
                deriv_avg[sym] = deriv_avg.get(sym, 0.0) + abs(float(w)) / max(1, len(dts))
    deriv_sorted = sorted(deriv_avg.items(), key=lambda x: -x[1])
    (OUT_DIR / "summary.json").write_text(json.dumps({"rows": summary_rows, "r3_remaining_deriv_avg_nav_pct": {k: round(v * 100.0, 3) for k, v in deriv_sorted}}, indent=2), encoding="utf-8")
    print("  Remaining NON_CASH/DERIV signals in R3:", {k: round(v * 100.0, 2) for k, v in deriv_sorted}, flush=True)


if __name__ == "__main__":
    main()
