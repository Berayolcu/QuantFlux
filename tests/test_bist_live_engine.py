"""Unit and integration tests for the Dynamic Live BIST Data Engine (`sync_bist_ticker_full`,
`POST /api/pipeline/fetch-bist/{ticker}`, and enriched `GET /api/companies`)."""

from datetime import date
import pandas as pd
import pytest

from backend import pipeline as pipeline_module
from backend.company_data import DYNAMIC_META, get_company_meta
from backend.models import CompanyMetadata, FinancialStatement, PriceBar


def _make_mock_ohlcv(start_price: float = 120.0, days: int = 90) -> pd.DataFrame:
    dates = pd.bdate_range(end=pd.Timestamp("2026-12-04"), periods=days)
    rows = []
    px = float(start_price)
    for i, ts in enumerate(dates):
        px = px * (1.0 + (0.004 if i % 2 == 0 else -0.002))
        rows.append(
            {
                "Open": round(px * 0.995, 2),
                "High": round(px * 1.015, 2),
                "Low": round(px * 0.985, 2),
                "Close": round(px, 2),
                "Adj Close": round(px, 2),
                "Volume": 2_500_000.0 + i * 1000.0,
            }
        )
    return pd.DataFrame(rows, index=dates)


def _make_mock_quarterly_frames():
    cols = [pd.Timestamp("2026-06-30"), pd.Timestamp("2025-12-31")]
    q_bs = pd.DataFrame(
        {
            cols[0]: [95e9, 130e9, 225e9, 60e9, 45e9, 120e9, 28e9],
            cols[1]: [80e9, 110e9, 190e9, 55e9, 40e9, 95e9, 22e9],
        },
        index=[
            "Current Assets",
            "Total Non Current Assets",
            "Total Assets",
            "Current Liabilities",
            "Total Non Current Liabilities Net Minority Interest",
            "Stockholders Equity",
            "Cash And Cash Equivalents",
        ],
    )
    q_is = pd.DataFrame(
        {
            cols[0]: [75e9, 21e9, 14e9, 32e9],
            cols[1]: [120e9, 34e9, 22e9, 48e9],
        },
        index=[
            "Total Revenue",
            "EBITDA",
            "Net Income",
            "Gross Profit",
        ],
    )
    q_cf = pd.DataFrame(
        {
            cols[0]: [18e9],
            cols[1]: [27e9],
        },
        index=["Operating Cash Flow"],
    )
    return q_bs, q_is, q_cf


class _FakeYFTicker:
    def __init__(
        self,
        symbol: str,
        hist: pd.DataFrame,
        q_bs: pd.DataFrame = None,
        q_is: pd.DataFrame = None,
        q_cf: pd.DataFrame = None,
        a_bs: pd.DataFrame = None,
        a_is: pd.DataFrame = None,
        a_cf: pd.DataFrame = None,
        info: dict = None,
    ):
        self.symbol = symbol
        self._hist = hist
        self.quarterly_balance_sheet = q_bs if q_bs is not None else pd.DataFrame()
        self.quarterly_income_stmt = q_is if q_is is not None else pd.DataFrame()
        self.quarterly_cashflow = q_cf if q_cf is not None else pd.DataFrame()
        self.balance_sheet = a_bs if a_bs is not None else pd.DataFrame()
        self.income_stmt = a_is if a_is is not None else pd.DataFrame()
        self.cashflow = a_cf if a_cf is not None else pd.DataFrame()
        self.info = info or {}

    def history(self, period: str = "2y", interval: str = "1d", auto_adjust: bool = False):
        return self._hist


def _cleanup_ticker(db_session, ticker: str):
    DYNAMIC_META.pop(ticker, None)
    db_session.query(PriceBar).filter(PriceBar.ticker == ticker).delete()
    db_session.query(FinancialStatement).filter(FinancialStatement.ticker == ticker).delete()
    db_session.query(CompanyMetadata).filter(CompanyMetadata.ticker == ticker).delete()
    db_session.commit()


def test_sync_bist_ticker_full_upserts_prices_statements_and_metadata(db_session, monkeypatch):
    called_symbols = []
    q_bs, q_is, q_cf = _make_mock_quarterly_frames()
    asels_hist = _make_mock_ohlcv(start_price=68.5, days=70)
    xu100_hist = _make_mock_ohlcv(start_price=10200.0, days=70)

    def fake_ticker(sym: str):
        called_symbols.append(sym)
        if sym == "XU100.IS":
            return _FakeYFTicker(sym, hist=xu100_hist)
        return _FakeYFTicker(
            sym,
            hist=asels_hist,
            q_bs=q_bs,
            q_is=q_is,
            q_cf=q_cf,
            info={
                "longName": "ASELSAN Elektronik Sanayi ve Ticaret A.S.",
                "sector": "Industrials",
                "sharesOutstanding": 4_560_000_000,
                "currentPrice": 74.10,
            },
        )

    monkeypatch.setattr(pipeline_module, "YFINANCE_AVAILABLE", True)
    monkeypatch.setattr(pipeline_module.yf, "Ticker", fake_ticker)

    try:
        # 1. First sync (inserts)
        res = pipeline_module.sync_bist_ticker_full("asels", db=db_session, period="2y")
        assert res["success"] is True
        assert res["ticker"] == "ASELS"
        assert res["symbol"] == "ASELS.IS"
        assert "ASELS.IS" in called_symbols
        assert res["price_bars_inserted"] == 70
        assert res["price_bars_total"] == 70
        assert res["statements_inserted"] == 2
        assert res["statements_total"] == 2
        assert res["data_source"] == "yfinance_bist_live"
        assert res["name"] == "ASELSAN Elektronik Sanayi ve Ticaret A.S."
        assert res["sector"] == "Industrials"
        assert res["shares"] == 4_560_000_000.0

        # Verify SQLite price_bars
        bars = db_session.query(PriceBar).filter(PriceBar.ticker == "ASELS").all()
        assert len(bars) == 70

        # Verify SQLite financial_statements (period format, PIT compliance, optional fields)
        stmts = (
            db_session.query(FinancialStatement)
            .filter(FinancialStatement.ticker == "ASELS")
            .order_by(FinancialStatement.period_end_date.desc())
            .all()
        )
        assert [s.period for s in stmts] == ["2026/06", "2025/12"]
        latest = stmts[0]
        assert latest.period_end_date == date(2026, 6, 30)
        assert latest.disclosure_date.date() >= latest.period_end_date
        assert latest.data_source == "yfinance_bist_live"
        assert latest.donen_varliklar == 95e9
        assert latest.duran_varliklar == 130e9
        assert latest.toplam_varliklar == 225e9
        assert latest.kisa_vadeli_yuk == 60e9
        assert latest.uzun_vadeli_yuk == 45e9
        assert latest.ozkaynaklar == 120e9
        assert latest.net_satislar == 75e9
        assert latest.favok == 21e9
        assert latest.net_kar == 14e9
        assert latest.brut_kar == 32e9
        assert latest.nakit == 28e9
        assert latest.isletme_nakit_akisi == 18e9
        assert latest.current_ratio == round(95e9 / 60e9, 4)

        # Verify dynamic metadata persisted in both DYNAMIC_META and CompanyMetadata table
        assert "ASELS" in DYNAMIC_META
        meta = get_company_meta("ASELS", db=db_session)
        assert meta["name"] == "ASELSAN Elektronik Sanayi ve Ticaret A.S."
        assert meta["sector"] == "Industrials"
        assert meta["shares"] == 4_560_000_000.0

        # 2. Second sync must cleanly upsert (update, not duplicate)
        res2 = pipeline_module.sync_bist_ticker_full("ASELS.IS", db=db_session, period="2y")
        assert res2["success"] is True
        assert res2["price_bars_inserted"] == 0
        assert res2["price_bars_updated"] == 70
        assert res2["statements_inserted"] == 0
        assert res2["statements_updated"] == 2
        assert db_session.query(PriceBar).filter(PriceBar.ticker == "ASELS").count() == 70
        assert db_session.query(FinancialStatement).filter(FinancialStatement.ticker == "ASELS").count() == 2
    finally:
        _cleanup_ticker(db_session, "ASELS")


def test_sync_bist_ticker_full_annual_fallback_when_quarterly_missing(db_session, monkeypatch):
    # Only annual balance_sheet & income_stmt populated (quarterly DataFrames empty)
    cols = [pd.Timestamp("2025-12-31"), pd.Timestamp("2024-12-31")]
    a_bs = pd.DataFrame(
        {
            cols[0]: [12e9, 28e9, 40e9, 10e9, 8e9, 22e9],
            cols[1]: [9e9, 21e9, 30e9, 8e9, 6e9, 16e9],
        },
        index=[
            "Current Assets",
            "Total Non Current Assets",
            "Total Assets",
            "Current Liabilities",
            "Total Non Current Liabilities",
            "Stockholders Equity",
        ],
    )
    a_is = pd.DataFrame(
        {
            cols[0]: [50e9, 11e9, 6.5e9],
            cols[1]: [38e9, 8.5e9, 4.8e9],
        },
        index=["Total Revenue", "EBITDA", "Net Income"],
    )

    def fake_ticker(sym: str):
        if sym == "XU100.IS":
            return _FakeYFTicker(sym, hist=_make_mock_ohlcv(10000.0, 65))
        return _FakeYFTicker(
            sym,
            hist=_make_mock_ohlcv(42.0, 65),
            a_bs=a_bs,
            a_is=a_is,
            info={"longName": "Kontrolmatik Teknoloji Enerji A.S.", "sector": "Technology", "sharesOutstanding": 650_000_000},
        )

    monkeypatch.setattr(pipeline_module, "YFINANCE_AVAILABLE", True)
    monkeypatch.setattr(pipeline_module.yf, "Ticker", fake_ticker)

    try:
        res = pipeline_module.sync_bist_ticker_full("KONTR", db=db_session, period="2y")
        assert res["success"] is True
        assert res["statements_total"] == 2
        assert res["periods"] == ["2025/12", "2024/12"]
        assert res["name"] == "Kontrolmatik Teknoloji Enerji A.S."
    finally:
        _cleanup_ticker(db_session, "KONTR")


def test_fetch_bist_endpoint_validation_cache_clear_companies_and_analytics(client, db_session, monkeypatch):
    # 1. Regex validation rejects invalid ticker formats
    for bad_ticker in ("AB", "TOOLONGTICKER", "ASELS$", "A_B"):
        bad_res = client.post(f"/api/pipeline/fetch-bist/{bad_ticker}")
        assert bad_res.status_code == 400, f"Expected 400 for {bad_ticker}, got {bad_res.status_code}"

    # 2. Mock yfinance for a non-preloaded BIST ticker (MGROS) and spy on Copilot cache clear
    q_bs, q_is, q_cf = _make_mock_quarterly_frames()
    mgros_hist = _make_mock_ohlcv(start_price=510.0, days=80)
    cleared_tickers = []

    import backend.routers.copilot as copilot_mod

    orig_clear = copilot_mod.clear_copilot_context_cache

    def spy_clear(t=None):
        cleared_tickers.append(t)
        return orig_clear(t)

    monkeypatch.setattr(copilot_mod, "clear_copilot_context_cache", spy_clear)
    monkeypatch.setattr(pipeline_module, "YFINANCE_AVAILABLE", True)
    monkeypatch.setattr(
        pipeline_module.yf,
        "Ticker",
        lambda sym: _FakeYFTicker(
            sym,
            hist=_make_mock_ohlcv(10100.0, 80) if sym == "XU100.IS" else mgros_hist,
            q_bs=None if sym == "XU100.IS" else q_bs,
            q_is=None if sym == "XU100.IS" else q_is,
            q_cf=None if sym == "XU100.IS" else q_cf,
            info={} if sym == "XU100.IS" else {
                "longName": "Migros Ticaret A.S.",
                "sector": "Consumer Defensive",
                "sharesOutstanding": 181_054_233,
            },
        ),
    )

    # Also upload a CSV company to confirm all 3 source badges in GET /api/companies
    csv_bytes = (
        "period,disclosure_date,donen_varliklar,duran_varliklar,toplam_varliklar,"
        "kisa_vadeli_yuk,uzun_vadeli_yuk,ozkaynaklar,net_satislar,favok,net_kar\n"
        "2025/12,2026-03-04,50000000,90000000,140000000,30000000,25000000,85000000,110000000,22000000,12000000\n"
    ).encode("utf-8")

    try:
        fetch_res = client.post("/api/pipeline/fetch-bist/mgros")
        assert fetch_res.status_code == 200
        body = fetch_res.json()
        assert body["success"] is True
        assert body["ticker"] == "MGROS"
        assert body["symbol"] == "MGROS.IS"
        assert body["name"] == "Migros Ticaret A.S."
        assert body["sector"] == "Consumer Defensive"
        assert body["price_bars_count"] == 80
        assert body["statements_count"] == 2
        assert body["latest_price"] is not None and body["latest_price"] > 0
        assert body["data_source"] == "yfinance_bist_live"
        assert body["data_source_label"] == "CANLI BIST"
        assert body["copilot_cache_cleared"] is True
        assert "MGROS" in cleared_tickers

        # Upload a user CSV ticker to check KULLANICI CSV label
        csv_res = client.post(
            "/api/financials/upload-csv",
            data={"ticker": "USRCSV"},
            files={"file": ("USRCSV.csv", csv_bytes, "text/csv")},
        )
        assert csv_res.status_code == 200 and csv_res.json()["success"] is True

        # Check GET /api/companies contains MGROS (CANLI BIST), THYAO (ÖN YÜKLÜ), USRCSV (KULLANICI CSV)
        comp_res = client.get("/api/companies")
        assert comp_res.status_code == 200
        companies = {c["ticker"]: c for c in comp_res.json()}

        assert "MGROS" in companies
        assert companies["MGROS"]["name"] == "Migros Ticaret A.S."
        assert companies["MGROS"]["sector"] == "Consumer Defensive"
        assert companies["MGROS"]["data_source"] == "CANLI BIST"
        assert companies["MGROS"]["statements_count"] == 2
        assert companies["MGROS"]["price_bars_count"] == 80

        assert "THYAO" in companies
        assert companies["THYAO"]["data_source"] == "ÖN YÜKLÜ"

        assert "USRCSV" in companies
        assert companies["USRCSV"]["data_source"] == "KULLANICI CSV"

        # Benchmark XU100 should not pollute companies list
        assert "XU100" not in companies

        # Downstream analytics engines immediately use MGROS live financials (real gross profit & real CFO!)
        ov_res = client.get("/api/terminal/overview/MGROS")
        assert ov_res.status_code == 200
        ov = ov_res.json()
        assert ov["name"] == "Migros Ticaret A.S."
        assert ov["price_source"] == "sqlite_price_bars"
        assert ov["data_source"] == "yfinance_bist_live"
        pf_assump = ov["scores"]["piotroski_f"]["assumptions"]
        assert pf_assump["cfo_is_proxy"] is False
        assert pf_assump["gross_profit_data_available"] is True

        # Popular BIST list exposed in pipeline universe
        uni_res = client.get("/api/pipeline/universe")
        assert uni_res.status_code == 200
        uni_data = uni_res.json()
        assert "popular_tickers" in uni_data
        assert "ASELS" in uni_data["popular_tickers"]
        assert "MGROS" in uni_data["popular_tickers"]
        assert "MIATK" in uni_data["popular_tickers"]
    finally:
        _cleanup_ticker(db_session, "MGROS")
        _cleanup_ticker(db_session, "USRCSV")


def test_live_bist_fetch_plus_extra_csv_merge_updates_overview_and_copilot(client, db_session, monkeypatch):
    import backend.routers.copilot as copilot_mod

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    q_bs, q_is, q_cf = _make_mock_quarterly_frames()
    asels_hist = _make_mock_ohlcv(start_price=70.0, days=90)
    xu100_hist = _make_mock_ohlcv(start_price=10100.0, days=90)

    monkeypatch.setattr(pipeline_module, "YFINANCE_AVAILABLE", True)
    monkeypatch.setattr(
        pipeline_module.yf,
        "Ticker",
        lambda sym: _FakeYFTicker(
            sym,
            hist=xu100_hist if sym == "XU100.IS" else asels_hist,
            q_bs=None if sym == "XU100.IS" else q_bs,
            q_is=None if sym == "XU100.IS" else q_is,
            q_cf=None if sym == "XU100.IS" else q_cf,
            info={} if sym == "XU100.IS" else {
                "longName": "ASELSAN Elektronik Sanayi ve Ticaret A.S.",
                "sector": "Savunma / Teknoloji",
                "sharesOutstanding": 4_560_000_000,
            },
        ),
    )

    try:
        # Step 1: Fetch ASELS live via API
        fetch_res = client.post("/api/pipeline/fetch-bist/ASELS")
        assert fetch_res.status_code == 200
        assert fetch_res.json()["statements_count"] == 2

        ov1 = client.get("/api/terminal/overview/ASELS").json()
        assert ov1["latest_period"] == "2026/06"
        assert ov1["data_source"] == "yfinance_bist_live"
        assert ov1["data_source_label"] == "CANLI BIST (Yahoo Finance)"
        assert ov1["price_bars_count"] == 90

        # Populate Copilot TTL cache BEFORE CSV upload
        chat1 = client.post(
            "/api/copilot/chat",
            json={"ticker": "ASELS", "message": "ASELS özeti ve risk profili nedir?"},
        )
        assert chat1.status_code == 200
        c1 = chat1.json()
        assert c1["context"]["latest_period"] == "2026/06"
        assert c1["context"]["price_date"] == "2026-12-04"
        assert c1["context"]["risk_var"]["available"] is True
        assert "2026/06" in c1["reply"]
        assert "2026-12-04" in c1["reply"]
        assert c1["eval_meta"]["faithfulness_check"] == "VERIFIED"

        # Step 2: Upload extra newer quarter CSV (2026/09) for ASELS -> must merge without deleting older quarters
        extra_csv = (
            "period,disclosure_date,donen_varliklar,duran_varliklar,toplam_varliklar,"
            "kisa_vadeli_yuk,uzun_vadeli_yuk,ozkaynaklar,net_satislar,favok,net_kar\n"
            "2026/09,2026-11-05,112000000000,148000000000,260000000000,"
            "64000000000,48000000000,148000000000,105000000000,31000000000,25500000000\n"
        ).encode("utf-8")
        up_res = client.post(
            "/api/financials/upload-csv",
            data={"ticker": "ASELS"},
            files={"file": ("ASELS_2026Q3.csv", extra_csv, "text/csv")},
        )
        assert up_res.status_code == 200
        up_body = up_res.json()
        assert up_body["success"] is True
        assert up_body["total_statements_for_ticker"] == 3
        assert up_body["merged_periods"] == ["2026/09", "2026/06", "2025/12"]
        assert up_body["price_bars_count"] == 90

        # Verify DB preserves older live BIST periods and marks new CSV period as user_uploaded_csv
        rows_by_period = {
            r.period: r
            for r in db_session.query(FinancialStatement).filter(FinancialStatement.ticker == "ASELS").all()
        }
        assert set(rows_by_period.keys()) == {"2026/09", "2026/06", "2025/12"}
        assert rows_by_period["2026/09"].data_source == "user_uploaded_csv"
        assert rows_by_period["2026/06"].data_source == "yfinance_bist_live"

        # Step 3: Overview immediately reflects merged 2026/09 CSV + live BIST closing price
        ov2 = client.get("/api/terminal/overview/ASELS").json()
        assert ov2["latest_period"] == "2026/09"
        assert ov2["statements_count"] == 3
        assert ov2["data_source"] == "user_uploaded_csv"
        assert ov2["data_source_label"] == "KULLANICI BİLANÇOSU + CANLI BIST FİYAT"
        assert ov2["price_source"] == "sqlite_price_bars"
        assert ov2["kpis"]["net_income"]["raw"] == 25_500_000_000.0

        # Step 4: Copilot automatically sees the brand-new 2026/09 CSV (cache invalidated on upload!)
        chat2 = client.post(
            "/api/copilot/chat",
            json={"ticker": "ASELS", "message": "ASELS son dönem kârlılık ve çarpan özeti nedir?"},
        )
        assert chat2.status_code == 200
        c2 = chat2.json()
        assert c2["eval_meta"]["context_cached"] is False
        assert c2["context"]["latest_period"] == "2026/09"
        assert c2["context"]["data_source_label"] == "KULLANICI BİLANÇOSU + CANLI BIST FİYAT"
        assert c2["context"]["kpis"]["net_income"] == "₺25.5 Mrd"
        assert "2026/09" in c2["reply"]
        assert "2026-12-04" in c2["reply"]
        assert "KULLANICI BİLANÇOSU + CANLI BIST FİYAT" in c2["reply"]
        assert "user_uploaded_csv" in c2["eval_meta"]["grounded_sources"]
        assert c2["eval_meta"]["faithfulness_check"] == "VERIFIED"

        # Direct helper alias `build_copilot_context` works identically
        ctx_direct = copilot_mod.build_copilot_context("ASELS", db=db_session)
        assert ctx_direct["latest_period"] == "2026/09"
        assert ctx_direct["price_bars_count"] == 90
    finally:
        copilot_mod.clear_copilot_context_cache("ASELS")
        _cleanup_ticker(db_session, "ASELS")


def test_csv_only_upload_auto_fetches_bist_prices_for_analytics(client, db_session, monkeypatch):
    sise_hist = _make_mock_ohlcv(start_price=48.0, days=80)
    xu100_hist = _make_mock_ohlcv(start_price=10100.0, days=80)

    monkeypatch.setattr(pipeline_module, "YFINANCE_AVAILABLE", True)
    monkeypatch.setattr(
        pipeline_module.yf,
        "Ticker",
        lambda sym: _FakeYFTicker(
            sym,
            hist=xu100_hist if sym == "XU100.IS" else sise_hist,
        ),
    )

    csv_bytes = (
        "period,disclosure_date,donen_varliklar,duran_varliklar,toplam_varliklar,"
        "kisa_vadeli_yuk,uzun_vadeli_yuk,ozkaynaklar,net_satislar,favok,net_kar\n"
        "2026/06,2026-08-14,90000000000,150000000000,240000000000,"
        "55000000000,45000000000,140000000000,92000000000,21000000000,11500000000\n"
    ).encode("utf-8")

    try:
        res = client.post(
            "/api/financials/upload-csv",
            data={"ticker": "SISE"},
            files={"file": ("SISE_bilanco.csv", csv_bytes, "text/csv")},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert body["auto_price_synced"] is True
        assert body["price_bars_count"] == 80

        # Time Series & Risk engines immediately work with auto-fetched live prices!
        ts_res = client.get("/api/terminal/timeseries/SISE?model=lstm&horizon=15")
        assert ts_res.status_code == 200
        ts_body = ts_res.json()
        assert not ts_body.get("error")
        assert ts_body["total_price_bars"] == 80

        rk_res = client.get("/api/terminal/risk/SISE")
        assert rk_res.status_code == 200
        assert rk_res.json()["available"] is True
    finally:
        _cleanup_ticker(db_session, "SISE")
