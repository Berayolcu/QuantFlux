"""Unit tests for financial ratios (annualization, no fake fallbacks) and Piotroski / Altman Z'' scoring."""

from backend.ratios import FinancialRatiosEngine
from backend.scoring import BalanceSheetScoringEngine


def test_loss_making_company_fk_is_none_and_zero_growth_is_zero():
    stmts = [
        {
            "period": "2025/12",
            "donen_varliklar": 100e9,
            "duran_varliklar": 200e9,
            "toplam_varliklar": 300e9,
            "kisa_vadeli_yuk": 80e9,
            "uzun_vadeli_yuk": 70e9,
            "ozkaynaklar": 150e9,
            "net_satislar": 200e9,
            "favok": 20e9,
            "net_kar": -10e9,
        },
        {
            "period": "2024/12",
            "donen_varliklar": 100e9,
            "duran_varliklar": 200e9,
            "toplam_varliklar": 300e9,
            "kisa_vadeli_yuk": 80e9,
            "uzun_vadeli_yuk": 70e9,
            "ozkaynaklar": 150e9,
            "net_satislar": 200e9,
            "favok": 20e9,
            "net_kar": -10e9,
        },
    ]
    res = FinancialRatiosEngine.compute_valuation_multiples(price=100.0, shares=1_000_000_000, statements=stmts)
    assert res["multiples"]["pe"] is None
    assert res["multiples"]["pe_display"] == "N/A"
    # Zero YoY change must return 0.0, never a fake fallback like 45.2
    assert res["kpis"]["net_income"]["yoy_change"] == 0.0
    assert res["kpis"]["equity"]["yoy_change"] == 0.0


def test_interim_6m_annualization_prevents_false_yoy_drop():
    stmts = [
        {
            "period": "2026/06",
            "donen_varliklar": 500e9,
            "duran_varliklar": 1500e9,
            "toplam_varliklar": 2000e9,
            "kisa_vadeli_yuk": 400e9,
            "uzun_vadeli_yuk": 600e9,
            "ozkaynaklar": 1000e9,
            "net_satislar": 500e9,   # 6-month revenue -> annualized 1000e9
            "favok": 100e9,          # 6-month EBITDA -> annualized 200e9
            "net_kar": 60e9,         # 6-month net income -> annualized 120e9
        },
        {
            "period": "2025/12",
            "donen_varliklar": 450e9,
            "duran_varliklar": 1350e9,
            "toplam_varliklar": 1800e9,
            "kisa_vadeli_yuk": 360e9,
            "uzun_vadeli_yuk": 540e9,
            "ozkaynaklar": 900e9,
            "net_satislar": 900e9,   # 12-month revenue
            "favok": 180e9,          # 12-month EBITDA
            "net_kar": 100e9,        # 12-month net income
        },
    ]
    res = FinancialRatiosEngine.compute_valuation_multiples(price=120.0, shares=1_000_000_000, statements=stmts)
    # Annualized net income is 120e9 vs 100e9 -> +20.0% YoY (not -40%!)
    assert res["kpis"]["net_income"]["yoy_change"] == 20.0
    assert res["kpis"]["net_income"]["annualized"] == 120e9
    assert res["period_context"]["is_interim"] is True


def test_piotroski_transparency_cfo_proxy_and_missing_shares():
    stmts = [
        {
            "period": "2025/12",
            "donen_varliklar": 400e9,
            "duran_varliklar": 1100e9,
            "toplam_varliklar": 1500e9,
            "kisa_vadeli_yuk": 300e9,
            "uzun_vadeli_yuk": 400e9,
            "ozkaynaklar": 800e9,
            "net_satislar": 900e9,
            "favok": 180e9,
            "net_kar": 100e9,
        },
        {
            "period": "2024/12",
            "donen_varliklar": 300e9,
            "duran_varliklar": 900e9,
            "toplam_varliklar": 1200e9,
            "kisa_vadeli_yuk": 280e9,
            "uzun_vadeli_yuk": 370e9,
            "ozkaynaklar": 550e9,
            "net_satislar": 680e9,
            "favok": 120e9,
            "net_kar": 70e9,
        },
    ]
    pf = BalanceSheetScoringEngine.calculate_piotroski_f_score(stmts)
    assert pf["assumptions"]["cfo_is_proxy"] is True
    assert pf["assumptions"]["dilution_data_available"] is False
    assert pf["assumptions"]["gross_profit_data_available"] is False
    assert pf["assumptions"]["gross_profit_is_proxy"] is False
    # Missing share count (crit_7) AND missing gross profit (crit_8) must both be unavailable -> max_score == 7
    assert pf["max_score"] == 7
    lev_items = pf["categories"]["leverage"]["items"]
    crit_7 = next(it for it in lev_items if it.get("status") == "unavailable")
    assert crit_7["passed"] is None
    eff_items = pf["categories"]["efficiency"]["items"]
    crit_8 = next(it for it in eff_items if it.get("status") == "unavailable")
    assert crit_8["passed"] is None
    assert pf["categories"]["efficiency"]["max"] == 1

    az = BalanceSheetScoringEngine.calculate_altman_z_score(stmts)
    assert az["z_score"] > 0
    assert az["zone"].upper() in ("SAFE", "GREY", "DISTRESS")


def test_piotroski_crit_8_with_real_gross_profit_evaluates_accurately():
    stmts = [
        {
            "period": "2025/12",
            "donen_varliklar": 400e9,
            "duran_varliklar": 1100e9,
            "toplam_varliklar": 1500e9,
            "kisa_vadeli_yuk": 300e9,
            "uzun_vadeli_yuk": 400e9,
            "ozkaynaklar": 800e9,
            "net_satislar": 1000e9,
            "brut_kar": 180e9,  # 18% gross margin (down from 25%)
            "favok": 150e9,
            "net_kar": 100e9,
            "odenmis_sermaye": 1e9,
        },
        {
            "period": "2024/12",
            "donen_varliklar": 300e9,
            "duran_varliklar": 900e9,
            "toplam_varliklar": 1200e9,
            "kisa_vadeli_yuk": 280e9,
            "uzun_vadeli_yuk": 370e9,
            "ozkaynaklar": 550e9,
            "net_satislar": 800e9,
            "brut_kar": 200e9,  # 25% gross margin
            "favok": 120e9,
            "net_kar": 70e9,
            "odenmis_sermaye": 1e9,
        },
    ]
    pf = BalanceSheetScoringEngine.calculate_piotroski_f_score(stmts)
    assert pf["max_score"] == 9
    assert pf["assumptions"]["gross_profit_data_available"] is True
    assert pf["categories"]["efficiency"]["max"] == 2
    crit_8 = pf["categories"]["efficiency"]["items"][0]
    assert crit_8["passed"] is False
    assert crit_8["status"] == "failed"


def test_altman_z_zero_debt_company_not_penalized_and_matches_formula_guide():
    import os

    zero_debt_stmts = [
        {
            "period": "2025/12",
            "donen_varliklar": 60e9,
            "duran_varliklar": 40e9,
            "toplam_varliklar": 100e9,
            "kisa_vadeli_yuk": 0.0,
            "uzun_vadeli_yuk": 0.0,
            "ozkaynaklar": 100e9,
            "net_satislar": 80e9,
            "favok": 20e9,
            "net_kar": 15e9,
        }
    ]
    az = BalanceSheetScoringEngine.calculate_altman_z_score(zero_debt_stmts)
    # Zero-debt company with positive equity must NOT be penalized with x4 = 1.0
    assert az["components"]["x4_equity_to_liabilities"] == 10.0
    assert az["assumptions"]["x4_zero_debt_cap_applied"] is True
    assert az["zone"] == "Safe"
    assert az["thresholds"] == {"safe": 2.60, "grey_low": 1.10}

    # Verify formula guide HTML matches backend scoring formula (no conflicting +3.25 constant)
    guide_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "pulsedata-ops",
        "frames",
        "formul-rehberi.html",
    )
    with open(guide_path, "r", encoding="utf-8") as f:
        html = f.read()
    assert "Z'' = 6.56·X₁ + 3.26·X₂ + 6.72·X₃ + 1.05·X₄" in html
    assert "Z'' = 3.25 +" not in html


def test_net_cash_position_preserves_negative_net_debt_in_ratios():
    cash_rich_stmts = [
        {
            "period": "2025/12",
            "donen_varliklar": 300e9,
            "duran_varliklar": 200e9,
            "toplam_varliklar": 500e9,
            "kisa_vadeli_yuk": 40e9,
            "uzun_vadeli_yuk": 60e9,
            "ozkaynaklar": 400e9,
            "nakit_ve_benzerleri": 220e9,  # 220B cash vs 100B debt -> -120B net debt (net cash)
            "net_satislar": 250e9,
            "favok": 60e9,
            "net_kar": 40e9,
        }
    ]
    res = FinancialRatiosEngine.compute_valuation_multiples(
        price=100.0, shares=5_000_000_000, statements=cash_rich_stmts
    )
    assert res["net_debt"] == -120e9
    assert res["enterprise_value"] == 500e9 - 120e9
    assert res["multiples"]["net_debt_ebitda"] == -2.0


def test_model_calculate_ratios_interim_annualization_and_no_utcnow():
    from datetime import date, datetime, timezone
    import inspect
    from backend import models
    from backend.models import FinancialStatement

    stmt = FinancialStatement(
        ticker="INTERIM",
        period="2026/06",
        period_end_date=date(2026, 6, 30),
        disclosure_date=datetime(2026, 8, 12, 18, 30, tzinfo=timezone.utc),
        donen_varliklar=200e9,
        duran_varliklar=800e9,
        toplam_varliklar=1000e9,
        kisa_vadeli_yuk=100e9,
        uzun_vadeli_yuk=400e9,
        ozkaynaklar=500e9,
        net_satislar=250e9,
        favok=80e9,
        net_kar=50e9,  # 6-month net income -> annualized 100e9
    )
    stmt.calculate_ratios()
    # Annualized ROE = (50e9 * 2) / 500e9 * 100 = 20.0%, ROA = (50e9 * 2) / 1000e9 * 100 = 10.0%
    assert stmt.roe == 20.0
    assert stmt.roa == 10.0
    # Net Margin is flow/flow -> 50e9 / 250e9 * 100 = 20.0% (not multiplied by 2)
    assert stmt.net_margin == 20.0
    assert stmt.current_ratio == 2.0
    assert stmt.debt_to_equity == 1.0

    # Ensure deprecated datetime.utcnow is eliminated from backend/models.py
    src = inspect.getsource(models)
    assert "datetime.utcnow" not in src

