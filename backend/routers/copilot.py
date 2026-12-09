"""
QuantFlux EvalOps-Powered Grounded AI Copilot Router (v3.3)
Endpoint: POST /api/copilot/chat
- Collects live verified financial metrics (F/K, PD/DD, ROE, Piotroski F, Altman Z'',
  Event Study CAR/SUE, Time Series Forecast, DB-backed Stress Test) from SQLite and
  active quantitative engines into a strict JSON grounding context.
- Per-company thread-safe in-memory TTL cache (60s) avoids re-running heavy econometric
  engines on consecutive questions for the same ticker.
- True multi-turn conversation memory (`history`, last 8 messages) for BOTH LLM providers
  (Gemini / OpenAI) AND the deterministic analyst fallback engine (follow-up tracking).
- EvalOps Grounding & Faithfulness Layer:
  * Strict anti-hallucination & proxy-disclosure guardrail system prompt.
  * Post-generation numerical faithfulness verifier (`verify_response_grounding`).
  * Structured `eval_meta` telemetry returned on every response.
"""

import copy
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.bist100_universe import BIST_100_UNIVERSE, get_bist100_map
from backend.copilot.evalops import (
    apply_hallucination_shield,
    audit_copilot_response,
    build_eval_meta,
)
from backend.copilot.nlu import analyze_user_intent
from backend.copilot.tools import (
    VIEW_ACTION_LABELS,
    build_ui_actions,
    make_trace_entry,
    run_bist100_screener_tool,
    run_custom_stress_tool,
    run_multi_compare_tool,
)
from backend.database import get_db
from backend.env_loader import load_project_dotenv
from backend.pipeline import normalize_ticker

# Automatically load project-root `.env` (`GEMINI_API_KEY` / `OPENAI_API_KEY`) when module initializes
load_project_dotenv()

router = APIRouter(prefix="/api/copilot", tags=["Grounded AI Copilot"])

CONTEXT_CACHE_TTL_SECONDS = 60.0
MAX_HISTORY_MESSAGES = 8
_CACHE_LOCK = threading.Lock()
# Key: (ticker, db_bind_id) -> (monotonic_timestamp, context_dict)
_CONTEXT_CACHE: Dict[Tuple[str, int], Tuple[float, Dict[str, Any]]] = {}

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
FALLBACK_GEMINI_MODEL = "gemini-2.0-flash"
EXTRA_GEMINI_FALLBACK_MODELS: Tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
)
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
SUPPORTED_COPILOT_TOOLS: List[str] = [
    "custom_stress",
    "bist100_screener",
    "multi_compare",
    "risk_var",
    "ui_actions",
]

SYSTEM_GUARDRAIL_PROMPT = (
    "Sen QuantFlux Kurumsal Kantitatif Araştırma ve Risk Analisti Copilotusun. "
    "Görevin, kullanıcının herhangi bir BIST hissesi, sektör taraması, çoklu karşılaştırma "
    "veya özel makro stres senaryosu hakkındaki sorularını YALNIZCA aşağıda sağlanan "
    "doğrulanmış JSON finansal bağlamı ve Agentic araç çıktılarını kullanarak yanıtlamaktır.\n"
    "KATİ EVALOPS GUARDRAIL KURALLARI:\n"
    "1. Yalnızca sağlanan JSON bağlamındaki ve `tool_results` içindeki doğrulanmış sayıları kullan, asla sayı uydurma veya tahmin yürütme.\n"
    "2. Bağlamda değeri null, None veya 'N/A' olan bir metrik sorulursa bu verinin mevcut olmadığını açıkça belirt.\n"
    "3. Bağlamda proxy (ör. FAVÖK bazlı CFO proxy, EBIT/Özkaynak proxy, varsayılan volatilite proxy) "
    "veya hariç tutulan kriter (ör. eksik hisse adedi / brüt kâr verisi) varsa bunu yanıtında açıkça belirt.\n"
    "4. Yanıtında hangi dönem bilançosunu (`latest_period`), hangi tarihli BIST kapanış fiyatını (`price_try`, `price_date`) "
    "ve hangi veri kaynağını (`data_source_label`) baz aldığını kısaca ve şeffafça belirt.\n"
    "5. Yatırım tavsiyesi (al/sat emri) verme; yalnızca nicel göstergeleri objektif olarak yorumla.\n"
    "6. Çok turlu sohbet geçmişini takip et ve yanıtını profesyonel Türkçe **Markdown** ile yapılandır "
    "(kısa yönetici özeti, düzenli Markdown tabloları `| Metrik | Değer |`, kalın vurgular `**...**`).\n"
    "7. ÜSLUP KURALI (DÜZ / NÖTR / ROBOTİK): Daima düz, nötr, nesnel, duygusuz ve kurumsal terminal/sistem dili kullan. "
    "Ünlem işareti, samimi sohbet kalıpları, nezaket dolgu ifadeleri ('memnuniyet duyarım', 'harika soru', 'iyiyim teşekkürler', 'rica ederim' vb.) "
    "ve dini/kültürel selamlaşma kalıpları ('Aleykümselam', 'Selamün aleyküm', 'Hoş geldiniz' vb.) KESİNLİKLE kullanma.\n"
    "8. Kullanıcı yalnızca kısa selamlama, hal hatır veya teşekkür yazdıysa bilanço/rasyo dökümü yapmadan 1-2 cümlelik düz, nötr ve robotik bir sistem yanıtı ver "
    "(ör. 'Merhaba. QuantFlux AI hazır. Aktif ekran: THYAO. Hisse analizi, karşılaştırma, tarama veya stres testi sorgusu girebilirsiniz.'). "
    "'Selam' ifadesine asla 'Aleykümselam' ile karşılık verme."
)


class CopilotChatRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=16, description="Aktif BIST hisse kodu (örn. ASELS, MGROS, THYAO)")
    message: str = Field(..., min_length=1, max_length=2000, description="Kullanıcı sorusu")
    history: Optional[List[Dict[str, str]]] = Field(default=None, description="Opsiyonel çok turlu sohbet geçmişi (son 6-8 mesaj)")


def clear_copilot_context_cache(ticker: Optional[str] = None) -> None:
    """Clears cached grounding context globally or for a specific ticker."""
    with _CACHE_LOCK:
        if ticker is None:
            _CONTEXT_CACHE.clear()
        else:
            clean = normalize_ticker(ticker)
            keys_to_delete = [k for k in _CONTEXT_CACHE if k[0] == clean]
            for k in keys_to_delete:
                _CONTEXT_CACHE.pop(k, None)


def _fmt_ratio(val: Any, suffix: str = "x") -> str:
    if val is None or val == "" or val == "N/A":
        return "N/A"
    try:
        return f"{float(val):.2f}{suffix}"
    except (TypeError, ValueError):
        return str(val)


def _fmt_pct(val: Any, signed: bool = False) -> str:
    if val is None or val == "" or val == "N/A":
        return "N/A"
    try:
        num = float(val)
        prefix = "+" if (signed and num > 0) else ""
        return f"{prefix}%{num:.2f}"
    except (TypeError, ValueError):
        return str(val)


def _sanitize_history(
    history: Optional[List[Dict[str, str]]],
    max_messages: int = MAX_HISTORY_MESSAGES,
) -> List[Dict[str, str]]:
    """Normalizes and trims conversation history to the last `max_messages` valid turns."""
    if not history or not isinstance(history, list):
        return []
    cleaned: List[Dict[str, str]] = []
    for item in history:
        if not isinstance(item, dict):
            continue
        raw_role = str(item.get("role", "user")).strip().lower()
        role = "assistant" if raw_role in ("assistant", "model", "ai", "system") else "user"
        raw_content = item.get("content") if item.get("content") is not None else item.get("text", "")
        content = str(raw_content or "").strip()
        if not content:
            continue
        cleaned.append({"role": role, "content": content[:1200]})
    return cleaned[-max_messages:]


def _build_fresh_grounded_context(clean_ticker: str, db: Session) -> Dict[str, Any]:
    """
    Gathers real, verified metrics for `clean_ticker` across Overview, Ratios, Piotroski/Altman,
    Event Study CAPM OLS, DB-backed Stress Test, and Time Series Forecasting engines.
    """
    # 1. Terminal overview (Ratios, KPIs, Piotroski, Altman Z'')
    from backend.routers.terminal import get_terminal_overview

    overview = get_terminal_overview(clean_ticker, price=None, db=db)
    multiples = overview.get("multiples", {})
    kpis = overview.get("kpis", {})
    scores = overview.get("scores", {})
    pf = scores.get("piotroski_f", {})
    az = scores.get("altman_z", {})
    pf_assump = pf.get("assumptions", {})
    az_assump = az.get("assumptions", {})

    # 2. Event Study (CAPM OLS on SQLite price_bars)
    es_summary: Dict[str, Any] = {"available": False}
    try:
        from backend.event_study import EventStudyEngine

        es = EventStudyEngine.calculate_event_study(clean_ticker, db=db)
        econ = es.get("econometrics")
        surp = es.get("surprise", {})
        if econ:
            es_summary = {
                "available": True,
                "quarter": es.get("quarter"),
                "disclosure_date": es.get("disclosure_date"),
                "surprise_pct": surp.get("surprise_pct"),
                "sue": surp.get("sue"),
                "event_window": econ.get("event_window"),
                "capm_beta": econ.get("capm_beta"),
                "capm_r2": econ.get("capm_r2"),
                "day0_reaction_pct": econ.get("day0_reaction_pct"),
                "total_car_pct": econ.get("total_car_pct"),
                "t_stat": econ.get("t_stat"),
                "p_value": econ.get("p_value"),
                "signal": econ.get("signal"),
            }
    except Exception:
        pass

    # 3. Canonical Stress Test (Standard Macro Shock: +20% FX, +10% COGS, +250 bps Rate, -5% Demand)
    # Passes db=db so live/uploaded financial statements & price_bars volatility are used!
    stress_summary: Dict[str, Any] = {"available": False}
    try:
        from backend.stress_test import StressTestingEngine

        sim = StressTestingEngine.simulate_stress_scenario(
            ticker=clean_ticker,
            cogs_increase_pct=10.0,
            fx_shock_pct=20.0,
            interest_rate_hike_bps=250.0,
            demand_contraction_pct=5.0,
            db=db,
        )
        sk = sim.get("kpis", {})
        stress_summary = {
            "available": True,
            "data_source": sim.get("data_source"),
            "scenario": "Standart Makro Şok (+%20 Kur, +%10 Maliyet, +250 bps Faiz, -%5 Talep)",
            "base_net_income_mrd": sk.get("base_net_income"),
            "stressed_net_income_mrd": sk.get("stressed_net_income"),
            "net_income_diff_mrd": sk.get("net_income_diff"),
            "net_income_diff_pct": sk.get("net_income_diff_pct"),
            "ebitda_diff_pct": sk.get("ebitda_diff_pct"),
            "tax_shield_mrd": sk.get("tax_shield"),
            "base_current_ratio": sk.get("base_current_ratio"),
            "stressed_current_ratio": sk.get("stressed_current_ratio"),
            "stressed_var_99_mrd": sk.get("stressed_var_99"),
            "stressed_cvar_99_mrd": sk.get("stressed_cvar_99"),
            "daily_volatility_pct": sk.get("daily_volatility_pct"),
            "volatility_source": sk.get("volatility_source"),
            "liquidity_status": sk.get("liquidity_status"),
            "stress_status": sk.get("stress_status"),
        }
    except Exception:
        pass

    # 4. Deterministic Time Series Forecast (30-day)
    ts_summary: Dict[str, Any] = {"available": False}
    try:
        from backend.forecasting import TimeSeriesForecastEngine

        fc = TimeSeriesForecastEngine.forecast(clean_ticker, model_type="lstm", horizon=30, db=db)
        if not fc.get("error"):
            fm = fc.get("metrics", {})
            ts_summary = {
                "available": True,
                "model_label": fc.get("model_label"),
                "horizon_days": fc.get("horizon"),
                "last_price": fc.get("last_price"),
                "target_price": fc.get("target_price"),
                "expected_return_pct": fc.get("expected_return_pct"),
                "band_low": fc.get("band_low"),
                "band_high": fc.get("band_high"),
                "rmse": fm.get("rmse"),
                "r2": fm.get("r2"),
                "adf_stat": fm.get("adf_stat"),
                "annual_volatility_pct": fm.get("annual_volatility_pct"),
            }
    except Exception:
        pass

    # 5. Real Statistical Market Risk & VaR Engine (from SQLite price_bars)
    risk_var_summary: Dict[str, Any] = {"available": False}
    try:
        from backend.risk_engine import RiskVaREngine

        rk = RiskVaREngine.analyze_ticker_risk(clean_ticker, db=db)
        if rk.get("available"):
            rm = rk.get("metrics", {})
            rp = rk.get("parameters", {})
            rd = rk.get("risk_decomposition", {})
            risk_var_summary = {
                "available": True,
                "observations": rk.get("observations"),
                "students_t_df": rp.get("students_t_df"),
                "param_var_95_normal_pct": rm.get("param_var_95_normal_pct"),
                "param_var_99_normal_pct": rm.get("param_var_99_normal_pct"),
                "param_var_95_student_t_pct": rm.get("param_var_95_student_t_pct"),
                "param_var_99_student_t_pct": rm.get("param_var_99_student_t_pct"),
                "hist_var_95_pct": rm.get("hist_var_95_pct"),
                "hist_var_99_pct": rm.get("hist_var_99_pct"),
                "cvar_99_pct": rm.get("cvar_99_pct"),
                "max_drawdown_pct": rm.get("max_drawdown_pct"),
                "annualized_volatility_pct": rm.get("annualized_volatility_pct"),
                "ewma_annualized_volatility_pct": rm.get("ewma_annualized_volatility_pct"),
                "systematic_risk_pct": rd.get("systematic_risk_pct"),
                "idiosyncratic_risk_pct": rd.get("idiosyncratic_risk_pct"),
                "market_beta": rd.get("market_beta"),
            }
    except Exception:
        pass

    return {
        "ticker": clean_ticker,
        "company_name": overview.get("name", clean_ticker),
        "sector": overview.get("sector", "BIST"),
        "price_try": overview.get("price"),
        "price_source": overview.get("price_source"),
        "price_date": overview.get("price_date"),
        "price_bars_count": overview.get("price_bars_count", 0),
        "statements_count": overview.get("statements_count", 0),
        "latest_period": overview.get("latest_period"),
        "latest_disclosure_date": overview.get("latest_disclosure_date"),
        "data_source": overview.get("data_source"),
        "data_source_label": overview.get("data_source_label") or "YEREL DEMO",
        "market_cap_formatted": overview.get("market_cap_formatted"),
        "kpis": {
            "net_income": kpis.get("net_income", {}).get("formatted"),
            "net_income_annualized": kpis.get("net_income", {}).get("annualized_formatted"),
            "net_income_yoy_pct": kpis.get("net_income", {}).get("yoy_change"),
            "equity": kpis.get("equity", {}).get("formatted"),
            "ebitda": kpis.get("ebitda", {}).get("formatted"),
            "ebitda_annualized": kpis.get("ebitda", {}).get("annualized_formatted"),
            "total_assets": kpis.get("total_assets", {}).get("formatted"),
        },
        "multiples": {
            "fk": multiples.get("pe"),
            "pddd": multiples.get("pb"),
            "fd_favok": multiples.get("ev_ebitda"),
            "cari_oran": multiples.get("current_ratio"),
            "net_borc_favok": multiples.get("net_debt_ebitda"),
            "roe_pct": multiples.get("roe"),
            "roa_pct": multiples.get("roa"),
        },
        "scoring": {
            "piotroski_score": pf.get("score"),
            "piotroski_max": pf.get("max_score", 9),
            "piotroski_verdict": pf.get("verdict"),
            "cfo_is_proxy": pf_assump.get("cfo_is_proxy"),
            "dilution_data_available": pf_assump.get("dilution_data_available"),
            "gross_profit_data_available": pf_assump.get("gross_profit_data_available"),
            "altman_z_score": az.get("z_score"),
            "altman_zone": az.get("zone_tr") or az.get("zone"),
            "altman_x2_is_proxy": az_assump.get("x2_is_proxy"),
            "altman_x3_is_proxy": az_assump.get("x3_is_proxy"),
            "altman_x4_zero_debt_cap": az_assump.get("x4_zero_debt_cap_applied"),
        },
        "event_study": es_summary,
        "stress_test": stress_summary,
        "forecast_30d": ts_summary,
        "risk_var": risk_var_summary,
    }


def _collect_grounded_context_cached(
    ticker: str,
    db: Session,
    use_cache: bool = True,
) -> Tuple[Dict[str, Any], bool]:
    """Returns `(context, cache_hit)` using a 60-second per-company in-memory TTL cache."""
    clean_ticker = normalize_ticker(ticker or "THYAO")
    try:
        bind_id = id(db.get_bind())
    except Exception:
        bind_id = 0
    cache_key = (clean_ticker, bind_id)
    now = time.monotonic()

    if use_cache:
        with _CACHE_LOCK:
            cached = _CONTEXT_CACHE.get(cache_key)
            if cached is not None:
                ts, payload = cached
                if (now - ts) < CONTEXT_CACHE_TTL_SECONDS:
                    return copy.deepcopy(payload), True

    fresh = _build_fresh_grounded_context(clean_ticker, db=db)

    if use_cache:
        with _CACHE_LOCK:
            _CONTEXT_CACHE[cache_key] = (now, copy.deepcopy(fresh))

    return fresh, False


def collect_grounded_context(ticker: str, db: Session, use_cache: bool = True) -> Dict[str, Any]:
    """Public helper returning verified JSON grounding context (60s TTL cached by default)."""
    ctx, _ = _collect_grounded_context_cached(ticker, db=db, use_cache=use_cache)
    return ctx


# Canonical alias for live BIST + CSV grounded Copilot context building
build_copilot_context = collect_grounded_context


def _extract_eval_sources_and_warnings(ctx: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """Derives verified data source list and transparent proxy/missing-data warnings."""
    ds = ctx.get("data_source")
    if ds == "bist100_universe_fallback":
        sources = ["bist100_universe_metadata"]
        if ctx.get("price_source") == "company_metadata_live":
            sources.append("company_metadata_live")
        warnings = [
            "Yerel veritabanında bilanço bulunmadığından BIST-100 temel metaverisi ile yanıt verildi"
        ]
        return sources, warnings

    sources = ["sqlite_financials", "valuation_ratios", "piotroski_altman"]
    if ds == "yfinance_bist_live":
        sources.append("yfinance_bist_live")
    elif ds == "user_uploaded_csv":
        sources.append("user_uploaded_csv")
    if ctx.get("price_source") == "sqlite_price_bars":
        sources.append("sqlite_price_bars")
    if ctx.get("event_study", {}).get("available"):
        sources.append("event_study_capm")
    if ctx.get("stress_test", {}).get("available"):
        sources.append("stress_test_engine")
    if ctx.get("forecast_30d", {}).get("available"):
        sources.append("timeseries_forecast")
    if ctx.get("risk_var", {}).get("available"):
        sources.append("risk_var_engine")

    warnings: List[str] = []
    sc = ctx.get("scoring", {})
    st = ctx.get("stress_test", {})

    if sc.get("cfo_is_proxy"):
        warnings.append("Piotroski CFO: FAVÖK proxy (0.95×FAVÖK) kullanıldı")
    if sc.get("dilution_data_available") is False:
        warnings.append("Piotroski crit_7: Hisse adedi verisi eksik (puanlamadan hariç)")
    if sc.get("gross_profit_data_available") is False:
        warnings.append("Piotroski crit_8: Gerçek brüt kâr verisi eksik (puanlamadan hariç)")
    if sc.get("altman_x2_is_proxy"):
        warnings.append("Altman X2: Geçmiş yıl kârı yerine özkaynak proxy kullanıldı")
    if sc.get("altman_x3_is_proxy"):
        warnings.append("Altman X3: Esas faaliyet kârı yerine FAVÖK proxy kullanıldı")
    if st.get("available") and st.get("volatility_source") == "bist_default_proxy":
        warnings.append("Stres Testi VaR: BIST varsayılan volatilite proxy kullanıldı")
    if ctx.get("multiples", {}).get("fk") is None:
        warnings.append("F/K çarpanı zarar/negatif kâr nedeniyle N/A")

    return sources, warnings


_NUM_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])([+-]?\d+(?:[.,]\d+)?)")
_DATE_OR_PERIOD_RE = re.compile(r"\b\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?\b")
_INDEX_LABEL_RE = re.compile(r"\b(?:BIST\s*(?:30|50|100)|XU(?:030|100)|X[1-4])\b", re.IGNORECASE)
_T_NOTATION_RE = re.compile(r"\bt[₀0]\b", re.IGNORECASE)


def _collect_context_numbers(obj: Any, bucket: Set[float]) -> None:
    """Recursively extracts all numeric figures (and formatted string numbers) from context."""
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        val = float(obj)
        bucket.add(val)
        bucket.add(abs(val))
        # Also allow billion/million scale equivalents of large TL values
        if abs(val) >= 1e6:
            bucket.add(val / 1e9)
            bucket.add(abs(val) / 1e9)
            bucket.add(val / 1e6)
            bucket.add(abs(val) / 1e6)
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _collect_context_numbers(v, bucket)
        return
    if isinstance(obj, (list, tuple, set)):
        for item in obj:
            _collect_context_numbers(item, bucket)
        return
    if isinstance(obj, str):
        for m in _NUM_TOKEN_RE.finditer(obj):
            raw = m.group(1).replace(",", ".")
            try:
                num = float(raw)
                bucket.add(num)
                bucket.add(abs(num))
            except ValueError:
                continue


def verify_response_grounding(reply: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """
    EvalOps numerical faithfulness check (delegates to `backend.copilot.evalops.audit_copilot_response`).
    Preserves legacy return keys (`status`, `checked_numbers`, `matched_numbers`, `unverified_numbers`)
    while also returning enriched source provenance (`verified_claims`, `faithfulness_score_pct`, `audit_summary`).
    """
    contexts_list = [context] if isinstance(context, dict) else []
    return audit_copilot_response(reply=reply, contexts=contexts_list)


def _extract_gemini_text(parsed: Dict[str, Any]) -> str:
    """Extracts visible assistant text from a Gemini `generateContent` JSON payload."""
    candidates = parsed.get("candidates") or []
    if not candidates:
        return ""
    parts = candidates[0].get("content", {}).get("parts") or []
    visible_chunks = [
        str(p.get("text", ""))
        for p in parts
        if isinstance(p, dict) and p.get("text") and not p.get("thought")
    ]
    text = "".join(visible_chunks).strip()
    if text:
        return text
    return "".join(
        str(p.get("text", ""))
        for p in parts
        if isinstance(p, dict) and p.get("text")
    ).strip()


def _call_gemini(
    question: str,
    context: Dict[str, Any],
    api_key: str,
    history: Optional[List[Dict[str, str]]] = None,
) -> Optional[str]:
    clean_key = (api_key or "").strip()
    if not clean_key:
        return None

    primary_model = (os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    if primary_model == DEFAULT_GEMINI_MODEL:
        candidate_models = [primary_model, FALLBACK_GEMINI_MODEL, *EXTRA_GEMINI_FALLBACK_MODELS]
    else:
        candidate_models = [primary_model, *EXTRA_GEMINI_FALLBACK_MODELS, FALLBACK_GEMINI_MODEL]
    models_to_try: List[str] = list(dict.fromkeys(m for m in candidate_models if m))

    system_payload = (
        f"{SYSTEM_GUARDRAIL_PROMPT}\n\n"
        f"DOĞRULANMIŞ FİNANSAL BAĞLAM VE ARAÇ ÇIKTILARI (JSON):\n{json.dumps(context, ensure_ascii=False, indent=2)}"
    )

    contents: List[Dict[str, Any]] = []
    for h in _sanitize_history(history):
        g_role = "model" if h["role"] == "assistant" else "user"
        contents.append({"role": g_role, "parts": [{"text": h["content"]}]})
    contents.append({"role": "user", "parts": [{"text": question}]})

    body = {
        "systemInstruction": {"parts": [{"text": system_payload}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1500},
    }
    encoded_body = json.dumps(body).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": clean_key,
    }
    is_aq_key = clean_key.startswith("AQ.")

    for model in models_to_try:
        endpoints = [
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        ]
        if is_aq_key:
            endpoints.append(
                f"https://aiplatform.googleapis.com/v1/publishers/google/models/{model}:generateContent"
            )

        for idx, url in enumerate(endpoints):
            req = urllib.request.Request(
                url,
                data=encoded_body,
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    parsed = json.loads(resp.read().decode("utf-8"))
                text = _extract_gemini_text(parsed)
                if text:
                    return text
            except urllib.error.HTTPError as exc:
                if idx == 0 and len(endpoints) > 1 and exc.code in (400, 401, 403):
                    continue
                break
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
                break
    return None


def _call_openai(
    question: str,
    context: Dict[str, Any],
    api_key: str,
    history: Optional[List[Dict[str, str]]] = None,
) -> Optional[str]:
    model = (os.getenv("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL).strip() or DEFAULT_OPENAI_MODEL
    url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1/chat/completions")
    system_payload = (
        f"{SYSTEM_GUARDRAIL_PROMPT}\n\n"
        f"DOĞRULANMIŞ FİNANSAL BAĞLAM VE ARAÇ ÇIKTILARI (JSON):\n{json.dumps(context, ensure_ascii=False, indent=2)}"
    )

    messages: List[Dict[str, str]] = [{"role": "system", "content": system_payload}]
    for h in _sanitize_history(history):
        messages.append({"role": h["role"], "content": h["content"]})
    messages.append({"role": "user", "content": question})

    body = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 900,
        "messages": messages,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
        choices = parsed.get("choices") or []
        if choices:
            text = choices[0].get("message", {}).get("content", "").strip()
            return text or None
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
        return None
    return None


# ---------------------------------------------------------------------------
# Turkish Company Name / Ticker Extraction & Dynamic Entity Resolution
# ---------------------------------------------------------------------------

def _fold_tr(text: str) -> str:
    """Turkish-aware lowercase & diacritic folding for robust entity matching."""
    s = (text or "").replace("İ", "i").replace("I", "ı").lower().replace("\u0307", "")
    return s.translate(str.maketrans("çğıöşü", "cgiosu"))


# BIST tickers that collide with common Turkish words if lowercase -> match ONLY when UPPERCASE
UPPERCASE_ONLY_BIST_TICKERS: Set[str] = {
    "LOGO", "MAVI", "KENT", "SODA", "ADEL", "DESA", "KOTON", "BIZIM", "PENGD",
    "TUKAS", "TATGD", "BANVT", "ARENA", "LINK", "AVOD", "KAYA", "PNSUT", "PETUN",
}

# Lowercase aliases that collide with common Turkish finance/general words (e.g. "kur şoku", "şirket logosu", "mavi grafik")
_AMBIGUOUS_LOWERCASE_ALIASES: Set[str] = {
    "sok",
    "logo",
    "mavi",
}

_BENCHMARK_SYMBOLS = {"XU100", "XU030", "XU050", "XBANK", "XUSIN"}
_GENERIC_COMPANY_STOPWORDS = {
    "turkiye", "turk", "anadolu", "holding", "bankasi", "bank", "sanayi", "ticaret",
    "yatirim", "elektronik", "enerji", "insaat", "genel", "grup", "grubu", "bist",
    "hava", "demir", "celik", "petrol", "cam", "gida", "otomotiv", "teknoloji",
}
_CORP_SUFFIX_RE = re.compile(
    r"\b(?:t\.?a\.?s\.?|a\.?s\.?|a\.?o\.?|t\.?a\.?o\.?|san\.?|tic\.?|ve|ltd\.?|inc\.?|corp\.?)\b",
    re.IGNORECASE,
)
_EXPLICIT_IS_TICKER_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z0-9]{3,8})\.IS(?![A-Za-z0-9])", re.IGNORECASE)
_TR_LONG_ALIAS_SUFFIX = r"(?:in|un|yi|yu|ya|ye|da|de|ta|te|dan|den|tan|ten|nin|nun|la|le|i|u|a|e)?"

# Supplementary shorthand phrases beyond canonical BIST_100_UNIVERSE aliases
_EXTRA_TURKISH_ALIASES: Dict[str, str] = {
    "turk hava": "THYAO",
    "ag anadolu grubu": "AGHOL",
    "anadolu holding": "AGHOL",
    "eregli demir": "EREGL",
    "tupras rafinerileri": "TUPRS",
    "bim birlesik": "BIMAS",
    "bim magazalar": "BIMAS",
    "turkiye sise ve cam": "SISE",
    "turkiye sise": "SISE",
}

# Additional non-BIST100 liquid BIST tickers safe for case-insensitive word-boundary matching
_EXTRA_KNOWN_BIST_TICKERS: Set[str] = {
    "BFREN", "KONYA", "GOODY", "BRISA", "KORDS", "INDES", "PENTA", "RYSAS",
    "RYGYO", "KLGYO", "HLGYO", "VKGYO", "PRKME", "DEVA", "LKMNH", "AGROT",
    "OBAMS", "PATEK", "LMKDC", "BORLS", "IZMDC", "CEMTS", "PARSN", "JANTS",
    "ASUZU", "BJKAS", "GSRAY", "FENER", "TSPOR",
}


def _clean_folded_alias(raw: str) -> str:
    """Folds Turkish characters and normalizes punctuation/whitespace for alias indexing."""
    folded = _fold_tr(raw or "")
    cleaned = re.sub(r"[^a-z0-9\s]", " ", folded)
    return re.sub(r"\s+", " ", cleaned).strip()


def _build_bist100_entity_tables() -> Tuple[Dict[str, str], Set[str]]:
    """
    Auto-populates the Turkish company alias dictionary and known ticker set directly
    from `BIST_100_UNIVERSE` (all 100 company names, tickers, and `aliases` lists),
    filtering out ambiguous short lowercase words to prevent false-positive matches.
    """
    aliases_map: Dict[str, str] = {}
    known_tickers: Set[str] = set(_EXTRA_KNOWN_BIST_TICKERS)

    for entry in BIST_100_UNIVERSE:
        ticker = normalize_ticker(entry.get("ticker", ""))
        if not ticker or ticker in _BENCHMARK_SYMBOLS:
            continue

        if ticker not in UPPERCASE_ONLY_BIST_TICKERS:
            known_tickers.add(ticker)

        # 1. Index canonical company name (with corporate suffixes stripped)
        folded_name = _fold_tr(entry.get("name", ""))
        stripped_name = _CORP_SUFFIX_RE.sub(" ", folded_name)
        cleaned_name = _clean_folded_alias(stripped_name)
        if (
            len(cleaned_name) >= 4
            and cleaned_name not in _GENERIC_COMPANY_STOPWORDS
            and cleaned_name not in _AMBIGUOUS_LOWERCASE_ALIASES
        ):
            aliases_map.setdefault(cleaned_name, ticker)

        # 2. Index every explicit alias declared in BIST_100_UNIVERSE
        for raw_alias in entry.get("aliases", []):
            folded_alias = _clean_folded_alias(raw_alias)
            if not folded_alias or len(folded_alias) < 3:
                continue
            if folded_alias in _GENERIC_COMPANY_STOPWORDS or folded_alias in _AMBIGUOUS_LOWERCASE_ALIASES:
                continue
            if folded_alias == ticker.lower() and ticker in UPPERCASE_ONLY_BIST_TICKERS:
                continue
            aliases_map[folded_alias] = ticker

    # 3. Merge supplementary shorthand variants without overriding canonical universe entries
    for extra_alias, extra_ticker in _EXTRA_TURKISH_ALIASES.items():
        folded_extra = _clean_folded_alias(extra_alias)
        if folded_extra and folded_extra not in _AMBIGUOUS_LOWERCASE_ALIASES:
            aliases_map.setdefault(folded_extra, extra_ticker)

    return aliases_map, known_tickers


# Auto-populated from BIST_100_UNIVERSE (all 100 companies: names, tickers, and aliases)
TURKISH_COMPANY_ALIASES, KNOWN_BIST_TICKERS = _build_bist100_entity_tables()


def _collect_db_company_aliases(db: Optional[Session]) -> Tuple[Set[str], Dict[str, str]]:
    """Loads known tickers and folded company-name aliases from SQLite `company_metadata` and `financial_statements`."""
    db_tickers: Set[str] = set()
    db_aliases: Dict[str, str] = {}
    if db is None:
        return db_tickers, db_aliases

    try:
        from backend.models import CompanyMetadata, FinancialStatement

        meta_rows = db.query(CompanyMetadata).all()
        for row in meta_rows:
            t = normalize_ticker(row.ticker or "")
            if not t or t in _BENCHMARK_SYMBOLS:
                continue
            db_tickers.add(t)
            folded_name = _fold_tr(row.name or "")
            cleaned_name = _CORP_SUFFIX_RE.sub(" ", folded_name)
            cleaned_name = re.sub(r"[^a-z0-9\s]", " ", cleaned_name)
            cleaned_name = re.sub(r"\s+", " ", cleaned_name).strip()
            if len(cleaned_name) >= 4 and cleaned_name not in _GENERIC_COMPANY_STOPWORDS:
                db_aliases.setdefault(cleaned_name, t)
            words = cleaned_name.split()
            if len(words) >= 2:
                two_word = f"{words[0]} {words[1]}"
                if len(two_word) >= 6 and two_word not in _GENERIC_COMPANY_STOPWORDS:
                    db_aliases.setdefault(two_word, t)
            if words and len(words[0]) >= 5 and words[0] not in _GENERIC_COMPANY_STOPWORDS:
                db_aliases.setdefault(words[0], t)

        stmt_rows = db.query(FinancialStatement.ticker).distinct().all()
        for (raw_t,) in stmt_rows:
            t = normalize_ticker(raw_t or "")
            if t and t not in _BENCHMARK_SYMBOLS:
                db_tickers.add(t)
    except Exception:
        pass

    return db_tickers, db_aliases


def extract_tickers_from_message(message: str, db: Optional[Session] = None) -> List[str]:
    """
    Extracts one or more BIST tickers mentioned in `message` (in order of appearance).
    Supports:
    - Turkish company names & common abbreviations (`pegasus` -> `PGSUS`, `thy` -> `THYAO`, etc.)
    - Dynamic company names/tickers stored in SQLite `company_metadata` & `financial_statements`
    - Known BIST ticker regex (`THYAO`, `PGSUS`, `ASELS`, `ASELS.IS`, etc.)
    """
    raw = (message or "").strip()
    if not raw:
        return []

    folded = _fold_tr(raw)
    db_tickers, db_aliases = _collect_db_company_aliases(db)

    all_known_tickers: Set[str] = set(KNOWN_BIST_TICKERS) | db_tickers
    all_aliases: Dict[str, str] = dict(db_aliases)
    # Curated Turkish aliases take priority over auto-derived ones
    all_aliases.update(TURKISH_COMPANY_ALIASES)

    matches: List[Tuple[int, int, str]] = []  # (start_pos, end_pos, ticker)
    claimed_spans: List[Tuple[int, int]] = []

    def _is_overlapping(s: int, e: int) -> bool:
        return any(not (e <= cs or s >= ce) for cs, ce in claimed_spans)

    def _claim(s: int, e: int, ticker: str) -> None:
        claimed_spans.append((s, e))
        matches.append((s, e, ticker))

    # 1. Explicit `.IS` Yahoo/BIST notation (e.g. "ASELS.IS", "mavi.is")
    for m in _EXPLICIT_IS_TICKER_RE.finditer(raw):
        cand = normalize_ticker(m.group(1))
        if cand and cand not in _BENCHMARK_SYMBOLS and not _is_overlapping(m.start(), m.end()):
            _claim(m.start(), m.end(), cand)

    # 2. Multi-word Turkish company aliases FIRST (longest phrases first so "Aksa Enerji" -> AKSEN beats "AKSA")
    multi_word_aliases = sorted(
        (a for a in all_aliases.keys() if " " in a),
        key=len,
        reverse=True,
    )
    for alias in multi_word_aliases:
        ticker = all_aliases[alias]
        pat = re.compile(rf"(?<![a-z0-9])({re.escape(alias)}){_TR_LONG_ALIAS_SUFFIX}(?![a-z0-9])")
        for m in pat.finditer(folded):
            s, e = m.start(1), m.end(1)
            if not _is_overlapping(s, e):
                _claim(s, e, ticker)

    # 3. Known BIST tickers & DB tickers (case-insensitive with safe boundaries; apostrophes count as boundary)
    if all_known_tickers:
        sorted_tickers = sorted(all_known_tickers - UPPERCASE_ONLY_BIST_TICKERS, key=len, reverse=True)
        if sorted_tickers:
            ticker_alt = "|".join(re.escape(t.lower()) for t in sorted_tickers)
            ticker_pat = re.compile(rf"(?<![a-z0-9])({ticker_alt})(?![a-z0-9])")
            for m in ticker_pat.finditer(folded):
                s, e = m.start(1), m.end(1)
                cand = normalize_ticker(m.group(1))
                if cand and cand not in _BENCHMARK_SYMBOLS and not _is_overlapping(s, e):
                    _claim(s, e, cand)

    # 4. Uppercase-only ambiguous BIST tickers (e.g. "LOGO", "MAVI")
    if UPPERCASE_ONLY_BIST_TICKERS:
        up_alt = "|".join(re.escape(t) for t in sorted(UPPERCASE_ONLY_BIST_TICKERS, key=len, reverse=True))
        up_pat = re.compile(rf"(?<![A-Za-z0-9])({up_alt})(?![A-Za-z0-9])")
        for m in up_pat.finditer(raw):
            s, e = m.start(1), m.end(1)
            cand = normalize_ticker(m.group(1))
            if cand and cand not in _BENCHMARK_SYMBOLS and not _is_overlapping(s, e):
                _claim(s, e, cand)

    # 5. Single-word Turkish company aliases & abbreviations (longest first, strict word boundaries)
    single_word_aliases = sorted(
        (a for a in all_aliases.keys() if " " not in a),
        key=len,
        reverse=True,
    )
    for alias in single_word_aliases:
        ticker = all_aliases[alias]
        if len(alias) >= 6:
            pat = re.compile(rf"(?<![a-z0-9])({re.escape(alias)}){_TR_LONG_ALIAS_SUFFIX}(?![a-z0-9])")
        else:
            pat = re.compile(rf"(?<![a-z0-9])({re.escape(alias)})(?![a-z0-9])")
        for m in pat.finditer(folded):
            s, e = m.start(1), m.end(1)
            if not _is_overlapping(s, e):
                _claim(s, e, ticker)

    matches.sort(key=lambda item: item[0])
    ordered: List[str] = []
    seen: Set[str] = set()
    for _, _, ticker in matches:
        if ticker not in seen:
            seen.add(ticker)
            ordered.append(ticker)
    return ordered


def _has_db_data(ticker: str, db: Session) -> bool:
    """Checks whether SQLite already holds any financial statements or price bars for `ticker`."""
    try:
        from backend.models import FinancialStatement, PriceBar

        if db.query(FinancialStatement.id).filter(FinancialStatement.ticker == ticker).first() is not None:
            return True
        if db.query(PriceBar.id).filter(PriceBar.ticker == ticker).first() is not None:
            return True
    except Exception:
        pass
    return False


def _build_bist100_offline_context(
    clean_ticker: str,
    db: Session,
    sync_note: str,
) -> Dict[str, Any]:
    """
    Builds an honest, grounded metadata-only context from `BIST_100_UNIVERSE` (and any
    quick-quote row in `company_metadata`) when a ticker has no financial statements in SQLite
    and live Yahoo Finance sync is unavailable/offline. Prevents synthetic placeholder ratios.
    """
    bist_entry = get_bist100_map().get(clean_ticker)

    meta_row = None
    try:
        from backend.models import CompanyMetadata

        meta_row = db.query(CompanyMetadata).filter(CompanyMetadata.ticker == clean_ticker).first()
    except Exception:
        meta_row = None

    company_name = (
        (bist_entry["name"] if bist_entry else None)
        or (meta_row.name if meta_row and meta_row.name else None)
        or f"{clean_ticker} A.Ş."
    )
    sector = (
        (bist_entry["sector"] if bist_entry else None)
        or (meta_row.sector if meta_row and meta_row.sector else None)
        or "BIST"
    )
    bist_index = (
        ("BIST 30" if bist_entry["bist30"] else "BIST 100")
        if bist_entry
        else (meta_row.bist if meta_row and meta_row.bist else "BIST")
    )

    price_try: Optional[float] = None
    price_source = "bist100_universe_fallback"
    price_date: Optional[str] = None
    daily_change_pct: Optional[float] = None

    if meta_row is not None and meta_row.last_price is not None and float(meta_row.last_price) > 0:
        price_try = round(float(meta_row.last_price), 2)
        price_source = "company_metadata_live"
        if meta_row.daily_change_pct is not None:
            daily_change_pct = round(float(meta_row.daily_change_pct), 2)
        ts_obj = meta_row.quote_updated_at or meta_row.updated_at
        price_date = ts_obj.isoformat() if ts_obj is not None else None
    elif bist_entry is not None and bist_entry.get("fallback_price"):
        price_try = round(float(bist_entry["fallback_price"]), 2)

    return {
        "ticker": clean_ticker,
        "company_name": company_name,
        "sector": sector,
        "bist_index": bist_index,
        "price_try": price_try,
        "daily_change_pct": daily_change_pct,
        "price_source": price_source,
        "price_date": price_date,
        "price_bars_count": 0,
        "statements_count": 0,
        "latest_period": None,
        "latest_disclosure_date": None,
        "data_source": "bist100_universe_fallback",
        "data_source_label": "BIST-100 REFERANS METAVERİ",
        "market_cap_formatted": None,
        "kpis": {
            "net_income": None,
            "net_income_annualized": None,
            "net_income_yoy_pct": None,
            "equity": None,
            "ebitda": None,
            "ebitda_annualized": None,
            "total_assets": None,
        },
        "multiples": {
            "fk": None,
            "pddd": None,
            "fd_favok": None,
            "cari_oran": None,
            "net_borc_favok": None,
            "roe_pct": None,
            "roa_pct": None,
        },
        "scoring": {
            "piotroski_score": None,
            "piotroski_max": 9,
            "piotroski_verdict": None,
            "cfo_is_proxy": None,
            "dilution_data_available": None,
            "gross_profit_data_available": None,
            "altman_z_score": None,
            "altman_zone": None,
            "altman_x2_is_proxy": None,
            "altman_x3_is_proxy": None,
            "altman_x4_zero_debt_cap": None,
        },
        "event_study": {"available": False},
        "stress_test": {"available": False},
        "forecast_30d": {"available": False},
        "risk_var": {"available": False},
        "live_sync_note": sync_note,
    }


def _ensure_ticker_context(ticker: str, db: Session) -> Tuple[Dict[str, Any], bool]:
    """
    Returns `(context, cache_hit)` for `ticker`.
    If `ticker` has no rows in SQLite (and is not a preloaded canonical company), attempts
    a live `sync_bist_ticker_full()` fetch; if offline or unavailable, transparently falls back
    to `BIST_100_UNIVERSE` metadata (without fabricating ratios) and annotates `live_sync_note`.
    """
    from backend.company_data import CANONICAL_STATEMENTS

    clean = normalize_ticker(ticker or "THYAO")
    sync_note: Optional[str] = None

    if clean not in CANONICAL_STATEMENTS and not _has_db_data(clean, db):
        try:
            from backend.pipeline import sync_bist_ticker_full

            sync_res = sync_bist_ticker_full(clean, db=db)
            if isinstance(sync_res, dict) and sync_res.get("success"):
                clear_copilot_context_cache(clean)
            else:
                err_msg = (sync_res.get("error") if isinstance(sync_res, dict) else None) or "çevrimdışı / veri kaynağına ulaşılamadı"
                sync_note = (
                    f"{clean} için veritabanında bilanço bulunamadı ve canlı BIST çekimi tamamlanamadı "
                    f"({err_msg}); BIST-100 temel metaverisi ile yanıt veriliyor."
                )
        except Exception as exc:
            sync_note = (
                f"{clean} için veritabanında bilanço bulunamadı ve canlı BIST çekimi sırasında hata oluştu "
                f"({exc}); BIST-100 temel metaverisi ile yanıt veriliyor."
            )

        # If still no DB statements/bars after attempting live sync, return honest BIST-100 metadata fallback
        if sync_note and not _has_db_data(clean, db):
            return _build_bist100_offline_context(clean, db=db, sync_note=sync_note), False

    ctx, cache_hit = _collect_grounded_context_cached(clean, db=db, use_cache=True)
    if sync_note:
        ctx["live_sync_note"] = sync_note
    return ctx, cache_hit


_GREETING_PHRASES = (
    "selam", "selamlar", "slm", "selamun aleykum", "selaminaleykum",
    "merhaba", "merhabalar", "mrb",
    "gunaydin", "iyi gunler", "iyi aksamlar", "iyi geceler", "tunaydin",
    "hey", "hi", "hello", "nasilsin", "nasilsiniz", "naber", "ne haber",
    "kimsin", "sen kimsin", "ne yapabilirsin", "neler yapabilirsin",
    "nasil yardimci olabilirsin", "yardim", "tesekkurler", "tesekkur ederim",
    "sag ol", "sagol", "eyvallah",
)

_ANALYTICAL_KEYWORDS = (
    "stres", "risk", "piotroski", "altman", "carpan", "f/k", "fk", "pd/dd",
    "roe", "roa", "favok", "kar", "bilanco", "event", "car", "sue", "tahmin",
    "lstm", "arima", "var", "cvar", "kur", "sok", "karsilastir", "kiyasla",
    "ozet", "analiz", "fiyat", "borc", "likidite", "marj", "degerleme",
    "hedef", "volatilite", "dupont", "iflas", "temerrut", "skor", "surpriz",
    "hakkinda", "bilgi", "nasil gidiyor",
)


def _is_pure_greeting_or_smalltalk(message: str, mentioned_tickers: Optional[List[str]] = None) -> bool:
    """
    Returns True ONLY for short standalone greetings / small-talk messages (e.g. 'selam',
    'merhaba', 'günaydın', 'nasılsın', 'ne yapabilirsin') that do NOT mention any company
    or analytical finance request.
    """
    if mentioned_tickers:
        return False
    folded = _fold_tr(message).strip()
    cleaned = re.sub(r"[^\w\s/]", " ", folded)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return False

    words = cleaned.split()
    if len(words) > 8:
        return False

    if any(re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", cleaned) for kw in _ANALYTICAL_KEYWORDS):
        return False

    return any(re.search(rf"(?<![a-z0-9]){re.escape(gp)}(?![a-z0-9])", cleaned) for gp in _GREETING_PHRASES)


_RELIGIOUS_GREETING_PREFIX_RE = re.compile(
    r"^\s*(?:ve\s+)?aleyk[üu]m\s*selam[!.,:;\s-]*",
    re.IGNORECASE,
)


def _sanitize_llm_greeting_tone(reply: str) -> str:
    """Strips religious/informal greeting prefixes (e.g. 'Aleykümselam!') if an LLM emits one."""
    if not reply:
        return reply
    cleaned = _RELIGIOUS_GREETING_PREFIX_RE.sub("", reply, count=1).lstrip()
    if not cleaned:
        return "Merhaba."
    if cleaned != reply and cleaned[0].islower():
        first = "İ" if cleaned[0] == "i" else cleaned[0].upper()
        cleaned = first + cleaned[1:]
    return cleaned


def _render_natural_greeting(message: str, active_ticker: str) -> str:
    """Produces a concise, flat, neutral, robotic Turkish system greeting without dumping financial tables."""
    folded = _fold_tr(message)
    if any(k in folded for k in ("tesekkur", "sag ol", "sagol", "eyvallah")):
        return (
            f"Anlaşıldı. Aktif ekran: {active_ticker}. "
            f"Yeni bir BIST hisse analizi, karşılaştırma, tarama veya stres testi sorgusu girebilirsiniz."
        )
    if any(k in folded for k in ("ne yapabilirsin", "neler yapabilirsin", "nasil yardimci", "kimsin", "yardim")):
        return (
            f"QuantFlux AI kantitatif analiz sistemi. Aktif ekran: {active_ticker}. "
            f"BIST hisseleri için bilanço sağlığı, değerleme çarpanları, piyasa riski, çoklu karşılaştırma ve stres testi sorgularını işleyebilirim."
        )
    if any(k in folded for k in ("nasilsin", "naber", "ne haber")):
        return (
            f"Sistem aktif. Aktif ekran: {active_ticker}. "
            f"Hisse analizi, karşılaştırma, tarama veya stres testi sorgusu girebilirsiniz."
        )
    return (
        f"Merhaba. QuantFlux AI hazır. Aktif ekran: {active_ticker}. "
        f"Hisse analizi, karşılaştırma, tarama veya stres testi sorgusu girebilirsiniz."
    )


def _detect_topic(text: str) -> Optional[str]:
    """Classifies user or prior-turn text into a canonical analytical topic."""
    q = (text or "").lower()
    if _is_pure_greeting_or_smalltalk(text):
        return "greeting"
    if any(k in q for k in ("en büyük risk", "temel risk", "risk taraf", "risk profil", "finansal risk")):
        return "risk_overview"
    if any(k in q for k in ("kur", "stres", "şok", "döviz", "faiz", "dayanıklılık", "var", "cvar", "senaryo")):
        return "stress"
    if any(k in q for k in ("piotroski", "altman", "iflas", "temerrüt", "sağlık", "skor")):
        return "scoring"
    if any(k in q for k in ("event", "sürpriz", "sue", "car", "reaksiyon", "bilanço tepki", "anormal")):
        return "event_study"
    if any(k in q for k in ("tahmin", "lstm", "arima", "prophet", "hedef", "trend", "volatilite", "projeksiyon")):
        return "forecast"
    if any(k in q for k in ("marj", "kâr", "roe", "roa", "dupont", "çarpan", "f/k", "fk", "pd/dd", "değerleme", "favök", "likidite", "borç")):
        return "multiples"
    return None


def _is_followup_prompt(text: str) -> bool:
    q = (text or "").lower().strip()
    followup_markers = (
        "bunu", "bunun", "onu", "onun", "biraz daha", "daha aç", "açıkla",
        "detay", "devam", "neden", "peki", "ya ", "ayrıntı", "açabilir",
        "derinleştir", "örnek", "yorumla",
    )
    return any(m in q for m in followup_markers)


def _infer_previous_topic(history: List[Dict[str, str]]) -> Optional[str]:
    for item in reversed(history):
        topic = _detect_topic(item.get("content", ""))
        if topic and topic != "greeting":
            return topic
    return None


def _format_provenance_line(ctx: Dict[str, Any]) -> str:
    """Formats a grounded EvalOps provenance line with period, closing price date, and data source."""
    period = ctx.get("latest_period") or "N/A"
    ds_label = ctx.get("data_source_label") or "YEREL DEMO"
    px = ctx.get("price_try")
    px_date = ctx.get("price_date")
    if px is not None:
        px_part = f"₺{float(px):.2f} ({px_date})" if px_date else f"₺{float(px):.2f} (Referans)"
    else:
        px_part = "N/A"
    return f"**Veri Kapsamı:** {ds_label} | **Baz Bilanço:** {period} | **BIST Kapanış:** {px_part}"


def _render_topic_deep_dive(topic: str, ctx: Dict[str, Any]) -> str:
    """Renders a rich Markdown grounded follow-up elaboration for the previous conversation topic."""
    ticker = ctx["ticker"]
    name = ctx["company_name"]
    mult = ctx["multiples"]
    kpis = ctx["kpis"]
    sc = ctx["scoring"]
    es = ctx["event_study"]
    st = ctx["stress_test"]
    fc = ctx["forecast_30d"]
    rv = ctx.get("risk_var", {})
    prov = _format_provenance_line(ctx)

    if topic == "scoring":
        notes: List[str] = []
        if sc.get("cfo_is_proxy"):
            notes.append("CFO için 0.95×FAVÖK proxy kullanıldı")
        if sc.get("dilution_data_available") is False:
            notes.append("hisse adedi verisi olmadığı için crit_7 hariç tutuldu")
        if sc.get("gross_profit_data_available") is False:
            notes.append("brüt kâr verisi olmadığı için crit_8 hariç tutuldu")
        note_str = f"\n- **Veri Notu:** {'; '.join(notes)}." if notes else ""
        return (
            f"**{ticker} ({name}) — Bilanço Kalitesi Derinlemesine Detayı (Önceki Konu Devamı)**\n"
            f"{prov}\n\n"
            f"| Metrik | Değer | Değerlendirme |\n"
            f"| --- | --- | --- |\n"
            f"| **Piotroski F-Score** | {sc.get('piotroski_score')}/{sc.get('piotroski_max')} | {sc.get('piotroski_verdict') or 'N/A'} |\n"
            f"| **Altman Z''-Score** | {_fmt_ratio(sc.get('altman_z_score'), '')} | {sc.get('altman_zone') or 'N/A'} (≥2.60 Güvenli, 1.10–2.60 Gri) |\n"
            f"| **Özkaynak / Toplam Varlık** | {kpis.get('equity') or 'N/A'} | Toplam Varlık: {kpis.get('total_assets') or 'N/A'} |\n"
            f"| **Cari Oran / Net Borç/FAVÖK** | {_fmt_ratio(mult.get('cari_oran'))} | Net Borç/FAVÖK: {_fmt_ratio(mult.get('net_borc_favok'))} |"
            f"{note_str}"
        )

    if topic in ("stress", "risk_overview", "risk_var"):
        rows = []
        if rv.get("available"):
            rows.extend([
                f"| **Student's t %99 VaR ({rv['observations']}g)** | -%{rv['param_var_99_student_t_pct']:.2f} | df={rv['students_t_df']} |",
                f"| **Tarihsel %99 CVaR / Max Drawdown** | -%{rv['cvar_99_pct']:.2f} | MaxDD %{rv['max_drawdown_pct']:.2f} |",
            ])
        if st.get("available"):
            rows.extend([
                f"| **Makro Stres Net Kâr** | ₺{st['base_net_income_mrd']} Mrd → ₺{st['stressed_net_income_mrd']} Mrd | {_fmt_pct(st.get('net_income_diff_pct'), signed=True)} |",
                f"| **FAVÖK / %25 Vergi Kalkanı** | {_fmt_pct(st.get('ebitda_diff_pct'), signed=True)} | Kalkan: ₺{st.get('tax_shield_mrd')} Mrd |",
                f"| **Stresli Cari Oran / %99 VaR** | {st['base_current_ratio']}x → {st['stressed_current_ratio']}x ({st['liquidity_status']}) | VaR: ₺{st['stressed_var_99_mrd']} Mrd / CVaR: ₺{st.get('stressed_cvar_99_mrd')} Mrd |",
            ])
        if rows:
            return (
                f"**{ticker} ({name}) — Stres & Kuyruk Riski Detaylandırması (Önceki Konu Devamı)**\n"
                f"{prov}\n\n"
                f"| Metrik | Değer | Detay |\n"
                f"| --- | --- | --- |\n"
                + "\n".join(rows)
            )
        return f"**{ticker}** için stres testi detayı üretilemedi.\n{prov}"

    if topic == "event_study":
        if es.get("available"):
            sig_label = "istatistiksel olarak anlamlı (p < 0.05)" if (es.get("p_value") is not None and float(es["p_value"]) < 0.05) else "istatistiksel olarak sınırda/anlamsız"
            return (
                f"**{ticker} — Event Study İstatistiksel Detayı (Önceki Konu Devamı, Dönem: {es['quarter']})**\n"
                f"{prov}\n\n"
                f"| Metrik | Değer |\n"
                f"| --- | --- |\n"
                f"| **İlan Tarihi / Pencere** | {es.get('disclosure_date')} ({es['event_window']}) |\n"
                f"| **CAPM Beta / R²** | {es['capm_beta']} (R²: {es['capm_r2']}) |\n"
                f"| **t₀ Anormal Getiri** | {_fmt_pct(es['day0_reaction_pct'], signed=True)} |\n"
                f"| **Toplam CAR** | {_fmt_pct(es['total_car_pct'], signed=True)} (t-stat: {es['t_stat']}, p-value: {es['p_value']} — {sig_label}, Sinyal: {es['signal']}) |"
            )
        return f"**{ticker}** için Event Study detay verisi bulunamadı.\n{prov}"

    if topic == "forecast":
        if fc.get("available"):
            return (
                f"**{ticker} — Zaman Serisi Projeksiyon Diagnostikleri (Önceki Konu Devamı)**\n"
                f"{prov}\n\n"
                f"| Metrik | Değer |\n"
                f"| --- | --- |\n"
                f"| **Model / Ufuk** | {fc['model_label']} ({fc['horizon_days']} gün) |\n"
                f"| **Son Fiyat → Hedef** | ₺{fc['last_price']:.2f} → ₺{fc['target_price']:.2f} ({_fmt_pct(fc['expected_return_pct'], signed=True)}) |\n"
                f"| **%95 Güven Konisi** | [₺{fc['band_low']:.2f} – ₺{fc['band_high']:.2f}] |\n"
                f"| **Diagnostikler** | RMSE ₺{fc['rmse']:.2f}, R² {fc['r2']:.3f}, ADF {fc['adf_stat']:.2f}, Yıllık Vol {_fmt_pct(fc['annual_volatility_pct'])} |"
            )
        return f"**{ticker}** için zaman serisi tahmin detayı bulunamadı.\n{prov}"

    # Default deep dive: multiples & fundamentals
    return (
        f"**{ticker} ({name}) — Temel Analiz & Değerleme Detayı (Önceki Konu Devamı)**\n"
        f"{prov}\n\n"
        f"| Metrik | Değer |\n"
        f"| --- | --- |\n"
        f"| **Fiyat / Piyasa Değeri** | ₺{ctx.get('price_try')} ({ctx.get('market_cap_formatted') or 'N/A'}) |\n"
        f"| **F/K / PD/DD / FD/FAVÖK** | {_fmt_ratio(mult.get('fk'))} / {_fmt_ratio(mult.get('pddd'))} / {_fmt_ratio(mult.get('fd_favok'))} |\n"
        f"| **ROE / ROA** | {_fmt_pct(mult.get('roe_pct'))} / {_fmt_pct(mult.get('roa_pct'))} |\n"
        f"| **Net Kâr / FAVÖK** | {kpis.get('net_income') or 'N/A'} (YoY: {_fmt_pct(kpis.get('net_income_yoy_pct'), signed=True)}) / {kpis.get('ebitda') or 'N/A'} |"
    )


def render_deterministic_custom_stress_reply(
    stress_result: Dict[str, Any],
    ctx: Dict[str, Any],
) -> str:
    """Renders a rich Markdown report for an Agentic custom macro stress test simulation."""
    ticker = stress_result.get("ticker") or ctx.get("ticker", "THYAO")
    name = stress_result.get("company_name") or ctx.get("company_name", ticker)
    scenario = stress_result.get("scenario") or "Özel Makro Şok"
    sk = stress_result.get("kpis") or {}
    wf_steps = (stress_result.get("waterfall") or {}).get("steps") or []
    prov = _format_provenance_line(ctx)

    lines = [
        f"**{ticker} ({name}) — Özel Makro Stres Testi Simülasyonu**",
        f"**Uygulanan Senaryo:** {scenario}",
        prov,
        "",
        "| Metrik | Baz Değer | Stres Sonrası | Etki / Durum |",
        "| --- | --- | --- | --- |",
        f"| **Net Dönem Kârı** | ₺{sk.get('base_net_income_mrd')} Mrd | ₺{sk.get('stressed_net_income_mrd')} Mrd | {_fmt_pct(sk.get('net_income_diff_pct'), signed=True)} ({float(sk.get('net_income_diff_mrd') or 0.0):+.2f} Mrd TL) |",
        f"| **FAVÖK (EBITDA)** | ₺{sk.get('base_ebitda_mrd')} Mrd | ₺{sk.get('stressed_ebitda_mrd')} Mrd | {_fmt_pct(sk.get('ebitda_diff_pct'), signed=True)} |",
        f"| **Cari Oran (Likidite)** | {sk.get('base_current_ratio')}x | {sk.get('stressed_current_ratio')}x | {sk.get('liquidity_status')} |",
        f"| **Stresli %99 VaR / CVaR** | — | ₺{sk.get('stressed_var_99_mrd')} Mrd / ₺{sk.get('stressed_cvar_99_mrd')} Mrd | {sk.get('stress_status')} |",
        "",
        f"- **%25 Kurumlar Vergisi Kalkanı Etkisi:** ₺{sk.get('tax_shield_mrd')} Mrd | **Stresli Günlük Volatilite:** {_fmt_pct(sk.get('stressed_daily_volatility_pct'))}.",
    ]

    rel_parts = [
        f"{s['label']}: {float(s['value_mrd']):+.2f} Mrd TL"
        for s in wf_steps
        if s.get("measure") == "relative" and float(s.get("value_mrd") or 0.0) != 0.0
    ]
    if rel_parts:
        lines.append(f"- **Kâr Şelale Kırılımı (Vergi Sonrası):** {' | '.join(rel_parts)}.")

    return "\n".join(lines)


def render_deterministic_screener_reply(screener_result: Dict[str, Any]) -> str:
    """Renders a rich Markdown BIST-100/BIST-30 screener table from `run_bist100_screener_tool`."""
    filters = screener_result.get("filters") or {}
    summary = screener_result.get("summary") or {}
    rows = screener_result.get("rows") or []

    scope_label = "BIST 30" if filters.get("bist30_only") else "BIST 100"
    sector_label = f" · Sektör: **{filters['sector_filter']}**" if filters.get("sector_filter") else ""
    sort_labels = {
        "daily_change_desc": "En Çok Yükselenler",
        "daily_change_asc": "En Çok Düşenler",
        "price_desc": "En Pahalı Hisseler",
        "price_asc": "En Ucuz Hisseler",
    }
    sort_txt = f" · Sıralama: **{sort_labels.get(filters.get('sort_by'), filters.get('sort_by'))}**" if filters.get("sort_by") else ""

    avg_chg = summary.get("avg_daily_change_pct")
    avg_part = f" | **Ort. Günlük Değişim:** {_fmt_pct(avg_chg, signed=True)}" if avg_chg is not None else ""

    lines = [
        f"**{scope_label} Kantitatif Evren Taraması**{sector_label}{sort_txt}",
        f"**Eşleşen Şirket:** {summary.get('matched_count', 0)} | **Gösterilen:** {summary.get('returned_count', 0)} | **Tam Analiz Hazır:** {summary.get('full_data_count', 0)}{avg_part}",
        "",
    ]

    if not rows:
        lines.append("Seçilen tarama ölçütlerine uyan BIST-100 hissesi bulunamadı.")
        return "\n".join(lines)

    lines.extend([
        "| Hisse | Şirket | Sektör | Endeks | Fiyat (TL) | Günlük % | Veri Durumu |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ])
    for r in rows:
        chg_str = _fmt_pct(r["daily_change_pct"], signed=True) if r.get("daily_change_pct") is not None else "N/A"
        status_tag = "Tam Analiz" if r.get("has_full_data") else r.get("quote_source", "REFERANS")
        lines.append(
            f"| **{r['ticker']}** | {r['name']} | {r['sector']} | {r['bist_index']} | "
            f"₺{float(r['price']):.2f} | {chg_str} | {status_tag} |"
        )
    return "\n".join(lines)


def render_deterministic_multi_compare_reply(
    compare_result: Dict[str, Any],
    contexts_map: Dict[str, Dict[str, Any]],
) -> str:
    """
    Renders a rich Markdown comparative matrix for 2 or 3 BIST companies using ONLY
    verified values from `compare_result` and `contexts_map`.
    """
    companies = compare_result.get("companies") or []
    winners = compare_result.get("winners") or {}
    if not companies:
        return "Karşılaştırma için yeterli şirket bağlamı bulunamadı."

    title_parts = [f"**{c['ticker']}** ({c['company_name']})" for c in companies]
    header_cols = " | ".join(f"**{c['ticker']}**" for c in companies)
    sep_cols = " | ".join("---" for _ in companies)

    def _px_cell(c: Dict[str, Any]) -> str:
        px = c.get("price_try")
        return f"₺{float(px):.2f}" if px is not None else "N/A"

    def _piotroski_cell(c: Dict[str, Any]) -> str:
        if c.get("piotroski_score") is None:
            return "N/A"
        return f"{int(round(float(c['piotroski_score'])))}/{c.get('piotroski_max', 9)}"

    def _altman_cell(c: Dict[str, Any]) -> str:
        if c.get("altman_z_score") is None:
            return "N/A"
        zone = f" ({c['altman_zone']})" if c.get("altman_zone") else ""
        return f"{float(c['altman_z_score']):.2f}{zone}"

    def _var_cell(c: Dict[str, Any]) -> str:
        v = c.get("var_99_student_t_pct")
        return f"-%{float(v):.2f}" if v is not None else "N/A"

    def _dd_cell(c: Dict[str, Any]) -> str:
        v = c.get("max_drawdown_pct")
        return f"%{float(v):.2f}" if v is not None else "N/A"

    lines = [
        f"{' vs '.join(title_parts)} — **Karşılaştırmalı Kantitatif Analiz**",
        "",
        f"| Metrik | {header_cols} |",
        f"| --- | {sep_cols} |",
        f"| **Son Kapanış (TL)** | {' | '.join(_px_cell(c) for c in companies)} |",
        f"| **F/K** | {' | '.join(_fmt_ratio(c.get('fk')) for c in companies)} |",
        f"| **PD/DD** | {' | '.join(_fmt_ratio(c.get('pddd')) for c in companies)} |",
        f"| **FD/FAVÖK** | {' | '.join(_fmt_ratio(c.get('fd_favok')) for c in companies)} |",
        f"| **ROE (%)** | {' | '.join(_fmt_pct(c.get('roe_pct')) for c in companies)} |",
        f"| **Cari Oran** | {' | '.join(_fmt_ratio(c.get('cari_oran')) for c in companies)} |",
        f"| **Piotroski F-Score** | {' | '.join(_piotroski_cell(c) for c in companies)} |",
        f"| **Altman Z''-Score** | {' | '.join(_altman_cell(c) for c in companies)} |",
        f"| **Student's t %99 VaR** | {' | '.join(_var_cell(c) for c in companies)} |",
        f"| **Max Drawdown** | {' | '.join(_dd_cell(c) for c in companies)} |",
    ]

    # Category Winners summary
    winner_lines: List[str] = []
    for cat_key in ("En Ucuz Çarpan", "En Güçlü Bilanço", "En Düşük Piyasa Riski"):
        w = winners.get(cat_key)
        if isinstance(w, dict) and w.get("ticker"):
            winner_lines.append(f"- **{cat_key}:** **{w['ticker']}** ({w['metric']}: {w['value']})")
    if winner_lines:
        lines.append("")
        lines.append("**Kategori Kazananları:**")
        lines.extend(winner_lines)

    # Provenance & sync notes per company
    prov_parts: List[str] = []
    for c in companies:
        raw_ctx = contexts_map.get(c["ticker"], {})
        period = raw_ctx.get("latest_period") or "Bilanço Yok"
        src = raw_ctx.get("data_source_label") or "YEREL DEMO"
        prov_parts.append(f"{c['ticker']}: {period} [{src}]")
    lines.append("")
    lines.append(f"**Veri Kapsamı:** {' | '.join(prov_parts)}")

    for c in companies:
        raw_ctx = contexts_map.get(c["ticker"], {})
        if raw_ctx.get("live_sync_note"):
            lines.append(f"- **Veri Notu ({c['ticker']}):** {raw_ctx['live_sync_note']}")

    return "\n".join(lines)


def render_deterministic_ui_command_reply(
    intent_info: Dict[str, Any],
    ctx: Dict[str, Any],
    ui_actions: List[Dict[str, Any]],
) -> str:
    """Renders a concise, grounded Markdown confirmation for UI navigation / report commands."""
    ticker = ctx["ticker"]
    name = ctx["company_name"]
    params = intent_info.get("extracted_params") or {}
    prov = _format_provenance_line(ctx)

    action_descriptions: List[str] = []
    if params.get("open_signal_report"):
        action_descriptions.append("**Kurumsal Sinyal Raporu (PDF)** hazırlanıyor")
    if params.get("requested_view"):
        view_lbl = VIEW_ACTION_LABELS.get(params["requested_view"], params["requested_view"])
        action_descriptions.append(f"**{view_lbl}** komutu iletildi")
    if not action_descriptions:
        action_descriptions.append(f"**{ticker} ({name})** ekranına geçiş hazırlanıyor")

    return (
        f"**Arayüz Komutu Uygulandı:** {' ve '.join(action_descriptions)}.\n"
        f"{prov}\n\n"
        f"Aşağıdaki hızlı eylem butonlarından görünümü anında kontrol edebilirsiniz."
    )


def render_deterministic_analyst_reply(
    question: str,
    ctx: Dict[str, Any],
    history: Optional[List[Dict[str, str]]] = None,
    intent_info: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Deterministic grounded Markdown response builder using ONLY verified fields in `ctx`.
    Supports multi-turn follow-up resolution via `history`, never fabricates numbers,
    and transparently discloses proxy/missing metrics.
    """
    clean_history = _sanitize_history(history)
    topic = _detect_topic(question)

    # Respect NLU follow-up + secondary intent pivot (e.g. "Peki risk tarafı?" -> risk_overview)
    if intent_info and intent_info.get("intent") == "follow_up":
        sec = list(intent_info.get("secondary_intents") or [])
        if "risk_var" in sec:
            topic = "risk_overview"
        elif "scoring" in sec:
            topic = "scoring"
        elif "event_study" in sec:
            topic = "event_study"
        elif "forecast" in sec:
            topic = "forecast"
        elif topic is None and clean_history:
            prev_topic = _infer_previous_topic(clean_history)
            if prev_topic:
                return _render_topic_deep_dive(prev_topic, ctx)

    # Multi-turn follow-up tracking when current message doesn't introduce a new topic
    if topic is None and clean_history and _is_followup_prompt(question):
        prev_topic = _infer_previous_topic(clean_history)
        if prev_topic:
            return _render_topic_deep_dive(prev_topic, ctx)

    ticker = ctx["ticker"]
    name = ctx["company_name"]
    mult = ctx["multiples"]
    kpis = ctx["kpis"]
    sc = ctx["scoring"]
    es = ctx["event_study"]
    st = ctx["stress_test"]
    fc = ctx["forecast_30d"]
    rv = ctx.get("risk_var", {})

    prov = _format_provenance_line(ctx)

    if topic == "greeting":
        return _render_natural_greeting(question, ticker)

    # If company has no DB financial statements (e.g. offline/fallback metadata only), disclose clearly
    sync_note = ctx.get("live_sync_note")
    if ctx.get("statements_count", 0) == 0:
        px = ctx.get("price_try")
        px_str = f"₺{float(px):.2f}" if px is not None else "N/A"
        index_str = ctx.get("bist_index") or "BIST"
        lines = [
            f"**{name} ({ticker}) — BIST-100 Temel Metaveri Özeti**",
            "",
            "| Alan | Değer |",
            "| --- | --- |",
            f"| **Endeks** | {index_str} |",
            f"| **Sektör** | {ctx.get('sector') or 'BIST'} |",
            f"| **Referans Fiyat** | {px_str} |",
            "",
            f"- **Veri Durumu:** {sync_note or f'{ticker} için yerel veritabanında henüz bilanço dönemi bulunmamaktadır.'}",
            "- **İpucu:** Üst arama çubuğundaki \"BIST'ten Çek\" butonu veya CSV bilanço yükleme aracıyla bu şirketin canlı finansallarını ekleyebilirsiniz.",
        ]
        return "\n".join(lines)

    if topic == "risk_overview" or (intent_info and intent_info.get("intent") == "risk_var"):
        lines = [
            f"**{ticker} ({name}) — Finansal Risk Profili & Kuyruk Riski Özeti**",
            prov,
            "",
            "| Risk Metriği | Değer | Açıklama |",
            "| --- | --- | --- |",
            f"| **Altman Z''-Score** | {_fmt_ratio(sc.get('altman_z_score'), '')} | {sc.get('altman_zone') or 'N/A'} |",
            f"| **Cari Oran / Net Borç/FAVÖK** | {_fmt_ratio(mult.get('cari_oran'))} | Net Borç/FAVÖK: {_fmt_ratio(mult.get('net_borc_favok'))} |",
        ]
        if rv.get("available"):
            lines.extend([
                f"| **Student's t %99 VaR ({rv['observations']}g)** | -%{rv['param_var_99_student_t_pct']:.2f} | df={rv['students_t_df']} |",
                f"| **Tarihsel %99 CVaR** | -%{rv['cvar_99_pct']:.2f} | Kuyruk ortalama kayıp |",
                f"| **Max Drawdown** | %{rv['max_drawdown_pct']:.2f} | Zirveden maksimum düşüş |",
                f"| **Yıllık Volatilite (EWMA)** | {_fmt_pct(rv.get('annualized_volatility_pct'))} | EWMA: {_fmt_pct(rv.get('ewma_annualized_volatility_pct'))} |",
                f"| **Sistematik / Şirkete Özgü Risk** | %{rv['systematic_risk_pct']:.1f} / %{rv['idiosyncratic_risk_pct']:.1f} | Piyasa β={rv['market_beta']} |",
            ])
        if st.get("available"):
            lines.append("")
            lines.append(
                f"- **Makro Stres Duyarlılığı ({st['scenario']}):** Net Kâr değişimi {_fmt_pct(st.get('net_income_diff_pct'), signed=True)} "
                f"(₺{st['base_net_income_mrd']} Mrd → ₺{st['stressed_net_income_mrd']} Mrd), "
                f"Stresli Cari Oran {st['stressed_current_ratio']}x ({st['liquidity_status']}), %99 VaR ₺{st['stressed_var_99_mrd']} Mrd."
            )
        return "\n".join(lines)

    if topic == "scoring" or (intent_info and intent_info.get("intent") == "scoring"):
        proxy_parts: List[str] = []
        if sc.get("cfo_is_proxy"):
            proxy_parts.append("CFO=0.95×FAVÖK proxy")
        if sc.get("dilution_data_available") is False:
            proxy_parts.append("hisse adedi verisi eksik (crit_7 hariç)")
        if sc.get("gross_profit_data_available") is False:
            proxy_parts.append("brüt kâr verisi eksik (crit_8 hariç)")
        proxy_line = f"\n- **Şeffaflık Notu:** {', '.join(proxy_parts)}." if proxy_parts else ""
        return (
            f"**{ticker} ({name}) — Bilanço Kalitesi & Skorlama Özeti**\n"
            f"{prov}\n\n"
            f"| Gösterge | Değer | Yorum |\n"
            f"| --- | --- | --- |\n"
            f"| **Piotroski F-Score** | {sc.get('piotroski_score')}/{sc.get('piotroski_max')} | {sc.get('piotroski_verdict') or 'N/A'} |\n"
            f"| **Altman Z''-Score** | {_fmt_ratio(sc.get('altman_z_score'), '')} | {sc.get('altman_zone') or 'N/A'} |\n"
            f"| **Cari Oran** | {_fmt_ratio(mult.get('cari_oran'))} | Kısa vadeli likidite tamponu |\n"
            f"| **Net Borç / FAVÖK** | {_fmt_ratio(mult.get('net_borc_favok'))} | Kaldıraç göstergesi |"
            f"{proxy_line}"
        )

    if topic == "stress":
        if st.get("available"):
            return (
                f"**{ticker} ({name}) — Stres Testi Sonucu ({st['scenario']})**\n"
                f"{prov}\n\n"
                f"| Metrik | Baz | Stres Sonrası | Etki |\n"
                f"| --- | --- | --- | --- |\n"
                f"| **Net Kâr** | ₺{st['base_net_income_mrd']} Mrd | ₺{st['stressed_net_income_mrd']} Mrd | {_fmt_pct(st['net_income_diff_pct'], signed=True)} ({st['net_income_diff_mrd']:+.2f} Mrd TL, %25 vergi kalkanı dahil) |\n"
                f"| **FAVÖK Etkisi** | — | — | {_fmt_pct(st.get('ebitda_diff_pct'), signed=True)} |\n"
                f"| **Cari Oran** | {st['base_current_ratio']}x | {st['stressed_current_ratio']}x | {st['liquidity_status']} |\n"
                f"| **Stresli %99 VaR / CVaR** | — | ₺{st['stressed_var_99_mrd']} Mrd / ₺{st.get('stressed_cvar_99_mrd')} Mrd | {st.get('stress_status')} |"
            )
        return f"**{ticker}** için stres testi simülasyon verisi şu anda üretilemedi.\n{prov}"

    if topic == "event_study" or (intent_info and intent_info.get("intent") == "event_study"):
        if es.get("available"):
            return (
                f"**{ticker} ({name}) — Event Study (CAPM OLS, {es['event_window']}, Dönem: {es['quarter']})**\n"
                f"{prov}\n\n"
                f"| Metrik | Değer |\n"
                f"| --- | --- |\n"
                f"| **Bilanço Sürprizi / SUE** | {_fmt_pct(es['surprise_pct'], signed=True)} ({es['sue']:+.2f} σ) |\n"
                f"| **CAPM Beta (R²)** | {es['capm_beta']} (R²: {es['capm_r2']}) |\n"
                f"| **t₀ Günü Tepkisi** | {_fmt_pct(es['day0_reaction_pct'], signed=True)} |\n"
                f"| **Kümülatif Anormal Getiri (CAR)** | {_fmt_pct(es['total_car_pct'], signed=True)} (t-stat: {es['t_stat']}, p-value: {es['p_value']}, Sinyal: {es['signal']}) |"
            )
        return f"**{ticker}** için SQLite `price_bars` tablosunda Event Study hesaplamasına yetecek günlük fiyat verisi henüz yok.\n{prov}"

    if topic == "multiples":
        return (
            f"**{ticker} ({name}) — Temel Çarpanlar & Kârlılık**\n"
            f"{prov}\n\n"
            f"| Metrik | Değer |\n"
            f"| --- | --- |\n"
            f"| **F/K** | {_fmt_ratio(mult.get('fk'))} |\n"
            f"| **PD/DD** | {_fmt_ratio(mult.get('pddd'))} |\n"
            f"| **FD/FAVÖK** | {_fmt_ratio(mult.get('fd_favok'))} |\n"
            f"| **ROE / ROA** | {_fmt_pct(mult.get('roe_pct'))} / {_fmt_pct(mult.get('roa_pct'))} |\n"
            f"| **Cari Oran** | {_fmt_ratio(mult.get('cari_oran'))} |\n"
            f"| **Net Kâr / Özkaynak / FAVÖK** | {kpis.get('net_income') or 'N/A'} (YoY: {_fmt_pct(kpis.get('net_income_yoy_pct'), signed=True)}) / {kpis.get('equity') or 'N/A'} / {kpis.get('ebitda') or 'N/A'} |"
        )

    if topic == "forecast" or (intent_info and intent_info.get("intent") == "forecast"):
        if fc.get("available"):
            return (
                f"**{ticker} ({name}) — Zaman Serisi Projeksiyonu ({fc['model_label']}, {fc['horizon_days']} gün)**\n"
                f"{prov}\n\n"
                f"| Metrik | Değer |\n"
                f"| --- | --- |\n"
                f"| **Son Kapanış → Hedef Fiyat** | ₺{fc['last_price']:.2f} → ₺{fc['target_price']:.2f} ({_fmt_pct(fc['expected_return_pct'], signed=True)}) |\n"
                f"| **%95 Güven Bandı** | [₺{fc['band_low']:.2f} – ₺{fc['band_high']:.2f}] |\n"
                f"| **Yıllık Volatilite** | {_fmt_pct(fc['annual_volatility_pct'])} |\n"
                f"| **Model Diagnostikleri** | RMSE ₺{fc['rmse']:.2f}, R² {fc['r2']:.3f}, ADF {fc['adf_stat']:.2f} |"
            )
        return f"**{ticker}** için zaman serisi tahmini üretilebilmesi adına `price_bars` senkronizasyonu gereklidir.\n{prov}"

    # General comprehensive grounded executive summary (Markdown table + bullet insights)
    parts = [
        f"**{name} ({ticker}) — Doğrulanmış Kantitatif Yönetici Özeti**",
        prov,
        "",
        "| Gösterge | Değer |",
        "| --- | --- |",
        f"| **Değerleme (F/K · PD/DD · FD/FAVÖK)** | {_fmt_ratio(mult.get('fk'))} · {_fmt_ratio(mult.get('pddd'))} · {_fmt_ratio(mult.get('fd_favok'))} |",
        f"| **Kârlılık (ROE · ROA)** | {_fmt_pct(mult.get('roe_pct'))} · {_fmt_pct(mult.get('roa_pct'))} |",
        f"| **Bilanço Kalitesi** | Piotroski {sc.get('piotroski_score')}/{sc.get('piotroski_max')} ({sc.get('piotroski_verdict')}) · Altman Z'' {_fmt_ratio(sc.get('altman_z_score'), '')} ({sc.get('altman_zone')}) |",
        f"| **Son Dönem Finansallar** | Net Kâr {kpis.get('net_income') or 'N/A'} · Özkaynak {kpis.get('equity') or 'N/A'} · FAVÖK {kpis.get('ebitda') or 'N/A'} |",
        "",
    ]
    if rv.get("available"):
        parts.append(
            f"- **Piyasa Riski & VaR ({rv['observations']} gün):** Student's t %99 VaR -%{rv['param_var_99_student_t_pct']:.2f}, "
            f"%99 CVaR -%{rv['cvar_99_pct']:.2f}, MaxDD %{rv['max_drawdown_pct']:.2f}."
        )
    if es.get("available"):
        parts.append(
            f"- **Event Study ({es['quarter']}):** CAR {_fmt_pct(es['total_car_pct'], signed=True)}, CAPM β={es['capm_beta']}, t={es['t_stat']}."
        )
    if st.get("available"):
        parts.append(
            f"- **Makro Stres Testi:** Net kâr etkisi {_fmt_pct(st['net_income_diff_pct'], signed=True)} (Stresli Cari Oran: {st['stressed_current_ratio']}x, %99 VaR: ₺{st['stressed_var_99_mrd']} Mrd)."
        )
    if fc.get("available"):
        parts.append(
            f"- **{fc['horizon_days']}G Tahmin ({fc['model_label']}):** ₺{fc['target_price']:.2f} ({_fmt_pct(fc['expected_return_pct'], signed=True)})."
        )
    if sync_note:
        parts.append(f"- **Senkronizasyon Notu:** {sync_note}")
    return "\n".join(parts)


def render_deterministic_comparison_reply(
    question: str,
    ctx_a: Dict[str, Any],
    ctx_b: Dict[str, Any],
) -> str:
    """Backward-compatible two-company comparison helper delegating to the multi-company Markdown renderer."""
    ta, tb = ctx_a["ticker"], ctx_b["ticker"]
    contexts_map = {ta: ctx_a, tb: ctx_b}
    compare_res = run_multi_compare_tool([ta, tb], contexts_map)
    return render_deterministic_multi_compare_reply(compare_res, contexts_map)


@router.get("/status", summary="AI Copilot Motor Durumu, Desteklenen Araçlar ve Önbellek Metrikleri")
def copilot_status() -> Dict[str, Any]:
    """
    Aktif motor modunu, model adını, desteklenen Agentic araçları, BIST-100 kapsama sayısını
    ve önbellek boyutunu döndürür. API anahtarı değerlerini hiçbir koşulda dışarı sızdırmaz.
    """
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()

    if gemini_key:
        engine_mode = "llm_gemini"
        active_model = (os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    elif openai_key:
        engine_mode = "llm_openai"
        active_model = (os.getenv("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL).strip() or DEFAULT_OPENAI_MODEL
    else:
        engine_mode = "deterministic_quant"
        active_model = "quantflux-deterministic-v4"

    with _CACHE_LOCK:
        cache_size = len(_CONTEXT_CACHE)

    if engine_mode == "llm_gemini":
        fallback_model = (
            FALLBACK_GEMINI_MODEL
            if active_model == DEFAULT_GEMINI_MODEL
            else next((m for m in EXTRA_GEMINI_FALLBACK_MODELS if m != active_model), FALLBACK_GEMINI_MODEL)
        )
    else:
        fallback_model = "quantflux-deterministic-v4"

    return {
        "status": "online",
        "engine_mode": engine_mode,
        "active_model": active_model,
        "fallback_model": fallback_model,
        "llm_configured": bool(gemini_key or openai_key),
        "supported_tools": list(SUPPORTED_COPILOT_TOOLS),
        "bist100_coverage": len(BIST_100_UNIVERSE),
        "cache_size": cache_size,
        "cache_ttl_seconds": CONTEXT_CACHE_TTL_SECONDS,
    }


@router.post("/chat", summary="Agentic EvalOps Destekli Doğrulanmış (Grounded) AI Copilot")
def copilot_chat(req: CopilotChatRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Tam Agentic Copilot orkestrasyon hattı:
      1. Şirket/ticker çıkarımı (3 şirkete kadar çoklu karşılaştırma desteği)
      2. Niyet (Intent) & sayısal parametre çıkarımı (`analyze_user_intent`)
      3. İlgili nicel araçların (`custom_stress`, `screener`, `multi_compare`, `context`) çalıştırılması
      4. LLM (Gemini 2.5 -> 2.0 fallback / OpenAI) veya zengin Markdown Deterministik Analist yanıtı
      5. EvalOps sayısal sadakat denetimi + Halüsinasyon Kalkanı
      6. Arayüz kontrol komutları (`ui_actions`) üretimi
    """
    t_start = time.perf_counter()
    clean_history = _sanitize_history(req.history)
    active_ticker = normalize_ticker(req.ticker or "THYAO")
    execution_trace: List[Dict[str, Any]] = []

    # 1. Entity / ticker extraction (supports up to 3 companies)
    t_nlu = time.perf_counter()
    mentioned_tickers = extract_tickers_from_message(req.message, db=db)

    # 2. Intent & parameter extraction
    nlu_info = analyze_user_intent(
        message=req.message,
        active_ticker=active_ticker,
        resolved_tickers=mentioned_tickers,
        history=clean_history,
    )
    intent = nlu_info["intent"]
    extracted_params = nlu_info["extracted_params"]

    is_comparison = intent == "compare" or len(mentioned_tickers) >= 2
    if is_comparison:
        compared_tickers: List[str] = (
            list(nlu_info["target_tickers"][:3])
            if len(nlu_info.get("target_tickers") or []) >= 2
            else mentioned_tickers[:3]
        )
    else:
        compared_tickers = []

    resolved_ticker = (
        compared_tickers[0]
        if compared_tickers
        else (mentioned_tickers[0] if mentioned_tickers else active_ticker)
    )
    is_pure_greeting = intent == "greeting" or _is_pure_greeting_or_smalltalk(req.message, mentioned_tickers)

    execution_trace.append(
        make_trace_entry(
            step="nlu_intent",
            title="Niyet ve Parametre Analizi",
            detail=(
                f"Niyet={intent}, Hedef={', '.join(compared_tickers) if compared_tickers else resolved_ticker}"
            ),
            duration_ms=max(1, int(round((time.perf_counter() - t_nlu) * 1000.0))),
            status="ok",
        )
    )

    # 3. Tool & grounded context execution
    tool_results: Dict[str, Any] = {}
    comparison_contexts: Dict[str, Dict[str, Any]] = {}
    audit_contexts: List[Dict[str, Any]] = []
    cache_hit = False

    if is_comparison and len(compared_tickers) >= 2:
        t_ctx = time.perf_counter()
        hits: List[bool] = []
        for t_sym in compared_tickers:
            c_ctx, c_hit = _ensure_ticker_context(t_sym, db=db)
            comparison_contexts[t_sym] = c_ctx
            hits.append(c_hit)
        primary_context = comparison_contexts[compared_tickers[0]]
        cache_hit = all(hits)
        execution_trace.append(
            make_trace_entry(
                step="context_grounding",
                title="Çoklu Şirket Finansal Bağlamı",
                detail=f"{', '.join(compared_tickers)} için doğrulanmış bağlamlar derlendi",
                duration_ms=max(1, int(round((time.perf_counter() - t_ctx) * 1000.0))),
                status="ok",
            )
        )
        compare_res = run_multi_compare_tool(
            tickers=compared_tickers,
            contexts=comparison_contexts,
            execution_trace=execution_trace,
        )
        tool_results["compare"] = compare_res
        audit_contexts = [comparison_contexts[t_sym] for t_sym in compared_tickers]
        llm_context: Dict[str, Any] = {
            "comparison_mode": True,
            "compared_tickers": compared_tickers,
            "companies": comparison_contexts,
            "tool_results": {"compare": {k: v for k, v in compare_res.items() if k != "execution_trace"}},
        }
    elif intent == "screener":
        screener_res = run_bist100_screener_tool(
            params=extracted_params,
            db=db,
            execution_trace=execution_trace,
        )
        tool_results["screener"] = screener_res
        primary_context, cache_hit = _ensure_ticker_context(active_ticker, db=db)
        audit_contexts = [primary_context]
        llm_context = {
            "screener_mode": True,
            "active_ticker": active_ticker,
            "tool_results": {"screener": {k: v for k, v in screener_res.items() if k != "execution_trace"}},
        }
    elif intent == "custom_stress":
        t_ctx = time.perf_counter()
        primary_context, cache_hit = _ensure_ticker_context(resolved_ticker, db=db)
        execution_trace.append(
            make_trace_entry(
                step="context_grounding",
                title="Doğrulanmış Finansal Bağlam",
                detail=f"{primary_context['ticker']} canlı finansal bağlamı ({'önbellekten' if cache_hit else 'taze'}) derlendi",
                duration_ms=max(1, int(round((time.perf_counter() - t_ctx) * 1000.0))),
                status="ok",
            )
        )
        custom_stress_res = run_custom_stress_tool(
            ticker=resolved_ticker,
            params=extracted_params,
            db=db,
            execution_trace=execution_trace,
        )
        tool_results["custom_stress"] = custom_stress_res
        audit_contexts = [primary_context]
        llm_context = {
            **primary_context,
            "tool_results": {
                "custom_stress": {k: v for k, v in custom_stress_res.items() if k != "execution_trace"}
            },
        }
    else:
        t_ctx = time.perf_counter()
        primary_context, cache_hit = _ensure_ticker_context(resolved_ticker, db=db)
        execution_trace.append(
            make_trace_entry(
                step="context_grounding",
                title="Doğrulanmış Finansal Bağlam",
                detail=f"{primary_context['ticker']} canlı finansal bağlamı ({'önbellekten' if cache_hit else 'taze'}) derlendi",
                duration_ms=max(1, int(round((time.perf_counter() - t_ctx) * 1000.0))),
                status="ok",
            )
        )
        audit_contexts = [primary_context]
        llm_context = primary_context

    # Pre-build ui_actions so ui_command deterministic reply can reflect them cleanly
    ui_actions = build_ui_actions(
        intent_info=nlu_info,
        resolved_ticker=resolved_ticker,
        active_ticker=active_ticker,
        compared_tickers=compared_tickers,
        execution_trace=execution_trace,
    )

    # 4. Reply generation (LLM if API key present, else rich deterministic Markdown analyst)
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()

    reply: Optional[str] = None
    mode = "deterministic_grounded"
    engine_mode = "deterministic_quant"

    if is_pure_greeting:
        reply = _render_natural_greeting(req.message, active_ticker)
        mode = "deterministic_grounded"
        engine_mode = "deterministic_quant"
    elif gemini_key:
        reply = _call_gemini(req.message, llm_context, gemini_key, history=clean_history)
        if reply:
            reply = _sanitize_llm_greeting_tone(reply)
            mode = "gemini_grounded"
            engine_mode = "llm_gemini"
    elif openai_key:
        reply = _call_openai(req.message, llm_context, openai_key, history=clean_history)
        if reply:
            reply = _sanitize_llm_greeting_tone(reply)
            mode = "openai_grounded"
            engine_mode = "llm_openai"

    if not reply:
        if is_pure_greeting:
            reply = _render_natural_greeting(req.message, active_ticker)
        elif is_comparison and "compare" in tool_results:
            reply = render_deterministic_multi_compare_reply(tool_results["compare"], comparison_contexts)
        elif intent == "screener" and "screener" in tool_results:
            reply = render_deterministic_screener_reply(tool_results["screener"])
        elif intent == "custom_stress" and tool_results.get("custom_stress", {}).get("available"):
            reply = render_deterministic_custom_stress_reply(tool_results["custom_stress"], primary_context)
        elif intent == "ui_command":
            reply = render_deterministic_ui_command_reply(nlu_info, primary_context, ui_actions)
        else:
            reply = render_deterministic_analyst_reply(
                req.message,
                primary_context,
                history=clean_history,
                intent_info=nlu_info,
            )
        mode = "deterministic_grounded"
        engine_mode = "deterministic_quant"

    # 5. EvalOps Faithfulness Audit + Hallucination Shield
    t_audit = time.perf_counter()
    audit_result = audit_copilot_response(
        reply=reply,
        contexts=audit_contexts,
        tool_results=tool_results or None,
        execution_trace=execution_trace,
    )
    reply, shield_triggered = apply_hallucination_shield(
        reply=reply,
        audit_result=audit_result,
        engine_mode=engine_mode,
    )
    execution_trace.append(
        make_trace_entry(
            step="evalops_audit",
            title="EvalOps Sayısal Sadakat Denetimi",
            detail=audit_result["audit_summary"],
            duration_ms=max(1, int(round((time.perf_counter() - t_audit) * 1000.0))),
            status="ok" if audit_result["faithfulness_check"] == "VERIFIED" else "warning",
        )
    )

    if is_comparison and comparison_contexts:
        all_sources: List[str] = []
        proxy_warnings: List[str] = []
        for t_sym in compared_tickers:
            src_i, warn_i = _extract_eval_sources_and_warnings(comparison_contexts[t_sym])
            all_sources.extend(src_i)
            proxy_warnings.extend([f"{t_sym}: {w}" for w in warn_i])
        grounded_sources = list(dict.fromkeys(all_sources + ["multi_compare_tool"]))
    else:
        grounded_sources, proxy_warnings = _extract_eval_sources_and_warnings(primary_context)
        if "custom_stress" in tool_results and "custom_stress_tool" not in grounded_sources:
            grounded_sources.append("custom_stress_tool")
        if "screener" in tool_results and "bist100_screener_tool" not in grounded_sources:
            grounded_sources.append("bist100_screener_tool")

    latency_ms = max(1, int(round((time.perf_counter() - t_start) * 1000.0)))

    eval_meta = build_eval_meta(
        engine_mode=engine_mode,
        grounded_sources=grounded_sources,
        proxy_warnings=proxy_warnings,
        audit_result=audit_result,
        context_cached=cache_hit,
        history_turns_used=len(clean_history),
        latency_ms=latency_ms,
        execution_trace=execution_trace,
        intent=intent,
        hallucination_shield_triggered=shield_triggered,
    )

    clean_tool_results = {
        k: {tk: tv for tk, tv in v.items() if tk != "execution_trace"}
        if isinstance(v, dict)
        else v
        for k, v in tool_results.items()
    }

    response_payload: Dict[str, Any] = {
        "ticker": primary_context["ticker"],
        "resolved_ticker": resolved_ticker,
        "compared_tickers": compared_tickers,
        "intent": intent,
        "extracted_params": extracted_params,
        "mode": mode,
        "reply": reply,
        "context": primary_context,
        "ui_actions": ui_actions,
        "tool_results": clean_tool_results,
        "execution_trace": execution_trace,
        "eval_meta": eval_meta,
    }
    if is_comparison and comparison_contexts:
        response_payload["comparison_contexts"] = comparison_contexts
    return response_payload
