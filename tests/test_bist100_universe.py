"""
Unit tests for backend/bist100_universe.py (BIST-100 Master Universe).
"""

import re

from backend.bist100_universe import (
    BIST_100_UNIVERSE,
    get_bist100_map,
    get_bist100_tickers,
)

TICKER_PATTERN = re.compile(r"^[A-Z0-9]{3,8}$")

REQUIRED_TICKERS = {
    "THYAO", "PGSUS", "KCHOL", "AGHOL", "BERA", "ASELS", "TUPRS", "BIMAS",
    "EREGL", "SISE", "FROTO", "GARAN", "AKBNK", "ISCTR", "YKBNK", "SAHOL",
    "TCELL", "TTKOM", "SASA", "HEKTS", "ENKAI", "MGROS", "TOASO", "ARCLK",
    "PETKM", "KOZAL", "KRDMD", "DOAS", "ULKER", "AEFES", "CCOLA", "ASTOR",
    "KONTR", "MIATK", "EKGYO", "GUBRF", "OYAKC", "VESTL", "ALARK", "BRSAN",
    "TAVHL", "TTRAK", "CIMSA", "SOKM", "MAVI", "OTKAR", "HALKB", "VAKBN",
    "TSKB", "ISMEN",
}


def test_bist100_universe_exact_count():
    assert len(BIST_100_UNIVERSE) == 100


def test_bist100_tickers_unique_and_valid_format():
    tickers = [entry["ticker"] for entry in BIST_100_UNIVERSE]
    assert len(set(tickers)) == 100
    for ticker in tickers:
        assert isinstance(ticker, str)
        assert TICKER_PATTERN.match(ticker), f"Invalid ticker format: {ticker}"


def test_bist30_exact_count():
    bist30_entries = [entry for entry in BIST_100_UNIVERSE if entry.get("bist30") is True]
    assert len(bist30_entries) == 30
    for entry in BIST_100_UNIVERSE:
        assert isinstance(entry["bist30"], bool)


def test_bist100_entries_have_valid_fields():
    required_keys = {"ticker", "name", "sector", "bist30", "aliases", "fallback_price"}
    for entry in BIST_100_UNIVERSE:
        assert required_keys.issubset(entry.keys()), f"Missing keys in {entry}"

        assert isinstance(entry["name"], str) and entry["name"].strip() != ""
        assert isinstance(entry["sector"], str) and entry["sector"].strip() != ""

        aliases = entry["aliases"]
        assert isinstance(aliases, list) and len(aliases) > 0
        for alias in aliases:
            assert isinstance(alias, str) and alias.strip() != ""

        price = entry["fallback_price"]
        assert isinstance(price, (int, float)) and not isinstance(price, bool)
        assert price > 0


def test_required_core_tickers_present():
    tickers = set(get_bist100_tickers())
    missing = REQUIRED_TICKERS - tickers
    assert not missing, f"Missing required BIST tickers: {sorted(missing)}"


def test_helper_functions():
    tickers = get_bist100_tickers()
    universe_map = get_bist100_map()

    assert len(tickers) == 100
    assert len(universe_map) == 100
    assert set(tickers) == set(universe_map.keys())
    assert universe_map["THYAO"]["name"] == "Türk Hava Yolları A.O."
    assert universe_map["THYAO"]["bist30"] is True
    assert universe_map["THYAO"]["fallback_price"] == 309.75


def test_company_metadata_idempotent_migration():
    from sqlalchemy import create_engine, inspect, text
    from backend.database import _ensure_company_metadata_columns

    legacy_engine = create_engine("sqlite:///:memory:")
    with legacy_engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE company_metadata (
                    ticker VARCHAR(20) PRIMARY KEY,
                    name VARCHAR(255) NOT NULL,
                    sector VARCHAR(128) NOT NULL,
                    bist VARCHAR(32) NOT NULL,
                    shares FLOAT,
                    last_price FLOAT,
                    data_source VARCHAR(64) NOT NULL,
                    updated_at DATETIME NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO company_metadata (ticker, name, sector, bist, shares, last_price, data_source, updated_at)
                VALUES ('THYAO', 'Türk Hava Yolları A.O.', 'Havacılık', 'BIST 30', 1380000000, 309.75, 'yfinance_bist_live', '2026-01-01 00:00:00')
                """
            )
        )

    # Run twice to verify strict idempotency
    _ensure_company_metadata_columns(legacy_engine)
    _ensure_company_metadata_columns(legacy_engine)

    cols = {c["name"] for c in inspect(legacy_engine).get_columns("company_metadata")}
    assert {"daily_change_pct", "daily_volume", "quote_updated_at"}.issubset(cols)

    with legacy_engine.connect() as conn:
        row = conn.execute(text("SELECT ticker, last_price FROM company_metadata WHERE ticker = 'THYAO'")).fetchone()
        assert row is not None
        assert row[0] == "THYAO"
        assert float(row[1]) == 309.75


def test_get_bist100_endpoint_returns_100_and_thyao_full_data(client):
    res = client.get("/api/bist100")
    assert res.status_code == 200
    body = res.json()

    assert body["count"] == 100
    assert body["bist30_count"] == 30
    companies = body["companies"]
    assert isinstance(companies, list)
    assert len(companies) == 100

    expected_keys = {
        "ticker",
        "name",
        "sector",
        "bist30",
        "price",
        "daily_change_pct",
        "daily_volume",
        "has_full_data",
        "price_bars_count",
        "quote_source",
        "quote_updated_at",
    }
    by_ticker = {}
    for item in companies:
        assert expected_keys.issubset(item.keys())
        assert item["quote_source"] in {"CANLI BIST", "REFERANS"}
        assert isinstance(item["price"], (int, float)) and item["price"] > 0
        by_ticker[item["ticker"]] = item

    assert by_ticker["THYAO"]["has_full_data"] is True
    assert by_ticker["THYAO"]["price_bars_count"] > 0
    assert by_ticker["THYAO"]["bist30"] is True
    assert by_ticker["AKSEN"]["has_full_data"] is False


def test_sync_bist100_quick_quotes_batches_and_persists_to_db(client, db_session, monkeypatch):
    import pandas as pd
    import backend.pipeline as pipeline_mod
    from backend.models import CompanyMetadata

    # Snapshot existing CompanyMetadata rows to restore after test (keeps shared test DB clean)
    pre_existing_tickers = {
        row.ticker for row in db_session.query(CompanyMetadata).all()
    }

    download_calls = []

    def fake_yf_download(symbols, period="5d", group_by="ticker", threads=True, progress=False):
        download_calls.append(
            {
                "symbols": list(symbols),
                "period": period,
                "group_by": group_by,
                "threads": threads,
                "progress": progress,
            }
        )
        idx = pd.to_datetime(["2026-12-04", "2026-12-07"])
        data = {}
        for sym in symbols:
            if sym == "THYAO.IS":
                closes = [300.0, 315.0]  # +5.0%
                vols = [10_000_000.0, 12_345_678.0]
            elif sym == "ASELS.IS":
                closes = [80.0, 76.0]  # -5.0%
                vols = [4_000_000.0, 5_500_000.0]
            elif sym == "TKNSA.IS":
                # Intentionally simulate a failing / empty ticker
                closes = [float("nan"), float("nan")]
                vols = [float("nan"), float("nan")]
            else:
                closes = [100.0, 102.5]  # +2.5%
                vols = [1_000_000.0, 1_500_000.0]

            data[(sym, "Open")] = closes
            data[(sym, "High")] = closes
            data[(sym, "Low")] = closes
            data[(sym, "Close")] = closes
            data[(sym, "Volume")] = vols

        df = pd.DataFrame(data, index=idx)
        df.columns = pd.MultiIndex.from_tuples(df.columns)
        return df

    class DummyYF:
        download = staticmethod(fake_yf_download)

    monkeypatch.setattr(pipeline_mod, "YFINANCE_AVAILABLE", True)
    monkeypatch.setattr(pipeline_mod, "yf", DummyYF)

    try:
        res = client.post("/api/pipeline/sync-bist100-quotes")
        assert res.status_code == 200
        summary = res.json()

        # Verify 2 batches of 50 symbols each with exact yf.download arguments
        assert len(download_calls) == 2
        assert len(download_calls[0]["symbols"]) == 50
        assert len(download_calls[1]["symbols"]) == 50
        for call in download_calls:
            assert call["period"] == "5d"
            assert call["group_by"] == "ticker"
            assert call["threads"] is True
            assert call["progress"] is False

        assert summary["success"] is True
        assert summary["total_tickers"] == 100
        assert summary["batches_processed"] == 2
        assert summary["updated_count"] == 99
        assert summary["failed_count"] == 1
        assert summary["failed_tickers"] == ["TKNSA"]

        # Verify persistence directly in DB
        db_session.expire_all()
        thyao_meta = db_session.query(CompanyMetadata).filter(CompanyMetadata.ticker == "THYAO").first()
        asels_meta = db_session.query(CompanyMetadata).filter(CompanyMetadata.ticker == "ASELS").first()
        assert thyao_meta is not None
        assert thyao_meta.last_price == 315.0
        assert thyao_meta.daily_change_pct == 5.0
        assert thyao_meta.daily_volume == 12_345_678.0
        assert thyao_meta.quote_updated_at is not None

        assert asels_meta is not None
        assert asels_meta.last_price == 76.0
        assert asels_meta.daily_change_pct == -5.0
        assert asels_meta.daily_volume == 5_500_000.0
        assert asels_meta.quote_updated_at is not None

        # Verify GET /api/bist100 reflects updated live quotes
        bist_res = client.get("/api/bist100")
        assert bist_res.status_code == 200
        by_ticker = {c["ticker"]: c for c in bist_res.json()["companies"]}

        assert by_ticker["THYAO"]["price"] == 315.0
        assert by_ticker["THYAO"]["daily_change_pct"] == 5.0
        assert by_ticker["THYAO"]["daily_volume"] == 12_345_678.0
        assert by_ticker["THYAO"]["quote_source"] == "CANLI BIST"
        assert by_ticker["THYAO"]["quote_updated_at"] is not None

        assert by_ticker["ASELS"]["price"] == 76.0
        assert by_ticker["ASELS"]["daily_change_pct"] == -5.0
        assert by_ticker["ASELS"]["quote_source"] == "CANLI BIST"

        assert by_ticker["TKNSA"]["quote_source"] == "REFERANS"
    finally:
        # Clean up metadata rows created during this test so sibling tests remain isolated
        db_session.query(CompanyMetadata).filter(
            ~CompanyMetadata.ticker.in_(pre_existing_tickers) if pre_existing_tickers else True
        ).delete(synchronize_session=False)
        db_session.commit()

