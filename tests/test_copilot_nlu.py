"""
Unit tests for QuantFlux AI Copilot Layer 1: Modular Turkish NLU & Parameter Extractor.
Covers all 11 canonical intents, multi-parameter macro shock extraction, BIST-100/BIST-30
screener filters & sorting, UI navigation commands, and follow-up vs greeting separation.
"""

from backend.bist100_universe import BIST_100_UNIVERSE
from backend.copilot import analyze_user_intent


def test_custom_stress_combined_fx_interest_demand_shock():
    res = analyze_user_intent(
        message="Dolar %35 artıp faiz 400 baz puan yükselir ve talep %15 düşerse THYAO ne olur?",
        active_ticker="ASELS",
        resolved_tickers=["THYAO"],
    )
    assert res["intent"] == "custom_stress"
    assert res["target_tickers"] == ["THYAO"]
    params = res["extracted_params"]
    assert params["fx_shock_pct"] == 35.0
    assert params["interest_shock_bps"] == 400
    assert params["demand_shock_pct"] == -15.0
    assert params["energy_shock_pct"] is None


def test_custom_stress_negative_fx_percent_interest_and_energy_shock():
    res = analyze_user_intent(
        message="Kur %10 düşerse, faiz %5 artarsa ve petrol %25 yükselirse PGSUS ne olur?",
        active_ticker="PGSUS",
        resolved_tickers=["PGSUS"],
    )
    assert res["intent"] == "custom_stress"
    params = res["extracted_params"]
    assert params["fx_shock_pct"] == -10.0
    assert params["interest_shock_bps"] == 500
    assert params["energy_shock_pct"] == 25.0
    assert params["demand_shock_pct"] is None
    # "petrol" consumed by macro shock must not falsely trigger sector_filter
    assert params["sector_filter"] is None


def test_custom_stress_positive_demand_and_cost_shocks():
    res = analyze_user_intent(
        message="Ciro %15 artarsa ve maliyet %20 yükselirse BIMAS nasıl etkilenir?",
        active_ticker="BIMAS",
        resolved_tickers=["BIMAS"],
    )
    assert res["intent"] == "custom_stress"
    params = res["extracted_params"]
    assert params["demand_shock_pct"] == 15.0
    assert params["energy_shock_pct"] == 20.0
    assert params["fx_shock_pct"] is None
    assert params["interest_shock_bps"] is None


def test_screener_bist30_banking_sector():
    res = analyze_user_intent(
        message="BIST 30 içindeki bankacılık hisselerini göster",
        active_ticker="THYAO",
        resolved_tickers=[],
    )
    assert res["intent"] == "screener"
    params = res["extracted_params"]
    assert params["bist30_only"] is True
    assert params["sector_filter"] == "Bankacılık"
    assert params["sort_by"] is None
    assert params["requested_view"] is None


def test_screener_top_5_gainers():
    res = analyze_user_intent(
        message="En çok yükselen 5 hisse",
        active_ticker="THYAO",
        resolved_tickers=[],
    )
    assert res["intent"] == "screener"
    params = res["extracted_params"]
    assert params["sort_by"] == "daily_change_desc"
    assert params["limit"] == 5
    assert params["bist30_only"] is False
    assert params["sector_filter"] is None


def test_screener_sort_variants_and_bist100_sectors():
    r_cheap = analyze_user_intent("En ucuz havacılık hisseleri", "THYAO", [])
    assert r_cheap["intent"] == "screener"
    assert r_cheap["extracted_params"]["sort_by"] == "price_asc"
    assert r_cheap["extracted_params"]["sector_filter"] == "Havacılık"

    r_tech = analyze_user_intent("BIST-100 teknoloji şirketleri", "THYAO", [])
    assert r_tech["intent"] == "screener"
    assert r_tech["extracted_params"]["sector_filter"] == "Teknoloji"
    assert r_tech["extracted_params"]["bist30_only"] is False

    r_losers = analyze_user_intent("BIST 30 içinde en çok düşen hisseler", "THYAO", [])
    assert r_losers["intent"] == "screener"
    assert r_losers["extracted_params"]["bist30_only"] is True
    assert r_losers["extracted_params"]["sort_by"] == "daily_change_asc"

    r_exp = analyze_user_intent("En pahalı demir çelik hisseleri", "THYAO", [])
    assert r_exp["intent"] == "screener"
    assert r_exp["extracted_params"]["sort_by"] == "price_desc"
    assert r_exp["extracted_params"]["sector_filter"] == "Demir Çelik"


def test_screener_sector_mappings_match_bist100_universe():
    valid_sectors = {item["sector"] for item in BIST_100_UNIVERSE}
    cases = [
        ("Banka hisselerini listele", "Bankacılık"),
        ("Havacılık şirketleri", "Havacılık"),
        ("Savunma hisselerini listele", "Savunma / Teknoloji"),
        ("Enerji hisselerini tara", "Enerji"),
        ("Otomotiv sektörü hisseleri", "Otomotiv"),
        ("Perakende hisselerini göster", "Perakende"),
        ("Holding hisseleri", "Holding"),
        ("Demir çelik şirketlerini listele", "Demir Çelik"),
        ("Teknoloji hisselerini göster", "Teknoloji"),
    ]
    for msg, expected_sector in cases:
        assert expected_sector in valid_sectors
        res = analyze_user_intent(msg, "THYAO", [])
        assert res["intent"] == "screener", f"Failed screener intent for: {msg}"
        assert res["extracted_params"]["sector_filter"] == expected_sector


def test_compare_two_and_three_companies():
    r2 = analyze_user_intent("THYAO ile PGSUS karşılaştır", "ASELS", ["THYAO", "PGSUS"])
    assert r2["intent"] == "compare"
    assert r2["target_tickers"] == ["THYAO", "PGSUS"]

    r3 = analyze_user_intent("BIMAS, MGROS ve SOKM kıyasla", "THYAO", ["BIMAS", "MGROS", "SOKM"])
    assert r3["intent"] == "compare"
    assert r3["target_tickers"] == ["BIMAS", "MGROS", "SOKM"]


def test_ui_command_open_pgsus_risk_tab():
    res = analyze_user_intent(
        message="PGSUS risk sekmesini aç",
        active_ticker="THYAO",
        resolved_tickers=["PGSUS"],
    )
    assert res["intent"] == "ui_command"
    assert res["target_tickers"] == ["PGSUS"]
    assert res["extracted_params"]["requested_view"] == "view-risk"
    assert res["extracted_params"]["open_signal_report"] is False


def test_ui_command_create_signal_report():
    r1 = analyze_user_intent("Sinyal raporunu oluştur", "THYAO", [])
    assert r1["intent"] == "ui_command"
    assert r1["extracted_params"]["open_signal_report"] is True

    r2 = analyze_user_intent("PDF rapor indir", "ASELS", [])
    assert r2["intent"] == "ui_command"
    assert r2["extracted_params"]["open_signal_report"] is True


def test_ui_command_all_views_and_ticker_switch():
    view_cases = [
        ("Stres testi ekranını aç", "view-stress"),
        ("Risk grafiğine geç", "view-risk"),
        ("Temel analiz ve bilanço sekmesine geç", "view-fundamental"),
        ("Event study ekranını aç", "view-eventstudy"),
        ("Olay çalışması sekmesine git", "view-eventstudy"),
        ("Regresyon faktör ekranını aç", "view-multifactor"),
        ("Zaman serisi tahmin ekranına geç", "view-timeseries"),
        ("Genel bakış ekranına dön", "view-overview"),
    ]
    for msg, expected_view in view_cases:
        res = analyze_user_intent(msg, "THYAO", [])
        assert res["intent"] == "ui_command", f"Expected ui_command for: {msg}"
        assert res["extracted_params"]["requested_view"] == expected_view

    r_switch = analyze_user_intent("ASELS ekranına geç", "THYAO", ["ASELS"])
    assert r_switch["intent"] == "ui_command"
    assert r_switch["target_tickers"] == ["ASELS"]
    assert r_switch["extracted_params"]["requested_view"] is None


def test_greeting_vs_analytical_message_with_greeting():
    for msg in ("Selam", "Merhaba, ne yapabilirsin?", "Günaydın, nasılsın?"):
        res = analyze_user_intent(msg, "THYAO", [])
        assert res["intent"] == "greeting", f"Expected greeting for: {msg}"
        assert res["is_follow_up"] is False

    # Greeting + concrete financial question must NOT stay greeting
    res_fin = analyze_user_intent("Merhaba, THYAO Piotroski F-Score nedir?", "THYAO", ["THYAO"])
    assert res_fin["intent"] == "scoring"


def test_followup_vs_greeting_with_conversation_history():
    history = [
        {"role": "user", "content": "THYAO Piotroski ve Altman skoru nedir?"},
        {"role": "assistant", "content": "THYAO Piotroski F-Score 7/9, Altman Z'' 2.85 (Güvenli Bölge)."},
    ]

    r_expand = analyze_user_intent("Bunu biraz daha aç", "THYAO", [], history=history)
    assert r_expand["intent"] == "follow_up"
    assert r_expand["is_follow_up"] is True
    assert r_expand["previous_intent"] == "scoring"
    # "aç" here means elaborate, NOT open a UI view
    assert r_expand["extracted_params"]["requested_view"] is None

    r_fx_follow = analyze_user_intent("Peki kur artarsa?", "THYAO", [], history=history)
    assert r_fx_follow["intent"] == "follow_up"
    assert r_fx_follow["is_follow_up"] is True
    assert r_fx_follow["extracted_params"]["fx_shock_pct"] is None

    r_risk_follow = analyze_user_intent("Risk tarafı nasıl?", "THYAO", [], history=history)
    assert r_risk_follow["intent"] == "follow_up"
    assert "risk_var" in r_risk_follow["secondary_intents"]

    # Standalone greeting remains greeting even when history is present
    r_greet = analyze_user_intent("Teşekkürler", "THYAO", [], history=history)
    assert r_greet["intent"] == "greeting"


def test_domain_intents_risk_scoring_event_study_forecast():
    r_risk = analyze_user_intent("THYAO %99 VaR, CVaR ve Max Drawdown volatilite analizi nedir?", "THYAO", ["THYAO"])
    assert r_risk["intent"] == "risk_var"

    r_score = analyze_user_intent("ASELS bilanço sağlığı, Piotroski F-Score ve iflas riski nedir?", "ASELS", ["ASELS"])
    assert r_score["intent"] == "scoring"

    r_event = analyze_user_intent("THYAO bilanço tepkisi, CAR, abnormal return ve CAPM betası kaç?", "THYAO", ["THYAO"])
    assert r_event["intent"] == "event_study"

    r_fc = analyze_user_intent("PGSUS 30 günlük ARIMA ve Holt-Winters hedef fiyat tahmini nedir?", "PGSUS", ["PGSUS"])
    assert r_fc["intent"] == "forecast"

    # Turkish existential verb "var" ("exists") must NOT falsely classify as VaR risk_var
    r_existential = analyze_user_intent("THYAO hakkında ne bilgi var?", "THYAO", ["THYAO"])
    assert r_existential["intent"] == "company_overview"


def test_company_overview_and_company_name_sector_guard():
    res = analyze_user_intent(
        message="Koç Holding genel analizi ve özeti",
        active_ticker="KCHOL",
        resolved_tickers=["KCHOL"],
    )
    assert res["intent"] == "company_overview"
    assert res["target_tickers"] == ["KCHOL"]
    # "Holding" in company name should not trigger a screener sector filter
    assert res["extracted_params"]["sector_filter"] is None
