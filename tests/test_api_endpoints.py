"""Integration tests for unified FastAPI endpoints, security mounts, econometrics, and Grounded Copilot."""

from datetime import datetime


def test_health_and_security_mounts(client):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "healthy"
    # Dynamic UTC ISO timestamp
    parsed_ts = datetime.fromisoformat(body["timestamp"])
    assert parsed_ts.year >= 2026

    # Frontend HTML served at /
    root = client.get("/")
    assert root.status_code == 200
    assert "text/html" in root.headers.get("content-type", "")

    # Sensitive workspace files MUST NOT be exposed
    assert client.get("/quantflux.db").status_code == 404
    assert client.get("/backend/fastapi_app.py").status_code == 404
    assert client.get("/requirements.txt").status_code == 404


def test_companies_overview_and_scores_endpoints(client):
    comp = client.get("/api/companies")
    assert comp.status_code == 200
    assert len(comp.json()) >= 4

    ov = client.get("/api/terminal/overview/THYAO")
    assert ov.status_code == 200
    ov_data = ov.json()
    assert ov_data["ticker"] == "THYAO"
    assert "multiples" in ov_data and "scores" in ov_data

    sc = client.get("/api/terminal/scores/KCHOL")
    assert sc.status_code == 200
    sc_data = sc.json()
    assert "piotroski_f" in sc_data and "altman_z" in sc_data


def test_model_configs_roundtrip(client):
    active = client.get("/api/terminal/model-configs/active")
    assert active.status_code == 200
    cfg = active.json()
    assert "risk_var" in cfg and "regression" in cfg

    # Alias route also responds identically
    alias = client.get("/api/model-configs/active")
    assert alias.status_code == 200

    # Save & reset cleanly
    cfg["risk_var"]["students_t_df"] = 6.5
    save_res = client.post("/api/terminal/model-configs/save", json=cfg)
    assert save_res.status_code == 200
    assert save_res.json()["success"] is True

    reset_res = client.post("/api/terminal/model-configs/reset")
    assert reset_res.status_code == 200
    assert reset_res.json()["config"]["risk_var"]["students_t_df"] == 5.0


def test_econometric_endpoints(client):
    pipe = client.get("/api/pipeline/status")
    assert pipe.status_code == 200
    assert "pipeline" in pipe.json()

    es = client.get("/api/terminal/event-study/THYAO?event_window_half=6")
    assert es.status_code == 200
    es_data = es.json()
    if es_data.get("econometrics"):
        assert es_data["econometrics"]["ols_engine"] == "statsmodels.api.OLS"
        assert len(es_data["curve"]) == 13

    reg = client.get("/api/terminal/regression/THYAO?vif_threshold=5.0")
    assert reg.status_code == 200
    reg_data = reg.json()
    if reg_data.get("metrics"):
        assert "statsmodels.api.OLS" in reg_data["metrics"]["statsmodels_engine"]

    ts = client.get("/api/terminal/timeseries/THYAO?model=arima&horizon=15")
    assert ts.status_code == 200
    ts_data = ts.json()
    if not ts_data.get("error"):
        assert len(ts_data["forecast"]["prices"]) == 15
        assert ts_data["forecast"]["lower"][-1] <= ts_data["forecast"]["prices"][-1] <= ts_data["forecast"]["upper"][-1]


def test_grounded_copilot_chat_endpoint(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "THYAO Piotroski ve Altman Z skoru nedir?"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["ticker"] == "THYAO"
    assert data["mode"] == "deterministic_grounded"
    assert "Piotroski" in data["reply"]
    assert "Altman" in data["reply"]
    assert data["context"]["ticker"] == "THYAO"
    assert data["context"]["multiples"]["fk"] is not None
    assert data["context"]["multiples"]["roe_pct"] is not None
    assert "scoring" in data["context"]

    # Stress-test topic grounded reply
    res_stress = client.post(
        "/api/copilot/chat",
        json={"ticker": "KCHOL", "message": "KCHOL kur şoku stres testi sonucu nedir?"},
    )
    assert res_stress.status_code == 200
    assert "Stres" in res_stress.json()["reply"]
    assert res_stress.json()["context"]["stress_test"]["available"] is True


def test_csv_upload_validation_and_size_limit(client):
    from backend.database import SessionLocal
    from backend.models import FinancialStatement

    csv_bytes = (
        "period,disclosure_date,donen_varliklar,duran_varliklar,toplam_varliklar,"
        "kisa_vadeli_yuk,uzun_vadeli_yuk,ozkaynaklar,net_satislar,favok,net_kar\n"
        "2025/12,2026-03-01,100000000,200000000,300000000,80000000,70000000,150000000,250000000,50000000,25000000\n"
    ).encode("utf-8")

    try:
        ok_res = client.post(
            "/api/financials/upload-csv",
            data={"ticker": "PYTESTCO"},
            files={"file": ("PYTESTCO.csv", csv_bytes, "text/csv")},
        )
        assert ok_res.status_code == 200
        upload_body = ok_res.json()
        assert upload_body["success"] is True
        assert upload_body["rows_parsed"] == 1
        assert (upload_body["rows_inserted"] + upload_body["rows_updated"]) >= 1
    finally:
        db = SessionLocal()
        try:
            db.query(FinancialStatement).filter(FinancialStatement.ticker == "PYTESTCO").delete()
            db.commit()
        finally:
            db.close()

    # > 5 MB file must be rejected with HTTP 413
    oversized = b"a" * (5 * 1024 * 1024 + 128)
    big_res = client.post(
        "/api/financials/upload-csv",
        files={"file": ("TOO_BIG.csv", oversized, "text/csv")},
    )
    assert big_res.status_code == 413


def test_pgsus_overview_uses_real_metadata_and_live_price_bars(client):
    res = client.get("/api/terminal/overview/PGSUS")
    assert res.status_code == 200
    data = res.json()
    assert data["ticker"] == "PGSUS"
    assert "Pegasus" in data["name"]
    assert data["shares"] == 500_000_000
    # Must read latest SQLite price_bars close (or 248.50 default), never generic 100.0
    assert data["price"] != 100.0
    assert data["price_source"] in ("sqlite_price_bars", "company_default")


def test_event_study_query_bounds_aligned_with_model_config(client):
    res_min = client.get("/api/terminal/event-study/THYAO?event_window_half=1&estimation_window=252")
    assert res_min.status_code == 200
    body_min = res_min.json()
    if body_min.get("econometrics"):
        assert len(body_min["curve"]) == 3  # [-1, 0, +1]

    res_max = client.get("/api/terminal/event-study/THYAO?event_window_half=20")
    assert res_max.status_code == 200
    body_max = res_max.json()
    if body_max.get("econometrics"):
        assert len(body_max["curve"]) == 41  # [-20 .. +20]


def test_multifactor_zero_look_ahead_bias_and_model_config_params(client):
    import math
    from datetime import date
    from backend.multifactor import build_pit_fundamental_series

    # Trading dates before the earliest disclosure MUST produce NaN (zero Look-Ahead Bias)
    trading_dates = [date(2024, 1, 10), date(2024, 3, 4), date(2024, 3, 5), date(2024, 6, 1)]
    stmts = [
        {"disclosure_date": date(2024, 3, 5), "period": "2023/12", "net_kar": 100e9, "total_debt": 50e9},
    ]
    ni_s, debt_s, excluded = build_pit_fundamental_series(trading_dates, stmts)
    assert excluded == 2
    assert math.isnan(ni_s[0]) and math.isnan(debt_s[0])
    assert math.isnan(ni_s[1]) and math.isnan(debt_s[1])
    assert ni_s[2] == 100e9 and debt_s[2] == 50e9
    assert ni_s[3] == 100e9 and debt_s[3] == 50e9

    # Regression endpoint must inherit active ModelConfig vif_threshold, ewma_lambda & significance_alpha
    active_cfg = client.get("/api/terminal/model-configs/active").json()
    try:
        active_cfg["regression"]["vif_threshold"] = 3.5
        active_cfg["regression"]["significance_alpha"] = 0.01
        active_cfg["risk_var"]["ewma_lambda"] = 0.90
        save_res = client.post("/api/terminal/model-configs/save", json=active_cfg)
        assert save_res.status_code == 200

        reg_res = client.get("/api/terminal/regression/THYAO")
        assert reg_res.status_code == 200
        reg_body = reg_res.json()
        assert reg_body["vif_control"]["threshold"] == 3.5
        if reg_body.get("metrics"):
            assert reg_body["metrics"]["ewma_lambda"] == 0.90
            assert reg_body["metrics"]["significance_alpha"] == 0.01
    finally:
        client.post("/api/terminal/model-configs/reset")


def test_pipeline_merges_db_disclosures_and_clustering_includes_uploaded_company(client):
    from backend.database import SessionLocal
    from backend.models import FinancialStatement

    csv_bytes = (
        "period,disclosure_date,donen_varliklar,duran_varliklar,toplam_varliklar,"
        "kisa_vadeli_yuk,uzun_vadeli_yuk,ozkaynaklar,net_satislar,favok,net_kar\n"
        "2025/12,2026-03-15,180000000000,220000000000,400000000000,100000000000,80000000000,220000000000,320000000000,80000000000,55000000000\n"
        "2024/12,2025-03-10,140000000000,180000000000,320000000000,90000000000,70000000000,160000000000,200000000000,50000000000,35000000000\n"
    ).encode("utf-8")

    try:
        up = client.post(
            "/api/financials/upload-csv",
            data={"ticker": "DYNTEST"},
            files={"file": ("DYNTEST.csv", csv_bytes, "text/csv")},
        )
        assert up.status_code == 200 and up.json()["success"] is True

        # Pipeline status must surface DB-persisted disclosures
        pipe = client.get("/api/pipeline/status").json()
        db_tickers_in_disclosures = {d["ticker"] for d in pipe["recent_disclosures"]}
        assert "DYNTEST" in db_tickers_in_disclosures

        # Clustering must include DYNTEST in real RobustScaler + K-Means with computed ratios
        clu = client.get("/api/terminal/clustering/DYNTEST")
        assert clu.status_code == 200
        sel = clu.json()["selected_company"]
        assert sel["ticker"] == "DYNTEST"
        assert sel["data_source"] == "database_statements"
        assert "scaled_coords" in sel and len(sel["scaled_coords"]) == 5
        # Real YoY revenue growth: (320 - 200) / 200 = 60.0% (not hardcoded 25.0)
        assert sel["revenue_growth"] == 60.0
        # Real ROE: 55 / 220 = 25.0%
        assert sel["roe"] == 25.0
    finally:
        db = SessionLocal()
        try:
            db.query(FinancialStatement).filter(FinancialStatement.ticker == "DYNTEST").delete()
            db.commit()
        finally:
            db.close()


def test_single_source_of_truth_core_companies_and_thyao_kchol_alignment(client, db_session):
    import os
    from backend.company_data import COMPANY_META
    from backend.models import FinancialStatement
    from backend.routers.terminal import COMPANY_DEFAULTS

    # 1. All 5 core tickers MUST be present in financial_statements table
    for ticker in ("THYAO", "KCHOL", "AGHOL", "BERA", "PGSUS"):
        rows = db_session.query(FinancialStatement).filter(FinancialStatement.ticker == ticker).all()
        assert len(rows) >= 4, f"{ticker} missing canonical statements in DB"

    # 2. THYAO 2026/06 FAVÖK MUST match 109,375,000,000 across DB, overview, financials, and data.js
    ov_thyao = client.get("/api/terminal/overview/THYAO").json()
    fin_thyao = client.get("/api/financials/THYAO").json()
    assert ov_thyao["kpis"]["ebitda"]["raw"] == 109375000000.0
    assert fin_thyao["statements"][0]["favok"] == 109375000000.0

    data_js_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "pulsedata-ops",
        "js",
        "data.js",
    )
    with open(data_js_path, "r", encoding="utf-8") as f:
        data_js = f.read()
    assert "109375000000.0" in data_js
    assert "25334100000.0" not in data_js

    # 3. KCHOL price MUST be consistent across COMPANY_META, terminal COMPANY_DEFAULTS, /api/companies, and overview
    assert COMPANY_DEFAULTS["KCHOL"]["price"] == COMPANY_META["KCHOL"]["price"]
    ov_kchol = client.get("/api/terminal/overview/KCHOL").json()
    fin_kchol = client.get("/api/financials/KCHOL").json()
    companies = {c["ticker"]: c for c in client.get("/api/companies").json()}
    assert ov_kchol["price"] == fin_kchol["price"] == companies["KCHOL"]["price"]


def test_live_quantflux_db_is_never_polluted_by_tests(client, db_session):
    import hashlib
    import os
    import sqlite3
    from backend.models import FinancialStatement

    live_db_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "quantflux.db",
    )
    assert os.path.exists(live_db_path)

    def _sha256(path: str) -> str:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()

    hash_before = _sha256(live_db_path)

    csv_bytes = (
        "period,disclosure_date,donen_varliklar,duran_varliklar,toplam_varliklar,"
        "kisa_vadeli_yuk,uzun_vadeli_yuk,ozkaynaklar,net_satislar,favok,net_kar\n"
        "2025/12,2026-03-01,50000000,100000000,150000000,40000000,30000000,80000000,120000000,30000000,15000000\n"
    ).encode("utf-8")
    res = client.post(
        "/api/financials/upload-csv",
        data={"ticker": "ISOLATIONCO"},
        files={"file": ("ISOLATIONCO.csv", csv_bytes, "text/csv")},
    )
    assert res.status_code == 200 and res.json()["success"] is True

    # Must exist inside the isolated in-memory test DB
    assert db_session.query(FinancialStatement).filter(FinancialStatement.ticker == "ISOLATIONCO").count() == 1

    # Live quantflux.db MUST be byte-for-byte untouched and free of test tickers
    assert _sha256(live_db_path) == hash_before
    conn = sqlite3.connect(f"file:{live_db_path}?mode=ro", uri=True)
    try:
        leaked = conn.execute(
            "SELECT ticker FROM financial_statements WHERE ticker IN ('ISOLATIONCO', 'PYTESTCO', 'DYNTEST')"
        ).fetchall()
        assert leaked == []
    finally:
        conn.close()


def test_cp1254_turkish_excel_csv_upload_and_quoted_commas(client):
    # Windows-1254 (Turkish Excel) encoded CSV with Turkish headers and quoted comma numbers
    csv_text = (
        "dönem,açıklanma_tarihi,dönen_varlıklar,duran_varlıklar,toplam_varlıklar,"
        "kısa_vadeli_yük,uzun_vadeli_yük,özkaynaklar,hasılat,favök,net_kâr\n"
        '2025/12,2026-03-04,"100,000,000","200,000,000","300,000,000",'
        '"80,000,000","70,000,000","150,000,000","250,000,000","60,000,000","30,000,000"\n'
    )
    cp1254_bytes = csv_text.encode("cp1254")
    res = client.post(
        "/api/financials/upload-csv",
        data={"ticker": "TRCSV"},
        files={"file": ("TRCSV_turkce.csv", cp1254_bytes, "text/csv")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["rows_parsed"] == 1

    fin = client.get("/api/financials/TRCSV").json()
    latest = fin["statements"][0]
    assert latest["donen_varliklar"] == 100_000_000.0
    assert latest["ozkaynaklar"] == 150_000_000.0
    assert latest["net_kar"] == 30_000_000.0


def test_forecasting_out_of_sample_metrics_and_honest_html_labels(client):
    import os

    ts = client.get("/api/terminal/timeseries/THYAO?model=lstm&horizon=20")
    assert ts.status_code == 200
    body = ts.json()
    assert "Holt-Winters Damped Trend" in body["model_label"]
    assert "PyTorch" not in body["model_label"]
    metrics = body["metrics"]
    assert metrics["oos_eval_days"] == 20
    assert metrics["oos_rmse"] is not None and metrics["oos_rmse"] > 0.0
    assert 0.0 <= metrics["oos_directional_accuracy_pct"] <= 100.0

    html_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "pulsedata-ops",
        "index.html",
    )
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()
    assert "PyTorch / Sequential" not in html
    assert "PyTorch sequential LSTM" not in html
    assert "LSTM Neural Net" not in html
    assert "Sektör Ort: 8.4x" not in html
    assert "+%24 YoY" not in html
    assert "[-120, -11] Gün" not in html
    assert "color: #ffffff;" not in html


