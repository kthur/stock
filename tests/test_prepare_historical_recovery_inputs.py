from types import SimpleNamespace

import pandas as pd
import pytest

from scripts.prepare_historical_recovery_inputs import (
    crsp_prices, krx_prices, resolve_security, verify_fundamentals,
)


def test_crsp_links_historical_ticker_and_rejects_wrong_last_close():
    names = pd.DataFrame({
        "ticker": ["SOLR", "GTAT", "GTAT"],
        "comnam": ["GT SOLAR", "GT ADVANCED TECHNOLOGIES", "UNRELATED"],
        "permno": ["1", "1", "2"],
        "shrcd": ["11", "11", "11"],
    })
    assert resolve_security(names, "GTAT") == "1"
    meta = SimpleNamespace(
        listing_date=pd.Timestamp("2014-10-01"), delisting_date=pd.Timestamp("2014-10-06"),
    )
    daily = pd.DataFrame({
        "permno": ["1", "1"], "date": ["2014-10-01", "2014-10-03"],
        "open": ["13", "9"], "high": ["14", "10"], "low": ["12", "7"],
        "close": ["12", "8"], "volume": ["10", "20"], "cfacpr": ["2", "1"],
    })
    event = pd.DataFrame({
        "permno": ["1"], "last_trade_date": ["2014-10-03"], "dlstdt": ["2014-10-06"],
        "last_trade_close": ["8"],
    })
    result = crsp_prices(daily, event, "GTAT", "1", meta)
    assert result["close"].tolist() == [6, 8]
    assert result["unadjusted_close"].tolist() == [12, 8]
    event.loc[0, "last_trade_close"] = "7"
    with pytest.raises(ValueError, match="raw close disagrees"):
        crsp_prices(daily, event, "GTAT", "1", meta)


def test_krx_preserves_raw_close_and_checks_final_trade(tmp_path):
    raw = tmp_path / "raw.csv"
    adjusted = tmp_path / "adjusted.csv"
    raw.write_text(
        "일자,종목코드,시가,고가,저가,종가,거래량\n"
        "1996-01-03,008400,120,130,100,110,10\n2009-05-12,008400,12,13,10,11,20\n",
        encoding="utf-8",
    )
    adjusted.write_text(
        "date,symbol,open,high,low,close,volume\n"
        "19960103,008400,60,65,50,55,10\n20090512,008400,12,13,10,11,20\n",
        encoding="utf-8",
    )
    result = krx_prices(raw, adjusted)
    assert result["close"].tolist() == [55, 11]
    assert result["unadjusted_close"].tolist() == [110, 11]
    adjusted.write_text(adjusted.read_text().replace("20090512", "20090511"), encoding="utf-8")
    with pytest.raises(ValueError, match="trading dates differ"):
        krx_prices(raw, adjusted)


def test_partial_filing_db_blocks_run(tmp_path):
    import sqlite3

    path = tmp_path / "partial.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE stock_fundamentals_pit(symbol, period_end, date_available)")
        conn.execute("INSERT INTO stock_fundamentals_pit VALUES ('BSC','2007-12-31','2008-04-01')")
    frame = pd.DataFrame(index=pd.to_datetime(["1996-01-03", "2008-05-29"]))
    with pytest.raises(ValueError, match="Incomplete filing history.*BSC"):
        verify_fundamentals(path, {"BSC": frame})
