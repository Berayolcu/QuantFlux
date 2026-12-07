"""
Unit & Integration tests for QuantFlux AI Copilot Layer 2:
Agentic Quantitative Tools (`run_custom_stress_tool`, `run_bist100_screener_tool`,
`run_multi_compare_tool`), `build_ui_actions`, and `execution_trace` telemetry.
"""

from backend.copilot import (
    analyze_user_intent,
    build_ui_actions,
    run_bist100_screener_tool,
    run_custom_stress_tool,
    run_multi_compare_tool,
)
from backend.models import CompanyMetadata
from backend.routers.copilot import collect_grounded_context


def test_run_custom_stress_tool_fx35_differs_from_default(db_session):
    trace = []
    custom = run_custom_stress_tool(
        ticker="THYAO",
        params={"fx_shock_pct": 35.0, "interest_shock_bps": 400, "demand_shock_pct": -15.0},
        db=db_session,
        execution_trace=trace,
    )
    default_sim = run_custom_stress_tool(
        ticker="THYAO",
        params={
            "fx_shock_pct": 20.0,
            "interest_shock_bps": 250,
            "demand_shock_pct": -5.0,
            "energy_shock_pct": 10.0,
        },
        db=db_session,
    )
    zero_sim = run_custom_stress_tool(ticker="THYAO", params={}, db=db_session)

    assert custom["available"] is True
    assert custom["ticker"] == "THYAO"
    assert custom["data_source"] == "database_statements"
    assert custom["applied_params"]["fx_shock_pct"] == 35.0
    assert custom["applied_params"]["interest_shock_bps"] == 400
    assert custom["applied_params"]["demand_shock_pct"] == -15.0
    assert custom["applied_params"]["demand_contraction_pct"] == 15.0

    # Custom shock must produce genuinely different results from both default macro shock and zero shock
    assert custom["kpis"]["stressed_net_income_mrd"] != default_sim["kpis"]["stressed_net_income_mrd"]
    assert custom["kpis"]["stressed_net_income_mrd"] != zero_sim["kpis"]["stressed_net_income_mrd"]
    assert custom["kpis"]["stressed_var_99_mrd"] > zero_sim["kpis"]["stressed_var_99_mrd"]

    # Waterfall breakdown must be present and structured
    wf = custom["waterfall"]
    assert len(wf["labels"]) == 6
    assert len(wf["values"]) == 6
    assert len(wf["steps"]) == 6

    # Execution trace must follow canonical schema
    assert len(trace) == 1
    entry = trace[0]
    assert entry["step"] == "custom_stress_test"
    assert entry["title"] == "Özel Makro Stres Simülasyonu"
    assert "Kur +%35" in entry["detail"]
    assert "Faiz +400 bps" in entry["detail"]
    assert "Talep -%15" in entry["detail"]
    assert isinstance(entry["duration_ms"], int) and entry["duration_ms"] >= 1
    assert entry["status"] == "ok"


def test_run_custom_stress_tool_demand_sign_direction(db_session):
    drop = run_custom_stress_tool("THYAO", {"demand_shock_pct": -20.0}, db=db_session)
    boom = run_custom_stress_tool("THYAO", {"demand_shock_pct": 20.0}, db=db_session)

    assert drop["available"] is True and boom["available"] is True
    assert drop["kpis"]["stressed_ebitda_mrd"] < drop["kpis"]["base_ebitda_mrd"]
    assert boom["kpis"]["stressed_ebitda_mrd"] > boom["kpis"]["base_ebitda_mrd"]
    assert boom["kpis"]["stressed_net_income_mrd"] > drop["kpis"]["stressed_net_income_mrd"]


def test_run_bist100_screener_tool_banking_bist30(db_session):
    trace = []
    res = run_bist100_screener_tool(
        params={"sector_filter": "Bankacılık", "bist30_only": True},
        db=db_session,
        limit=8,
        execution_trace=trace,
    )

    assert res["available"] is True
    tickers = {row["ticker"] for row in res["rows"]}
    assert tickers == {"GARAN", "AKBNK", "ISCTR", "YKBNK"}
    assert all(row["bist30"] is True for row in res["rows"])
    assert all(row["sector"] == "Bankacılık" for row in res["rows"])
    assert res["summary"]["matched_count"] == 4
    assert res["summary"]["returned_count"] == 4
    assert res["summary"]["bist30_count"] == 4

    assert len(trace) == 1
    assert trace[0]["step"] == "bist100_screener"
    assert trace[0]["status"] == "ok"


def test_run_bist100_screener_tool_sorting_and_full_data_filter(db_session):
    # Add isolated test CompanyMetadata live quotes for deterministic sorting checks
    test_quotes = [
        CompanyMetadata(
            ticker="GARAN",
            name="Türkiye Garanti Bankası A.Ş.",
            sector="Bankacılık",
            bist="BIST 30",
            last_price=131.50,
            daily_change_pct=4.85,
            daily_volume=55_000_000.0,
            data_source="yfinance_bist_live",
        ),
        CompanyMetadata(
            ticker="AKBNK",
            name="Akbank T.A.Ş.",
            sector="Bankacılık",
            bist="BIST 30",
            last_price=64.20,
            daily_change_pct=-2.40,
            daily_volume=72_000_000.0,
            data_source="yfinance_bist_live",
        ),
    ]
    for q in test_quotes:
        db_session.merge(q)
    db_session.commit()

    try:
        res_gainers = run_bist100_screener_tool(
            params={"sector_filter": "Bankacılık", "bist30_only": True, "sort_by": "daily_change_desc"},
            db=db_session,
            limit=2,
        )
        assert res_gainers["rows"][0]["ticker"] == "GARAN"
        assert res_gainers["rows"][0]["daily_change_pct"] == 4.85
        assert res_gainers["summary"]["returned_count"] == 2
        assert res_gainers["summary"]["avg_daily_change_pct"] == round((4.85 - 2.40) / 2, 2)

        res_cheap = run_bist100_screener_tool(
            params={"sector_filter": "Bankacılık", "bist30_only": True, "sort_by": "price_asc"},
            db=db_session,
            limit=4,
        )
        prices = [r["price"] for r in res_cheap["rows"]]
        assert prices == sorted(prices)

        res_full = run_bist100_screener_tool(
            params={"has_full_data": True},
            db=db_session,
            limit=10,
        )
        assert res_full["summary"]["matched_count"] >= 5
        assert all(r["has_full_data"] is True for r in res_full["rows"])
        assert "THYAO" in {r["ticker"] for r in res_full["rows"]}
    finally:
        db_session.query(CompanyMetadata).filter(CompanyMetadata.ticker.in_(["GARAN", "AKBNK"])).delete(
            synchronize_session=False
        )
        db_session.commit()


def test_run_multi_compare_tool_three_companies_and_winners():
    contexts = {
        "BIMAS": {
            "ticker": "BIMAS",
            "company_name": "BİM Birleşik Mağazalar A.Ş.",
            "sector": "Perakende",
            "price_try": 485.0,
            "multiples": {"fk": 14.2, "pddd": 3.4, "fd_favok": 9.1, "roe_pct": 28.5, "cari_oran": 1.15},
            "scoring": {"piotroski_score": 8, "piotroski_max": 9, "altman_z_score": 3.40, "altman_zone": "Güvenli Bölge"},
            "risk_var": {"available": True, "param_var_99_student_t_pct": 4.10, "max_drawdown_pct": -14.5, "annualized_volatility_pct": 28.0},
        },
        "MGROS": {
            "ticker": "MGROS",
            "company_name": "Migros Ticaret A.Ş.",
            "sector": "Perakende",
            "price_try": 518.0,
            "multiples": {"fk": 11.5, "pddd": 2.9, "fd_favok": 7.8, "roe_pct": 31.2, "cari_oran": 0.95},
            "scoring": {"piotroski_score": 7, "piotroski_max": 9, "altman_z_score": 2.70, "altman_zone": "Güvenli Bölge"},
            "risk_var": {"available": True, "param_var_99_student_t_pct": 4.80, "max_drawdown_pct": -18.2, "annualized_volatility_pct": 32.5},
        },
        "SOKM": {
            "ticker": "SOKM",
            "company_name": "Şok Marketler Ticaret A.Ş.",
            "sector": "Perakende",
            "price_try": 46.8,
            "multiples": {"fk": 16.0, "pddd": 2.5, "fd_favok": 8.4, "roe_pct": 18.0, "cari_oran": 0.88},
            "scoring": {"piotroski_score": 6, "piotroski_max": 9, "altman_z_score": 1.95, "altman_zone": "Gri Bölge"},
            "risk_var": {"available": True, "param_var_99_student_t_pct": 5.60, "max_drawdown_pct": -24.0, "annualized_volatility_pct": 39.0},
        },
    }

    trace = []
    res = run_multi_compare_tool(["BIMAS", "MGROS", "SOKM"], contexts, execution_trace=trace)

    assert res["available"] is True
    assert res["tickers"] == ["BIMAS", "MGROS", "SOKM"]
    assert len(res["companies"]) == 3
    assert len(res["metrics_matrix"]) == 9

    winners = res["winners"]
    assert winners["En Ucuz Çarpan"]["ticker"] == "MGROS"
    assert winners["En Ucuz Çarpan"]["value"] == 11.5
    assert winners["En Güçlü Bilanço"]["ticker"] == "BIMAS"
    assert winners["En Güçlü Bilanço"]["value"] == 8
    assert winners["En Düşük Piyasa Riski"]["ticker"] == "BIMAS"
    assert winners["En Düşük Piyasa Riski"]["value"] == 4.1

    assert len(trace) == 1
    assert trace[0]["step"] == "multi_company_compare"
    assert trace[0]["status"] == "ok"


def test_run_multi_compare_tool_with_live_db_contexts(db_session):
    ctx_thyao = collect_grounded_context("THYAO", db=db_session, use_cache=False)
    ctx_pgsus = collect_grounded_context("PGSUS", db=db_session, use_cache=False)

    res = run_multi_compare_tool(["THYAO", "PGSUS"], {"THYAO": ctx_thyao, "PGSUS": ctx_pgsus})
    assert res["available"] is True
    assert res["tickers"] == ["THYAO", "PGSUS"]
    assert res["winners"]["En Güçlü Bilanço"] is not None
    assert res["winners"]["En Düşük Piyasa Riski"] is not None


def test_build_ui_actions_stress_shock_and_navigate_view_schemas():
    # 1. Custom stress shock from another active screen -> switch_ticker (auto=False), navigate_view (auto=False), apply_stress_shock (auto=False)
    nlu_stress = analyze_user_intent(
        "Dolar %30 artıp faiz 500 baz puan yükselir ve talep %15 düşerse THYAO ne olur?",
        active_ticker="ASELS",
        resolved_tickers=["THYAO"],
    )
    trace = []
    actions_stress = build_ui_actions(
        intent_info=nlu_stress,
        resolved_ticker="THYAO",
        active_ticker="ASELS",
        compared_tickers=[],
        execution_trace=trace,
    )
    by_type = {a["type"]: a for a in actions_stress}

    assert "switch_ticker" in by_type
    assert by_type["switch_ticker"]["ticker"] == "THYAO"
    assert by_type["switch_ticker"]["auto"] is False

    assert "navigate_view" in by_type
    assert by_type["navigate_view"]["view_id"] == "view-stress"
    assert by_type["navigate_view"]["auto"] is False

    assert "apply_stress_shock" in by_type
    shock_act = by_type["apply_stress_shock"]
    assert shock_act["ticker"] == "THYAO"
    assert shock_act["fx_shock_pct"] == 30.0
    assert shock_act["interest_shock_bps"] == 500
    assert shock_act["demand_shock_pct"] == -15.0
    assert shock_act["auto"] is False
    assert shock_act["label"] == "Bu Şoku Stres Simülatöründe Uygula"
    assert len(trace) == 1 and trace[0]["step"] == "build_ui_actions"

    # 2. Explicit UI command -> auto=True
    nlu_ui = analyze_user_intent("PGSUS risk sekmesini aç", active_ticker="THYAO", resolved_tickers=["PGSUS"])
    actions_ui = build_ui_actions(nlu_ui, resolved_ticker="PGSUS", active_ticker="THYAO", compared_tickers=[])
    ui_by_type = {a["type"]: a for a in actions_ui}
    assert ui_by_type["switch_ticker"]["ticker"] == "PGSUS"
    assert ui_by_type["switch_ticker"]["auto"] is True
    assert ui_by_type["navigate_view"]["view_id"] == "view-risk"
    assert ui_by_type["navigate_view"]["auto"] is True

    # 3. Signal report command -> open_signal_report auto=True
    nlu_report = analyze_user_intent("Sinyal raporunu oluştur", active_ticker="THYAO", resolved_tickers=[])
    actions_report = build_ui_actions(nlu_report, resolved_ticker="THYAO", active_ticker="THYAO", compared_tickers=[])
    assert any(a["type"] == "open_signal_report" and a["auto"] is True for a in actions_report)

    # 4. Screener -> open_markets_filter auto=False
    nlu_screen = analyze_user_intent("BIST 30 içindeki bankacılık hisselerini göster", active_ticker="THYAO", resolved_tickers=[])
    actions_screen = build_ui_actions(nlu_screen, resolved_ticker="THYAO", active_ticker="THYAO", compared_tickers=[])
    assert any(
        a["type"] == "open_markets_filter" and a["sector"] == "Bankacılık" and a["auto"] is False
        for a in actions_screen
    )

    # 5. Pure greeting -> no UI actions
    nlu_greet = analyze_user_intent("Merhaba", active_ticker="THYAO", resolved_tickers=[])
    assert build_ui_actions(nlu_greet, resolved_ticker="THYAO", active_ticker="THYAO", compared_tickers=[]) == []
