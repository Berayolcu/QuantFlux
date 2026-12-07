"""
Unit & Integration tests for the real SQLite `price_bars` Risk & VaR Engine:
- GET /api/terminal/risk/THYAO
- Parametric Normal & Student's t VaR with exact sqrt((df - 2) / df) unit-variance scaling
- Historical VaR & CVaR (CVaR >= VaR)
- Maximum Drawdown (MaxDD <= 0)
- Real 6x6 Pearson correlation matrix (diagonal == 1.0, symmetric)
- CAPM Systematic vs. Idiosyncratic risk decomposition (strictly 100% total)
- Copilot grounding context integration with real Risk & VaR metrics
"""

import math


def test_risk_endpoint_thyao_real_var_cvar_maxdd_and_6x6_correlation(client):
    res = client.get("/api/terminal/risk/THYAO")
    assert res.status_code == 200
    body = res.json()

    assert body["ticker"] == "THYAO"
    assert body["available"] is True
    assert body["data_source"] == "sqlite_price_bars"
    assert body["observations"] >= 200

    m = body["metrics"]
    # Parametric Normal VaR & Student's t VaR (positive loss magnitudes %)
    assert m["param_var_95_normal_pct"] > 0.0
    assert m["param_var_99_normal_pct"] > m["param_var_95_normal_pct"]
    assert m["param_var_95_student_t_pct"] > 0.0
    # Fat-tailed Student's t (df=5) 99% VaR MUST exceed Normal 99% VaR
    assert m["param_var_99_student_t_pct"] > m["param_var_99_normal_pct"]

    # Historical Simulation VaR & Expected Shortfall (CVaR >= VaR)
    assert m["hist_var_95_pct"] > 0.0
    assert m["hist_var_99_pct"] >= m["hist_var_95_pct"]
    assert m["cvar_99_pct"] >= m["hist_var_99_pct"]
    assert m["cvar_95_pct"] >= m["hist_var_95_pct"]

    # Maximum Drawdown MUST be <= 0.0
    assert m["max_drawdown_pct"] <= 0.0

    # Annualized & EWMA volatility positive
    assert m["annualized_volatility_pct"] > 0.0
    assert m["ewma_annualized_volatility_pct"] > 0.0

    # Real 6x6 Pearson Correlation Matrix
    corr = body["correlation_matrix"]
    tickers = corr["tickers"]
    mat = corr["matrix"]
    assert len(tickers) == 6
    assert set(tickers) == {"THYAO", "KCHOL", "AGHOL", "BERA", "PGSUS", "XU100"}
    assert len(mat) == 6
    for i in range(6):
        assert len(mat[i]) == 6
        # Diagonal entries MUST be strictly 1.0
        assert mat[i][i] == 1.0
        for j in range(6):
            assert -1.0 <= mat[i][j] <= 1.0
            assert mat[i][j] == mat[j][i]

    # CAPM Risk Decomposition MUST sum strictly to 100.0%
    decomp = body["risk_decomposition"]
    assert round(decomp["systematic_risk_pct"] + decomp["idiosyncratic_risk_pct"], 1) == 100.0
    assert 0.0 <= decomp["systematic_risk_pct"] <= 100.0

    # Distribution histogram + Normal & Student's t PDF curves
    dist = body["distribution"]
    n_bins = len(dist["bin_centers_pct"])
    assert n_bins >= 20
    assert len(dist["histogram_density"]) == n_bins
    assert len(dist["normal_pdf"]) == n_bins
    assert len(dist["student_t_pdf"]) == n_bins


def test_students_t_unit_variance_scaling_and_model_config_inheritance(client):
    r_fat = client.get("/api/terminal/risk/THYAO?students_t_df=3.5").json()
    r_thin = client.get("/api/terminal/risk/THYAO?students_t_df=30.0").json()

    # Exact unit-variance scaling factor sqrt((df - 2) / df)
    assert r_fat["parameters"]["unit_variance_scale"] == round(math.sqrt((3.5 - 2.0) / 3.5), 4)
    assert r_thin["parameters"]["unit_variance_scale"] == round(math.sqrt((30.0 - 2.0) / 30.0), 4)

    # Lower df -> fatter tails -> higher 99% Student's t VaR
    assert r_fat["metrics"]["param_var_99_student_t_pct"] > r_thin["metrics"]["param_var_99_student_t_pct"]

    # Inherit active ModelConfig students_t_df when query param omitted
    cfg = client.get("/api/terminal/model-configs/active").json()
    try:
        cfg["risk_var"]["students_t_df"] = 4.2
        save = client.post("/api/terminal/model-configs/save", json=cfg)
        assert save.status_code == 200
        inherited = client.get("/api/terminal/risk/THYAO").json()
        assert inherited["parameters"]["students_t_df"] == 4.2
    finally:
        client.post("/api/terminal/model-configs/reset")


def test_copilot_grounding_includes_real_risk_var_engine_metrics(client, monkeypatch):
    from backend.routers import copilot as copilot_mod

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "THYAO için en büyük finansal risk nedir?"},
    )
    assert res.status_code == 200
    body = res.json()

    rv = body["context"]["risk_var"]
    assert rv["available"] is True
    assert rv["cvar_99_pct"] >= rv["hist_var_99_pct"]
    assert rv["max_drawdown_pct"] <= 0.0
    assert "risk_var_engine" in body["eval_meta"]["grounded_sources"]
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"
    assert "Max Drawdown" in body["reply"] and "CVaR" in body["reply"]
