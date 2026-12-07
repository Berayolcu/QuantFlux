"""
QuantFlux AI Copilot v2.0 — EvalOps Golden Benchmark Suite (8 End-to-End Scenarios).

Validates the entire Agentic Copilot pipeline (NLU -> Tools -> Markdown/LLM ->
EvalOps Audit & Hallucination Shield -> UI Actions) across 8 realistic Turkish
financial scenarios without touching live `quantflux.db`.
"""

import io
import json

from backend.copilot import HALLUCINATION_SHIELD_PREFIX
from backend.routers import copilot as copilot_mod


def _reset_deterministic(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()


def test_benchmark_01_pure_greeting(client, monkeypatch):
    _reset_deterministic(monkeypatch)
    res = client.post("/api/copilot/chat", json={"ticker": "THYAO", "message": "Merhaba"})
    assert res.status_code == 200
    body = res.json()
    assert body["intent"] == "greeting"
    assert len(body["reply"]) < 320
    assert body["ui_actions"] == []
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"
    assert body["eval_meta"]["faithfulness_score_pct"] == 100


def test_benchmark_02_cross_company_dynamic_routing(client, monkeypatch):
    _reset_deterministic(monkeypatch)
    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "Pegasus bilanço sağlığı nasıl?"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["resolved_ticker"] == "PGSUS"
    assert body["ticker"] == "PGSUS"
    assert body["intent"] == "scoring"
    assert "Piotroski" in body["reply"] and "Altman" in body["reply"]
    assert any(
        a["type"] == "switch_ticker" and a["ticker"] == "PGSUS" and a["auto"] is False
        for a in body["ui_actions"]
    )
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"
    assert body["eval_meta"]["faithfulness_score_pct"] == 100


def test_benchmark_03_custom_multi_macro_stress_shock(client, monkeypatch):
    _reset_deterministic(monkeypatch)
    res = client.post(
        "/api/copilot/chat",
        json={
            "ticker": "ASELS",
            "message": "Dolar %35 artar ve talep %15 düşerse THYAO ne olur?",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["intent"] == "custom_stress"
    assert body["resolved_ticker"] == "THYAO"
    assert "|" in body["reply"]

    stress_tool = body["tool_results"]["custom_stress"]
    assert stress_tool["available"] is True
    assert stress_tool["applied_params"]["fx_shock_pct"] == 35.0
    assert stress_tool["applied_params"]["demand_shock_pct"] == -15.0
    assert stress_tool["kpis"]["stressed_net_income_mrd"] != stress_tool["kpis"]["base_net_income_mrd"]

    shock_acts = [a for a in body["ui_actions"] if a["type"] == "apply_stress_shock"]
    assert len(shock_acts) == 1
    assert shock_acts[0]["ticker"] == "THYAO"
    assert shock_acts[0]["fx_shock_pct"] == 35.0
    assert shock_acts[0]["demand_shock_pct"] == -15.0

    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"
    assert body["eval_meta"]["faithfulness_score_pct"] == 100
    assert any(s["step"] == "custom_stress_test" for s in body["execution_trace"])


def test_benchmark_04_bist30_banking_screener(client, monkeypatch):
    _reset_deterministic(monkeypatch)
    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "BIST 30 içindeki bankacılık hisselerini listele"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["intent"] == "screener"
    assert "|" in body["reply"]
    for bank in ("GARAN", "AKBNK", "ISCTR", "YKBNK"):
        assert bank in body["reply"]
    assert body["tool_results"]["screener"]["summary"]["matched_count"] == 4
    assert any(a["type"] == "open_markets_filter" and a["sector"] == "Bankacılık" for a in body["ui_actions"])
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"
    assert body["eval_meta"]["faithfulness_score_pct"] == 100


def test_benchmark_05_multi_company_comparison(client, monkeypatch):
    _reset_deterministic(monkeypatch)
    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "THYAO ile PGSUS'u karşılaştır"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["intent"] == "compare"
    assert body["compared_tickers"] == ["THYAO", "PGSUS"]
    assert "|" in body["reply"]
    assert "THYAO" in body["reply"] and "PGSUS" in body["reply"]
    assert "Kategori Kazananları" in body["reply"]
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"
    assert body["eval_meta"]["faithfulness_score_pct"] == 100


def test_benchmark_06_terminal_ui_navigation_command(client, monkeypatch):
    _reset_deterministic(monkeypatch)
    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "Risk ve VaR sekmesini aç"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["intent"] == "ui_command"
    nav_actions = [a for a in body["ui_actions"] if a["type"] == "navigate_view"]
    assert len(nav_actions) == 1
    assert nav_actions[0]["view_id"] == "view-risk"
    assert nav_actions[0]["auto"] is True
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"
    assert body["eval_meta"]["faithfulness_score_pct"] == 100


def test_benchmark_07_multi_turn_followup_preserves_context(client, monkeypatch):
    _reset_deterministic(monkeypatch)
    turn1 = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "THYAO Piotroski ve Altman skoru nedir?"},
    )
    assert turn1.status_code == 200
    r1 = turn1.json()

    history = [
        {"role": "user", "content": "THYAO Piotroski ve Altman skoru nedir?"},
        {"role": "assistant", "content": r1["reply"]},
    ]
    turn2 = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "Bunu biraz daha aç", "history": history},
    )
    assert turn2.status_code == 200
    r2 = turn2.json()
    assert r2["intent"] == "follow_up"
    assert "Önceki Konu Devamı" in r2["reply"]
    assert "Piotroski" in r2["reply"] and "Altman" in r2["reply"]
    assert r2["eval_meta"]["history_turns_used"] == 2
    assert r2["eval_meta"]["faithfulness_check"] == "VERIFIED"
    assert r2["eval_meta"]["faithfulness_score_pct"] == 100


def test_benchmark_08_mock_llm_hallucination_injection_triggers_shield(client, monkeypatch):
    copilot_mod.clear_copilot_context_cache()

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _hallucinating_llm(req, timeout=12):
        payload = {
            "choices": [
                {
                    "message": {
                        "content": "THYAO şu anda F/K 999.9x çarpanıyla işlem görmektedir."
                    }
                }
            ]
        }
        return _FakeResp(json.dumps(payload).encode("utf-8"))

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "fake-benchmark-key")
    monkeypatch.setattr(copilot_mod.urllib.request, "urlopen", _hallucinating_llm)

    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "THYAO F/K çarpanı kaç?"},
    )
    assert res.status_code == 200
    body = res.json()
    meta = body["eval_meta"]
    assert meta["engine_mode"] == "llm_openai"
    assert meta["faithfulness_check"] == "WARNING"
    assert meta["faithfulness_score_pct"] < 80
    assert 999.9 in meta["unverified_numbers"]
    assert meta["hallucination_shield_triggered"] is True
    assert HALLUCINATION_SHIELD_PREFIX in body["reply"]
    assert "999.9" in body["reply"]
