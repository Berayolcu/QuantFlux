"""
QuantFlux AI Copilot — Layer 3: Advanced EvalOps Audit & Hallucination Shield Engine.

Provides independent, deterministic numerical faithfulness auditing across:
  - Injected company grounding contexts (`contexts`)
  - Agentic tool outputs (`tool_results`: custom stress test, BIST-100 screener, multi-compare)
  - Execution trace telemetry (`execution_trace`)

Produces:
  - Source-attributed number index (`extract_grounded_number_index`)
  - Verified claim provenance list (`verified_claims`, up to 12 claims)
  - Quantitative faithfulness score (`faithfulness_score_pct`, 0–100)
  - Status tier (`VERIFIED` / `PARTIAL` / `WARNING`)
  - Transparent LLM hallucination shield (`apply_hallucination_shield`)
  - One-sentence Turkish explainability summary (`audit_summary`)
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# Token Scrubbing & Number Extraction Regexes
# ---------------------------------------------------------------------------

_ISO_TIMESTAMP_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b")
_DATE_OR_PERIOD_RE = re.compile(r"\b\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?\b")
_INDEX_LABEL_RE = re.compile(r"\b(?:BIST[\s\-]*(?:30|50|100)|XU(?:030|050|100)|X[1-5])\b", re.IGNORECASE)
_CRIT_OR_HORIZON_RE = re.compile(r"\b(?:crit_\d+|t[₀0]|30[gG]|252[gG]|df=\d+(?:\.\d+)?)\b")
_LIST_BULLET_NUM_RE = re.compile(r"(?m)^\s*\d{1,2}\.\s+")
# Standalone calendar years (e.g. "2025 yılında", "2026 bilançosu") NOT attached to currency/percent/unit
_STANDALONE_YEAR_RE = re.compile(
    r"(?<![₺$€%0-9.,])\b(?:199\d|20[0-3]\d)\b(?![.,]\d|\s*(?:TL|₺|x|%|Mrd|Mn|bps|baz\s+puan))",
    re.IGNORECASE,
)
_NUM_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+-]?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?))"
)
_AMBIGUOUS_COMMA_THOUSANDS_RE = re.compile(r"^[+-]?[1-9]\d{0,2},\d{3}$")
_AMBIGUOUS_DOT_THOUSANDS_RE = re.compile(r"^[+-]?[1-9]\d{0,2}\.\d{3}$")


def _parse_numeric_candidates(raw_tok: str) -> List[float]:
    """
    Parses a numeric token supporting both US/EN (`1,170.14`, `25,855,546.0`) and
    Turkish (`1.170,14`, `25.855.546`) thousand/decimal formats.
    Returns the primary parsed float (plus an optional alternate interpretation only
    for genuinely ambiguous single-separator 3-digit forms like `1,250` or `1.250`).
    """
    s = (raw_tok or "").strip()
    if not s:
        return []
    has_comma = "," in s
    has_dot = "." in s
    try:
        if has_comma and has_dot:
            if s.rfind(",") < s.rfind("."):
                # US format: 1,170.14 or 25,855,546.0
                return [float(s.replace(",", ""))]
            # Turkish format: 1.170,14 or 25.855.546,0
            return [float(s.replace(".", "").replace(",", "."))]
        if has_comma:
            if s.count(",") >= 2:
                return [float(s.replace(",", ""))]
            if _AMBIGUOUS_COMMA_THOUSANDS_RE.match(s):
                return [float(s.replace(",", "")), float(s.replace(",", "."))]
            return [float(s.replace(",", "."))]
        if has_dot:
            if s.count(".") >= 2:
                return [float(s.replace(".", ""))]
            if _AMBIGUOUS_DOT_THOUSANDS_RE.match(s):
                return [float(s), float(s.replace(".", ""))]
            return [float(s)]
        return [float(s)]
    except ValueError:
        return []

# Structural / academic domain constants legitimately referenced in explanations
STRUCTURAL_CONSTANTS: Set[float] = {
    0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0,
    12.0, 20.0, 25.0, 30.0, 50.0, 60.0, 95.0, 99.0, 100.0,
    250.0, 252.0, 0.05, 0.95, 1.1, 2.6,
}

# Field-to-human-readable Turkish source label mapping for company grounding contexts
_MULTIPLE_LABELS: Dict[str, str] = {
    "fk": "Temel Değerleme (F/K)",
    "pddd": "Temel Değerleme (PD/DD)",
    "fd_favok": "Temel Değerleme (FD/FAVÖK)",
    "cari_oran": "Likidite (Cari Oran)",
    "net_borc_favok": "Kaldıraç (Net Borç/FAVÖK)",
    "roe_pct": "Kârlılık (ROE)",
    "roa_pct": "Kârlılık (ROA)",
}

_SCORING_LABELS: Dict[str, str] = {
    "piotroski_score": "Bilanço Skorlama (Piotroski F-Score)",
    "piotroski_max": "Bilanço Skorlama (Piotroski F-Score)",
    "altman_z_score": "Bilanço Skorlama (Altman Z'')",
}

HALLUCINATION_SHIELD_PREFIX = "> ⚠️ EvalOps Notu:"


# ---------------------------------------------------------------------------
# Source-Attributed Grounded Number Index
# ---------------------------------------------------------------------------


def _add_indexed_value(
    val: float,
    source_label: str,
    index: List[Tuple[float, str]],
    seen: Set[Tuple[float, str]],
) -> None:
    """Adds a numeric value (plus billion/million equivalents for large TL figures) with its source label."""
    candidates: List[float] = [val, abs(val)]
    if abs(val) >= 1e6:
        candidates.extend([val / 1e9, abs(val) / 1e9, val / 1e6, abs(val) / 1e6])
    if abs(val) >= 1e11:
        candidates.extend([val / 1e12, abs(val) / 1e12])
    for c in candidates:
        key = (round(c, 6), source_label)
        if key not in seen:
            seen.add(key)
            index.append((c, source_label))


def _index_recursive(
    obj: Any,
    source_label: str,
    index: List[Tuple[float, str]],
    seen: Set[Tuple[float, str]],
) -> None:
    """Recursively extracts numeric values from any nested dict/list/str under `source_label`."""
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        _add_indexed_value(float(obj), source_label, index, seen)
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _index_recursive(v, source_label, index, seen)
        return
    if isinstance(obj, (list, tuple, set)):
        for item in obj:
            _index_recursive(item, source_label, index, seen)
        return
    if isinstance(obj, str):
        scrubbed = _ISO_TIMESTAMP_RE.sub(" ", obj)
        scrubbed = _DATE_OR_PERIOD_RE.sub(" ", scrubbed)
        scrubbed = _INDEX_LABEL_RE.sub(" ", scrubbed)
        for m in _NUM_TOKEN_RE.finditer(scrubbed):
            for parsed_val in _parse_numeric_candidates(m.group(1)):
                _add_indexed_value(parsed_val, source_label, index, seen)


def _index_single_company_context(
    ctx: Dict[str, Any],
    index: List[Tuple[float, str]],
    seen: Set[Tuple[float, str]],
) -> None:
    """Indexes a grounded company context dict with granular Turkish source labels."""
    if not isinstance(ctx, dict):
        return

    # Unwrap comparison wrapper if passed directly (e.g. from legacy callers)
    if ctx.get("comparison_mode") and isinstance(ctx.get("companies"), dict):
        for sub_ctx in ctx["companies"].values():
            _index_single_company_context(sub_ctx, index, seen)
        return

    ticker = str(ctx.get("ticker") or "").upper()
    period = ctx.get("latest_period")
    bs_label = f"SQLite Bilanço {period}" if period else "SQLite Bilanço"
    price_label = f"BIST Kapanış Fiyatı ({ticker})" if ticker else "BIST Kapanış Fiyatı"

    # Top-level price & metadata
    if ctx.get("price_try") is not None:
        _index_recursive(ctx.get("price_try"), price_label, index, seen)
    if ctx.get("daily_change_pct") is not None:
        _index_recursive(ctx.get("daily_change_pct"), f"Günlük Değişim ({ticker})" if ticker else "Günlük Değişim", index, seen)
    if ctx.get("market_cap_formatted") is not None:
        _index_recursive(ctx.get("market_cap_formatted"), "Piyasa Değeri", index, seen)
    for meta_key in ("price_bars_count", "statements_count"):
        if ctx.get(meta_key) is not None:
            _index_recursive(ctx.get(meta_key), bs_label, index, seen)

    # KPIs (Balance sheet / Income statement)
    if isinstance(ctx.get("kpis"), dict):
        _index_recursive(ctx["kpis"], bs_label, index, seen)

    # Valuation Multiples
    if isinstance(ctx.get("multiples"), dict):
        for k, v in ctx["multiples"].items():
            lbl = _MULTIPLE_LABELS.get(k, "Temel Değerleme")
            _index_recursive(v, lbl, index, seen)

    # Scoring (Piotroski / Altman)
    if isinstance(ctx.get("scoring"), dict):
        for k, v in ctx["scoring"].items():
            lbl = _SCORING_LABELS.get(k, "Bilanço Skorlama")
            _index_recursive(v, lbl, index, seen)

    # Event Study
    es = ctx.get("event_study")
    if isinstance(es, dict) and es.get("available"):
        q = es.get("quarter")
        es_lbl = f"Event Study ({q})" if q else "Event Study (CAPM OLS)"
        _index_recursive(es, es_lbl, index, seen)

    # Standard Stress Test
    st = ctx.get("stress_test")
    if isinstance(st, dict) and st.get("available"):
        _index_recursive(st, "Makro Stres Motoru", index, seen)

    # Time Series Forecast
    fc = ctx.get("forecast_30d")
    if isinstance(fc, dict) and fc.get("available"):
        h = fc.get("horizon_days")
        fc_lbl = f"Zaman Serisi Tahmini ({h}g)" if h else "Zaman Serisi Tahmini"
        _index_recursive(fc, fc_lbl, index, seen)

    # Risk & VaR
    rv = ctx.get("risk_var")
    if isinstance(rv, dict) and rv.get("available"):
        obs = rv.get("observations")
        rv_lbl = f"Risk & VaR ({obs}g)" if obs else "Risk & VaR Motoru"
        _index_recursive(rv, rv_lbl, index, seen)

    # Fallback: index any additional top-level custom keys not covered above
    covered = {
        "ticker", "company_name", "sector", "bist_index", "price_try", "daily_change_pct",
        "price_source", "price_date", "price_bars_count", "statements_count",
        "latest_period", "latest_disclosure_date", "data_source", "data_source_label",
        "market_cap_formatted", "kpis", "multiples", "scoring", "event_study",
        "stress_test", "forecast_30d", "risk_var", "live_sync_note",
    }
    for k, v in ctx.items():
        if k not in covered:
            _index_recursive(v, bs_label, index, seen)


def _index_tool_results(
    tool_results: Optional[Dict[str, Any]],
    index: List[Tuple[float, str]],
    seen: Set[Tuple[float, str]],
) -> None:
    """Indexes numbers produced by Agentic tools with explicit tool source labels."""
    if not tool_results or not isinstance(tool_results, dict):
        return

    tool_label_map: Dict[str, str] = {
        "custom_stress": "Özel Stres Motoru",
        "stress": "Özel Stres Motoru",
        "screener": "BIST-100 Tarayıcı",
        "bist100_screener": "BIST-100 Tarayıcı",
        "compare": "Çoklu Karşılaştırma Matrisi",
        "multi_compare": "Çoklu Karşılaştırma Matrisi",
    }

    for key, payload in tool_results.items():
        if payload is None:
            continue
        label = tool_label_map.get(key, f"Agentic Araç ({key})")
        # Skip indexing execution_trace durations inside tool_results so latencies aren't treated as metrics
        if isinstance(payload, dict):
            filtered = {k: v for k, v in payload.items() if k != "execution_trace"}
            _index_recursive(filtered, label, index, seen)
        else:
            _index_recursive(payload, label, index, seen)


def extract_grounded_number_index(
    contexts: Sequence[Dict[str, Any]],
    tool_results: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Builds a source-attributed index of every verified number across all injected
    company contexts and agentic tool results.

    Returns:
        List of `{"value": float, "source_label": str}` records.
    """
    raw_index: List[Tuple[float, str]] = []
    seen: Set[Tuple[float, str]] = set()

    for ctx in (contexts or []):
        if isinstance(ctx, dict):
            _index_single_company_context(ctx, raw_index, seen)

    _index_tool_results(tool_results, raw_index, seen)

    return [{"value": val, "source_label": lbl} for val, lbl in raw_index]


# ---------------------------------------------------------------------------
# Numerical Faithfulness Auditor & Hallucination Shield
# ---------------------------------------------------------------------------


def _scrub_non_metric_tokens(text: str) -> str:
    """Removes dates, timestamps, index names, list numbers, and standalone years."""
    s = _ISO_TIMESTAMP_RE.sub(" ", text or "")
    s = _DATE_OR_PERIOD_RE.sub(" ", s)
    s = _INDEX_LABEL_RE.sub(" ", s)
    s = _CRIT_OR_HORIZON_RE.sub(" ", s)
    s = _LIST_BULLET_NUM_RE.sub(" ", s)
    s = _STANDALONE_YEAR_RE.sub(" ", s)
    s = s.replace("²", " ").replace("³", " ")
    return s


def _match_against_index(
    num: float,
    indexed_entries: Sequence[Dict[str, Any]],
) -> Optional[str]:
    """Finds the best matching grounded source label for `num` within display rounding tolerance."""
    abs_num = abs(num)
    best_source: Optional[str] = None
    best_err = float("inf")

    for entry in indexed_entries:
        c = float(entry["value"])
        tol = max(0.06, abs(c) * 0.015)
        err = min(abs(num - c), abs(abs_num - abs(c)))
        if err <= tol and err < best_err:
            best_err = err
            best_source = str(entry["source_label"])
            if err == 0.0:
                break

    return best_source


def _is_structural_constant(num: float) -> bool:
    abs_num = abs(num)
    for c in STRUCTURAL_CONSTANTS:
        tol = 0.02 if c < 10 else 0.06
        if abs(abs_num - c) <= tol:
            return True
    return False


def _count_active_engines(
    contexts: Sequence[Dict[str, Any]],
    tool_results: Optional[Dict[str, Any]],
    execution_trace: Optional[Sequence[Dict[str, Any]]],
    verified_sources: Set[str],
) -> int:
    engines: Set[str] = set()
    for ctx in (contexts or []):
        if not isinstance(ctx, dict):
            continue
        if ctx.get("comparison_mode") and isinstance(ctx.get("companies"), dict):
            for sub in ctx["companies"].values():
                if isinstance(sub, dict):
                    engines.add("sqlite_financials")
                    if sub.get("risk_var", {}).get("available"):
                        engines.add("risk_var")
                    if sub.get("stress_test", {}).get("available"):
                        engines.add("stress_test")
                    if sub.get("event_study", {}).get("available"):
                        engines.add("event_study")
                    if sub.get("forecast_30d", {}).get("available"):
                        engines.add("forecast")
            continue
        if ctx.get("statements_count", 0) > 0 or ctx.get("multiples") or ctx.get("scoring"):
            engines.add("sqlite_financials")
            engines.add("valuation_scoring")
        if ctx.get("risk_var", {}).get("available"):
            engines.add("risk_var")
        if ctx.get("stress_test", {}).get("available"):
            engines.add("stress_test")
        if ctx.get("event_study", {}).get("available"):
            engines.add("event_study")
        if ctx.get("forecast_30d", {}).get("available"):
            engines.add("forecast")

    if isinstance(tool_results, dict):
        for k, v in tool_results.items():
            if v:
                engines.add(f"tool:{k}")

    if execution_trace:
        for step in execution_trace:
            if isinstance(step, dict) and step.get("status") == "ok" and step.get("step"):
                engines.add(f"trace:{step['step']}")

    return max(1, len(engines), len(verified_sources))


def audit_copilot_response(
    reply: str,
    contexts: Sequence[Dict[str, Any]],
    tool_results: Optional[Dict[str, Any]] = None,
    execution_trace: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Performs full EvalOps numerical faithfulness auditing of `reply` against all
    injected company `contexts` and `tool_results`.

    Returns:
        Dict containing:
          - `status` & `faithfulness_check`: `"VERIFIED"` | `"PARTIAL"` | `"WARNING"`
          - `faithfulness_score_pct`: int (0–100)
          - `checked_numbers`: int
          - `matched_numbers`: int
          - `unverified_numbers`: list[float]
          - `verified_claims`: list[{"value": str, "source": str}] (first 12 unique claims)
          - `audit_summary`: single-sentence Turkish audit summary
          - `indexed_numbers_count`: int
    """
    if not reply or not str(reply).strip():
        return {
            "status": "WARNING",
            "faithfulness_check": "WARNING",
            "faithfulness_score_pct": 0,
            "checked_numbers": 0,
            "matched_numbers": 0,
            "unverified_numbers": [],
            "verified_claims": [],
            "audit_summary": "EvalOps uyarısı: Boş yanıt üretildiğinden doğrulama yapılamadı.",
            "indexed_numbers_count": 0,
        }

    # Ignore any previously appended EvalOps shield footer so re-auditing is idempotent
    core_reply = reply.split(HALLUCINATION_SHIELD_PREFIX)[0]

    indexed = extract_grounded_number_index(contexts=contexts, tool_results=tool_results)
    scrubbed = _scrub_non_metric_tokens(core_reply)

    checked = 0
    matched = 0
    unverified: List[float] = []
    verified_claims: List[Dict[str, str]] = []
    seen_claims: Set[Tuple[str, str]] = set()
    verified_sources: Set[str] = set()

    for m in _NUM_TOKEN_RE.finditer(scrubbed):
        raw_tok = m.group(1)
        candidates = _parse_numeric_candidates(raw_tok)
        if not candidates:
            continue

        # 1. Check against source-attributed grounded index first
        matched_source = None
        for cand in candidates:
            matched_source = _match_against_index(cand, indexed)
            if matched_source is not None:
                break
        if matched_source is not None:
            checked += 1
            matched += 1
            verified_sources.add(matched_source)
            display_val = raw_tok.lstrip("+")
            claim_key = (display_val, matched_source)
            if claim_key not in seen_claims and len(verified_claims) < 12:
                seen_claims.add(claim_key)
                verified_claims.append({"value": display_val, "source": matched_source})
            continue

        # 2. Allow known academic/structural constants without penalizing faithfulness
        if any(_is_structural_constant(cand) for cand in candidates):
            continue

        # 3. Unverified financial/statistical claim
        checked += 1
        unverified.append(round(candidates[0], 4))

    if checked == 0:
        score_pct = 100
    else:
        score_pct = int(round((matched / checked) * 100.0))

    # Critical mismatch if 3+ distinct financial figures are unverified
    critical_mismatch = len(unverified) >= 3

    if score_pct >= 95 and len(unverified) == 0:
        status = "VERIFIED"
    elif not critical_mismatch and 80 <= score_pct < 95:
        status = "PARTIAL"
    elif not critical_mismatch and score_pct >= 95 and len(unverified) > 0:
        status = "PARTIAL"
    else:
        status = "WARNING"

    engine_count = _count_active_engines(contexts, tool_results, execution_trace, verified_sources)

    if checked == 0:
        audit_summary = (
            "Yanıt sayısal finansal iddia içermediğinden (%100) bağlam uyumlu olarak onaylandı."
        )
    elif status == "VERIFIED":
        audit_summary = (
            f"Yanıttaki {checked} finansal metriğin {matched} tanesi (%{score_pct}) "
            f"{engine_count} canlı Python motoruyla birebir doğrulandı."
        )
    elif status == "PARTIAL":
        audit_summary = (
            f"Yanıttaki {checked} finansal metriğin {matched} tanesi (%{score_pct}) doğrulandı; "
            f"{len(unverified)} sayısal ifade bağlamda doğrulanamadı."
        )
    else:
        audit_summary = (
            f"EvalOps uyarısı: Yanıttaki {checked} finansal metriğin {matched} tanesi (%{score_pct}) "
            f"doğrulandı; {len(unverified)} doğrulanamayan değer tespit edildi."
        )

    return {
        "status": status,
        "faithfulness_check": status,
        "faithfulness_score_pct": score_pct,
        "checked_numbers": checked,
        "matched_numbers": matched,
        "unverified_numbers": unverified[:10],
        "verified_claims": verified_claims,
        "audit_summary": audit_summary,
        "indexed_numbers_count": len(indexed),
    }


def apply_hallucination_shield(
    reply: str,
    audit_result: Dict[str, Any],
    engine_mode: str = "deterministic_quant",
) -> Tuple[str, bool]:
    """
    Hallucination Shield:
    When an LLM-generated reply (`llm_gemini` / `llm_openai`) fails numerical verification
    with `WARNING`, appends a transparent `> ⚠️ EvalOps Notu:` footer listing the unverified
    values so users are explicitly warned. Deterministic replies are returned unchanged.

    Returns:
        `(possibly_annotated_reply, shield_triggered)`
    """
    is_llm_mode = str(engine_mode or "").startswith("llm_")
    status = str(audit_result.get("faithfulness_check") or audit_result.get("status") or "")
    unverified = list(audit_result.get("unverified_numbers") or [])

    if not is_llm_mode or status != "WARNING" or not unverified:
        return reply, False

    if HALLUCINATION_SHIELD_PREFIX in (reply or ""):
        return reply, True

    vals_str = ", ".join(str(v) for v in unverified[:6])
    note = (
        f"\n\n{HALLUCINATION_SHIELD_PREFIX} Yanıttaki şu sayısal değerler ({vals_str}) "
        f"canlı QuantFlux veri bağlamında birebir doğrulanamadı; karar alırken yalnızca "
        f"doğrulanmış bilanço ve motor çıktılarını esas alınız."
    )
    return f"{(reply or '').rstrip()}{note}", True


def build_eval_meta(
    *,
    engine_mode: str,
    grounded_sources: List[str],
    proxy_warnings: List[str],
    audit_result: Dict[str, Any],
    context_cached: bool,
    history_turns_used: int,
    latency_ms: int,
    execution_trace: Optional[List[Dict[str, Any]]] = None,
    intent: Optional[str] = None,
    hallucination_shield_triggered: bool = False,
) -> Dict[str, Any]:
    """
    Constructs the backward-compatible, enriched `eval_meta` dictionary preserving all
    legacy API contract fields while adding Layer 3 EvalOps telemetry.
    """
    return {
        # Legacy API contract fields (strictly preserved)
        "engine_mode": engine_mode,
        "grounded_sources": grounded_sources,
        "proxy_warnings": proxy_warnings,
        "faithfulness_check": audit_result["faithfulness_check"],
        "checked_numbers": audit_result["checked_numbers"],
        "unverified_numbers": audit_result["unverified_numbers"],
        "context_cached": context_cached,
        "history_turns_used": history_turns_used,
        "latency_ms": latency_ms,
        # Enriched Layer 3 EvalOps fields
        "faithfulness_score_pct": audit_result["faithfulness_score_pct"],
        "verified_claims": audit_result["verified_claims"],
        "execution_trace": list(execution_trace or []),
        "audit_summary": audit_result["audit_summary"],
        "intent": intent or "company_overview",
        "hallucination_shield_triggered": bool(hallucination_shield_triggered),
    }
