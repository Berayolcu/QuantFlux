"""
QuantFlux Çoklu Ajanlı Yatırım Kurulu (Multi-Agent Investment Boardroom) Motoru.

BIST-100 hisseleri için 3 uzman ajanın (Değer & Büyüme Analisti, Risk & Stres Direktörü,
Baş Stratejist & EvalOps Hakemi) 3 aşamalı / 5 turluk canlı tartışma yürüttüğü,
opsiyonel özel makro şokları simüle edebilen ve tüm sayısal iddiaları `audit_copilot_response()`
ile denetleyen hibrit (Gemini LLM + Deterministik) kurumsal karar destek motoru.

Not: Üretilen kanaatler yatırım tavsiyesi (al/sat emri) değildir; nicel göstergelere dayalı
kurumsal karar destek çıktısıdır.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from backend.bist100_universe import get_bist100_map
from backend.company_data import CANONICAL_STATEMENTS
from backend.copilot.evalops import audit_copilot_response
from backend.copilot.nlu import analyze_user_intent
from backend.env_loader import load_project_dotenv
from backend.models import FinancialStatement, PriceBar
from backend.pipeline import normalize_ticker
from backend.routers.copilot import (
    DEFAULT_GEMINI_MODEL,
    EXTRA_GEMINI_FALLBACK_MODELS,
    FALLBACK_GEMINI_MODEL,
    _build_bist100_offline_context,
    _extract_eval_sources_and_warnings,
    _extract_gemini_text,
    clear_copilot_context_cache,
    collect_grounded_context,
)
from backend.stress_test import StressTestingEngine

# Ensure project-root `.env` (`GEMINI_API_KEY`) is loaded on module import
load_project_dotenv()

BOARDROOM_DISCLAIMER = (
    "Bu çıktı yatırım tavsiyesi değildir; QuantFlux kantitatif motorları ve EvalOps "
    "doğrulama katmanı üzerinden üretilen kurumsal karar destek kanaatidir."
)

BOARDROOM_AGENTS: List[Dict[str, Any]] = [
    {
        "id": "bull_analyst",
        "name": "Değer & Büyüme Analisti",
        "short_name": "Değer Analisti",
        "stance": "Fırsat Odaklı",
        "role_badge": "BULL / FIRSAT",
        "focus": "F/K, PD/DD, FD/FAVÖK iskontosu, ROE kârlılığı, Piotroski F-Score, Altman Z'' ve 30G trend",
    },
    {
        "id": "bear_risk",
        "name": "Risk & Stres Direktörü",
        "short_name": "Risk Direktörü",
        "stance": "Şüpheci / Risk Odaklı",
        "role_badge": "BEAR / RİSK",
        "focus": "Student's t %99 VaR/CVaR, Max Drawdown, CAPM sistematik risk, Event Study CAR, makro stres ve proxy uyarıları",
    },
    {
        "id": "chief_strategist",
        "name": "Baş Stratejist & EvalOps Hakemi",
        "short_name": "Baş Stratejist",
        "stance": "Kurumsal Karar Destek & Denetim",
        "role_badge": "HAKEM / EVALOPS",
        "focus": "Argüman ağırlıklandırma, EvalOps sayısal doğrulama mührü ve kurumsal izleme eşikleri",
    },
]

_AGENT_MAP: Dict[str, Dict[str, Any]] = {a["id"]: a for a in BOARDROOM_AGENTS}

_TURN_BLUEPRINTS: List[Dict[str, Any]] = [
    {
        "turn": 1,
        "round": 1,
        "phase": "opening",
        "phase_label": "Tur 1 — Açılış Fırsat Tezi",
        "agent_id": "bull_analyst",
    },
    {
        "turn": 2,
        "round": 1,
        "phase": "opening",
        "phase_label": "Tur 1 — Açılış Risk & Zayıflık Tezi",
        "agent_id": "bear_risk",
    },
    {
        "turn": 3,
        "round": 2,
        "phase": "rebuttal",
        "phase_label": "Tur 2 — Risk Direktörü'ne Karşı Yanıt",
        "agent_id": "bull_analyst",
    },
    {
        "turn": 4,
        "round": 2,
        "phase": "rebuttal",
        "phase_label": "Tur 2 — Değer Analisti'ne Karşı İtiraz",
        "agent_id": "bear_risk",
    },
    {
        "turn": 5,
        "round": 3,
        "phase": "verdict",
        "phase_label": "Tur 3 — Nihai Sentez & EvalOps Hakem Mührü",
        "agent_id": "chief_strategist",
    },
]

_JSON_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Safe Numeric & Formatting Helpers
# ---------------------------------------------------------------------------


def _safe_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
        if not math.isfinite(num):
            return default
        return num
    except (TypeError, ValueError):
        return default


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    if not math.isfinite(val):
        return lo
    return max(lo, min(hi, val))


def _fmt_num(val: Any, decimals: int = 2, suffix: str = "") -> str:
    num = _safe_float(val)
    if num is None:
        return "N/A"
    return f"{num:.{decimals}f}{suffix}"


def _fmt_pct(val: Any, decimals: int = 2, signed: bool = False) -> str:
    num = _safe_float(val)
    if num is None:
        return "N/A"
    sign = "+" if (signed and num > 0) else ""
    return f"{sign}%{num:.{decimals}f}"


def _fmt_shock_pct(val: float) -> str:
    sign = "+" if val > 0 else ("-" if val < 0 else "")
    mag = abs(val)
    num_str = f"{int(round(mag))}" if float(mag).is_integer() else f"{mag:.1f}"
    return f"{sign}%{num_str}"


def _fmt_shock_bps(val: float) -> str:
    sign = "+" if val > 0 else ("-" if val < 0 else "")
    mag = abs(val)
    num_str = f"{int(round(mag))}" if float(mag).is_integer() else f"{mag:.1f}"
    return f"{sign}{num_str} bps"


def _format_custom_shock_label(fx: float, rate_bps: float, demand: float) -> str:
    parts: List[str] = []
    if fx != 0.0:
        parts.append(f"Kur {_fmt_shock_pct(fx)}")
    if rate_bps != 0.0:
        parts.append(f"Faiz {_fmt_shock_bps(rate_bps)}")
    if demand != 0.0:
        parts.append(f"Talep {_fmt_shock_pct(demand)}")
    if not parts:
        return "Standart Makro Stres Çerçevesi"
    return "Özel Makro Şok (" + ", ".join(parts) + ")"


# ---------------------------------------------------------------------------
# Context Acquisition (with Auto-Sync for BIST-100 Tickers Missing in DB)
# ---------------------------------------------------------------------------


def _has_db_records(clean_ticker: str, db: Session) -> bool:
    try:
        has_stmt = (
            db.query(FinancialStatement.id)
            .filter(FinancialStatement.ticker == clean_ticker)
            .first()
            is not None
        )
        if has_stmt:
            return True
        has_bar = (
            db.query(PriceBar.id)
            .filter(PriceBar.ticker == clean_ticker)
            .first()
            is not None
        )
        return has_bar
    except Exception:
        return False


def _load_boardroom_context(ticker: str, db: Session) -> Dict[str, Any]:
    """
    Collects grounded quantitative context via `collect_grounded_context()`.
    If a BIST-100 ticker is not yet in SQLite (and not a preloaded canonical company),
    attempts a live `sync_bist_ticker_full()` first; if offline or unavailable, safely
    falls back to BIST-100 metadata without crashing.
    """
    clean_ticker = normalize_ticker(ticker or "THYAO")
    sync_note: Optional[str] = None
    bist100_map = get_bist100_map()

    if clean_ticker not in CANONICAL_STATEMENTS and not _has_db_records(clean_ticker, db):
        if clean_ticker in bist100_map:
            try:
                from backend.pipeline import sync_bist_ticker_full

                sync_res = sync_bist_ticker_full(clean_ticker, db=db)
                if isinstance(sync_res, dict) and sync_res.get("success"):
                    clear_copilot_context_cache(clean_ticker)
                else:
                    err_msg = (
                        sync_res.get("error") if isinstance(sync_res, dict) else None
                    ) or "canlı veri kaynağına ulaşılamadı"
                    sync_note = (
                        f"{clean_ticker} için yerel bilanço bulunamadı ve canlı BIST senkronizasyonu "
                        f"tamamlanamadı ({err_msg}); BIST-100 temel metaverisi ile değerlendirme yapılıyor."
                    )
            except Exception as exc:
                sync_note = (
                    f"{clean_ticker} için canlı BIST senkronizasyonu sırasında hata oluştu ({exc}); "
                    "BIST-100 temel metaverisi ile değerlendirme yapılıyor."
                )

            if sync_note and not _has_db_records(clean_ticker, db):
                return _build_bist100_offline_context(clean_ticker, db=db, sync_note=sync_note)

    ctx = copy.deepcopy(collect_grounded_context(clean_ticker, db=db, use_cache=True))
    if sync_note:
        ctx["live_sync_note"] = sync_note
    return ctx


# ---------------------------------------------------------------------------
# Optional Custom Macro Shock Execution
# ---------------------------------------------------------------------------


def _resolve_and_run_custom_shock(
    clean_ticker: str,
    base_ctx: Dict[str, Any],
    custom_question: Optional[str],
    fx_shock_pct: Optional[float],
    interest_shock_bps: Optional[float],
    demand_shock_pct: Optional[float],
    db: Session,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """
    Determines whether a custom macro shock should be applied (either from explicit
    numeric parameters or parsed from `custom_question` via NLU), runs
    `StressTestingEngine.simulate_stress_scenario()`, and returns:
        `(applied_shock_payload, custom_stress_summary_or_None)`
    """
    fx = _safe_float(fx_shock_pct)
    rate = _safe_float(interest_shock_bps)
    demand = _safe_float(demand_shock_pct)

    explicit_shock = any(v is not None and v != 0.0 for v in (fx, rate, demand))

    # If no explicit numeric shock was provided, check if custom_question specifies a shock
    if not explicit_shock and custom_question and custom_question.strip():
        try:
            nlu = analyze_user_intent(
                custom_question,
                active_ticker=clean_ticker,
                resolved_tickers=[clean_ticker],
            )
            if nlu.get("intent") == "custom_stress":
                nlu_params = nlu.get("extracted_params") or nlu.get("params") or {}
                n_fx = _safe_float(nlu_params.get("fx_shock_pct"), 0.0) or 0.0
                n_rate = _safe_float(nlu_params.get("interest_shock_bps"), 0.0) or 0.0
                n_demand = _safe_float(nlu_params.get("demand_shock_pct"), 0.0) or 0.0
                if any(v != 0.0 for v in (n_fx, n_rate, n_demand)):
                    fx, rate, demand = n_fx, n_rate, n_demand
                    explicit_shock = True
        except Exception:
            pass

    if not explicit_shock:
        base_stress = base_ctx.get("stress_test") if isinstance(base_ctx.get("stress_test"), dict) else {}
        return (
            {
                "is_custom": False,
                "fx_shock_pct": 0.0,
                "interest_shock_bps": 0.0,
                "demand_shock_pct": 0.0,
                "label": base_stress.get("scenario") or "Standart Kurumsal Baz & Makro Stres Çerçevesi",
                "stress_summary": base_stress if base_stress.get("available") else None,
            },
            None,
        )

    fx_val = round(fx or 0.0, 2)
    rate_val = round(rate or 0.0, 2)
    demand_val = round(demand or 0.0, 2)
    # Sign convention: demand_shock_pct = -20 means 20% contraction -> demand_contraction_pct = +20
    demand_contraction_pct = round(-demand_val, 2)
    label = _format_custom_shock_label(fx_val, rate_val, demand_val)

    sim = StressTestingEngine.simulate_stress_scenario(
        ticker=clean_ticker,
        cogs_increase_pct=0.0,
        fx_shock_pct=fx_val,
        interest_rate_hike_bps=rate_val,
        demand_contraction_pct=demand_contraction_pct,
        db=db,
    )
    sk = sim.get("kpis", {}) or {}
    custom_stress: Dict[str, Any] = {
        "available": True,
        "is_custom": True,
        "data_source": sim.get("data_source"),
        "scenario": label,
        "fx_shock_pct": fx_val,
        "interest_shock_bps": rate_val,
        "demand_shock_pct": demand_val,
        "demand_contraction_pct": demand_contraction_pct,
        "base_net_income_mrd": _safe_float(sk.get("base_net_income")),
        "stressed_net_income_mrd": _safe_float(sk.get("stressed_net_income")),
        "net_income_diff_mrd": _safe_float(sk.get("net_income_diff")),
        "net_income_diff_pct": _safe_float(sk.get("net_income_diff_pct")),
        "ebitda_diff_pct": _safe_float(sk.get("ebitda_diff_pct")),
        "tax_shield_mrd": _safe_float(sk.get("tax_shield")),
        "base_current_ratio": _safe_float(sk.get("base_current_ratio")),
        "stressed_current_ratio": _safe_float(sk.get("stressed_current_ratio")),
        "stressed_var_99_mrd": _safe_float(sk.get("stressed_var_99")),
        "stressed_cvar_99_mrd": _safe_float(sk.get("stressed_cvar_99")),
        "daily_volatility_pct": _safe_float(sk.get("daily_volatility_pct")),
        "stressed_daily_volatility_pct": _safe_float(sk.get("stressed_daily_volatility_pct")),
        "volatility_source": sk.get("volatility_source"),
        "liquidity_status": sk.get("liquidity_status"),
        "stress_status": sk.get("stress_status"),
    }

    applied_shock = {
        "is_custom": True,
        "fx_shock_pct": fx_val,
        "interest_shock_bps": rate_val,
        "demand_shock_pct": demand_val,
        "label": label,
        "stress_summary": custom_stress,
    }
    return applied_shock, custom_stress


# ---------------------------------------------------------------------------
# Deterministic Quantitative Scoring (NaN / Inf Protected)
# ---------------------------------------------------------------------------


def _verdict_from_score(consensus_score: float) -> Tuple[str, str]:
    if consensus_score >= 65.0:
        return "STRONG_POSITIVE", "YÜKSEK POZİTİF KANAAT"
    if consensus_score >= 42.0:
        return "BALANCED", "DENGELİ & SEÇİCİ KANAAT"
    return "DEFENSIVE", "DEFANSİF & YÜKSEK RİSK"


def _compute_boardroom_scores(
    ctx: Dict[str, Any],
    active_stress: Dict[str, Any],
    applied_shock: Dict[str, Any],
    proxy_warnings: List[str],
) -> Dict[str, Any]:
    """
    Deterministically computes `bull_score` (0–100), `bear_risk_score` (0–100),
    and weighted `consensus_score` (0–100) from real fundamental, risk, event-study,
    forecast, and active stress metrics. Fully NaN/Inf guarded.
    """
    multiples = ctx.get("multiples") or {}
    scoring = ctx.get("scoring") or {}
    kpis = ctx.get("kpis") or {}
    risk = ctx.get("risk_var") or {}
    es = ctx.get("event_study") or {}
    fc = ctx.get("forecast_30d") or {}

    fk = _safe_float(multiples.get("fk"))
    pddd = _safe_float(multiples.get("pddd"))
    fd_favok = _safe_float(multiples.get("fd_favok"))
    cari_oran = _safe_float(multiples.get("cari_oran"))
    net_borc_favok = _safe_float(multiples.get("net_borc_favok"))
    roe = _safe_float(multiples.get("roe_pct"))
    roa = _safe_float(multiples.get("roa_pct"))
    yoy_ni = _safe_float(kpis.get("net_income_yoy_pct"))

    pf_score = _safe_float(scoring.get("piotroski_score"))
    pf_max = _safe_float(scoring.get("piotroski_max"), 9.0) or 9.0
    az_score = _safe_float(scoring.get("altman_z_score"))

    # --- 1. BULL SCORE (Opportunity & Fundamental Strength: 0..100) ---
    bull = 50.0

    # Valuation discount (F/K, PD/DD, FD/FAVÖK)
    if fk is not None:
        if 0.0 < fk <= 8.0:
            bull += 11.0
        elif 8.0 < fk <= 14.0:
            bull += 6.0
        elif 14.0 < fk <= 22.0:
            bull += 1.0
        elif fk > 22.0:
            bull -= 5.0
        else:
            bull -= 9.0
    else:
        bull -= 4.0

    if pddd is not None:
        if 0.0 < pddd <= 1.2:
            bull += 7.0
        elif 1.2 < pddd <= 2.5:
            bull += 3.5
        elif pddd > 4.0:
            bull -= 4.0

    if fd_favok is not None:
        if 0.0 < fd_favok <= 6.5:
            bull += 6.0
        elif 6.5 < fd_favok <= 11.0:
            bull += 2.5
        elif fd_favok > 15.0:
            bull -= 4.0

    # Profitability & Earnings Growth
    if roe is not None:
        if roe >= 25.0:
            bull += 9.0
        elif roe >= 15.0:
            bull += 5.5
        elif roe >= 5.0:
            bull += 1.5
        else:
            bull -= 7.0

    if roa is not None and roa >= 6.0:
        bull += 2.5

    if yoy_ni is not None:
        if yoy_ni >= 20.0:
            bull += 5.0
        elif yoy_ni > 0.0:
            bull += 2.0
        elif yoy_ni < -15.0:
            bull -= 5.0

    # Balance Sheet Quality (Piotroski F-Score & Altman Z'')
    if pf_score is not None and pf_max > 0:
        pf_ratio = pf_score / pf_max
        bull += (pf_ratio - 0.5) * 16.0  # up to +8 / -8

    if az_score is not None:
        if az_score >= 2.6:
            bull += 6.5
        elif az_score >= 1.1:
            bull += 1.5
        else:
            bull -= 8.0

    # Liquidity & Leverage cushion
    if cari_oran is not None:
        if cari_oran >= 1.5:
            bull += 3.0
        elif cari_oran < 1.0:
            bull -= 4.0

    if net_borc_favok is not None:
        if net_borc_favok <= 1.5:
            bull += 3.0
        elif net_borc_favok >= 4.0:
            bull -= 5.0

    # 30D Forecast & Event Study Momentum
    if fc.get("available"):
        exp_ret = _safe_float(fc.get("expected_return_pct"))
        if exp_ret is not None:
            bull += _clamp(exp_ret * 0.6, -6.0, 7.0)

    if es.get("available"):
        car = _safe_float(es.get("total_car_pct"))
        if car is not None:
            bull += _clamp(car * 0.4, -4.0, 5.0)

    # --- 2. BEAR RISK SCORE (Tail Risk, Macro Stress & Fragility: 0..100) ---
    bear = 34.0

    # Market Risk & Tail VaR / CVaR / Drawdown / Systematic Risk
    if risk.get("available"):
        var99_t = _safe_float(risk.get("param_var_99_student_t_pct"))
        cvar99 = _safe_float(risk.get("cvar_99_pct"))
        max_dd = _safe_float(risk.get("max_drawdown_pct"))
        ann_vol = _safe_float(risk.get("annualized_volatility_pct"))
        sys_risk = _safe_float(risk.get("systematic_risk_pct"))
        beta = _safe_float(risk.get("market_beta"))

        if var99_t is not None:
            bear += _clamp((abs(var99_t) - 3.5) * 2.5, -3.0, 12.0)
        if cvar99 is not None:
            bear += _clamp((abs(cvar99) - 4.0) * 1.8, -2.0, 9.0)
        if max_dd is not None:
            bear += _clamp((abs(max_dd) - 15.0) * 0.35, -2.0, 11.0)
        if ann_vol is not None and ann_vol > 35.0:
            bear += _clamp((ann_vol - 35.0) * 0.25, 0.0, 7.0)
        if sys_risk is not None and sys_risk >= 45.0:
            bear += _clamp((sys_risk - 45.0) * 0.14, 0.0, 5.0)
        if beta is not None and beta > 1.1:
            bear += _clamp((beta - 1.1) * 8.0, 0.0, 5.0)

    # Event Study CAR & Surprise Risk
    if es.get("available"):
        car = _safe_float(es.get("total_car_pct"))
        if car is not None and car < 0.0:
            bear += _clamp(abs(car) * 0.65, 0.0, 7.0)

    # Balance Sheet Fragility
    if az_score is not None:
        if az_score < 1.1:
            bear += 12.0
        elif az_score < 2.6:
            bear += 4.5
        else:
            bear -= 3.5

    if pf_score is not None and pf_max > 0:
        pf_ratio = pf_score / pf_max
        if pf_ratio < 0.45:
            bear += 8.0
        elif pf_ratio >= 0.7:
            bear -= 3.0

    if cari_oran is not None and cari_oran < 1.0:
        bear += _clamp((1.0 - cari_oran) * 14.0, 1.5, 9.0)

    if net_borc_favok is not None and net_borc_favok > 2.5:
        bear += _clamp((net_borc_favok - 2.5) * 2.5, 0.0, 8.0)

    # Active Macro Stress Impact (Base standard stress OR Custom Shock!)
    if active_stress.get("available"):
        ni_diff_pct = _safe_float(active_stress.get("net_income_diff_pct"), 0.0) or 0.0
        stressed_ni = _safe_float(active_stress.get("stressed_net_income_mrd"))
        stressed_cr = _safe_float(active_stress.get("stressed_current_ratio"))
        base_cr = _safe_float(active_stress.get("base_current_ratio"))
        stressed_vol = _safe_float(active_stress.get("stressed_daily_volatility_pct"))
        base_vol = _safe_float(active_stress.get("daily_volatility_pct"))

        if ni_diff_pct < 0.0:
            bear += _clamp(abs(ni_diff_pct) * 0.22, 0.0, 18.0)
        elif ni_diff_pct > 5.0:
            bear -= _clamp(ni_diff_pct * 0.10, 0.0, 4.0)

        if stressed_ni is not None and stressed_ni < 0.0:
            bear += 8.5

        if stressed_cr is not None and stressed_cr < 1.0:
            bear += 4.5
        if stressed_cr is not None and base_cr is not None and stressed_cr < base_cr:
            bear += _clamp((base_cr - stressed_cr) * 10.0, 0.0, 5.0)

        if stressed_vol is not None and base_vol is not None and stressed_vol > base_vol:
            bear += _clamp((stressed_vol - base_vol) * 2.2, 0.0, 7.0)

    # Additional explicit custom shock severity calibration
    if applied_shock.get("is_custom"):
        fx_s = _safe_float(applied_shock.get("fx_shock_pct"), 0.0) or 0.0
        rate_s = _safe_float(applied_shock.get("interest_shock_bps"), 0.0) or 0.0
        demand_s = _safe_float(applied_shock.get("demand_shock_pct"), 0.0) or 0.0

        # Adverse macro shock intensity (FX depreciation, rate hike, negative demand)
        adverse_intensity = (
            max(0.0, fx_s) * 0.18
            + max(0.0, rate_s) / 100.0 * 0.9
            + max(0.0, -demand_s) * 0.45
        )
        # Positive relief (rate cut, positive demand expansion)
        relief_intensity = (
            max(0.0, -rate_s) / 100.0 * 0.5
            + max(0.0, demand_s) * 0.25
        )
        net_shock_pressure = adverse_intensity - relief_intensity

        if net_shock_pressure > 0.0:
            bear += _clamp(net_shock_pressure * 0.65, 0.0, 18.0)
            bull -= _clamp(net_shock_pressure * 0.40, 0.0, 14.0)
        elif net_shock_pressure < 0.0:
            bear -= _clamp(abs(net_shock_pressure) * 0.35, 0.0, 8.0)
            bull += _clamp(abs(net_shock_pressure) * 0.30, 0.0, 7.0)

    # Data transparency / proxy & fallback uncertainty
    if ctx.get("data_source") == "bist100_universe_fallback":
        bear += 10.0
        bull -= 6.0
    elif proxy_warnings:
        bear += min(5.0, len(proxy_warnings) * 0.9)

    bull_score = round(_clamp(bull, 0.0, 100.0), 1)
    bear_risk_score = round(_clamp(bear, 0.0, 100.0), 1)
    consensus_score = round(_clamp(0.55 * bull_score + 0.45 * (100.0 - bear_risk_score), 0.0, 100.0), 1)
    verdict_code, verdict_label = _verdict_from_score(consensus_score)

    return {
        "score": consensus_score,
        "bull_score": bull_score,
        "bear_risk_score": bear_risk_score,
        "verdict_code": verdict_code,
        "verdict_label": verdict_label,
    }


# ---------------------------------------------------------------------------
# Evidence Badges, Catalysts, Risks & Watch Triggers (Strictly Grounded)
# ---------------------------------------------------------------------------


def _build_evidence_badges(
    ctx: Dict[str, Any],
    active_stress: Dict[str, Any],
    scores: Dict[str, Any],
    proxy_warnings: List[str],
) -> Dict[int, List[Dict[str, str]]]:
    """Builds 3 verified numeric evidence badges per turn strictly from grounded context."""
    m = ctx.get("multiples") or {}
    sc = ctx.get("scoring") or {}
    rk = ctx.get("risk_var") or {}
    es = ctx.get("event_study") or {}
    fc = ctx.get("forecast_30d") or {}
    kpis = ctx.get("kpis") or {}

    fk = _safe_float(m.get("fk"))
    pddd = _safe_float(m.get("pddd"))
    fd_favok = _safe_float(m.get("fd_favok"))
    roe = _safe_float(m.get("roe_pct"))
    cari_oran = _safe_float(m.get("cari_oran"))
    pf_score = _safe_float(sc.get("piotroski_score"))
    pf_max = int(_safe_float(sc.get("piotroski_max"), 9.0) or 9)
    az_score = _safe_float(sc.get("altman_z_score"))
    exp_ret = _safe_float(fc.get("expected_return_pct")) if fc.get("available") else None

    var99_t = _safe_float(rk.get("param_var_99_student_t_pct")) if rk.get("available") else None
    cvar99 = _safe_float(rk.get("cvar_99_pct")) if rk.get("available") else None
    max_dd = _safe_float(rk.get("max_drawdown_pct")) if rk.get("available") else None
    sys_risk = _safe_float(rk.get("systematic_risk_pct")) if rk.get("available") else None
    car_pct = _safe_float(es.get("total_car_pct")) if es.get("available") else None

    ni_diff = _safe_float(active_stress.get("net_income_diff_pct")) if active_stress.get("available") else None
    stressed_cr = _safe_float(active_stress.get("stressed_current_ratio")) if active_stress.get("available") else None
    stressed_var = _safe_float(active_stress.get("stressed_var_99_mrd")) if active_stress.get("available") else None

    # Turn 1 (Bull Opening — 3 badges)
    t1: List[Dict[str, str]] = [
        {
            "label": "F/K & PD/DD",
            "value": f"{_fmt_num(fk, 2, 'x')} / {_fmt_num(pddd, 2, 'x')}",
            "tone": "positive" if (fk is not None and fk > 0) else "neutral",
        },
        {
            "label": "ROE Kârlılık",
            "value": _fmt_pct(roe, 2),
            "tone": "positive" if (roe is not None and roe > 0) else "neutral",
        },
        {
            "label": "Piotroski F-Score",
            "value": f"{int(round(pf_score))}/{pf_max}" if pf_score is not None else "N/A",
            "tone": "positive" if (pf_score is not None and pf_score >= 5) else "neutral",
        },
    ]

    # Turn 2 (Bear Opening — 3 badges)
    t2: List[Dict[str, str]] = [
        {
            "label": "Student's t %99 VaR",
            "value": _fmt_pct(var99_t, 2) if var99_t is not None else "N/A",
            "tone": "negative" if var99_t is not None else "neutral",
        },
        {
            "label": "Max Drawdown",
            "value": _fmt_pct(max_dd, 2) if max_dd is not None else "N/A",
            "tone": "negative" if max_dd is not None else "neutral",
        },
        {
            "label": "Stres Net Kâr Etkisi",
            "value": _fmt_pct(ni_diff, 1, signed=True) if ni_diff is not None else "N/A",
            "tone": "negative" if (ni_diff is not None and ni_diff < 0) else "neutral",
        },
    ]

    # Turn 3 (Bull Rebuttal — 3 badges)
    t3: List[Dict[str, str]] = [
        {
            "label": "FD/FAVÖK",
            "value": _fmt_num(fd_favok, 2, "x"),
            "tone": "positive" if (fd_favok is not None and fd_favok > 0) else "neutral",
        },
        {
            "label": "Altman Z'' Skoru",
            "value": _fmt_num(az_score, 2),
            "tone": "positive" if (az_score is not None and az_score >= 2.6) else "neutral",
        },
        {
            "label": "30G Tahmin Trendi" if exp_ret is not None else "Cari Oran",
            "value": _fmt_pct(exp_ret, 2, signed=True) if exp_ret is not None else _fmt_num(cari_oran, 2, "x"),
            "tone": "positive" if ((exp_ret is not None and exp_ret > 0) or (exp_ret is None and cari_oran is not None and cari_oran >= 1.0)) else "neutral",
        },
    ]

    # Turn 4 (Bear Rebuttal — 3 badges)
    t4: List[Dict[str, str]] = [
        {
            "label": "CVaR %99 (Kuyruk)",
            "value": _fmt_pct(cvar99, 2) if cvar99 is not None else "N/A",
            "tone": "negative" if cvar99 is not None else "neutral",
        },
        {
            "label": "Stres Cari Oran" if stressed_cr is not None else "CAPM Sistematik Risk",
            "value": _fmt_num(stressed_cr, 2, "x") if stressed_cr is not None else _fmt_pct(sys_risk, 1),
            "tone": "negative" if ((stressed_cr is not None and stressed_cr < 1.0) or sys_risk is not None) else "neutral",
        },
        {
            "label": "Stres %99 VaR" if stressed_var is not None else ("Event Study CAR" if car_pct is not None else "Proxy Uyarı Sayısı"),
            "value": (
                f"₺{stressed_var:.2f} Mrd"
                if stressed_var is not None
                else (_fmt_pct(car_pct, 2, signed=True) if car_pct is not None else f"{len(proxy_warnings)}")
            ),
            "tone": "negative",
        },
    ]

    # Turn 5 (Chief Strategist & EvalOps Verdict — 3 badges)
    tone_verdict = (
        "positive"
        if scores["verdict_code"] == "STRONG_POSITIVE"
        else ("negative" if scores["verdict_code"] == "DEFENSIVE" else "neutral")
    )
    t5: List[Dict[str, str]] = [
        {
            "label": "Kurul Konsensüs Skoru",
            "value": f"{scores['score']:.1f}/100",
            "tone": tone_verdict,
        },
        {
            "label": "Fırsat / Risk Dengesi",
            "value": f"{scores['bull_score']:.1f} / {scores['bear_risk_score']:.1f}",
            "tone": "neutral",
        },
        {
            "label": "Dönem / Fiyat",
            "value": (
                f"{ctx.get('latest_period') or 'N/A'} | "
                f"{_fmt_num(ctx.get('price_try'), 2, ' TL')}"
                if ctx.get("price_try") is not None
                else (ctx.get("latest_period") or kpis.get("net_income") or "N/A")
            ),
            "tone": "neutral",
        },
    ]

    return {1: t1, 2: t2, 3: t3, 4: t4, 5: t5}


def _build_consensus_bullets(
    ctx: Dict[str, Any],
    active_stress: Dict[str, Any],
    applied_shock: Dict[str, Any],
    proxy_warnings: List[str],
) -> Tuple[List[str], List[str], List[str]]:
    """Builds grounded `key_catalysts`, `key_risks`, and `watch_triggers` lists."""
    m = ctx.get("multiples") or {}
    sc = ctx.get("scoring") or {}
    rk = ctx.get("risk_var") or {}
    es = ctx.get("event_study") or {}
    fc = ctx.get("forecast_30d") or {}
    kpis = ctx.get("kpis") or {}

    catalysts: List[str] = []
    risks: List[str] = []
    triggers: List[str] = []

    fk = _safe_float(m.get("fk"))
    pddd = _safe_float(m.get("pddd"))
    fd_favok = _safe_float(m.get("fd_favok"))
    roe = _safe_float(m.get("roe_pct"))
    cari_oran = _safe_float(m.get("cari_oran"))
    pf_score = _safe_float(sc.get("piotroski_score"))
    pf_max = int(_safe_float(sc.get("piotroski_max"), 9.0) or 9)
    az_score = _safe_float(sc.get("altman_z_score"))
    az_zone = sc.get("altman_zone") or "N/A"

    if fk is not None or pddd is not None:
        catalysts.append(
            f"Temel değerleme çarpanları: F/K {_fmt_num(fk, 2, 'x')}, PD/DD {_fmt_num(pddd, 2, 'x')} ve FD/FAVÖK {_fmt_num(fd_favok, 2, 'x')}."
        )
    if roe is not None:
        catalysts.append(
            f"Özkaynak kârlılığı (ROE) {_fmt_pct(roe, 2)} ve son dönem net kârı {kpis.get('net_income') or 'N/A'}."
        )
    if pf_score is not None or az_score is not None:
        catalysts.append(
            f"Bilanço kalite skoru Piotroski {int(round(pf_score)) if pf_score is not None else 'N/A'}/{pf_max} ve Altman Z'' {_fmt_num(az_score, 2)} ({az_zone})."
        )
    if fc.get("available") and _safe_float(fc.get("expected_return_pct")) is not None:
        catalysts.append(
            f"30G zaman serisi projeksiyonu hedef fiyat {_fmt_num(fc.get('target_price'), 2, ' TL')} ({_fmt_pct(fc.get('expected_return_pct'), 2, signed=True)})."
        )
    if not catalysts:
        catalysts.append(
            f"{ctx.get('company_name') or ctx.get('ticker')} ({ctx.get('sector') or 'BIST'}) için temel bilanço verileri güncellendikçe çarpan bazlı katalizörler netleşecektir."
        )

    if rk.get("available"):
        risks.append(
            f"Kuyruk ve piyasa riski: Student's t %99 VaR {_fmt_pct(rk.get('param_var_99_student_t_pct'), 2)}, "
            f"CVaR %99 {_fmt_pct(rk.get('cvar_99_pct'), 2)} ve Max Drawdown {_fmt_pct(rk.get('max_drawdown_pct'), 2)}."
        )
        if _safe_float(rk.get("systematic_risk_pct")) is not None:
            risks.append(
                f"CAPM sistematik risk payı {_fmt_pct(rk.get('systematic_risk_pct'), 1)} (Beta: {_fmt_num(rk.get('market_beta'), 2)})."
            )
    if active_stress.get("available"):
        risks.append(
            f"{active_stress.get('scenario') or applied_shock.get('label')} altında Net Kâr değişimi "
            f"{_fmt_pct(active_stress.get('net_income_diff_pct'), 1, signed=True)} "
            f"(stresli Net Kâr ₺{_fmt_num(active_stress.get('stressed_net_income_mrd'), 2)} Mrd, "
            f"Cari Oran {_fmt_num(active_stress.get('stressed_current_ratio'), 2, 'x')})."
        )
    if es.get("available") and _safe_float(es.get("total_car_pct")) is not None:
        risks.append(
            f"Bilanço olay çalışması ({es.get('quarter') or 'son dönem'}) toplam CAR {_fmt_pct(es.get('total_car_pct'), 2, signed=True)} ve SUE {_fmt_num(es.get('sue'), 2)}."
        )
    if proxy_warnings:
        risks.append(f"Veri şeffaflığı notu: {proxy_warnings[0]}.")
    if not risks:
        risks.append("Bilanço veya tarihsel fiyat serisi eksikliği nedeniyle istatistiksel risk marjı yüksek izlenmelidir.")

    # Watch triggers (grounded, using only structural constants 1.0, 2.6, 5, 9 or context values)
    triggers.append(
        f"Likidite eşiği: Cari Oran (mevcut {_fmt_num(cari_oran, 2, 'x')}) 1.0x kritik eşiğinin üzerinde tutulmalı."
    )
    triggers.append(
        f"Bilanço sağlamlığı: Altman Z'' ({_fmt_num(az_score, 2)}) 2.6 güvenli bölge eşiği ve Piotroski F-Score ({int(round(pf_score)) if pf_score is not None else 'N/A'}/{pf_max}) yakından izlenmeli."
    )
    if active_stress.get("available"):
        triggers.append(
            f"Makro stres dayanıklılığı: Stres altında Net Kâr (₺{_fmt_num(active_stress.get('stressed_net_income_mrd'), 2)} Mrd) pozitif bölgede ve %99 VaR (₺{_fmt_num(active_stress.get('stressed_var_99_mrd'), 2)} Mrd) kontrol altında kalmalı."
        )
    else:
        triggers.append(
            "Veri kapsamı: Güncel çeyreklik bilanço ve günlük BIST fiyat barları senkronize edilerek stres testi yenilenmeli."
        )

    return catalysts[:4], risks[:4], triggers[:3]


# ---------------------------------------------------------------------------
# Deterministic 5-Turn Debate Generator (100% Grounded, Zero Hallucination)
# ---------------------------------------------------------------------------


def _build_deterministic_turns(
    ctx: Dict[str, Any],
    active_stress: Dict[str, Any],
    applied_shock: Dict[str, Any],
    scores: Dict[str, Any],
    proxy_warnings: List[str],
    custom_question: Optional[str],
    badges_by_turn: Dict[int, List[Dict[str, str]]],
) -> List[Dict[str, Any]]:
    """
    Produces a rich, institutional Turkish 5-turn boardroom debate using ONLY verified
    numbers from `ctx`, `active_stress`, and `scores` (plus EvalOps structural constants),
    guaranteeing 100% numerical faithfulness.
    """
    ticker = ctx.get("ticker") or "BIST"
    company = ctx.get("company_name") or ticker
    sector = ctx.get("sector") or "BIST"
    period = ctx.get("latest_period") or "N/A"
    price_str = _fmt_num(ctx.get("price_try"), 2, " TL")
    ds_label = ctx.get("data_source_label") or "YEREL DEMO"

    m = ctx.get("multiples") or {}
    sc = ctx.get("scoring") or {}
    rk = ctx.get("risk_var") or {}
    es = ctx.get("event_study") or {}
    fc = ctx.get("forecast_30d") or {}
    kpis = ctx.get("kpis") or {}

    fk = _fmt_num(m.get("fk"), 2, "x")
    pddd = _fmt_num(m.get("pddd"), 2, "x")
    fd_favok = _fmt_num(m.get("fd_favok"), 2, "x")
    roe = _fmt_pct(m.get("roe_pct"), 2)
    roa = _fmt_pct(m.get("roa_pct"), 2)
    cari_oran = _fmt_num(m.get("cari_oran"), 2, "x")
    net_borc_favok = _fmt_num(m.get("net_borc_favok"), 2, "x")

    pf_raw = _safe_float(sc.get("piotroski_score"))
    pf_max = int(_safe_float(sc.get("piotroski_max"), 9.0) or 9)
    pf_str = f"{int(round(pf_raw))}/{pf_max}" if pf_raw is not None else "N/A"
    az_str = _fmt_num(sc.get("altman_z_score"), 2)
    az_zone = sc.get("altman_zone") or "N/A"

    # Turn 1: Bull Analyst Opening
    t1_parts = [
        f"{company} ({ticker}, {sector}) için {period} dönem bilançosu ve {price_str} kapanış fiyatı "
        f"({ds_label}) baz alındığında değerleme ve kârlılık cephesinde somut bir fırsat zemini görüyoruz.",
        f"Hisse F/K {fk}, PD/DD {pddd} ve FD/FAVÖK {fd_favok} çarpanlarıyla işlem görürken, "
        f"özkaynak kârlılığı (ROE) {roe} ve aktif kârlılığı (ROA) {roa} seviyesinde gerçekleşmiştir.",
        f"Bilanço kalitesi tarafında Piotroski F-Score {pf_str} düzeyinde olup, Altman Z'' skoru {az_str} ile "
        f"'{az_zone}' bölgesini işaret etmektedir; son dönem net kârı {kpis.get('net_income') or 'N/A'} "
        f"ve FAVÖK {kpis.get('ebitda') or 'N/A'} düzeyindedir.",
    ]
    if fc.get("available") and _safe_float(fc.get("expected_return_pct")) is not None:
        t1_parts.append(
            f"Ayrıca 30G deterministik zaman serisi modeli {_fmt_num(fc.get('target_price'), 2, ' TL')} hedef seviyesi "
            f"ile {_fmt_pct(fc.get('expected_return_pct'), 2, signed=True)} yönlü getiri projeksiyonu üretmektedir."
        )
    if applied_shock.get("is_custom"):
        t1_parts.append(
            f"Kurul gündemindeki {applied_shock['label']} senaryosu altında dahi şirketin mevcut bilanço ölçeği "
            f"ve operasyonel kârlılık tamponu orta vadeli değerleme çıpasını korumaktadır."
        )

    # Turn 2: Bear Risk Director Opening
    t2_parts = [
        f"Değer Analisti'nin çarpan vurgusuna doğrudan itiraz ediyorum: {ticker} cephesinde kuyruk riski, "
        f"sistematik piyasa hassasiyeti ve makro stres erimesi göz ardı edilemez.",
    ]
    if rk.get("available"):
        t2_parts.append(
            f"Gerçek fiyat serisi üzerinde Student's t %99 günlük VaR {_fmt_pct(rk.get('param_var_99_student_t_pct'), 2)}, "
            f"beklenen kuyruk kaybı (CVaR %99) {_fmt_pct(rk.get('cvar_99_pct'), 2)} ve tarihsel Max Drawdown "
            f"{_fmt_pct(rk.get('max_drawdown_pct'), 2)} düzeyindedir; CAPM sistematik risk payı "
            f"{_fmt_pct(rk.get('systematic_risk_pct'), 1)} (Beta: {_fmt_num(rk.get('market_beta'), 2)}) olarak ölçülmektedir."
        )
    else:
        t2_parts.append(
            f"{ticker} için tarihsel fiyat serisi risk motoru verisi sınırlı olduğundan piyasa kuyruk riski belirsizliği yüksektir."
        )

    if active_stress.get("available"):
        t2_parts.append(
            f"{active_stress.get('scenario') or applied_shock['label']} simülasyonunda yıllıklandırılmış Net Kâr "
            f"₺{_fmt_num(active_stress.get('base_net_income_mrd'), 2)} Mrd seviyesinden "
            f"₺{_fmt_num(active_stress.get('stressed_net_income_mrd'), 2)} Mrd seviyesine "
            f"({_fmt_pct(active_stress.get('net_income_diff_pct'), 1, signed=True)}) hareket etmekte, "
            f"Cari Oran {_fmt_num(active_stress.get('base_current_ratio'), 2, 'x')} düzeyinden "
            f"{_fmt_num(active_stress.get('stressed_current_ratio'), 2, 'x')} seviyesine gerilemektedir."
        )
    if es.get("available") and _safe_float(es.get("total_car_pct")) is not None:
        t2_parts.append(
            f"Olay çalışmasında ({es.get('quarter') or 'son bilanço'}) kümülatif anormal getiri (CAR) "
            f"{_fmt_pct(es.get('total_car_pct'), 2, signed=True)} ve t-istatistiği {_fmt_num(es.get('t_stat'), 2)} olarak gözlenmiştir."
        )
    if proxy_warnings:
        t2_parts.append(
            f"Veri kalitesi uyarısı olarak değerlendirmede şu proxy/eksik veri notları bulunmaktadır: "
            f"{'; '.join(proxy_warnings[:2])}."
        )

    # Turn 3: Bull Analyst Rebuttal
    t3_parts = [
        f"Risk Direktörü'nün volatilite ve stres vurgusu önemlidir; ancak mevcut piyasa fiyatlaması "
        f"bu makro baskıların önemli bir bölümünü F/K {fk}, PD/DD {pddd} ve FD/FAVÖK {fd_favok} çarpanlarına zaten yansıtmaktadır.",
        f"Şirketin özkaynak tabanı {kpis.get('equity') or 'N/A'}, cari oranı {cari_oran} ve Net Borç/FAVÖK oranı "
        f"{net_borc_favok} düzeyindedir; bu yapı nakit üretimi ve bilanço tamponu açısından savunma hattı oluşturmaktadır.",
    ]
    if active_stress.get("available"):
        t3_parts.append(
            f"Aktif stres testinde dahi FAVÖK değişimi {_fmt_pct(active_stress.get('ebitda_diff_pct'), 1, signed=True)} "
            f"ve vergi kalkanı etkisi ₺{_fmt_num(active_stress.get('tax_shield_mrd'), 2)} Mrd ile şokun net kâr üzerindeki "
            f"darbesini kısmen yumuşatmaktadır; Altman Z'' ({az_str}) ve ROE ({roe}) uzun vadeli değer tezini desteklemektedir."
        )
    else:
        t3_parts.append(
            f"Altman Z'' ({az_str}) ve Piotroski F-Score ({pf_str}) göstergeleri, kısa vadeli piyasa dalgalanmalarının "
            f"ötesinde temel bilanço dayanıklılığına işaret etmektedir."
        )

    # Turn 4: Bear Risk Director Rebuttal
    t4_parts = [
        f"Çarpan iskontosu tek başına aşağı yönlü kuyruk riskini ortadan kaldırmaz; özellikle stres dönemlerinde "
        f"kârlılık marjları hızla daraldığında tarihsel çarpanlar yanıltıcı olabilir.",
    ]
    if active_stress.get("available"):
        t4_parts.append(
            f"Aktif senaryoda stres altındaki %99 VaR ₺{_fmt_num(active_stress.get('stressed_var_99_mrd'), 2)} Mrd, "
            f"stres CVaR %99 ise ₺{_fmt_num(active_stress.get('stressed_cvar_99_mrd'), 2)} Mrd düzeyine ulaşmakta "
            f"ve stres durumu '{active_stress.get('stress_status') or 'N/A'}' olarak sınıflandırılmaktadır."
        )
    if rk.get("available"):
        t4_parts.append(
            f"Yıllıklandırılmış volatilite {_fmt_pct(rk.get('annualized_volatility_pct'), 2)} ve "
            f"EWMA volatilite {_fmt_pct(rk.get('ewma_annualized_volatility_pct'), 2)} iken, "
            f"olası bir derin satış dalgasında {_fmt_pct(rk.get('max_drawdown_pct'), 2)} ölçeğindeki düşüş riskine karşı "
            f"pozisyon boyutlandırması ve likidite disiplini şarttır."
        )
    if proxy_warnings:
        t4_parts.append(
            f"Ayrıca proxy varsayımları ({proxy_warnings[0]}) nedeniyle model belirsizliği ek ihtiyat payı gerektirmektedir."
        )

    # Turn 5: Chief Strategist & EvalOps Referee Synthesis
    q_clause = (
        "Kurula iletilen özel soru ve makro senaryo çerçevesi dikkate alınarak iki tezin nicel ağırlıklandırması tamamlanmıştır. "
        if (custom_question and custom_question.strip())
        else "Her iki uzman ajanın temel değerleme ve kantitatif risk argümanları ağırlıklandırılmıştır. "
    )
    t5_parts = [
        f"{q_clause}{company} ({ticker}) için Fırsat Skoru {scores['bull_score']:.1f}/100, "
        f"Risk & Stres Skoru {scores['bear_risk_score']:.1f}/100 olarak hesaplanmış; ağırlıklı Kurul Konsensüs Skoru "
        f"{scores['score']:.1f}/100 ile '{scores['verdict_label']}' kanaatine ulaşılmıştır.",
        f"Kurumsal izleme şartları: Cari Oran ({cari_oran}) 1.0x eşiğinin üzerinde korunmalı, "
        f"Altman Z'' ({az_str}) 2.6 güvenli bölge eşiği ile Piotroski F-Score ({pf_str}) takip edilmelidir.",
    ]
    if active_stress.get("available"):
        t5_parts.append(
            f"Makro şok tarafında {active_stress.get('scenario') or applied_shock['label']} altında stresli Net Kâr "
            f"(₺{_fmt_num(active_stress.get('stressed_net_income_mrd'), 2)} Mrd) ve stresli Cari Oran "
            f"({_fmt_num(active_stress.get('stressed_current_ratio'), 2, 'x')}) ana erken uyarı göstergeleridir."
        )
    t5_parts.append(
        "EvalOps Hakem Mührü: Kurul tartışmasındaki tüm sayısal ifadeler canlı QuantFlux motor bağlamıyla "
        "bağımsız olarak denetlenmiştir. Bu değerlendirme yatırım tavsiyesi değildir; kurumsal karar destek kanaatidir."
    )

    headlines = {
        1: f"{ticker} Temel Değerleme & Bilanço Fırsat Tezi",
        2: f"{ticker} Kuyruk Riski, Stres Erimesi & Veri Şeffaflığı İtirazı",
        3: "Çarpan İskontosu ve Bilanço Tamponuyla Karşı Yanıt",
        4: "Stres Altında Kuyruk Riski ve Likidite Baskısı İtirazı",
        5: f"Kurul Nihai Kanaati: {scores['verdict_label']} ({scores['score']:.1f}/100)",
    }
    bodies = {
        1: " ".join(t1_parts),
        2: " ".join(t2_parts),
        3: " ".join(t3_parts),
        4: " ".join(t4_parts),
        5: " ".join(t5_parts),
    }

    turns: List[Dict[str, Any]] = []
    for bp in _TURN_BLUEPRINTS:
        t_num = bp["turn"]
        agent = _AGENT_MAP[bp["agent_id"]]
        turns.append(
            {
                "turn": t_num,
                "round": bp["round"],
                "phase": bp["phase"],
                "phase_label": bp["phase_label"],
                "agent_id": agent["id"],
                "agent_name": agent["name"],
                "stance": agent["stance"],
                "headline": headlines[t_num],
                "message": bodies[t_num],
                "evidence_badges": badges_by_turn[t_num],
            }
        )
    return turns


# ---------------------------------------------------------------------------
# Hybrid Gemini Structured JSON Call (Single Fast Call + Graceful Fallback)
# ---------------------------------------------------------------------------


def _parse_gemini_turns_json(raw_text: str) -> Optional[Dict[int, Dict[str, str]]]:
    """Parses Gemini JSON response into `{1: {headline, message}, ..., 5: ...}` or returns None."""
    if not raw_text or not str(raw_text).strip():
        return None
    cleaned = _JSON_FENCE_RE.sub("", raw_text.strip()).strip()
    try:
        parsed = json.loads(cleaned)
    except (ValueError, TypeError):
        # Attempt to recover JSON object substring if surrounded by text
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end == -1 or end <= start:
            return None
        try:
            parsed = json.loads(cleaned[start : end + 1])
        except (ValueError, TypeError):
            return None

    if not isinstance(parsed, dict):
        return None
    raw_turns = parsed.get("turns")
    if not isinstance(raw_turns, list) or len(raw_turns) < 5:
        return None

    result: Dict[int, Dict[str, str]] = {}
    for item in raw_turns:
        if not isinstance(item, dict):
            continue
        t_num = item.get("turn")
        try:
            t_idx = int(t_num)
        except (TypeError, ValueError):
            continue
        if t_idx not in (1, 2, 3, 4, 5):
            continue
        msg = str(item.get("message") or "").strip()
        headline = str(item.get("headline") or "").strip()
        if len(msg) < 25:
            return None
        result[t_idx] = {"headline": headline, "message": msg}

    if len(result) != 5:
        return None
    return result


def _call_gemini_boardroom(
    ctx: Dict[str, Any],
    active_stress: Dict[str, Any],
    applied_shock: Dict[str, Any],
    scores: Dict[str, Any],
    proxy_warnings: List[str],
    custom_question: Optional[str],
    api_key: str,
) -> Optional[Dict[int, Dict[str, str]]]:
    """
    Executes a single fast structured JSON Gemini call to generate rich natural Turkish
    debate speeches for all 5 boardroom turns strictly grounded in verified JSON context.
    Returns None on any network/HTTP/quota/parsing error so the engine silently falls back.
    """
    clean_key = (api_key or "").strip()
    if not clean_key:
        return None

    primary_model = (os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    if primary_model == DEFAULT_GEMINI_MODEL:
        candidate_models = [primary_model, FALLBACK_GEMINI_MODEL, *EXTRA_GEMINI_FALLBACK_MODELS]
    else:
        candidate_models = [primary_model, *EXTRA_GEMINI_FALLBACK_MODELS, FALLBACK_GEMINI_MODEL]
    models_to_try = list(dict.fromkeys(m for m in candidate_models if m))

    compact_payload = {
        "ticker": ctx.get("ticker"),
        "company_name": ctx.get("company_name"),
        "sector": ctx.get("sector"),
        "latest_period": ctx.get("latest_period"),
        "price_try": ctx.get("price_try"),
        "data_source_label": ctx.get("data_source_label"),
        "kpis": ctx.get("kpis"),
        "multiples": ctx.get("multiples"),
        "scoring": ctx.get("scoring"),
        "risk_var": ctx.get("risk_var"),
        "event_study": ctx.get("event_study"),
        "forecast_30d": ctx.get("forecast_30d"),
        "active_stress": active_stress,
        "applied_shock": {
            "is_custom": applied_shock.get("is_custom"),
            "label": applied_shock.get("label"),
            "fx_shock_pct": applied_shock.get("fx_shock_pct"),
            "interest_shock_bps": applied_shock.get("interest_shock_bps"),
            "demand_shock_pct": applied_shock.get("demand_shock_pct"),
        },
        "boardroom_scores": scores,
        "proxy_warnings": proxy_warnings,
        "custom_question": custom_question,
    }

    system_prompt = (
        "Sen QuantFlux Çoklu Ajanlı Yatırım Kurulu (Boardroom) simülatörüsün. "
        "3 uzman ajanın (Tur 1: Değer & Büyüme Analisti, Tur 2: Risk & Stres Direktörü, "
        "Tur 3: Değer Analisti Karşı Yanıt, Tur 4: Risk Direktörü Karşı İtiraz, "
        "Tur 5: Baş Stratejist & EvalOps Hakemi) canlı, akıcı, kurumsal Türkçe tartışmasını "
        "YALNIZCA geçerli bir JSON nesnesi olarak üret.\n"
        "KATİ KURALLAR:\n"
        "1. YALNIZCA verilen JSON bağlamındaki gerçek sayıları kullan; KESİNLİKLE bağlamda olmayan "
        "yeni sayı, oran, hedef veya eşik uydurma (EvalOps tüm sayıları denetleyecektir).\n"
        "2. Yatırım tavsiyesi (al/sat emri) verme; yalnızca kurumsal karar destek kanaati sun.\n"
        "3. Değer Analisti ve Risk Direktörü 2. turda birbirlerinin argümanlarına doğrudan yanıt versin.\n"
        "4. Baş Stratejist 5. turda kurul skorlarını, izleme şartlarını ve EvalOps denetim mührünü özetlesin.\n"
        "5. Çıktı formatı TAM OLARAK şu JSON şemasında olsun:\n"
        '{"turns": [{"turn": 1, "headline": "...", "message": "..."}, '
        '{"turn": 2, "headline": "...", "message": "..."}, '
        '{"turn": 3, "headline": "...", "message": "..."}, '
        '{"turn": 4, "headline": "...", "message": "..."}, '
        '{"turn": 5, "headline": "...", "message": "..."}]}'
    )

    user_prompt = (
        f"DOĞRULANMIŞ FİNANSAL BAĞLAM (JSON):\n{json.dumps(compact_payload, ensure_ascii=False)}\n\n"
        "Yukarıdaki doğrulanmış metriklerle 5 turluk Yatırım Kurulu tartışmasını JSON olarak üret."
    )

    body = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 2200,
            "responseMimeType": "application/json",
        },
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
                with urllib.request.urlopen(req, timeout=18) as resp:
                    parsed = json.loads(resp.read().decode("utf-8"))
                text = _extract_gemini_text(parsed)
                parsed_turns = _parse_gemini_turns_json(text)
                if parsed_turns is not None:
                    return parsed_turns
            except urllib.error.HTTPError as exc:
                if idx == 0 and len(endpoints) > 1 and exc.code in (400, 401, 403):
                    continue
                break
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError):
                break

    return None


# ---------------------------------------------------------------------------
# Public Orchestrator Entrypoint
# ---------------------------------------------------------------------------


def run_boardroom_session(
    ticker: str,
    db: Session,
    *,
    custom_question: Optional[str] = None,
    fx_shock_pct: Optional[float] = None,
    interest_shock_bps: Optional[float] = None,
    demand_shock_pct: Optional[float] = None,
    use_llm: bool = True,
) -> Dict[str, Any]:
    """
    Runs a full 3-agent, 3-round (5-turn) Multi-Agent Investment Boardroom session
    with deterministic quantitative scoring, optional custom macro stress testing,
    optional Gemini LLM prose enrichment, and full EvalOps numerical faithfulness auditing.
    """
    t0 = time.perf_counter()
    clean_ticker = normalize_ticker(ticker or "THYAO")
    clean_question = (custom_question or "").strip() or None

    # 1. Collect verified financial context (auto-syncs BIST-100 ticker if missing in DB)
    ctx = _load_boardroom_context(clean_ticker, db=db)
    grounded_sources, proxy_warnings = _extract_eval_sources_and_warnings(ctx)

    # 2. Optional custom macro shock simulation
    applied_shock, custom_stress = _resolve_and_run_custom_shock(
        clean_ticker=clean_ticker,
        base_ctx=ctx,
        custom_question=clean_question,
        fx_shock_pct=fx_shock_pct,
        interest_shock_bps=interest_shock_bps,
        demand_shock_pct=demand_shock_pct,
        db=db,
    )
    active_stress = custom_stress if custom_stress is not None else (ctx.get("stress_test") or {})
    if custom_stress is not None and "custom_stress_engine" not in grounded_sources:
        grounded_sources.append("custom_stress_engine")

    # 3. Deterministic quantitative scoring (NaN/Inf protected)
    scores = _compute_boardroom_scores(
        ctx=ctx,
        active_stress=active_stress,
        applied_shock=applied_shock,
        proxy_warnings=proxy_warnings,
    )

    # 4. Grounded evidence badges & consensus bullet lists
    badges_by_turn = _build_evidence_badges(
        ctx=ctx,
        active_stress=active_stress,
        scores=scores,
        proxy_warnings=proxy_warnings,
    )
    key_catalysts, key_risks, watch_triggers = _build_consensus_bullets(
        ctx=ctx,
        active_stress=active_stress,
        applied_shock=applied_shock,
        proxy_warnings=proxy_warnings,
    )

    # 5. Build deterministic 5-turn debate first (always available as fallback & structure)
    deterministic_turns = _build_deterministic_turns(
        ctx=ctx,
        active_stress=active_stress,
        applied_shock=applied_shock,
        scores=scores,
        proxy_warnings=proxy_warnings,
        custom_question=clean_question,
        badges_by_turn=badges_by_turn,
    )

    # 6. Optional Gemini LLM enhancement (single fast structured JSON call; silent fallback)
    transcript = deterministic_turns
    engine_mode = "deterministic_boardroom"
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if use_llm and api_key:
        llm_turns = _call_gemini_boardroom(
            ctx=ctx,
            active_stress=active_stress,
            applied_shock=applied_shock,
            scores=scores,
            proxy_warnings=proxy_warnings,
            custom_question=clean_question,
            api_key=api_key,
        )
        if llm_turns is not None:
            merged_turns: List[Dict[str, Any]] = []
            for base_turn in deterministic_turns:
                t_idx = base_turn["turn"]
                llm_item = llm_turns.get(t_idx) or {}
                merged = dict(base_turn)
                if llm_item.get("headline"):
                    merged["headline"] = llm_item["headline"]
                if llm_item.get("message"):
                    merged["message"] = llm_item["message"]
                merged_turns.append(merged)
            transcript = merged_turns
            engine_mode = "llm_gemini"

    # 7. EvalOps numerical faithfulness audit across ALL 5 debate turns
    audit_tool_results: Dict[str, Any] = {
        "boardroom_consensus": {
            "score": scores["score"],
            "bull_score": scores["bull_score"],
            "bear_risk_score": scores["bear_risk_score"],
        }
    }
    if custom_stress is not None:
        audit_tool_results["custom_stress"] = custom_stress

    combined_debate_text = "\n\n".join(
        f"{t['headline']}\n{t['message']}" for t in transcript
    )
    audit = audit_copilot_response(
        reply=combined_debate_text,
        contexts=[ctx],
        tool_results=audit_tool_results,
    )

    latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000.0)))
    latest_price = _safe_float(ctx.get("price_try"))

    return {
        "ticker": clean_ticker,
        "company_name": ctx.get("company_name") or clean_ticker,
        "sector": ctx.get("sector") or "BIST",
        "data_source_label": ctx.get("data_source_label") or "YEREL DEMO",
        "latest_period": ctx.get("latest_period"),
        "latest_price": round(latest_price, 2) if latest_price is not None else None,
        "price_date": ctx.get("price_date"),
        "engine_mode": engine_mode,
        "custom_question": clean_question,
        "applied_shock": applied_shock,
        "agents": copy.deepcopy(BOARDROOM_AGENTS),
        "transcript": transcript,
        "consensus": {
            "score": scores["score"],
            "bull_score": scores["bull_score"],
            "bear_risk_score": scores["bear_risk_score"],
            "verdict_code": scores["verdict_code"],
            "verdict_label": scores["verdict_label"],
            "disclaimer": BOARDROOM_DISCLAIMER,
            "key_catalysts": key_catalysts,
            "key_risks": key_risks,
            "watch_triggers": watch_triggers,
        },
        "evalops": {
            "faithfulness_score_pct": audit["faithfulness_score_pct"],
            "faithfulness_check": audit["faithfulness_check"],
            "audit_summary": audit["audit_summary"],
            "checked_numbers": audit["checked_numbers"],
            "unverified_numbers": audit["unverified_numbers"],
            "verified_claims": audit["verified_claims"],
            "latency_ms": latency_ms,
            "grounded_sources": grounded_sources,
            "proxy_warnings": proxy_warnings,
        },
    }
