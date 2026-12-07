"""
Unit & API tests for QuantFlux Multi-Agent Investment Boardroom Engine
(`backend/boardroom_engine.py` and `POST /api/terminal/boardroom/{ticker}`).
"""

import io
import json
import math
import urllib.error
import urllib.request
from typing import Any

import pytest

from backend.routers import copilot as copilot_mod

VALID_VERDICT_MAP = {
    "STRONG_POSITIVE": "YÜKSEK POZİTİF KANAAT",
    "BALANCED": "DENGELİ & SEÇİCİ KANAAT",
    "DEFENSIVE": "DEFANSİF & YÜKSEK RİSK",
}


def _assert_no_nan_or_inf(obj: Any, path: str = "root") -> None:
    if isinstance(obj, float):
        assert math.isfinite(obj), f"Non-finite float at {path}: {obj}"
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _assert_no_nan_or_inf(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_no_nan_or_inf(item, f"{path}[{idx}]")


class _FakeHTTPResponse:
    def __init__(self, payload: bytes):
        self._buf = io.BytesIO(payload)

    def read(self) -> bytes:
        return self._buf.read()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


@pytest.mark.parametrize("ticker", ["THYAO", "PGSUS"])
def test_boardroom_thyao_and_pgsus_full_debate_and_verified_evalops(
    client, monkeypatch, ticker
):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    res = client.post(f"/api/terminal/boardroom/{ticker}")
    assert res.status_code == 200
    data = res.json()
    _assert_no_nan_or_inf(data)

    # Top-level contract fields
    required_top_keys = {
        "ticker",
        "company_name",
        "sector",
        "data_source_label",
        "latest_period",
        "latest_price",
        "engine_mode",
        "custom_question",
        "applied_shock",
        "agents",
        "transcript",
        "consensus",
        "evalops",
    }
    assert required_top_keys.issubset(data.keys())
    assert data["ticker"] == ticker
    assert data["engine_mode"] == "deterministic_boardroom"
    assert data["latest_price"] is not None and data["latest_price"] > 0

    # 3 expert agents
    agents = data["agents"]
    assert len(agents) == 3
    assert [a["id"] for a in agents] == ["bull_analyst", "bear_risk", "chief_strategist"]

    # 5 structured debate turns across 3 rounds
    transcript = data["transcript"]
    assert len(transcript) == 5
    assert [t["turn"] for t in transcript] == [1, 2, 3, 4, 5]
    assert [t["round"] for t in transcript] == [1, 1, 2, 2, 3]
    assert [t["agent_id"] for t in transcript] == [
        "bull_analyst",
        "bear_risk",
        "bull_analyst",
        "bear_risk",
        "chief_strategist",
    ]
    for turn in transcript:
        assert isinstance(turn["headline"], str) and len(turn["headline"]) >= 5
        assert isinstance(turn["message"], str) and len(turn["message"]) >= 60
        assert isinstance(turn["evidence_badges"], list) and len(turn["evidence_badges"]) == 3
        for badge in turn["evidence_badges"]:
            assert {"label", "value", "tone"}.issubset(badge.keys())

    # Consensus score & academic verdict
    consensus = data["consensus"]
    required_consensus_keys = {
        "score",
        "bull_score",
        "bear_risk_score",
        "verdict_code",
        "verdict_label",
        "key_catalysts",
        "key_risks",
        "watch_triggers",
    }
    assert required_consensus_keys.issubset(consensus.keys())
    assert 0.0 <= consensus["score"] <= 100.0
    assert 0.0 <= consensus["bull_score"] <= 100.0
    assert 0.0 <= consensus["bear_risk_score"] <= 100.0
    assert VALID_VERDICT_MAP[consensus["verdict_code"]] == consensus["verdict_label"]
    if consensus["score"] >= 65:
        assert consensus["verdict_code"] == "STRONG_POSITIVE"
    elif consensus["score"] >= 42:
        assert consensus["verdict_code"] == "BALANCED"
    else:
        assert consensus["verdict_code"] == "DEFENSIVE"
    assert len(consensus["key_catalysts"]) >= 1
    assert len(consensus["key_risks"]) >= 1
    assert len(consensus["watch_triggers"]) >= 3

    # EvalOps 100% VERIFIED audit
    evalops = data["evalops"]
    required_evalops_keys = {
        "faithfulness_score_pct",
        "faithfulness_check",
        "audit_summary",
        "checked_numbers",
        "unverified_numbers",
        "verified_claims",
        "latency_ms",
    }
    assert required_evalops_keys.issubset(evalops.keys())
    assert evalops["faithfulness_score_pct"] == 100
    assert evalops["faithfulness_check"] == "VERIFIED"
    assert evalops["unverified_numbers"] == []
    assert evalops["checked_numbers"] > 0
    assert len(evalops["verified_claims"]) > 0
    assert isinstance(evalops["latency_ms"], int) and evalops["latency_ms"] >= 1


@pytest.mark.parametrize("ticker", ["THYAO", "PGSUS"])
def test_boardroom_custom_macro_shock_increases_bear_risk_and_lowers_consensus(
    client, monkeypatch, ticker
):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    base_res = client.post(
        f"/api/terminal/boardroom/{ticker}",
        json={"use_llm": False},
    )
    assert base_res.status_code == 200
    base = base_res.json()

    shock_res = client.post(
        f"/api/terminal/boardroom/{ticker}",
        json={
            "fx_shock_pct": 40,
            "demand_shock_pct": -20,
            "custom_question": "Kur %40 artar ve talep %20 daralırsa kurul kararı ne olur?",
            "use_llm": False,
        },
    )
    assert shock_res.status_code == 200
    shocked = shock_res.json()
    _assert_no_nan_or_inf(shocked)

    assert shocked["applied_shock"]["is_custom"] is True
    assert shocked["applied_shock"]["fx_shock_pct"] == 40.0
    assert shocked["applied_shock"]["demand_shock_pct"] == -20.0
    assert shocked["applied_shock"]["stress_summary"] is not None

    # Under severe FX + demand contraction shock, risk must rise and consensus must fall
    assert shocked["consensus"]["bear_risk_score"] > base["consensus"]["bear_risk_score"]
    assert shocked["consensus"]["score"] < base["consensus"]["score"]

    # EvalOps must remain 100% VERIFIED even with custom shock numbers
    assert shocked["evalops"]["faithfulness_score_pct"] == 100
    assert shocked["evalops"]["faithfulness_check"] == "VERIFIED"
    assert shocked["evalops"]["unverified_numbers"] == []


def test_boardroom_custom_question_parses_shock_and_remains_verified(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    res = client.post(
        "/api/terminal/boardroom/THYAO",
        json={"custom_question": "Dolar %30 artarsa kurul kararı ne olur?", "use_llm": False},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["custom_question"] == "Dolar %30 artarsa kurul kararı ne olur?"
    assert data["applied_shock"]["is_custom"] is True
    assert data["applied_shock"]["fx_shock_pct"] == 30.0
    assert data["evalops"]["faithfulness_score_pct"] == 100
    assert data["evalops"]["faithfulness_check"] == "VERIFIED"


def test_boardroom_falls_back_silently_on_malformed_llm_json(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-gemini-key")
    copilot_mod.clear_copilot_context_cache()

    bad_gemini_payload = json.dumps(
        {
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": "{not valid json at all <<<"}]
                    }
                }
            ]
        }
    ).encode("utf-8")

    def _fake_urlopen(req, timeout=18):
        return _FakeHTTPResponse(bad_gemini_payload)

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)

    res = client.post(
        "/api/terminal/boardroom/THYAO",
        json={"use_llm": True},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["engine_mode"] == "deterministic_boardroom"
    assert len(data["transcript"]) == 5
    assert data["evalops"]["faithfulness_score_pct"] == 100
    assert data["evalops"]["faithfulness_check"] == "VERIFIED"


def test_boardroom_falls_back_silently_on_llm_network_error(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-gemini-key")
    copilot_mod.clear_copilot_context_cache()

    def _failing_urlopen(req, timeout=18):
        raise urllib.error.URLError("simulated network timeout / quota outage")

    monkeypatch.setattr(urllib.request, "urlopen", _failing_urlopen)

    res = client.post(
        "/api/terminal/boardroom/PGSUS",
        json={"use_llm": True},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["engine_mode"] == "deterministic_boardroom"
    assert len(data["transcript"]) == 5
    assert data["evalops"]["faithfulness_score_pct"] == 100
    assert data["evalops"]["faithfulness_check"] == "VERIFIED"


def test_boardroom_uses_gemini_mode_when_valid_json_returned(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-gemini-key")
    copilot_mod.clear_copilot_context_cache()

    valid_turns = {
        "turns": [
            {
                "turn": 1,
                "headline": "THYAO Değerleme Fırsatı",
                "message": "THYAO için mevcut bilanço kârlılığı ve çarpan yapısı uzun vadeli değer tezi sunmaktadır.",
            },
            {
                "turn": 2,
                "headline": "THYAO Risk & Kuyruk Uyarısı",
                "message": "Kuyruk riski, volatilite ve makro stres altında net kâr duyarlılığı dikkatle izlenmelidir.",
            },
            {
                "turn": 3,
                "headline": "Çarpan İskontosu Yanıtı",
                "message": "Mevcut piyasa çarpanları makro risklerin önemli bir kısmını halihazırda fiyatlamaktadır.",
            },
            {
                "turn": 4,
                "headline": "Stres & Likidite İtirazı",
                "message": "Yüksek stres senaryolarında likidite ve volatilite artışı pozisyon disiplinini zorunlu kılar.",
            },
            {
                "turn": 5,
                "headline": "Baş Stratejist & EvalOps Kararı",
                "message": "İki tarafın argümanları dengelenmiş ve EvalOps hakemliğinde kurumsal karar destek kanaati oluşturulmuştur.",
            },
        ]
    }
    wrapped = json.dumps(
        {
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": json.dumps(valid_turns, ensure_ascii=False)}]
                    }
                }
            ]
        }
    ).encode("utf-8")

    def _ok_urlopen(req, timeout=18):
        return _FakeHTTPResponse(wrapped)

    monkeypatch.setattr(urllib.request, "urlopen", _ok_urlopen)

    res = client.post("/api/terminal/boardroom/THYAO", json={"use_llm": True})
    assert res.status_code == 200
    data = res.json()
    assert data["engine_mode"] == "llm_gemini"
    assert len(data["transcript"]) == 5
    assert data["transcript"][0]["headline"] == "THYAO Değerleme Fırsatı"
    assert data["evalops"]["faithfulness_check"] == "VERIFIED"


@pytest.mark.parametrize(
    "bad_ticker",
    ["AB", "TOOLONGTICKER99", "THY$1", "THY-AO", "12", "THY_AO"],
)
def test_boardroom_rejects_invalid_ticker_with_400_or_422(client, bad_ticker):
    res = client.post(f"/api/terminal/boardroom/{bad_ticker}")
    assert res.status_code in (400, 422)
