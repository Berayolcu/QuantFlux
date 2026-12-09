"""
Unit & Integration tests for the EvalOps-powered Grounded AI Copilot:
- Live DB stress-test integration (`db=db`)
- Per-company 60s TTL context caching & cache invalidation
- Multi-turn `history` forwarding (deterministic follow-ups + Gemini/OpenAI LLM payloads)
- EvalOps `verify_response_grounding` faithfulness checks (VERIFIED vs WARNING)
- `eval_meta` schema & graceful fallback when API keys are absent or LLM fails
"""

import io
import json
import urllib.error

from backend.routers import copilot as copilot_mod


def test_copilot_stress_context_uses_live_db(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    csv_bytes = (
        "period,disclosure_date,donen_varliklar,duran_varliklar,toplam_varliklar,"
        "kisa_vadeli_yuk,uzun_vadeli_yuk,ozkaynaklar,net_satislar,favok,net_kar\n"
        "2025/12,2026-03-01,200000000000,300000000000,500000000000,"
        "120000000000,80000000000,300000000000,400000000000,90000000000,48000000000\n"
    ).encode("utf-8")

    up = client.post(
        "/api/financials/upload-csv",
        data={"ticker": "COPIDB"},
        files={"file": ("COPIDB.csv", csv_bytes, "text/csv")},
    )
    assert up.status_code == 200 and up.json()["success"] is True

    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "COPIDB", "message": "COPIDB kur şoku stres testi sonucu nedir?"},
    )
    assert res.status_code == 200
    body = res.json()
    st = body["context"]["stress_test"]
    assert st["available"] is True
    # Must read from DB statements via db=db, NOT static fallback
    assert st["data_source"] == "database_statements"
    assert st["base_net_income_mrd"] == 48.0
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"


def test_copilot_ttl_cache_reuses_context_for_consecutive_questions(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    build_calls = []
    orig_builder = copilot_mod._build_fresh_grounded_context

    def _counting_builder(clean_ticker, db):
        build_calls.append(clean_ticker)
        return orig_builder(clean_ticker, db)

    monkeypatch.setattr(copilot_mod, "_build_fresh_grounded_context", _counting_builder)

    r1 = client.post("/api/copilot/chat", json={"ticker": "THYAO", "message": "THYAO özeti"})
    r2 = client.post("/api/copilot/chat", json={"ticker": "THYAO", "message": "THYAO stres testi?"})
    assert r1.status_code == 200 and r2.status_code == 200
    assert len(build_calls) == 1
    assert r1.json()["eval_meta"]["context_cached"] is False
    assert r2.json()["eval_meta"]["context_cached"] is True

    # Invalidating cache forces fresh rebuild on next request
    copilot_mod.clear_copilot_context_cache("THYAO")
    r3 = client.post("/api/copilot/chat", json={"ticker": "THYAO", "message": "THYAO çarpanlar"})
    assert r3.status_code == 200
    assert len(build_calls) == 2
    assert r3.json()["eval_meta"]["context_cached"] is False


def test_copilot_deterministic_multi_turn_history_followup_and_eval_meta(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    # Turn 1: Scoring question
    t1 = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "THYAO Piotroski ve Altman skoru nedir?"},
    )
    assert t1.status_code == 200
    d1 = t1.json()
    assert d1["mode"] == "deterministic_grounded"
    meta1 = d1["eval_meta"]
    assert meta1["engine_mode"] == "deterministic_quant"
    assert "sqlite_financials" in meta1["grounded_sources"]
    assert "stress_test_engine" in meta1["grounded_sources"]
    assert isinstance(meta1["proxy_warnings"], list) and len(meta1["proxy_warnings"]) >= 1
    assert meta1["faithfulness_check"] == "VERIFIED"
    assert isinstance(meta1["latency_ms"], int) and meta1["latency_ms"] >= 1

    # Turn 2: Ambiguous follow-up relying on history ("Bunu biraz daha aç")
    history = [
        {"role": "user", "content": "THYAO Piotroski ve Altman skoru nedir?"},
        {"role": "assistant", "content": d1["reply"]},
    ]
    t2 = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "Bunu biraz daha aç", "history": history},
    )
    assert t2.status_code == 200
    d2 = t2.json()
    assert "Önceki Konu Devamı" in d2["reply"]
    assert "Piotroski" in d2["reply"] and "Altman" in d2["reply"]
    assert d2["eval_meta"]["history_turns_used"] == 2
    assert d2["eval_meta"]["faithfulness_check"] == "VERIFIED"

    # Turn 3: Pivot to risk side ("Peki risk tarafı?")
    history.extend([
        {"role": "user", "content": "Bunu biraz daha aç"},
        {"role": "assistant", "content": d2["reply"]},
    ])
    t3 = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "Peki risk tarafı?", "history": history},
    )
    assert t3.status_code == 200
    d3 = t3.json()
    assert "Risk" in d3["reply"]
    assert "VaR" in d3["reply"]
    assert d3["eval_meta"]["history_turns_used"] == 4
    assert d3["eval_meta"]["faithfulness_check"] == "VERIFIED"


def test_verify_response_grounding_verified_vs_warning():
    sample_ctx = {
        "ticker": "KCHOL",
        "price_try": 228.0,
        "multiples": {"fk": 6.17, "pddd": 0.45, "roe_pct": 7.26},
        "scoring": {"piotroski_score": 5, "piotroski_max": 7, "altman_z_score": 1.42},
        "stress_test": {"available": True, "stressed_var_99_mrd": 19.5},
    }

    faithful_reply = (
        "KCHOL hisse fiyatı ₺228.00 olup F/K 6.17x, PD/DD 0.45x ve ROE %7.26 seviyesindedir. "
        "Piotroski 5/7, Altman Z'' 1.42 ve stresli %99 VaR ₺19.5 Mrd olarak hesaplanmıştır."
    )
    ok = copilot_mod.verify_response_grounding(faithful_reply, sample_ctx)
    assert ok["status"] == "VERIFIED"
    assert ok["unverified_numbers"] == []

    hallucinated_reply = (
        "KCHOL hedef fiyatı ₺987.65 olup F/K 77.42x seviyesine yükselecektir."
    )
    warn = copilot_mod.verify_response_grounding(hallucinated_reply, sample_ctx)
    assert warn["status"] == "WARNING"
    assert 987.65 in warn["unverified_numbers"]
    assert 77.42 in warn["unverified_numbers"]


def test_copilot_gemini_and_openai_forward_history_and_run_evalops(client, monkeypatch):
    copilot_mod.clear_copilot_context_cache()

    captured_payloads = []

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    # 1. Gemini path with grounded reply + multi-turn history
    def _fake_gemini_urlopen(req, timeout=12):
        captured_payloads.append(json.loads(req.data.decode("utf-8")))
        resp_body = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": "THYAO için doğrulanan Piotroski ve Altman Z'' metrikleri bağlama uygundur."
                            }
                        ]
                    }
                }
            ]
        }
        return _FakeResp(json.dumps(resp_body).encode("utf-8"))

    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(copilot_mod.urllib.request, "urlopen", _fake_gemini_urlopen)

    hist = [
        {"role": "user", "content": "THYAO özet"},
        {"role": "assistant", "content": "THYAO özeti hazır."},
    ]
    res_g = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "Peki risk tarafı?", "history": hist},
    )
    assert res_g.status_code == 200
    body_g = res_g.json()
    assert body_g["eval_meta"]["engine_mode"] == "llm_gemini"
    assert body_g["eval_meta"]["faithfulness_check"] == "VERIFIED"
    # Verify Gemini received multi-turn contents (2 history turns + 1 current user turn = 3)
    assert len(captured_payloads[-1]["contents"]) == 3
    assert captured_payloads[-1]["contents"][0]["role"] == "user"
    assert captured_payloads[-1]["contents"][1]["role"] == "model"
    assert captured_payloads[-1]["contents"][2]["parts"][0]["text"] == "Peki risk tarafı?"

    # 2. OpenAI path with hallucinated number -> EvalOps must flag WARNING
    def _fake_openai_urlopen(req, timeout=12):
        captured_payloads.append(json.loads(req.data.decode("utf-8")))
        resp_body = {
            "choices": [
                {
                    "message": {
                        "content": "KCHOL için uydurma hedef fiyat ₺9999.99 ve F/K 123.45x öngörülüyor."
                    }
                }
            ]
        }
        return _FakeResp(json.dumps(resp_body).encode("utf-8"))

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "fake-openai-key")
    monkeypatch.setattr(copilot_mod.urllib.request, "urlopen", _fake_openai_urlopen)

    res_o = client.post(
        "/api/copilot/chat",
        json={"ticker": "KCHOL", "message": "Hedef nedir?", "history": hist},
    )
    assert res_o.status_code == 200
    body_o = res_o.json()
    assert body_o["eval_meta"]["engine_mode"] == "llm_openai"
    assert body_o["eval_meta"]["faithfulness_check"] == "WARNING"
    assert 9999.99 in body_o["eval_meta"]["unverified_numbers"]
    # Verify OpenAI received system + 2 history turns + 1 current turn = 4 messages
    assert len(captured_payloads[-1]["messages"]) == 4
    assert captured_payloads[-1]["messages"][0]["role"] == "system"

    # 3. Graceful fallback when external LLM call raises URLError
    def _failing_urlopen(req, timeout=12):
        raise urllib.error.URLError("simulated network error")

    monkeypatch.setattr(copilot_mod.urllib.request, "urlopen", _failing_urlopen)
    res_fb = client.post(
        "/api/copilot/chat",
        json={"ticker": "KCHOL", "message": "KCHOL stres testi nedir?"},
    )
    assert res_fb.status_code == 200
    body_fb = res_fb.json()
    assert body_fb["eval_meta"]["engine_mode"] == "deterministic_quant"
    assert body_fb["eval_meta"]["faithfulness_check"] == "VERIFIED"


def test_copilot_dynamic_company_routing_pegasus_from_thyao_screen(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    res = client.post(
        "/api/copilot/chat",
        json={
            "ticker": "THYAO",
            "message": "ben Pegasus hakkında bilgi almak istiyorum",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["resolved_ticker"] == "PGSUS"
    assert body["ticker"] == "PGSUS"
    assert body["compared_tickers"] == []
    assert body["context"]["ticker"] == "PGSUS"
    assert "PGSUS" in body["reply"] or "Pegasus" in body["reply"]
    assert "Pegasus" in body["reply"]
    assert "THYAO" not in body["reply"]
    assert "Türk Hava Yolları" not in body["reply"]
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"


def test_copilot_natural_greeting_without_balance_sheet_dump(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "selam"},
    )
    assert res.status_code == 200
    body = res.json()
    reply = body["reply"]
    assert body["resolved_ticker"] == "THYAO"
    assert "THYAO" in reply
    assert len(reply) < 320
    # Must NOT dump financial statement metrics or ratio tables on a simple greeting
    for forbidden in ("F/K", "PD/DD", "ROE", "Piotroski", "Altman", "FAVÖK", "Veri Kapsamı"):
        assert forbidden not in reply
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"


def test_copilot_two_company_comparison_thyao_and_pegasus(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    res = client.post(
        "/api/copilot/chat",
        json={
            "ticker": "THYAO",
            "message": "THYAO ile Pegasus'u karşılaştır",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["compared_tickers"] == ["THYAO", "PGSUS"]
    assert body["resolved_ticker"] == "THYAO"
    reply = body["reply"]
    assert "THYAO" in reply and "Türk Hava Yolları" in reply
    assert "PGSUS" in reply and "Pegasus" in reply
    assert "comparison_contexts" in body
    assert set(body["comparison_contexts"].keys()) == {"THYAO", "PGSUS"}
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"


def test_env_loader_reads_dotenv_file_into_os_environ(tmp_path, monkeypatch):
    from backend.env_loader import load_project_dotenv

    env_file = tmp_path / ".env"
    env_file.write_text(
        '# Sample env\n'
        'GEMINI_API_KEY="test-gemini-from-dotenv"\n'
        "export OPENAI_API_KEY='test-openai-from-dotenv'\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    loaded = load_project_dotenv(dotenv_path=str(env_file), override=False)
    assert loaded is True
    assert copilot_mod.os.getenv("GEMINI_API_KEY") == "test-gemini-from-dotenv"
    assert copilot_mod.os.getenv("OPENAI_API_KEY") == "test-openai-from-dotenv"


def test_extract_tickers_bist100_aliases_and_turkish_folding():
    from backend.bist100_universe import get_bist100_tickers

    assert copilot_mod.extract_tickers_from_message("Tüpraş ne durumda?") == ["TUPRS"]
    assert copilot_mod.extract_tickers_from_message("Ford Otosan'ın değerleme çarpanları nedir?") == ["FROTO"]
    assert copilot_mod.extract_tickers_from_message("Şişecam bilançosu nasıl?") == ["SISE"]
    assert copilot_mod.extract_tickers_from_message("BIMAS ile MGROS karşılaştır") == ["BIMAS", "MGROS"]
    assert copilot_mod.extract_tickers_from_message("BİM'in kâr marjı nedir?") == ["BIMAS"]
    assert copilot_mod.extract_tickers_from_message("Ülker ve Anadolu Efes analizi") == ["ULKER", "AEFES"]
    assert copilot_mod.extract_tickers_from_message("Aksa Enerji ile Galata Wind kıyasla") == ["AKSEN", "GWIND"]
    assert copilot_mod.extract_tickers_from_message("Gübretaş ve Çimsa nasıl?") == ["GUBRF", "CIMSA"]
    assert copilot_mod.extract_tickers_from_message("Mavi Giyim ile Logo Yazılım") == ["MAVI", "LOGO"]
    assert copilot_mod.extract_tickers_from_message("MAVI ve LOGO incele") == ["MAVI", "LOGO"]

    # Every single one of the 100 BIST-100 tickers must be recognized by ticker symbol
    for ticker in get_bist100_tickers():
        extracted = copilot_mod.extract_tickers_from_message(f"{ticker} analizi nedir?")
        assert ticker in extracted, f"Failed to extract BIST-100 ticker: {ticker}"


def test_extract_tickers_false_positive_protection():
    # "bim" must NOT match inside "ekibim" / "hesabım" / "abim"
    assert copilot_mod.extract_tickers_from_message("ekibim ve hesabım hazır, abim de baktı") == []
    # "şok" (stress shock) must NOT falsely trigger SOKM (Şok Marketler)
    assert copilot_mod.extract_tickers_from_message("kur şoku ve faiz şok etkisi nedir?") == []
    # "tav" must NOT match inside "tavsiye" / "tavan"
    assert copilot_mod.extract_tickers_from_message("yatırım tavsiyesi ve tavan fiyatı") == []
    # "aksa" and "efes" must NOT match inside "akşam" / "nefes"
    assert copilot_mod.extract_tickers_from_message("akşam seansında nefes aldı") == []
    # lowercase "mavi" and "logo" must NOT falsely trigger MAVI / LOGO
    assert copilot_mod.extract_tickers_from_message("mavi grafik ve şirket logosu nasıl görünüyor?") == []
    # "koc" must NOT match inside "kocaman"
    assert copilot_mod.extract_tickers_from_message("kocaman bir bilanço tablosu") == []


def test_copilot_bist100_unseeded_company_attempts_live_sync_and_falls_back_cleanly(client, monkeypatch):
    import backend.pipeline as pipeline_mod

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    sync_attempts = []

    def fake_offline_sync(ticker, db, period="2y"):
        sync_attempts.append(ticker)
        return {"success": False, "ticker": ticker, "error": "çevrimdışı test simülasyonu"}

    monkeypatch.setattr(pipeline_mod, "sync_bist_ticker_full", fake_offline_sync)

    # 1. Single unseeded BIST-100 company via Turkish alias ("Tüpraş ne durumda?")
    res1 = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "Tüpraş ne durumda?"},
    )
    assert res1.status_code == 200
    body1 = res1.json()
    assert "TUPRS" in sync_attempts
    assert body1["resolved_ticker"] == "TUPRS"
    assert body1["context"]["statements_count"] == 0
    assert body1["context"]["company_name"] == "Tüpraş - Türkiye Petrol Rafinerileri A.Ş."
    assert body1["context"]["sector"] == "Petrol / Kimya"
    assert body1["context"]["price_try"] == 172.5
    assert body1["context"]["data_source"] == "bist100_universe_fallback"
    assert "Tüpraş" in body1["reply"]
    assert "Petrol / Kimya" in body1["reply"]
    assert "172.50" in body1["reply"]
    assert "bilanço bulunamadı" in body1["reply"]
    assert body1["eval_meta"]["faithfulness_check"] == "VERIFIED"

    # 2. Two-company unseeded BIST-100 comparison ("BIMAS ile MGROS karşılaştır")
    res2 = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "BIMAS ile MGROS karşılaştır"},
    )
    assert res2.status_code == 200
    body2 = res2.json()
    assert "BIMAS" in sync_attempts and "MGROS" in sync_attempts
    assert body2["compared_tickers"] == ["BIMAS", "MGROS"]
    assert body2["comparison_contexts"]["BIMAS"]["company_name"] == "BİM Birleşik Mağazalar A.Ş."
    assert body2["comparison_contexts"]["MGROS"]["company_name"] == "Migros Ticaret A.Ş."
    assert "BIMAS" in body2["reply"] and "MGROS" in body2["reply"]
    assert "None/" not in body2["reply"]
    assert body2["eval_meta"]["faithfulness_check"] == "VERIFIED"


def test_copilot_agentic_custom_stress_end_to_end(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    res = client.post(
        "/api/copilot/chat",
        json={
            "ticker": "ASELS",
            "message": "Dolar %30 artarsa ve faiz 500 baz puan yükselirse THYAO ne olur?",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["intent"] == "custom_stress"
    assert body["resolved_ticker"] == "THYAO"
    assert "|" in body["reply"]
    assert "Özel Makro Stres" in body["reply"]

    shock_actions = [a for a in body["ui_actions"] if a["type"] == "apply_stress_shock"]
    assert len(shock_actions) == 1
    assert shock_actions[0]["ticker"] == "THYAO"
    assert shock_actions[0]["fx_shock_pct"] == 30.0
    assert shock_actions[0]["interest_shock_bps"] == 500

    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"
    assert body["eval_meta"]["faithfulness_score_pct"] == 100
    assert len(body["execution_trace"]) >= 4
    trace_steps = {s["step"] for s in body["execution_trace"]}
    assert "custom_stress_test" in trace_steps
    assert "evalops_audit" in trace_steps


def test_copilot_agentic_bist30_banking_screener_end_to_end(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    res = client.post(
        "/api/copilot/chat",
        json={
            "ticker": "THYAO",
            "message": "BIST 30 içindeki bankacılık hisselerini listele",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["intent"] == "screener"
    assert "|" in body["reply"]
    for bank in ("GARAN", "AKBNK", "ISCTR", "YKBNK"):
        assert bank in body["reply"]
    assert any(
        a["type"] == "open_markets_filter" and a["sector"] == "Bankacılık"
        for a in body["ui_actions"]
    )
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"
    assert body["eval_meta"]["faithfulness_score_pct"] == 100


def test_copilot_agentic_three_company_comparison_end_to_end(client, monkeypatch):
    import backend.pipeline as pipeline_mod

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    copilot_mod.clear_copilot_context_cache()

    monkeypatch.setattr(
        pipeline_mod,
        "sync_bist_ticker_full",
        lambda ticker, db, period="2y": {"success": False, "ticker": ticker, "error": "offline stub"},
    )

    res = client.post(
        "/api/copilot/chat",
        json={
            "ticker": "THYAO",
            "message": "THYAO, PGSUS ve ASELS karşılaştır",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["intent"] == "compare"
    assert body["compared_tickers"] == ["THYAO", "PGSUS", "ASELS"]
    assert set(body["comparison_contexts"].keys()) == {"THYAO", "PGSUS", "ASELS"}
    assert "|" in body["reply"]
    for sym in ("THYAO", "PGSUS", "ASELS"):
        assert sym in body["reply"]
    assert "None/" not in body["reply"]
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"
    assert body["eval_meta"]["faithfulness_score_pct"] == 100


def test_copilot_status_endpoint_and_no_secret_leakage(client, monkeypatch):
    # 1. Deterministic mode (no API keys)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    r_det = client.get("/api/copilot/status")
    assert r_det.status_code == 200
    d_det = r_det.json()
    assert d_det["engine_mode"] == "deterministic_quant"
    assert d_det["bist100_coverage"] == 100
    assert d_det["llm_configured"] is False
    for tool_name in ("custom_stress", "bist100_screener", "multi_compare", "risk_var", "ui_actions"):
        assert tool_name in d_det["supported_tools"]
    assert isinstance(d_det["cache_size"], int) and d_det["cache_size"] >= 0

    # 2. Gemini mode: must NEVER leak API key or any part of it
    secret_key = "AIzaSySUPERSECRETKEYVALUE987654321"
    monkeypatch.setenv("GEMINI_API_KEY", secret_key)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    r_gem = client.get("/api/copilot/status")
    assert r_gem.status_code == 200
    d_gem = r_gem.json()
    assert d_gem["engine_mode"] == "llm_gemini"
    assert d_gem["active_model"] == "gemini-2.5-flash"
    assert d_gem["fallback_model"] == "gemini-2.0-flash"
    assert d_gem["llm_configured"] is True
    raw_json = json.dumps(d_gem)
    assert secret_key not in raw_json
    assert "SUPERSECRET" not in raw_json
    assert "AIzaSy" not in raw_json


def test_copilot_gemini_25_to_20_fallback_on_primary_error(client, monkeypatch):
    copilot_mod.clear_copilot_context_cache()
    called_urls = []

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_urlopen(req, timeout=12):
        called_urls.append(req.full_url)
        if "gemini-2.5-flash" in req.full_url:
            raise urllib.error.URLError("simulated 2.5 quota error")
        resp_body = {
            "candidates": [
                {"content": {"parts": [{"text": "THYAO bilanço verileri doğrulandı."}]}}
            ]
        }
        return _FakeResp(json.dumps(resp_body).encode("utf-8"))

    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(copilot_mod.urllib.request, "urlopen", _fake_urlopen)

    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "THYAO özeti"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["eval_meta"]["engine_mode"] == "llm_gemini"
    assert any("gemini-2.5-flash" in u for u in called_urls)
    assert any("gemini-2.0-flash" in u for u in called_urls)
    assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"


def test_copilot_gemini_uses_x_goog_api_key_header_and_supports_aq_keys(client, monkeypatch):
    copilot_mod.clear_copilot_context_cache()
    captured_requests = []

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake_aq_key = "AQ.test_dummy_key_value_not_real"

    def _fake_urlopen(req, timeout=20):
        captured_requests.append((req.full_url, dict(req.header_items())))
        if "generativelanguage.googleapis.com" in req.full_url:
            raise urllib.error.HTTPError(
                req.full_url, 400, "Bad Request", hdrs=None, fp=io.BytesIO(b"{}")
            )
        resp_body = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": "internal reasoning", "thought": True},
                            {"text": "THYAO verileri doğrulandı."},
                        ]
                    }
                }
            ]
        }
        return _FakeResp(json.dumps(resp_body).encode("utf-8"))

    monkeypatch.setenv("GEMINI_API_KEY", fake_aq_key)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(copilot_mod.urllib.request, "urlopen", _fake_urlopen)

    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "THYAO özeti"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["mode"] == "gemini_grounded"
    assert body["eval_meta"]["engine_mode"] == "llm_gemini"
    assert body["reply"] == "THYAO verileri doğrulandı."
    assert len(captured_requests) == 2

    # First attempt: official Gemini Developer API with x-goog-api-key header (never ?key= in URL)
    url0, hdrs0 = captured_requests[0]
    assert url0 == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    assert "?key=" not in url0
    assert {k.lower(): v for k, v in hdrs0.items()}.get("x-goog-api-key") == fake_aq_key

    # Second attempt: automatic Vertex AI Express fallback for AQ. keys on 400/401/403
    url1, hdrs1 = captured_requests[1]
    assert url1 == "https://aiplatform.googleapis.com/v1/publishers/google/models/gemini-2.5-flash:generateContent"
    assert "?key=" not in url1
    assert {k.lower(): v for k, v in hdrs1.items()}.get("x-goog-api-key") == fake_aq_key


def test_copilot_pure_greeting_is_neutral_robotic_and_skips_llm(client, monkeypatch):
    copilot_mod.clear_copilot_context_cache()

    def _forbid_llm_call(req, timeout=20):
        raise AssertionError("Pure greetings must not call external LLM endpoints")

    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(copilot_mod.urllib.request, "urlopen", _forbid_llm_call)

    for msg in ("selam", "Selamün aleyküm", "nasılsın", "teşekkürler"):
        res = client.post(
            "/api/copilot/chat",
            json={"ticker": "THYAO", "message": msg},
        )
        assert res.status_code == 200
        body = res.json()
        reply = body["reply"]
        folded = reply.lower()
        assert body["intent"] == "greeting"
        assert "THYAO" in reply
        assert "aleyküm" not in folded
        assert "aleykum" not in folded
        assert "memnuniyet" not in folded
        assert "iyiyim" not in folded
        assert "!" not in reply
        assert body["eval_meta"]["faithfulness_check"] == "VERIFIED"


def test_copilot_sanitizes_religious_greeting_prefix_from_llm_reply(client, monkeypatch):
    copilot_mod.clear_copilot_context_cache()

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_gemini_urlopen(req, timeout=20):
        resp_body = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": "Aleykümselam! THYAO verileri doğrulandı."}
                        ]
                    }
                }
            ]
        }
        return _FakeResp(json.dumps(resp_body).encode("utf-8"))

    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(copilot_mod.urllib.request, "urlopen", _fake_gemini_urlopen)

    res = client.post(
        "/api/copilot/chat",
        json={"ticker": "THYAO", "message": "selam THYAO özeti"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["eval_meta"]["engine_mode"] == "llm_gemini"
    assert body["reply"] == "THYAO verileri doğrulandı."
    assert "Aleykümselam" in copilot_mod.SYSTEM_GUARDRAIL_PROMPT
