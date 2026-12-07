"""Unit and API consistency tests for the unified StressTestingEngine."""

from backend.stress_test import StressTestingEngine


def test_zero_shock_produces_zero_impact():
    sim = StressTestingEngine.simulate_stress_scenario(
        ticker="THYAO",
        cogs_increase_pct=0.0,
        fx_shock_pct=0.0,
        interest_rate_hike_bps=0.0,
        demand_contraction_pct=0.0,
    )
    k = sim["kpis"]
    assert k["net_income_diff"] == 0.0
    assert k["net_income_diff_pct"] == 0.0
    assert k["base_net_income"] == k["stressed_net_income"]


def test_positive_cost_and_rate_shock_reduces_net_income():
    sim = StressTestingEngine.simulate_stress_scenario(
        ticker="KCHOL",
        cogs_increase_pct=15.0,
        fx_shock_pct=0.0,
        interest_rate_hike_bps=500.0,
        demand_contraction_pct=10.0,
    )
    k = sim["kpis"]
    assert k["stressed_net_income"] < k["base_net_income"]
    assert k["net_income_diff"] < 0
    assert k["stressed_current_ratio"] <= k["base_current_ratio"]
    assert len(sim["waterfall"]["labels"]) == 6
    assert len(sim["comparison_matrix"]) == 7


def test_get_and_post_stress_endpoints_are_identical(client):
    get_res = client.get("/api/terminal/stress-test/THYAO?cogs=12&fx=25&rate=300&demand=8")
    assert get_res.status_code == 200
    get_data = get_res.json()

    post_res = client.post(
        "/api/stress-test",
        json={"ticker": "THYAO", "costShock": 12.0, "fxShock": 25.0, "rateShock": 300.0, "revShock": -8.0},
    )
    assert post_res.status_code == 200
    post_data = post_res.json()

    assert post_data["stressedNetIncome"] == get_data["kpis"]["stressed_net_income_raw"]
    assert post_data["netIncomeChangePct"] == get_data["kpis"]["net_income_diff_pct"]
    assert post_data["stressedVaR99"] == get_data["kpis"]["stressed_var_99_raw"]


def test_zero_base_values_no_zero_division_and_no_fake_fallback():
    zero_profile = {
        "name": "ZeroCo A.Ş.",
        "sector": "Test",
        "data_source": "unit_test",
        "base_revenue": 0.0,
        "base_cost_of_sales": 0.0,
        "base_ebitda": 0.0,
        "base_financial_exp": 0.0,
        "base_net_income": 0.0,
        "current_assets": 0.0,
        "short_term_liab": 0.0,
        "base_current_ratio": 0.0,
        "fx_import_share": 0.35,
        "net_fx_exposure": 0.0,
        "floating_debt_share": 0.35,
        "demand_elasticity": 0.85,
    }
    sim = StressTestingEngine.simulate_stress_scenario(
        ticker="ZEROCO",
        cogs_increase_pct=20.0,
        fx_shock_pct=30.0,
        interest_rate_hike_bps=500.0,
        demand_contraction_pct=10.0,
        profile_override=zero_profile,
    )
    assert sim["kpis"]["base_net_income_raw"] == 0.0
    assert sim["kpis"]["stressed_net_income_raw"] == 0.0
    assert sim["kpis"]["base_current_ratio"] == 0.0
    for row in sim["comparison_matrix"]:
        assert row["diff_pct"] == 0.0


def test_stress_test_prefers_db_statements_over_static_profiles():
    sim = StressTestingEngine.simulate_stress_scenario(ticker="THYAO")
    assert sim["data_source"] == "database_statements"
    # THYAO DB latest is 2026/06 (6-month revenue 585.069 Mrd -> annualized ~1170.14 Mrd), not static 745.43 Mrd
    rev_row = sim["comparison_matrix"][0]
    assert rev_row["base_val"] != 745.43


def test_stressed_var_does_not_collapse_when_net_income_approaches_zero():
    # Construct a company whose stressed net income hits ~0.0 under a targeted cost shock
    profile = {
        "name": "BreakEvenCo A.Ş.",
        "sector": "Test",
        "data_source": "unit_test",
        "base_revenue": 100e9,
        "base_cost_of_sales": 80e9,
        "base_ebitda": 20e9,
        "base_financial_exp": 2e9,
        "base_net_income": 12e9,  # 16e9 pre-tax * 0.75 = 12e9
        "current_assets": 50e9,
        "short_term_liab": 40e9,
        "base_current_ratio": 1.25,
        "market_cap": 200e9,
        "daily_volatility": 0.025,
        "fx_import_share": 0.0,
        "net_fx_exposure": 0.0,
        "floating_debt_share": 0.0,
        "demand_elasticity": 1.0,
        "variable_cogs_share": 0.80,
    }
    base_sim = StressTestingEngine.simulate_stress_scenario(
        ticker="BREAKEVEN",
        cogs_increase_pct=0.0,
        profile_override=profile,
    )
    # 20% COGS increase -> +16B pre-tax cost -> -12B after-tax -> stressed_net == 0.0!
    zero_profit_sim = StressTestingEngine.simulate_stress_scenario(
        ticker="BREAKEVEN",
        cogs_increase_pct=20.0,
        profile_override=profile,
    )
    assert abs(zero_profit_sim["kpis"]["stressed_net_income_raw"]) < 1e-3
    # VaR MUST remain strictly positive and HIGHER under shock than baseline (never collapse to 0!)
    assert zero_profit_sim["kpis"]["stressed_var_99_raw"] > base_sim["kpis"]["stressed_var_99_raw"] > 0.0
    assert zero_profit_sim["kpis"]["stressed_cvar_99_raw"] > zero_profit_sim["kpis"]["stressed_var_99_raw"]


def test_demand_contraction_reduces_variable_cogs_and_applies_tax_shield():
    profile = {
        "name": "AcctCo A.Ş.",
        "sector": "Sanayi",
        "data_source": "unit_test",
        "base_revenue": 200e9,
        "base_cost_of_sales": 120e9,
        "base_ebitda": 50e9,
        "base_financial_exp": 5e9,
        "base_net_income": 30e9,
        "current_assets": 80e9,
        "short_term_liab": 60e9,
        "base_current_ratio": 1.33,
        "market_cap": 300e9,
        "daily_volatility": 0.02,
        "fx_import_share": 0.0,
        "net_fx_exposure": 0.0,
        "floating_debt_share": 0.0,
        "demand_elasticity": 1.0,
        "variable_cogs_share": 0.75,  # 90B variable, 30B fixed
    }
    sim = StressTestingEngine.simulate_stress_scenario(
        ticker="ACCTCO",
        demand_contraction_pct=20.0,  # -40B rev, -18B variable COGS -> -22B GP & EBITDA -> -16.5B Net Income (25% tax shield)
        profile_override=profile,
    )
    mat = {r["metric"]: r for r in sim["comparison_matrix"]}
    # COGS dropped from 120B to 102B (-18B variable cost savings)
    assert mat["Satışların Maliyeti (-)"]["stressed_val"] == 102.0
    assert sim["kpis"]["variable_cogs_savings_raw"] == 18e9
    # Gross Profit & EBITDA both dropped by exact same -22B
    assert mat["Brüt Kâr"]["diff_val"] == -22.0
    assert mat["FAVÖK (EBITDA)"]["diff_val"] == -22.0
    assert sim["kpis"]["ebitda_diff_raw"] == -22e9
    # 25% corporate tax shield = +5.5B -> Net Income drop = -16.5B
    assert sim["kpis"]["tax_rate"] == 0.25
    assert sim["kpis"]["tax_shield_raw"] == 5.5e9
    assert sim["kpis"]["stressed_net_income_raw"] == 30e9 - 16.5e9
    # Waterfall bars sum accurately to stressed net income
    wf = sim["waterfall"]["values"]
    assert round(sum(wf[:-1]), 2) == wf[-1]


def test_build_profile_annualizes_interim_cost_of_sales_and_financial_expense():
    interim_stmts = [
        {
            "period": "2026/06",
            "donen_varliklar": 100e9,
            "duran_varliklar": 200e9,
            "toplam_varliklar": 300e9,
            "kisa_vadeli_yuk": 80e9,
            "uzun_vadeli_yuk": 70e9,
            "ozkaynaklar": 150e9,
            "net_satislar": 500e9,
            "costOfSales": -400e9,      # 6-month COGS -> annualized 800e9
            "financialExpense": 15e9,   # 6-month FinExp -> annualized 30e9
            "favok": 100e9,
            "net_kar": 50e9,
        }
    ]
    prof = StressTestingEngine._build_profile_from_statements(
        ticker_clean="INTERIM",
        statements=interim_stmts,
        company_name="Interim A.Ş.",
        sector="Test",
    )
    assert prof["base_revenue"] == 1000e9
    assert prof["base_cost_of_sales"] == 800e9
    assert prof["base_financial_exp"] == 30e9
    assert prof["base_ebitda"] == 200e9
    assert prof["base_net_income"] == 100e9

