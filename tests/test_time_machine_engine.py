"""
Unit & API tests for QuantFlux BIST Zaman Makinesi (Time Machine) Backtest Engine
(`backend/time_machine_engine.py` and `/api/terminal/time-machine*` endpoints).
"""

import math
from typing import Any
from unittest.mock import patch

import pytest

from backend.time_machine_engine import (
    TIME_MACHINE_PRESETS,
    TIME_MACHINE_PRESETS_BY_ID,
    TimeMachineError,
    run_time_machine_backtest,
)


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


def test_time_machine_presets_endpoint(client):
    resp = client.get("/api/terminal/time-machine/presets")
    assert resp.status_code == 200
    data = resp.json()
    _assert_no_nan_or_inf(data)

    assert data["count"] == 4
    presets = data["presets"]
    assert len(presets) == 4
    ids = {p["id"] for p in presets}
    assert ids == {"aviation_duo", "bluechip_mix", "balanced_five", "single_leader"}

    for preset in presets:
        assert preset["name"]
        assert 1 <= len(preset["allocations"]) <= 5
        total_w = sum(a["weight_pct"] for a in preset["allocations"])
        assert abs(total_w - 100.0) < 1e-6


def test_time_machine_aviation_duo_endpoint_basic(client):
    payload = {
        "allocations": [
            {"ticker": "THYAO", "weight_pct": 50},
            {"ticker": "PGSUS", "weight_pct": 50},
        ],
        "initial_capital": 100000.0,
        "lookback_days": 252,
        "rebalance": "none",
    }
    resp = client.post("/api/terminal/time-machine", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    _assert_no_nan_or_inf(data)

    assert data["benchmark"] == "XU100"
    assert data["initial_capital"] == 100000.0
    assert data["lookback_days"] == 252
    assert data["actual_trading_days"] == 252
    assert data["rebalance"] == "none"
    assert data["rebalance_count"] == 0
    assert data["weights_normalized"] is False
    assert data["data_source"] == "sqlite_price_bars"

    timeline = data["timeline"]
    assert len(timeline) == 252
    assert timeline[0]["portfolio_value"] == 100000.0
    assert timeline[0]["benchmark_value"] == 100000.0
    assert timeline[0]["portfolio_return_pct"] == 0.0
    assert timeline[0]["benchmark_return_pct"] == 0.0
    assert timeline[0]["alpha_pct"] == 0.0
    assert timeline[0]["drawdown_pct"] == 0.0
    assert timeline[0]["daily_return_pct"] == 0.0

    required_timeline_keys = {
        "date",
        "portfolio_value",
        "benchmark_value",
        "portfolio_return_pct",
        "benchmark_return_pct",
        "alpha_pct",
        "drawdown_pct",
        "daily_return_pct",
    }
    for point in timeline:
        assert required_timeline_keys.issubset(point.keys())
        assert point["portfolio_value"] > 0.0
        assert point["benchmark_value"] > 0.0
        assert point["drawdown_pct"] <= 0.0

    metrics = data["metrics"]
    required_metric_keys = {
        "final_value",
        "benchmark_final_value",
        "net_profit_tl",
        "total_return_pct",
        "benchmark_return_pct",
        "alpha_pct",
        "beat_benchmark",
        "annualized_return_pct",
        "annualized_volatility_pct",
        "sharpe_ratio",
        "sortino_ratio",
        "max_drawdown_pct",
        "max_drawdown_date",
        "peak_value",
        "peak_date",
        "win_rate_pct",
        "best_day",
        "worst_day",
        "beta_vs_xu100",
    }
    assert required_metric_keys.issubset(metrics.keys())
    assert metrics["final_value"] == timeline[-1]["portfolio_value"]
    assert metrics["benchmark_final_value"] == timeline[-1]["benchmark_value"]
    assert abs(metrics["net_profit_tl"] - (metrics["final_value"] - 100000.0)) < 0.05
    assert isinstance(metrics["beat_benchmark"], bool)
    assert metrics["beat_benchmark"] is (metrics["final_value"] > metrics["benchmark_final_value"])
    assert metrics["max_drawdown_pct"] <= 0.0
    assert 0.0 <= metrics["win_rate_pct"] <= 100.0
    assert metrics["peak_value"] >= metrics["final_value"]
    assert metrics["best_day"]["return_pct"] >= metrics["worst_day"]["return_pct"]

    # Asset contributions
    contribs = data["asset_contributions"]
    assert len(contribs) == 2
    assert [c["ticker"] for c in contribs] == ["THYAO", "PGSUS"]
    for c in contribs:
        assert c["initial_weight_pct"] == 50.0
        assert c["start_price"] > 0.0
        assert c["end_price"] > 0.0
    contrib_tl_sum = sum(c["profit_contribution_tl"] for c in contribs)
    assert abs(contrib_tl_sum - metrics["net_profit_tl"]) < 0.1
    contrib_ret_sum = sum(c["return_contribution_pct"] for c in contribs)
    assert abs(contrib_ret_sum - metrics["total_return_pct"]) < 0.1

    # Historical event markers (earnings + shock + rally + peak + max_dd)
    events = data["events"]
    event_types = {e["type"] for e in events}
    assert {"earnings", "shock", "rally", "peak", "max_dd"}.issubset(event_types)
    timeline_dates = {pt["date"] for pt in timeline}
    for ev in events:
        assert ev["date"] in timeline_dates
        assert ev["label"]
        assert ev["description"]
    earnings_events = [e for e in events if e["type"] == "earnings"]
    assert len(earnings_events) >= 1
    assert all(e["ticker"] in {"THYAO", "PGSUS"} for e in earnings_events)


def test_weight_normalization_and_duplicate_merging(client):
    # Sum != 100 (30 + 10 = 40 -> 75% / 25%)
    resp = client.post(
        "/api/terminal/time-machine",
        json={
            "allocations": [
                {"ticker": "THYAO", "weight_pct": 30},
                {"ticker": "PGSUS", "weight_pct": 10},
            ],
            "initial_capital": 50000.0,
            "lookback_days": 126,
            "rebalance": "none",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    _assert_no_nan_or_inf(data)

    assert data["weights_normalized"] is True
    assert data["timeline"][0]["portfolio_value"] == 50000.0
    assert len(data["timeline"]) == 126
    weights = {a["ticker"]: a["weight_pct"] for a in data["allocations"]}
    assert weights == {"THYAO": 75.0, "PGSUS": 25.0}
    assert abs(sum(weights.values()) - 100.0) < 1e-6

    # 3 equal arbitrary weights (1, 1, 1 -> 33.33, 33.33, 33.34 summing strictly to 100.0)
    resp3 = client.post(
        "/api/terminal/time-machine",
        json={
            "allocations": [
                {"ticker": "THYAO", "weight_pct": 1},
                {"ticker": "KCHOL", "weight_pct": 1},
                {"ticker": "AGHOL", "weight_pct": 1},
            ],
            "initial_capital": 100000.0,
            "lookback_days": 126,
        },
    )
    assert resp3.status_code == 200
    d3 = resp3.json()
    _assert_no_nan_or_inf(d3)
    assert d3["weights_normalized"] is True
    assert round(sum(a["weight_pct"] for a in d3["allocations"]), 2) == 100.0
    assert d3["timeline"][0]["portfolio_value"] == 100000.0


def test_monthly_rebalance_vs_buy_and_hold(client):
    allocs = [
        {"ticker": "THYAO", "weight_pct": 40},
        {"ticker": "KCHOL", "weight_pct": 35},
        {"ticker": "PGSUS", "weight_pct": 25},
    ]
    resp_none = client.post(
        "/api/terminal/time-machine",
        json={
            "allocations": allocs,
            "initial_capital": 100000.0,
            "lookback_days": 252,
            "rebalance": "none",
        },
    )
    resp_monthly = client.post(
        "/api/terminal/time-machine",
        json={
            "allocations": allocs,
            "initial_capital": 100000.0,
            "lookback_days": 252,
            "rebalance": "monthly",
        },
    )
    assert resp_none.status_code == 200
    assert resp_monthly.status_code == 200

    d_none = resp_none.json()
    d_monthly = resp_monthly.json()
    _assert_no_nan_or_inf(d_none)
    _assert_no_nan_or_inf(d_monthly)

    assert d_none["rebalance"] == "none"
    assert d_none["rebalance_count"] == 0
    assert d_monthly["rebalance"] == "monthly"
    assert d_monthly["rebalance_count"] >= 6

    # Both start at exact initial capital and have finite metrics
    assert d_none["timeline"][0]["portfolio_value"] == 100000.0
    assert d_monthly["timeline"][0]["portfolio_value"] == 100000.0
    assert d_none["metrics"]["max_drawdown_pct"] <= 0.0
    assert d_monthly["metrics"]["max_drawdown_pct"] <= 0.0
    assert 0.0 <= d_monthly["metrics"]["win_rate_pct"] <= 100.0

    # P&L attribution telescopes exactly to net_profit_tl even with monthly rebalancing
    monthly_pnl_sum = sum(c["profit_contribution_tl"] for c in d_monthly["asset_contributions"])
    assert abs(monthly_pnl_sum - d_monthly["metrics"]["net_profit_tl"]) < 0.1
    monthly_ret_sum = sum(c["return_contribution_pct"] for c in d_monthly["asset_contributions"])
    assert abs(monthly_ret_sum - d_monthly["metrics"]["total_return_pct"]) < 0.1


def test_all_presets_and_504_full_history_window(client):
    for preset in TIME_MACHINE_PRESETS:
        resp = client.post(
            "/api/terminal/time-machine",
            json={
                "allocations": preset["allocations"],
                "initial_capital": preset["default_initial_capital"],
                "lookback_days": 504,
                "rebalance": preset["default_rebalance"],
            },
        )
        assert resp.status_code == 200, f"Preset {preset['id']} failed: {resp.text}"
        data = resp.json()
        _assert_no_nan_or_inf(data)
        assert data["timeline"][0]["portfolio_value"] == 100000.0
        assert data["actual_trading_days"] >= 252
        assert data["metrics"]["max_drawdown_pct"] <= 0.0
        assert 0.0 <= data["metrics"]["win_rate_pct"] <= 100.0
        assert len(data["asset_contributions"]) == len(preset["allocations"])


def test_missing_bist100_ticker_attempts_live_sync_and_refuses_synthetic(client):
    """
    When a valid BIST-100 ticker (e.g. ASELS) has < 30 price bars in SQLite,
    Time Machine attempts `sync_bist_ticker_full()` and returns HTTP 400 if live
    data cannot be retrieved — NEVER fabricating synthetic prices.
    """
    with patch(
        "backend.pipeline.sync_bist_ticker_full",
        return_value={"success": False, "ticker": "ASELS", "error": "offline_test_stub"},
    ) as mock_sync:
        resp = client.post(
            "/api/terminal/time-machine",
            json={
                "allocations": [
                    {"ticker": "THYAO", "weight_pct": 50},
                    {"ticker": "ASELS", "weight_pct": 50},
                ],
                "initial_capital": 100000.0,
                "lookback_days": 252,
            },
        )
        assert mock_sync.call_count == 1
        assert resp.status_code == 400
        detail = resp.json()["detail"]
        assert "ASELS" in detail
        assert "sentetik" in detail.lower()


@pytest.mark.parametrize(
    "bad_payload,expected_statuses",
    [
        # Empty portfolio
        ({"allocations": [], "initial_capital": 100000.0}, {400, 422}),
        # More than 5 tickers
        (
            {
                "allocations": [
                    {"ticker": "THYAO", "weight_pct": 20},
                    {"ticker": "PGSUS", "weight_pct": 20},
                    {"ticker": "KCHOL", "weight_pct": 20},
                    {"ticker": "AGHOL", "weight_pct": 20},
                    {"ticker": "BERA", "weight_pct": 10},
                    {"ticker": "ASELS", "weight_pct": 10},
                ]
            },
            {400, 422},
        ),
        # Invalid ticker characters
        ({"allocations": [{"ticker": "BAD$!", "weight_pct": 100}]}, {400, 422}),
        # Non-existent ticker (not in DB and not in BIST-100)
        ({"allocations": [{"ticker": "FAKE99", "weight_pct": 100}]}, {400, 422}),
        # Benchmark index selected as portfolio stock
        ({"allocations": [{"ticker": "XU100", "weight_pct": 100}]}, {400, 422}),
        # Zero / negative weight
        ({"allocations": [{"ticker": "THYAO", "weight_pct": 0}]}, {400, 422}),
        ({"allocations": [{"ticker": "THYAO", "weight_pct": -25}]}, {400, 422}),
        # Invalid lookback_days
        (
            {"allocations": [{"ticker": "THYAO", "weight_pct": 100}], "lookback_days": 999},
            {400, 422},
        ),
        # Invalid rebalance mode
        (
            {"allocations": [{"ticker": "THYAO", "weight_pct": 100}], "rebalance": "weekly"},
            {400, 422},
        ),
        # Capital out of bounds
        (
            {"allocations": [{"ticker": "THYAO", "weight_pct": 100}], "initial_capital": 500.0},
            {400, 422},
        ),
        (
            {
                "allocations": [{"ticker": "THYAO", "weight_pct": 100}],
                "initial_capital": 500000000.0,
            },
            {400, 422},
        ),
    ],
)
def test_time_machine_invalid_inputs_return_400_or_422(client, bad_payload, expected_statuses):
    resp = client.post("/api/terminal/time-machine", json=bad_payload)
    assert resp.status_code in expected_statuses, (
        f"Expected {expected_statuses}, got {resp.status_code} for {bad_payload}: {resp.text}"
    )


def test_engine_direct_validation_raises_time_machine_error(db_session):
    with pytest.raises(TimeMachineError):
        run_time_machine_backtest(allocations=[], db=db_session)

    with pytest.raises(TimeMachineError):
        run_time_machine_backtest(
            allocations=[{"ticker": "NONEXIST", "weight_pct": 100}],
            db=db_session,
        )

    assert "aviation_duo" in TIME_MACHINE_PRESETS_BY_ID
