"""V16 Real-Instrument Mapping & Fixed-Date (2026-06-17) W6 Diagnostic (SHADOW_ONLY).

Demonstrates the exact drop-reason & orderability transformation when real recovered ETF proxies
(17 unique ETFs covering all 18 RAW_INDEX_SIGNALS) and real spot FX (`TWD`, `SGD`, `CAD`, `JPY`,
`USD`, plus `USDKRW/USDXXX` cross for `CNY`, `BRL`) replace raw index levels & single-FX fallback.

Reads ONLY from `scratch/return_improvement_v16/recovered_data/` and writes under
`scratch/return_improvement_v16/w6_real_instrument_<stamp>/`.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_return_improvement.instrument_map import (  # noqa: E402
    INDEX_TO_DOCUMENTED_ETF_PROXY,
    RAW_INDEX_SIGNALS,
    InstrumentSpec,
    explain_target_drop_reason,
)

REC_DIR = ROOT / "scratch" / "return_improvement_v16" / "recovered_data"
# Exact V3 §4.2 fixed 2026-06-17 A11 8 dropped assets (100M KRW account!)
FIXED_2026_06_17_DROPPED: Tuple[Tuple[str, str, float, float], ...] = (
    # (signal_asset_id, orig_ccy, target_weight, legacy_raw_price)
    ("TAIWAN_TWSE", "TWD", 0.14420, 45877.39),
    ("CHINA_SZSE", "CNY", 0.09650, 15880.95),
    ("CANADA_TSX", "CAD", 0.05280, 35125.10),
    ("NASDAQ", "USD", 0.04382, 26021.66),
    ("JAPAN_TSE", "JPY", 0.03950, 69902.25),
    ("BRAZIL_B3", "BRL", 0.02760, 168454.00),
    ("AVGO", "USD", 0.00505, 390.85),
    ("032830", "KRW", 0.00446, 447000.00),
)
CAPITAL_KRW = 100_000_000.0
TEST_DATE = pd.Timestamp("2026-06-17")


def _load_close_on_or_before(path: Path, dt: pd.Timestamp) -> Tuple[Optional[float], Optional[str]]:
    if not path.is_file():
        return None, None
    df = pd.read_parquet(path)
    df["date"] = pd.to_datetime(df["date"])
    sub = df[df["date"] <= dt].sort_values("date")
    if sub.empty:
        return None, None
    last = sub.iloc[-1]
    return float(last["close"]), str(last["date"].date())


def _resolve_fx_krw(ccy: str, dt: pd.Timestamp) -> Tuple[Optional[float], str, Optional[str]]:
    if ccy == "KRW":
        return 1.0, "IDENTITY_KRW", str(dt.date())
    fx_dir = REC_DIR / "fx"
    direct_map = {
        "USD": "KRW_X.parquet",
        "JPY": "JPYKRW_X.parquet",
        "TWD": "TWDKRW_X.parquet",
        "SGD": "SGDKRW_X.parquet",
        "CAD": "CADKRW_X.parquet",
    }
    if ccy in direct_map:
        px, odt = _load_close_on_or_before(fx_dir / direct_map[ccy], dt)
        if px is not None and px > 0:
            return px, f"YAHOO_{direct_map[ccy].replace('.parquet', '')}", odt
    # Honest cross fallback for CNY / BRL where direct XXXKRW=X has only 1 bar on Yahoo
    uk, udt = _load_close_on_or_before(fx_dir / "KRW_X.parquet", dt)
    ux, xdt = _load_close_on_or_before(fx_dir / f"{ccy}_X.parquet", dt)
    if uk and ux and ux > 0:
        return uk / ux, f"YAHOO_CROSS_KRW_X_DIV_{ccy}_X", min(str(udt), str(xdt))
    return None, "MISSING_SPOT_FX", None


def main() -> None:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = ROOT / "scratch" / "return_improvement_v16" / f"w6_real_instrument_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    etf_dir = REC_DIR / "etfs"
    usdkrw_px, usdkrw_src, usdkrw_dt = _resolve_fx_krw("USD", TEST_DATE)
    print(f"[W6 REAL DIAG] Date={TEST_DATE.date()} | USD/KRW={usdkrw_px:.2f} ({usdkrw_src} @ {usdkrw_dt})", flush=True)

    rows: List[Dict[str, Any]] = []
    recovered_weight = 0.0
    for sig_id, orig_ccy, w, legacy_px in FIXED_2026_06_17_DROPPED:
        if sig_id in RAW_INDEX_SIGNALS:
            etf_tk = INDEX_TO_DOCUMENTED_ETF_PROXY[sig_id]
            safe_fn = etf_tk.replace(".", "_").replace("=", "_") + ".parquet"
            px, px_dt = _load_close_on_or_before(etf_dir / safe_fn, TEST_DATE)
            etf_ccy = "KRW" if etf_tk.endswith(".KS") else "USD"
            fx_v, fx_src, fx_dt = _resolve_fx_krw(etf_ccy, TEST_DATE)
            spec = InstrumentSpec(
                signal_asset_id=sig_id,
                instrument_id=etf_tk if px is not None else None,
                instrument_type="ETF_PROXY" if px is not None else "INDEX_SIGNAL_UNMAPPED",
                asset_class="EQUITY",
                exchange="KRX" if etf_ccy == "KRW" else "US_ETF",
                quote_currency=etf_ccy,
                base_index_currency=orig_ccy,
                fx_source=fx_src,
                lot_size=1,
                contract_multiplier=1.0,
                is_tradable_in_cash_account=(px is not None and fx_v is not None),
                documented_proxy_ticker=etf_tk,
                valid_from="2000-01-01",
                valid_to=None,
                unmapped_reason=None if (px is not None and fx_v is not None) else "MISSING_RECOVERED_ETF_OR_FX",
            )
            diag = explain_target_drop_reason(sig_id, w, CAPITAL_KRW, spec, px, fx_v, legacy_mode=False)
            eff_fx = 1.0 if etf_ccy == "KRW" else float(fx_v or 1.0)
            ord_qty = int(float(diag["raw_qty"] or 0.0) + 1e-9) if diag["stage"] == "OK" else 0
            filled_krw = ord_qty * float(px or 0.0) * eff_fx
            invested_w = filled_krw / CAPITAL_KRW
        else:
            # Individual stocks (AVGO, 032830): genuine lot-floor / capital constraint on 100M KRW account!
            fx_v, fx_src, fx_dt = _resolve_fx_krw(orig_ccy, TEST_DATE)
            spec = InstrumentSpec(
                signal_asset_id=sig_id, instrument_id=sig_id, instrument_type="CASH_EQUITY",
                asset_class="EQUITY", exchange="KRX" if orig_ccy == "KRW" else "NASDAQ",
                quote_currency=orig_ccy, base_index_currency=orig_ccy, fx_source=fx_src,
                lot_size=1, contract_multiplier=1.0, is_tradable_in_cash_account=True,
                documented_proxy_ticker=sig_id, valid_from="1996-01-01", valid_to=None, unmapped_reason=None,
            )
            diag = explain_target_drop_reason(sig_id, w, CAPITAL_KRW, spec, legacy_px, fx_v, legacy_mode=False)
            ord_qty = int(float(diag["raw_qty"] or 0.0) + 1e-9) if diag["stage"] == "OK" else 0
            eff_fx = 1.0 if orig_ccy == "KRW" else float(fx_v or 1.0)
            filled_krw = ord_qty * legacy_px * eff_fx
            invested_w = filled_krw / CAPITAL_KRW
            px, px_dt = legacy_px, str(TEST_DATE.date())

        recovered_weight += invested_w
        row = {
            "signal_asset_id": sig_id,
            "orig_currency": orig_ccy,
            "target_weight_pct": round(w * 100.0, 3),
            "legacy_raw_price": legacy_px,
            "real_instrument": spec.instrument_id,
            "trade_currency": spec.quote_currency,
            "real_price": round(float(px), 2) if px is not None else None,
            "price_date": px_dt,
            "fx_to_krw": round(float(fx_v), 4) if fx_v is not None else None,
            "fx_source": fx_src,
            "stage": diag["stage"],
            "reason": diag["reason"],
            "raw_qty": diag["raw_qty"],
            "floored_qty": ord_qty,
            "filled_krw": round(filled_krw, 0),
            "filled_weight_pct": round(invested_w * 100.0, 3),
            "residual_cash_pct": round((w - invested_w) * 100.0, 3),
        }
        rows.append(row)
        print(
            f"  {sig_id:12s} ({w*100:5.2f}%) -> {str(spec.instrument_id):10s} [{spec.quote_currency}] "
            f"px={px:8.2f} qty={ord_qty:4d} filled={invested_w*100:5.2f}% ({diag['stage']}: {diag['reason']})",
            flush=True,
        )

    tot_tgt_pct = sum(r["target_weight_pct"] for r in rows)
    df = pd.DataFrame(rows)
    df.to_csv(out_dir / "fixed_2026_06_17_real_vs_legacy.csv", index=False)

    # Also build coverage summary for ALL 18 documented equity ETF proxies
    etf_cov: List[Dict[str, Any]] = []
    for sig_id, etf_tk in sorted(INDEX_TO_DOCUMENTED_ETF_PROXY.items()):
        safe_fn = etf_tk.replace(".", "_").replace("=", "_") + ".parquet"
        p = etf_dir / safe_fn
        if p.is_file():
            edf = pd.read_parquet(p)
            edf["date"] = pd.to_datetime(edf["date"])
            px_0617, dt_0617 = _load_close_on_or_before(p, TEST_DATE)
            etf_cov.append({
                "signal_asset_id": sig_id, "etf_ticker": etf_tk,
                "first_date": str(edf["date"].min().date()), "last_date": str(edf["date"].max().date()),
                "rows": int(len(edf)), "price_2026_06_17": round(px_0617, 2) if px_0617 else None,
                "tradable_2006_start": bool(str(edf["date"].min().date()) <= "2006-01-01"),
                "tradable_2026_06_17": px_0617 is not None,
            })
    pd.DataFrame(etf_cov).to_csv(out_dir / "all_18_index_etf_coverage.csv", index=False)

    # Check direct spot FX coverage on 2026-06-17
    fx_cov: List[Dict[str, Any]] = []
    for ccy in ("USD", "JPY", "TWD", "SGD", "CNY", "CAD", "BRL"):
        fx_v, fx_src, fx_dt = _resolve_fx_krw(ccy, TEST_DATE)
        fx_cov.append({"currency": ccy, "fx_to_krw_2026_06_17": round(float(fx_v), 4) if fx_v else None, "source": fx_src, "observed_date": fx_dt})
    pd.DataFrame(fx_cov).to_csv(out_dir / "spot_fx_coverage_2026_06_17.csv", index=False)

    summary = {
        "test_date": str(TEST_DATE.date()),
        "capital_krw": CAPITAL_KRW,
        "dropped_8_total_target_pct": round(tot_tgt_pct, 3),
        "legacy_filled_pct": 0.0,
        "real_etf_filled_pct": round(recovered_weight * 100.0, 3),
        "remaining_lot_floor_cash_pct": round(tot_tgt_pct - recovered_weight * 100.0, 3),
        "all_18_etfs_tradable_2026_06_17": sum(1 for r in etf_cov if r["tradable_2026_06_17"]),
        "all_18_etfs_tradable_from_2006": sum(1 for r in etf_cov if r["tradable_2006_start"]),
        "spot_fx_present_2026_06_17": sum(1 for r in fx_cov if r["fx_to_krw_2026_06_17"] is not None),
        "shadow_only": True,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"[W6 REAL DIAG DONE] {summary['dropped_8_total_target_pct']:.3f}%p previously dropped -> "
        f"{summary['real_etf_filled_pct']:.3f}%p NOW ORDERABLE, "
        f"{summary['remaining_lot_floor_cash_pct']:.3f}%p genuine lot-floor residual cash! "
        f"({summary['all_18_etfs_tradable_2026_06_17']}/18 ETFs tradable on 2026-06-17, "
        f"{summary['all_18_etfs_tradable_from_2006']}/18 from 2006)",
        flush=True,
    )


if __name__ == "__main__":
    main()
