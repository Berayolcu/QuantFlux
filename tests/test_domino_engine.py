"""
Unit & API tests for QuantFlux BIST-100 Kriz Domino & Sektörel Bulaşma Motoru
(`backend/domino_engine.py` and `/api/terminal/domino-map*` endpoints).
"""

import math
from typing import Any

from backend.bist100_universe import get_bist100_tickers
from backend.domino_engine import (
    DOMINO_PRESETS,
    DOMINO_PRESETS_BY_ID,
    SECTOR_SENSITIVITIES,
    simulate_domino_shock,
)


VALID_STRESS_TIERS = {"SEVERE_LOSS", "LOSS", "NEUTRAL", "GAIN", "STRONG_GAIN"}
VALID_WAVE_ORDERS = {0, 1, 2}


def _assert_no_nan_or_inf(obj: Any, path: str = "root") -> None:
    """Recursively verifies that no float in a nested payload is NaN or Infinity."""
    if isinstance(obj, float):
        assert math.isfinite(obj), f"Non-finite float at {path}: {obj}"
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _assert_no_nan_or_inf(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_no_nan_or_inf(item, f"{path}[{idx}]")


def test_all_bist100_sectors_covered_in_sensitivity_table():
    from backend.bist100_universe import BIST_100_UNIVERSE

    universe_sectors = {entry["sector"] for entry in BIST_100_UNIVERSE}
    missing = universe_sectors - set(SECTOR_SENSITIVITIES.keys())
    assert not missing, f"Sectors missing from SECTOR_SENSITIVITIES: {sorted(missing)}"


def test_zero_shock_returns_100_stocks_and_exact_zeros(db_session):
    result = simulate_domino_shock(
        fx_shock_pct=0.0,
        interest_shock_bps=0.0,
        energy_shock_pct=0.0,
        demand_shock_pct=0.0,
        db=db_session,
    )
    _assert_no_nan_or_inf(result)

    assert result["universe_count"] == 100
    assert len(result["stocks"]) == 100
    assert {s["ticker"] for s in result["stocks"]} == set(get_bist100_tickers())
    assert sum(1 for s in result["stocks"] if s["bist30"]) == 30
    assert abs(sum(s["weight"] for s in result["stocks"]) - 100.0) < 0.05

    summary = result["summary"]
    assert summary["index_impact_pct"] == 0.0
    assert summary["total_companies"] == 100
    assert summary["affected_count"] == 0
    assert summary["winners_count"] == 0
    assert summary["losers_count"] == 0
    assert summary["neutral_count"] == 100
    assert len(summary["top_losers"]) == 3
    assert len(summary["top_winners"]) == 3
    assert summary["most_impacted_sector"] is not None

    assert result["contagion_links"] == []
    assert len(result["sectors"]) > 0

    required_stock_keys = {
        "ticker",
        "name",
        "sector",
        "bist30",
        "weight",
        "price",
        "daily_change_pct",
        "has_full_data",
        "direct_impact_pct",
        "contagion_impact_pct",
        "total_impact_pct",
        "breakdown",
        "wave_order",
        "stress_tier",
    }
    for stock in result["stocks"]:
        assert required_stock_keys.issubset(stock.keys())
        assert stock["price"] > 0
        assert stock["weight"] > 0
        assert stock["direct_impact_pct"] == 0.0
        assert stock["contagion_impact_pct"] == 0.0
        assert stock["total_impact_pct"] == 0.0
        assert stock["breakdown"] == {"fx": 0.0, "rate": 0.0, "energy": 0.0, "demand": 0.0}
        assert stock["wave_order"] == 0
        assert stock["stress_tier"] == "NEUTRAL"

    by_ticker = {s["ticker"]: s for s in result["stocks"]}
    assert by_ticker["THYAO"]["has_full_data"] is True
    assert by_ticker["KCHOL"]["has_full_data"] is True
    assert by_ticker["AKSEN"]["has_full_data"] is False


def test_energy_crisis_separates_energy_refinery_from_aviation(db_session):
    preset = DOMINO_PRESETS_BY_ID["energy_crisis"]
    result = simulate_domino_shock(
        fx_shock_pct=preset["fx_shock_pct"],
        interest_shock_bps=preset["interest_shock_bps"],
        energy_shock_pct=preset["energy_shock_pct"],
        demand_shock_pct=preset["demand_shock_pct"],
        scenario_name=preset["name"],
        db=db_session,
    )
    _assert_no_nan_or_inf(result)
    assert len(result["stocks"]) == 100

    by_ticker = {s["ticker"]: s for s in result["stocks"]}
    by_sector = {s["sector"]: s for s in result["sectors"]}

    tuprs = by_ticker["TUPRS"]
    thyao = by_ticker["THYAO"]
    pgsus = by_ticker["PGSUS"]
    gwind = by_ticker["GWIND"]

    # Refinery & clean energy outperform aviation by a wide, economically realistic margin
    assert tuprs["total_impact_pct"] > 10.0
    assert gwind["total_impact_pct"] > 5.0
    assert thyao["total_impact_pct"] < -10.0
    assert pgsus["total_impact_pct"] < -10.0
    assert tuprs["total_impact_pct"] - thyao["total_impact_pct"] > 25.0

    # Sector-level separation: Enerji & Petrol/Kimya clearly above Havacılık
    assert by_sector["Enerji"]["avg_impact_pct"] > 0.0
    assert by_sector["Havacılık"]["avg_impact_pct"] < -10.0
    assert by_sector["Enerji"]["avg_impact_pct"] - by_sector["Havacılık"]["avg_impact_pct"] > 15.0

    # Energy cost-push contagion link to Havacılık must be active
    aviation_links = [
        link for link in result["contagion_links"] if link["target_sector"] == "Havacılık"
    ]
    assert len(aviation_links) >= 1
    assert aviation_links[0]["impact_pct"] < 0


def test_stagflation_triggers_wave2_contagion_links_and_no_nan(db_session):
    preset = DOMINO_PRESETS_BY_ID["stagflation"]
    result = simulate_domino_shock(
        fx_shock_pct=preset["fx_shock_pct"],
        interest_shock_bps=preset["interest_shock_bps"],
        energy_shock_pct=preset["energy_shock_pct"],
        demand_shock_pct=preset["demand_shock_pct"],
        scenario_name=preset["name"],
        db=db_session,
    )
    _assert_no_nan_or_inf(result)
    assert len(result["stocks"]) == 100

    # Wave-2 contagion links must be active and properly structured
    links = result["contagion_links"]
    assert len(links) >= 5
    for link in links:
        assert {"source_sector", "target_sector", "intensity", "label"}.issubset(link.keys())
        assert isinstance(link["source_sector"], str) and link["source_sector"]
        assert isinstance(link["target_sector"], str) and link["target_sector"]
        assert isinstance(link["label"], str) and len(link["label"]) > 5
        assert link["intensity"] > 0

    # Contagion actually propagates to Wave-2 stocks
    wave_orders = {s["wave_order"] for s in result["stocks"]}
    assert 1 in wave_orders
    assert 2 in wave_orders
    assert 0 in wave_orders

    for s in result["stocks"]:
        assert s["wave_order"] in VALID_WAVE_ORDERS
        assert s["stress_tier"] in VALID_STRESS_TIERS

    # Stagflation should be net negative for the BIST-100 index
    assert result["summary"]["index_impact_pct"] < 0
    assert result["summary"]["losers_count"] > result["summary"]["winners_count"]


def test_all_presets_and_extreme_bounds_remain_finite(db_session):
    for preset in DOMINO_PRESETS:
        res = simulate_domino_shock(
            fx_shock_pct=preset["fx_shock_pct"],
            interest_shock_bps=preset["interest_shock_bps"],
            energy_shock_pct=preset["energy_shock_pct"],
            demand_shock_pct=preset["demand_shock_pct"],
            scenario_name=preset["name"],
            db=db_session,
        )
        _assert_no_nan_or_inf(res)
        assert len(res["stocks"]) == 100

    # Extreme upper & lower bounds
    for shocks in [
        (60.0, 1500.0, 80.0, -40.0),
        (-30.0, -1000.0, -40.0, 30.0),
    ]:
        res = simulate_domino_shock(*shocks, db=db_session)
        _assert_no_nan_or_inf(res)
        assert len(res["stocks"]) == 100


def test_balance_sheet_calibration_reflects_leverage_on_rate_hike(db_session):
    from datetime import date, datetime
    from backend.models import FinancialStatement

    # Baseline rate hike before adding a high-leverage statement for AKSEN
    before = simulate_domino_shock(interest_shock_bps=500.0, db=db_session)
    aksen_before = next(s for s in before["stocks"] if s["ticker"] == "AKSEN")
    assert aksen_before["has_full_data"] is False

    # Insert a temporary high-leverage, low-cash FinancialStatement for AKSEN
    stmt = FinancialStatement(
        ticker="AKSEN",
        period="2026/06",
        period_end_date=date(2026, 6, 30),
        disclosure_date=datetime(2026, 8, 10, 18, 0, 0),
        donen_varliklar=1_000_000_000.0,
        duran_varliklar=9_000_000_000.0,
        toplam_varliklar=10_000_000_000.0,
        kisa_vadeli_yuk=3_500_000_000.0,
        uzun_vadeli_yuk=4_500_000_000.0,
        ozkaynaklar=2_000_000_000.0,
        net_satislar=4_000_000_000.0,
        favok=900_000_000.0,
        net_kar=200_000_000.0,
        nakit=150_000_000.0,  # 1.5% cash ratio
        current_ratio=0.2857,
        debt_to_equity=4.0,   # High leverage
        source_filename="test_domino_calibration",
    )
    db_session.add(stmt)
    db_session.commit()

    try:
        after = simulate_domino_shock(interest_shock_bps=500.0, db=db_session)
        aksen_after = next(s for s in after["stocks"] if s["ticker"] == "AKSEN")
        assert aksen_after["has_full_data"] is True
        # Higher D/E + lower cash should worsen rate-hike direct impact
        assert aksen_after["breakdown"]["rate"] < aksen_before["breakdown"]["rate"]
    finally:
        db_session.delete(stmt)
        db_session.commit()


def test_domino_presets_endpoint_http_200(client):
    res = client.get("/api/terminal/domino-map/presets")
    assert res.status_code == 200
    body = res.json()

    assert body["count"] == 5
    presets = body["presets"]
    assert len(presets) == 5
    ids = [p["id"] for p in presets]
    assert ids == ["fx_surge", "rate_hike", "energy_crisis", "stagflation", "bull_rally"]

    by_id = {p["id"]: p for p in presets}
    assert by_id["fx_surge"]["fx_shock_pct"] == 30.0
    assert by_id["fx_surge"]["interest_shock_bps"] == 250.0
    assert by_id["rate_hike"]["interest_shock_bps"] == 500.0
    assert by_id["energy_crisis"]["energy_shock_pct"] == 45.0
    assert by_id["stagflation"]["demand_shock_pct"] == -20.0
    assert by_id["bull_rally"]["demand_shock_pct"] == 18.0


def test_domino_map_post_endpoint_http_200_and_validation(client):
    # 1. Custom stagflation payload
    res = client.post(
        "/api/terminal/domino-map",
        json={
            "fx_shock_pct": 25.0,
            "interest_shock_bps": 400.0,
            "energy_shock_pct": 25.0,
            "demand_shock_pct": -20.0,
            "scenario_name": "Stagflasyon Fırtınası",
        },
    )
    assert res.status_code == 200
    body = res.json()
    _assert_no_nan_or_inf(body)
    assert body["scenario_name"] == "Stagflasyon Fırtınası"
    assert len(body["stocks"]) == 100
    assert len(body["contagion_links"]) > 0
    assert "summary" in body and "sectors" in body

    # 2. Preset ID invocation
    preset_res = client.post("/api/terminal/domino-map", json={"preset_id": "bull_rally"})
    assert preset_res.status_code == 200
    preset_body = preset_res.json()
    assert preset_body["summary"]["index_impact_pct"] > 0
    assert len(preset_body["stocks"]) == 100

    # 3. Zero-shock empty JSON body
    zero_res = client.post("/api/terminal/domino-map", json={})
    assert zero_res.status_code == 200
    assert zero_res.json()["summary"]["index_impact_pct"] == 0.0

    # 4. Out-of-bounds shock rejected with HTTP 422
    bad_range = client.post("/api/terminal/domino-map", json={"fx_shock_pct": 999.0})
    assert bad_range.status_code == 422

    # 5. Unknown preset_id rejected with HTTP 400
    bad_preset = client.post("/api/terminal/domino-map", json={"preset_id": "nonexistent_crisis"})
    assert bad_preset.status_code == 400
