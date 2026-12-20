"""Check availability/history of defensive asset series for universe expansion.

Candidates: gold, US Treasury bond ETFs (total-return proxies), T-bill ETF.
Prints first/last date and row count per ticker; saves nothing.
"""
import sys

try:
    import yfinance as yf
except ImportError:
    print("yfinance not installed. Run: pip install yfinance")
    sys.exit(1)

CANDIDATES = {
    "GOLD_futures": "GC=F",
    "GOLD_spot": "XAUUSD=X",
    "IEF_7_10y": "IEF",
    "TLT_20y_plus": "TLT",
    "SHY_1_3y": "SHY",
    "BIL_tbill": "BIL",
    "AGG_bond": "AGG",
    "DBC_commodity": "DBC",
}

for name, ticker in CANDIDATES.items():
    try:
        df = yf.download(ticker, start="1996-01-01", end="2026-09-01",
                         auto_adjust=True, progress=False)
        if df is None or len(df) == 0:
            print(f"{name:16s} {ticker:10s} NO DATA")
            continue
        print(f"{name:16s} {ticker:10s} rows={len(df):6d} "
              f"{df.index[0].date()} ~ {df.index[-1].date()}")
    except Exception as e:
        print(f"{name:16s} {ticker:10s} ERROR {e}")
