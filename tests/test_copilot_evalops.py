"""
Unit & Integration tests for QuantFlux AI Copilot Layer 3:
Advanced EvalOps Audit Engine (`extract_grounded_number_index`, `audit_copilot_response`,
`apply_hallucination_shield`, `build_eval_meta`) and backward-compatible API integration.
"""

import io
import json

from backend.copilot import (
    HALLUCINATION_SHIELD_PREFIX,
    apply_hallucination_shield,
    audit_copilot_response,
    extract_grounded_number_index,
    run_bist100_screener_tool,
    run_custom_stress_tool,
)
from backend.routers import copilot as copilot_mod


def _sample_thyao_context():
    return {
        "ticker": "THYAO",
        "company_name": "Türk Hava Yolları A.O.",
        "sector": "Havacılık",
        "latest_period": "2026/06",
        "price_try": 309.75,
        "statements_count": 4,
        "kpis": {
            "net_income": "₺64.2 Mrd",
            "ebitda": "₺118.5 Mrd",
            "equity": "₺512.0 Mrd",
        },
        "multiples": {
            "fk": 11.39,
            "pddd": 0.84,
            "fd_favok": 5.42,
            "cari_oran": 1.18,
            "roe_pct": 14.75,
        },
        "scoring": {
            "piotroski_score": 7,
            "piotroski_max": 9,
            "altman_z_score": 2.15,
            "altman_zone": "Gri Bölge",
        },
        "risk_var": {
            "available": True,
            "observations": 252,
            "param_var_99_student_t_pct": 5.64,
            "cvar_99_pct": 6.82,
            "max_drawdown_pct": -22.40,
            "annualized_volatility_pct": 34.10,
        },
    }


def test_evalops_perfect_verified_reply_with_source_attribution():
    ctx = _sample_thyao_context()
    reply = (
        "2026 yılı THYAO Kantitatif Özeti:\n"
        "1. Kapanış fiyatı ₺309.75 olup F/K 11.39x, PD/DD 0.84x ve ROE %14.75 seviyesindedir.\n"
        "2. Bilanço 2026/06 döneminde Net Kâr ₺64.2 Mrd, FAVÖK ₺118.5 Mrd, Piotroski 7/9 ve Altman Z'' 2.15.\n"
        "3. Piyasa Riski (252g): %99 Student's t VaR -%5.64, %99 CVaR -%6.82, MaxDD -%22.40."
    )

    audit = audit_copilot_response(reply=reply, contexts=[ctx])
    assert audit["faithfulness_check"] == "VERIFIED"
    assert audit["status"] == "VERIFIED"
    assert audit["faithfulness_score_pct"] == 100
    assert audit["unverified_numbers"] == []
    assert audit["checked_numbers"] >= 10
    assert audit["matched_numbers"] == audit["checked_numbers"]
    assert "%100" in audit["audit_summary"]

    claims = audit["verified_claims"]
    assert 1 <= len(claims) <= 12
    claim_sources = {c["value"]: c["source"] for c in claims}
    assert claim_sources.get("11.39") == "Temel Değerleme (F/K)"
    assert claim_sources.get("0.84") == "Temel Değerleme (PD/DD)"
    assert "Risk & VaR (252g)" in claim_sources.values()
    assert "SQLite Bilanço 2026/06" in claim_sources.values()


def test_evalops_pure_greeting_zero_numbers_is_verified_100():
    ctx = _sample_thyao_context()
    audit = audit_copilot_response(
        reply="Merhaba! Şu an THYAO ekranındasınız; bilanço, risk veya stres testi sorabilirsiniz.",
        contexts=[ctx],
    )
    assert audit["checked_numbers"] == 0
    assert audit["faithfulness_score_pct"] == 100
    assert audit["faithfulness_check"] == "VERIFIED"
    assert audit["unverified_numbers"] == []


def test_evalops_hallucinated_llm_numbers_trigger_warning_and_shield():
    ctx = _sample_thyao_context()
    hallucinated_reply = (
        "THYAO hedef fiyatı ₺987.65 olup F/K çarpanı 77.42x ve PD/DD oranı 19.88x seviyesindedir."
    )
    audit = audit_copilot_response(reply=hallucinated_reply, contexts=[ctx])
    assert audit["faithfulness_check"] == "WARNING"
    assert audit["faithfulness_score_pct"] < 80
    assert 987.65 in audit["unverified_numbers"]
    assert 77.42 in audit["unverified_numbers"]
    assert 19.88 in audit["unverified_numbers"]

    # LLM mode activates hallucination shield footer listing unverified figures
    shielded, triggered = apply_hallucination_shield(
        hallucinated_reply, audit, engine_mode="llm_openai"
    )
    assert triggered is True
    assert HALLUCINATION_SHIELD_PREFIX in shielded
    assert "987.65" in shielded
    assert "77.42" in shielded

    # Re-applying shield is idempotent (no duplicated footer)
    shielded_again, triggered_again = apply_hallucination_shield(
        shielded, audit, engine_mode="llm_openai"
    )
    assert triggered_again is True
    assert shielded_again.count(HALLUCINATION_SHIELD_PREFIX) == 1

    # Deterministic mode does not append LLM shield note
    det_reply, det_triggered = apply_hallucination_shield(
        hallucinated_reply, audit, engine_mode="deterministic_quant"
    )
    assert det_triggered is False
    assert det_reply == hallucinated_reply


def test_evalops_partial_faithfulness_classification():
    ctx = _sample_thyao_context()
    # 5 grounded numbers (309.75, 11.39, 0.84, 14.75, 5.64) + 1 unverified (42.77) => 5/6 = 83% -> PARTIAL
    reply = (
        "THYAO fiyatı ₺309.75, F/K 11.39x, PD/DD 0.84x, ROE %14.75 ve %99 VaR -%5.64 olup "
        "ek tahmin katsayısı 42.77 olarak verilmiştir."
    )
    audit = audit_copilot_response(reply=reply, contexts=[ctx])
    assert audit["faithfulness_check"] == "PARTIAL"
    assert 80 <= audit["faithfulness_score_pct"] < 95
    assert 42.77 in audit["unverified_numbers"]


def test_evalops_verifies_custom_stress_and_screener_tool_results(db_session):
    stress_res = run_custom_stress_tool(
        ticker="THYAO",
        params={"fx_shock_pct": 35.0, "interest_shock_bps": 400, "demand_shock_pct": -15.0},
        db=db_session,
    )
    screener_res = run_bist100_screener_tool(
        params={"sector_filter": "Bankacılık", "bist30_only": True},
        db=db_session,
        limit=4,
    )

    kpis = stress_res["kpis"]
    first_bank = screener_res["rows"][0]
    second_bank = screener_res["rows"][1]

    reply = (
        f"Özel Stres Testi (Kur +%35, Faiz +400 bps, Talep -%15): "
        f"THYAO Baz Net Kâr ₺{kpis['base_net_income_mrd']} Mrd -> "
        f"Stres Sonrası ₺{kpis['stressed_net_income_mrd']} Mrd (Değişim %{kpis['net_income_diff_pct']}), "
        f"Stresli %99 VaR ₺{kpis['stressed_var_99_mrd']} Mrd.\n"
        f"BIST 30 Bankacılık Taraması ({screener_res['summary']['matched_count']} banka): "
        f"{first_bank['ticker']} ₺{first_bank['price']}, {second_bank['ticker']} ₺{second_bank['price']}."
    )

    tool_results = {"custom_stress": stress_res, "screener": screener_res}
    idx = extract_grounded_number_index(contexts=[], tool_results=tool_results)
    sources_in_index = {entry["source_label"] for entry in idx}
    assert "Özel Stres Motoru" in sources_in_index
    assert "BIST-100 Tarayıcı" in sources_in_index

    audit = audit_copilot_response(
        reply=reply,
        contexts=[],
        tool_results=tool_results,
        execution_trace=stress_res["execution_trace"] + screener_res["execution_trace"],
    )
    assert audit["faithfulness_check"] == "VERIFIED"
    assert audit["faithfulness_score_pct"] == 100
    assert audit["unverified_numbers"] == []
    claim_sources = {c["source"] for c in audit["verified_claims"]}
    assert "Özel Stres Motoru" in claim_sources
    assert "BIST-100 Tarayıcı" in claim_sources


def test_copilot_chat_preserves_legacy_eval_meta_and_adds_layer3_fields(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "THYAO Piotroski ve Altman skoru nedir?"},
    )
    assert res.status_code == 200
    body = res.json()
    meta = body["eval_meta"]

    # All 9 legacy contract keys preserved
    for key in (
        "engine_mode",
        "grounded_sources",
        "proxy_warnings",
        "faithfulness_check",
        "checked_numbers",
        "unverified_numbers",
        "context_cached",
        "history_turns_used",
        "latency_ms",
    ):
        assert key in meta

    # All new Layer 3 enriched keys present
    assert meta["faithfulness_check"] == "VERIFIED"
    assert meta["faithfulness_score_pct"] == 100
    assert isinstance(meta["verified_claims"], list) and len(meta["verified_claims"]) >= 1
    assert isinstance(meta["execution_trace"], list) and len(meta["execution_trace"]) >= 2
    assert isinstance(meta["audit_summary"], str) and "%100" in meta["audit_summary"]
    assert meta["intent"] == "scoring"
    assert meta["hallucination_shield_triggered"] is False

    # Verify LLM hallucination shield fires on /api/copilot/chat when OpenAI hallucinates
    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_hallucinating_openai(req, timeout=12):
        resp_body = {
            "choices": [
                {
                    "message": {
                        "content": "THYAO için hedef fiyat ₺8888.88 ve F/K 99.77x öngörülüyor."
                    }
                }
            ]
        }
        return _FakeResp(json.dumps(resp_body).encode("utf-8"))

    monkeypatch.setenv("OPENAI_API_KEY", "fake-openai-key")
    monkeypatch.setattr(copilot_mod.urllib.request, "urlopen", _fake_hallucinating_openai)

    res_llm = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "THYAO hedef fiyat nedir?"},
    )
    assert res_llm.status_code == 200
    body_llm = res_llm.json()
    assert body_llm["eval_meta"]["faithfulness_check"] == "WARNING"
    assert body_llm["eval_meta"]["hallucination_shield_triggered"] is True
    assert HALLUCINATION_SHIELD_PREFIX in body_llm["reply"]
    assert "8888.88" in body_llm["reply"]


def test_evalops_parses_thousand_separated_us_and_tr_numbers():
    """Thousand-grouped numbers like 1,170.14 or 25,855,546.0 or 1.170,14 must not split into false unverified tokens."""
    ctx = {
        "ticker": "THYAO",
        "price_try": 309.75,
        "latest_period": "2026/06",
        "kpis": {"revenue_mrd": 1170.14, "cogs_mrd": 1071.26},
    }
    tool_results = {
        "screener": {
            "matches": [
                {"ticker": "GARAN", "price": 137.10, "daily_volume": 25855546.0},
            ]
        }
    }
    reply = (
        "| Kalem | Değer |\n|---|---|\n"
        "| Satış Hasılatı | 1,170.14 ₺ Mrd |\n"
        "| Maliyet (TR format) | 1.071,26 ₺ Mrd |\n"
        "| GARAN Hacim | 25,855,546.0 |\n"
    )
    audit = audit_copilot_response(reply=reply, contexts=[ctx], tool_results=tool_results)
    assert audit["faithfulness_check"] == "VERIFIED"
    assert audit["faithfulness_score_pct"] == 100
    assert audit["unverified_numbers"] == []
