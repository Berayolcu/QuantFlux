"""
QuantFlux AI Copilot — Layer 2: Agentic Tool Orchestrator & UI Actions Engine.

Executes real quantitative backend tools from NLU intent & extracted parameters:
  1. `run_custom_stress_tool`: Live DB-backed custom macro shock simulation via `StressTestingEngine`.
  2. `run_bist100_screener_tool`: Live BIST-100 / BIST-30 universe + SQLite screening & sorting.
  3. `run_multi_compare_tool`: 2–3 company comparative matrix & category winner derivation.
  4. `build_ui_actions`: Safe, standardized frontend control & suggestion actions (`ui_actions`).

Every tool execution appends/returns standardized `execution_trace` telemetry records.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.bist100_universe import BIST_100_UNIVERSE
from backend.copilot.nlu import _fold_tr
from backend.models import CompanyMetadata, FinancialStatement, PriceBar
from backend.pipeline import normalize_ticker
from backend.stress_test import StressTestingEngine

VIEW_ACTION_LABELS: Dict[str, str] = {
    "view-risk": "Risk & VaR Sekmesini Aç",
    "view-stress": "Stres Testi Sekmesini Aç",
    "view-fundamental": "Temel Analiz & Bilanço Sekmesini Aç",
    "view-eventstudy": "Olay Çalışması Sekmesini Aç",
    "view-multifactor": "Regresyon & Faktör Sekmesini Aç",
    "view-timeseries": "Zaman Serisi & Tahmin Sekmesini Aç",
    "view-overview": "Genel Bakış Sekmesine Geç",
}

_INTENT_DEFAULT_VIEW: Dict[str, str] = {
    "risk_var": "view-risk",
    "scoring": "view-fundamental",
    "event_study": "view-eventstudy",
    "forecast": "view-timeseries",
    "custom_stress": "view-stress",
}


def make_trace_entry(
    step: str,
    title: str,
    detail: str,
    duration_ms: int,
    status: str = "ok",
) -> Dict[str, Any]:
    """Creates a standardized `execution_trace` telemetry record."""
    return {
        "step": str(step),
        "title": str(title),
        "detail": str(detail),
        "duration_ms": max(0, int(duration_ms)),
        "status": str(status),
    }


def _elapsed_ms(t_start: float) -> int:
    return max(1, int(round((time.perf_counter() - t_start) * 1000.0)))


def _fmt_signed_pct(val: float) -> str:
    sign = "+" if val > 0 else ("-" if val < 0 else "")
    mag = abs(val)
    num_str = f"{int(mag)}" if float(mag).is_integer() else f"{mag:.1f}"
    return f"{sign}%{num_str}"


def _fmt_signed_bps(val: float) -> str:
    sign = "+" if val > 0 else ("-" if val < 0 else "")
    mag = abs(val)
    num_str = f"{int(round(mag))}" if float(mag).is_integer() else f"{mag:.1f}"
    return f"{sign}{num_str} bps"


def _format_shock_summary(
    fx_shock_pct: float,
    interest_shock_bps: float,
    demand_shock_pct: float,
    energy_shock_pct: float,
    inflation_shock_pct: float,
) -> str:
    parts: List[str] = []
    if fx_shock_pct != 0.0:
        parts.append(f"Kur {_fmt_signed_pct(fx_shock_pct)}")
    if interest_shock_bps != 0.0:
        parts.append(f"Faiz {_fmt_signed_bps(interest_shock_bps)}")
    if demand_shock_pct != 0.0:
        parts.append(f"Talep {_fmt_signed_pct(demand_shock_pct)}")
    if energy_shock_pct != 0.0:
        parts.append(f"Enerji/Maliyet {_fmt_signed_pct(energy_shock_pct)}")
    if inflation_shock_pct != 0.0:
        parts.append(f"Enflasyon {_fmt_signed_pct(inflation_shock_pct)}")
    return ", ".join(parts) if parts else "Baz Senaryo (0 Şok)"


# ---------------------------------------------------------------------------
# Tool 1: Custom Macro Stress Simulation Tool
# ---------------------------------------------------------------------------


def run_custom_stress_tool(
    ticker: str,
    params: Dict[str, Any],
    db: Session,
    execution_trace: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Runs `StressTestingEngine.simulate_stress_scenario()` with user-specified
    custom macro shock parameters extracted by the NLU layer.

    Note on sign convention:
    - NLU `demand_shock_pct` is signed (`-15.0` = 15% demand drop, `+15.0` = 15% demand rise).
    - `StressTestingEngine.simulate_stress_scenario` expects `demand_contraction_pct`
      where positive values represent contraction (`+15.0` = 15% demand drop).
    """
    t0 = time.perf_counter()
    clean_ticker = normalize_ticker(ticker or "THYAO")
    safe_params = params if isinstance(params, dict) else {}

    fx_shock_pct = float(safe_params.get("fx_shock_pct") or 0.0)
    interest_shock_bps = float(safe_params.get("interest_shock_bps") or 0.0)
    demand_shock_pct = float(safe_params.get("demand_shock_pct") or 0.0)
    energy_shock_pct = float(safe_params.get("energy_shock_pct") or 0.0)
    inflation_shock_pct = float(safe_params.get("inflation_shock_pct") or 0.0)

    if safe_params.get("cogs_increase_pct") is not None:
        cogs_increase_pct = float(safe_params["cogs_increase_pct"])
    else:
        cogs_increase_pct = energy_shock_pct + inflation_shock_pct

    # Invert signed demand shock into engine contraction parameter
    demand_contraction_pct = -demand_shock_pct

    scenario_label = _format_shock_summary(
        fx_shock_pct=fx_shock_pct,
        interest_shock_bps=interest_shock_bps,
        demand_shock_pct=demand_shock_pct,
        energy_shock_pct=energy_shock_pct,
        inflation_shock_pct=inflation_shock_pct,
    )

    applied_params: Dict[str, Any] = {
        "fx_shock_pct": round(fx_shock_pct, 2),
        "interest_shock_bps": int(round(interest_shock_bps))
        if float(interest_shock_bps).is_integer()
        else round(interest_shock_bps, 2),
        "demand_shock_pct": round(demand_shock_pct, 2),
        "energy_shock_pct": round(energy_shock_pct, 2),
        "inflation_shock_pct": round(inflation_shock_pct, 2),
        "cogs_increase_pct": round(cogs_increase_pct, 2),
        "demand_contraction_pct": round(demand_contraction_pct, 2),
    }

    try:
        sim = StressTestingEngine.simulate_stress_scenario(
            ticker=clean_ticker,
            cogs_increase_pct=cogs_increase_pct,
            fx_shock_pct=fx_shock_pct,
            interest_rate_hike_bps=interest_shock_bps,
            demand_contraction_pct=demand_contraction_pct,
            db=db,
        )
        sk = sim.get("kpis", {})
        wf_raw = sim.get("waterfall", {})
        wf_labels = list(wf_raw.get("labels") or [])
        wf_values = list(wf_raw.get("values") or [])
        wf_measures = list(wf_raw.get("measures") or [])
        wf_steps = [
            {"label": lbl, "value_mrd": val, "measure": msr}
            for lbl, val, msr in zip(wf_labels, wf_values, wf_measures)
        ]

        net_diff_pct = sk.get("net_income_diff_pct")
        net_diff_txt = f" ({_fmt_signed_pct(float(net_diff_pct))})" if net_diff_pct is not None else ""
        trace_entry = make_trace_entry(
            step="custom_stress_test",
            title="Özel Makro Stres Simülasyonu",
            detail=f"{scenario_label} -> {clean_ticker} Net Kâr etkisi{net_diff_txt} hesaplandı",
            duration_ms=_elapsed_ms(t0),
            status="ok",
        )
        if execution_trace is not None:
            execution_trace.append(trace_entry)

        return {
            "available": True,
            "ticker": sim.get("ticker", clean_ticker),
            "company_name": sim.get("company_name", clean_ticker),
            "sector": sim.get("sector", "BIST"),
            "data_source": sim.get("data_source", "database_statements"),
            "scenario": scenario_label,
            "applied_params": applied_params,
            "kpis": {
                "base_net_income_mrd": sk.get("base_net_income"),
                "stressed_net_income_mrd": sk.get("stressed_net_income"),
                "net_income_diff_mrd": sk.get("net_income_diff"),
                "net_income_diff_pct": sk.get("net_income_diff_pct"),
                "base_ebitda_mrd": sk.get("base_ebitda"),
                "stressed_ebitda_mrd": sk.get("stressed_ebitda"),
                "ebitda_diff_pct": sk.get("ebitda_diff_pct"),
                "tax_shield_mrd": sk.get("tax_shield"),
                "base_current_ratio": sk.get("base_current_ratio"),
                "stressed_current_ratio": sk.get("stressed_current_ratio"),
                "stressed_var_99_mrd": sk.get("stressed_var_99"),
                "stressed_cvar_99_mrd": sk.get("stressed_cvar_99"),
                "daily_volatility_pct": sk.get("daily_volatility_pct"),
                "stressed_daily_volatility_pct": sk.get("stressed_daily_volatility_pct"),
                "volatility_source": sk.get("volatility_source"),
                "liquidity_status": sk.get("liquidity_status"),
                "stress_status": sk.get("stress_status"),
            },
            "waterfall": {
                "labels": wf_labels,
                "values": wf_values,
                "measures": wf_measures,
                "steps": wf_steps,
            },
            "comparison_matrix": sim.get("comparison_matrix", []),
            "execution_trace": [trace_entry],
        }
    except Exception as exc:
        trace_entry = make_trace_entry(
            step="custom_stress_test",
            title="Özel Makro Stres Simülasyonu",
            detail=f"{clean_ticker} stres simülasyonu çalıştırılamadı: {exc}",
            duration_ms=_elapsed_ms(t0),
            status="error",
        )
        if execution_trace is not None:
            execution_trace.append(trace_entry)
        return {
            "available": False,
            "ticker": clean_ticker,
            "scenario": scenario_label,
            "applied_params": applied_params,
            "error": str(exc),
            "execution_trace": [trace_entry],
        }


# ---------------------------------------------------------------------------
# Tool 2: Live BIST-100 / BIST-30 Universe Screener Tool
# ---------------------------------------------------------------------------


def _sector_matches(company_sector: str, requested_sector: str) -> bool:
    """Matches canonical BIST-100 sector names including composite `/` segments."""
    comp_folded = _fold_tr(company_sector).strip()
    req_folded = _fold_tr(requested_sector).strip()
    if not req_folded:
        return True
    if comp_folded == req_folded:
        return True
    segments = [seg.strip() for seg in comp_folded.split("/") if seg.strip()]
    return req_folded in segments


def run_bist100_screener_tool(
    params: Dict[str, Any],
    db: Session,
    limit: int = 8,
    execution_trace: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Screens the 100-stock `BIST_100_UNIVERSE` joined with SQLite `CompanyMetadata`,
    `FinancialStatement`, and `PriceBar` records according to sector, BIST-30,
    full-data coverage, and sorting parameters.
    """
    t0 = time.perf_counter()
    safe_params = params if isinstance(params, dict) else {}

    sector_filter: Optional[str] = safe_params.get("sector_filter") or None
    bist30_only: bool = bool(safe_params.get("bist30_only", False))
    has_full_data_filter: Optional[bool] = safe_params.get("has_full_data")
    sort_by: Optional[str] = safe_params.get("sort_by") or None

    raw_limit = safe_params.get("limit") if safe_params.get("limit") is not None else limit
    try:
        effective_limit = max(1, min(100, int(raw_limit)))
    except (TypeError, ValueError):
        effective_limit = max(1, min(100, int(limit)))

    meta_map: Dict[str, CompanyMetadata] = {
        str(row.ticker).upper(): row
        for row in db.query(CompanyMetadata).all()
        if row.ticker
    }

    stmt_counts: Dict[str, int] = {
        str(ticker).upper(): int(cnt)
        for ticker, cnt in db.query(
            FinancialStatement.ticker,
            func.count(FinancialStatement.id),
        )
        .group_by(FinancialStatement.ticker)
        .all()
        if ticker
    }

    bar_counts: Dict[str, int] = {
        str(ticker).upper(): int(cnt)
        for ticker, cnt in db.query(
            PriceBar.ticker,
            func.count(PriceBar.id),
        )
        .group_by(PriceBar.ticker)
        .all()
        if ticker
    }

    matched_rows: List[Dict[str, Any]] = []

    for entry in BIST_100_UNIVERSE:
        ticker = str(entry["ticker"]).upper()
        is_bist30 = bool(entry.get("bist30", False))
        sector = str(entry.get("sector") or "BIST")

        if bist30_only and not is_bist30:
            continue
        if sector_filter and not _sector_matches(sector, sector_filter):
            continue

        stmts_cnt = stmt_counts.get(ticker, 0)
        bars_cnt = bar_counts.get(ticker, 0)
        has_full_data = stmts_cnt > 0

        if has_full_data_filter is True and not has_full_data:
            continue
        if has_full_data_filter is False and has_full_data:
            continue

        meta = meta_map.get(ticker)
        price = round(float(entry.get("fallback_price") or 0.0), 2)
        daily_change_pct: Optional[float] = None
        daily_volume: Optional[float] = None
        quote_source = "REFERANS"

        has_live_meta = (
            meta is not None
            and meta.last_price is not None
            and float(meta.last_price) > 0
        )
        if has_live_meta and meta is not None:
            price = round(float(meta.last_price), 2)
            if meta.daily_change_pct is not None:
                daily_change_pct = round(float(meta.daily_change_pct), 2)
            if meta.daily_volume is not None:
                daily_volume = round(float(meta.daily_volume), 2)
            quote_source = "CANLI BIST"

        # Enrich from SQLite price_bars if live quote or daily_change_pct is missing
        if bars_cnt > 0 and (not has_live_meta or daily_change_pct is None):
            latest_bars = (
                db.query(PriceBar)
                .filter(PriceBar.ticker == ticker)
                .order_by(PriceBar.timestamp.desc())
                .limit(2)
                .all()
            )
            if latest_bars:
                latest = latest_bars[0]
                latest_px = float(latest.adj_close if (latest.adj_close and latest.adj_close > 0) else latest.close)
                if not has_live_meta and latest_px > 0:
                    price = round(latest_px, 2)
                    quote_source = "CANLI BIST"
                if daily_volume is None and latest.volume is not None:
                    daily_volume = round(float(latest.volume), 2)
                if daily_change_pct is None and len(latest_bars) >= 2:
                    prev = latest_bars[1]
                    prev_px = float(prev.adj_close if (prev.adj_close and prev.adj_close > 0) else prev.close)
                    if prev_px > 0 and latest_px > 0:
                        daily_change_pct = round(((latest_px - prev_px) / prev_px) * 100.0, 2)

        matched_rows.append(
            {
                "ticker": ticker,
                "name": str(entry.get("name") or ticker),
                "sector": sector,
                "bist30": is_bist30,
                "bist_index": "BIST 30" if is_bist30 else "BIST 100",
                "price": price,
                "daily_change_pct": daily_change_pct,
                "daily_volume": daily_volume,
                "has_full_data": has_full_data,
                "statements_count": stmts_cnt,
                "price_bars_count": bars_cnt,
                "quote_source": quote_source,
            }
        )

    # Sort matched universe
    if sort_by == "daily_change_desc":
        matched_rows.sort(
            key=lambda r: (
                r["daily_change_pct"] is None,
                -(r["daily_change_pct"] if r["daily_change_pct"] is not None else -1e9),
                not r["bist30"],
                r["ticker"],
            )
        )
    elif sort_by == "daily_change_asc":
        matched_rows.sort(
            key=lambda r: (
                r["daily_change_pct"] is None,
                r["daily_change_pct"] if r["daily_change_pct"] is not None else 1e9,
                not r["bist30"],
                r["ticker"],
            )
        )
    elif sort_by == "price_desc":
        matched_rows.sort(key=lambda r: (-r["price"], r["ticker"]))
    elif sort_by == "price_asc":
        matched_rows.sort(key=lambda r: (r["price"], r["ticker"]))
    else:
        matched_rows.sort(
            key=lambda r: (
                not r["has_full_data"],
                not r["bist30"],
                r["daily_change_pct"] is None,
                -(r["daily_change_pct"] if r["daily_change_pct"] is not None else 0.0),
                r["ticker"],
            )
        )

    valid_changes = [r["daily_change_pct"] for r in matched_rows if r["daily_change_pct"] is not None]
    avg_daily_change_pct = (
        round(sum(valid_changes) / len(valid_changes), 2) if valid_changes else None
    )
    full_data_count = sum(1 for r in matched_rows if r["has_full_data"])
    bist30_count = sum(1 for r in matched_rows if r["bist30"])
    live_quotes_count = sum(1 for r in matched_rows if r["quote_source"] == "CANLI BIST")

    top_rows = matched_rows[:effective_limit]

    filter_desc_parts: List[str] = []
    if bist30_only:
        filter_desc_parts.append("BIST 30")
    else:
        filter_desc_parts.append("BIST 100")
    if sector_filter:
        filter_desc_parts.append(f"Sektör={sector_filter}")
    if has_full_data_filter is True:
        filter_desc_parts.append("Tam Analiz Hazır")
    if sort_by:
        filter_desc_parts.append(f"Sıralama={sort_by}")

    trace_entry = make_trace_entry(
        step="bist100_screener",
        title="BIST-100 Evren Taraması",
        detail=(
            f"{', '.join(filter_desc_parts)} -> {len(matched_rows)} şirket eşleşti, "
            f"ilk {len(top_rows)} listelendi ({full_data_count} tam analiz hazır)"
        ),
        duration_ms=_elapsed_ms(t0),
        status="ok",
    )
    if execution_trace is not None:
        execution_trace.append(trace_entry)

    return {
        "available": True,
        "filters": {
            "sector_filter": sector_filter,
            "bist30_only": bist30_only,
            "has_full_data": has_full_data_filter,
            "sort_by": sort_by,
            "limit": effective_limit,
        },
        "summary": {
            "matched_count": len(matched_rows),
            "returned_count": len(top_rows),
            "avg_daily_change_pct": avg_daily_change_pct,
            "full_data_count": full_data_count,
            "bist30_count": bist30_count,
            "live_quotes_count": live_quotes_count,
        },
        "rows": top_rows,
        "execution_trace": [trace_entry],
    }


# ---------------------------------------------------------------------------
# Tool 3: Multi-Company Comparative Matrix Tool (2–3 Companies)
# ---------------------------------------------------------------------------


def _to_float_or_none(val: Any) -> Optional[float]:
    if val is None or val == "" or val == "N/A":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def run_multi_compare_tool(
    tickers: Sequence[str],
    contexts: Dict[str, Dict[str, Any]],
    execution_trace: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Produces a structured 2-or-3 company comparison matrix across valuation multiples,
    balance sheet scores (Piotroski F, Altman Z''), market risk (Student's t %99 VaR,
    Max Drawdown), and closing price, along with category winner highlights.
    """
    t0 = time.perf_counter()

    # Normalize & preserve ticker order (up to 3 companies)
    norm_contexts: Dict[str, Dict[str, Any]] = {
        normalize_ticker(k): v for k, v in (contexts or {}).items() if isinstance(v, dict)
    }
    ordered_tickers: List[str] = []
    for t in (tickers or []):
        nt = normalize_ticker(t)
        if nt and nt in norm_contexts and nt not in ordered_tickers:
            ordered_tickers.append(nt)
        if len(ordered_tickers) >= 3:
            break

    companies: List[Dict[str, Any]] = []
    for t in ordered_tickers:
        ctx = norm_contexts[t]
        mult = ctx.get("multiples") or {}
        sc = ctx.get("scoring") or {}
        rv = ctx.get("risk_var") or {}
        rv_ok = bool(rv.get("available"))

        companies.append(
            {
                "ticker": t,
                "company_name": ctx.get("company_name", t),
                "sector": ctx.get("sector", "BIST"),
                "latest_period": ctx.get("latest_period"),
                "data_source_label": ctx.get("data_source_label") or "YEREL DEMO",
                "price_try": _to_float_or_none(ctx.get("price_try")),
                "fk": _to_float_or_none(mult.get("fk")),
                "pddd": _to_float_or_none(mult.get("pddd")),
                "fd_favok": _to_float_or_none(mult.get("fd_favok")),
                "roe_pct": _to_float_or_none(mult.get("roe_pct")),
                "cari_oran": _to_float_or_none(mult.get("cari_oran")),
                "piotroski_score": _to_float_or_none(sc.get("piotroski_score")),
                "piotroski_max": int(sc.get("piotroski_max") or 9),
                "altman_z_score": _to_float_or_none(sc.get("altman_z_score")),
                "altman_zone": sc.get("altman_zone"),
                "var_99_student_t_pct": _to_float_or_none(rv.get("param_var_99_student_t_pct")) if rv_ok else None,
                "max_drawdown_pct": _to_float_or_none(rv.get("max_drawdown_pct")) if rv_ok else None,
                "annualized_volatility_pct": _to_float_or_none(rv.get("annualized_volatility_pct")) if rv_ok else None,
            }
        )

    # Metric-by-metric rows for easy tabular rendering
    metric_specs = [
        ("price_try", "Son Kapanış (TL)", "₺"),
        ("fk", "F/K", "x"),
        ("pddd", "PD/DD", "x"),
        ("fd_favok", "FD/FAVÖK", "x"),
        ("roe_pct", "ROE (%)", "%"),
        ("piotroski_score", "Piotroski F-Score", "/9"),
        ("altman_z_score", "Altman Z''-Score", ""),
        ("var_99_student_t_pct", "Student's t %99 VaR (%)", "%"),
        ("max_drawdown_pct", "Max Drawdown (%)", "%"),
    ]
    metrics_matrix: List[Dict[str, Any]] = [
        {
            "key": key,
            "label": label,
            "unit": unit,
            "values": {row["ticker"]: row[key] for row in companies},
        }
        for key, label, unit in metric_specs
    ]

    # Compute category winners
    winners: Dict[str, Optional[Dict[str, Any]]] = {
        "En Ucuz Çarpan": None,
        "En Güçlü Bilanço": None,
        "En Düşük Piyasa Riski": None,
    }

    # 1. En Ucuz Çarpan: lowest positive F/K, fallback lowest positive PD/DD, then FD/FAVÖK
    for metric_key, metric_label in (("fk", "F/K"), ("pddd", "PD/DD"), ("fd_favok", "FD/FAVÖK")):
        positive_cands = [
            row for row in companies if row[metric_key] is not None and row[metric_key] > 0
        ]
        if positive_cands:
            best = min(positive_cands, key=lambda r: float(r[metric_key]))
            winners["En Ucuz Çarpan"] = {
                "category": "En Ucuz Çarpan",
                "ticker": best["ticker"],
                "metric": metric_label,
                "value": round(float(best[metric_key]), 2),
            }
            break

    # 2. En Güçlü Bilanço: highest Piotroski F-Score (tie-break highest Altman Z'')
    piotroski_cands = [row for row in companies if row["piotroski_score"] is not None]
    if piotroski_cands:
        best = max(
            piotroski_cands,
            key=lambda r: (
                float(r["piotroski_score"]),
                float(r["altman_z_score"]) if r["altman_z_score"] is not None else -1e9,
            ),
        )
        winners["En Güçlü Bilanço"] = {
            "category": "En Güçlü Bilanço",
            "ticker": best["ticker"],
            "metric": "Piotroski F-Score",
            "value": int(round(float(best["piotroski_score"]))),
            "altman_z_score": round(float(best["altman_z_score"]), 2)
            if best["altman_z_score"] is not None
            else None,
        }
    else:
        altman_cands = [row for row in companies if row["altman_z_score"] is not None]
        if altman_cands:
            best = max(altman_cands, key=lambda r: float(r["altman_z_score"]))
            winners["En Güçlü Bilanço"] = {
                "category": "En Güçlü Bilanço",
                "ticker": best["ticker"],
                "metric": "Altman Z''-Score",
                "value": round(float(best["altman_z_score"]), 2),
            }

    # 3. En Düşük Piyasa Riski: lowest Student's t %99 VaR magnitude (tie-break smallest |MaxDD|)
    var_cands = [row for row in companies if row["var_99_student_t_pct"] is not None]
    if var_cands:
        best = min(
            var_cands,
            key=lambda r: (
                abs(float(r["var_99_student_t_pct"])),
                abs(float(r["max_drawdown_pct"])) if r["max_drawdown_pct"] is not None else 1e9,
            ),
        )
        winners["En Düşük Piyasa Riski"] = {
            "category": "En Düşük Piyasa Riski",
            "ticker": best["ticker"],
            "metric": "Student's t %99 VaR",
            "value": round(abs(float(best["var_99_student_t_pct"])), 2),
            "max_drawdown_pct": round(float(best["max_drawdown_pct"]), 2)
            if best["max_drawdown_pct"] is not None
            else None,
        }
    else:
        dd_cands = [row for row in companies if row["max_drawdown_pct"] is not None]
        if dd_cands:
            best = min(dd_cands, key=lambda r: abs(float(r["max_drawdown_pct"])))
            winners["En Düşük Piyasa Riski"] = {
                "category": "En Düşük Piyasa Riski",
                "ticker": best["ticker"],
                "metric": "Max Drawdown",
                "value": round(float(best["max_drawdown_pct"]), 2),
            }

    ticker_pair_str = " vs ".join(ordered_tickers) if ordered_tickers else "N/A"
    trace_entry = make_trace_entry(
        step="multi_company_compare",
        title="Çoklu Şirket Karşılaştırması",
        detail=(
            f"{ticker_pair_str} ({len(companies)} şirket) değerleme, bilanço skoru "
            f"ve piyasa riski matrisi oluşturuldu"
        ),
        duration_ms=_elapsed_ms(t0),
        status="ok" if len(companies) >= 2 else "warning",
    )
    if execution_trace is not None:
        execution_trace.append(trace_entry)

    return {
        "available": len(companies) >= 2,
        "tickers": ordered_tickers,
        "companies": companies,
        "metrics_matrix": metrics_matrix,
        "winners": winners,
        "execution_trace": [trace_entry],
    }


# ---------------------------------------------------------------------------
# Tool 4: Safe Frontend UI Actions Builder (`ui_actions`)
# ---------------------------------------------------------------------------


def build_ui_actions(
    intent_info: Dict[str, Any],
    resolved_ticker: str,
    active_ticker: str,
    compared_tickers: Sequence[str],
    execution_trace: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Produces safe, schema-consistent UI control actions (`ui_actions`) for the frontend.
    `auto=True` is set ONLY when the user explicitly issued a UI navigation / report command;
    analytical suggestions always use `auto=False`.
    """
    t0 = time.perf_counter()
    info = intent_info if isinstance(intent_info, dict) else {}
    intent = str(info.get("intent") or "company_overview")
    secondary_intents = list(info.get("secondary_intents") or [])
    params = info.get("extracted_params") if isinstance(info.get("extracted_params"), dict) else {}

    clean_resolved = normalize_ticker(resolved_ticker) if resolved_ticker else ""
    clean_active = normalize_ticker(active_ticker) if active_ticker else ""
    clean_compared = [normalize_ticker(t) for t in (compared_tickers or []) if normalize_ticker(t)]

    actions: List[Dict[str, Any]] = []

    if intent == "greeting":
        if execution_trace is not None:
            execution_trace.append(
                make_trace_entry(
                    step="build_ui_actions",
                    title="Arayüz Eylem Planlayıcı",
                    detail="Selamlama niyeti için arayüz aksiyonu üretilmedi",
                    duration_ms=_elapsed_ms(t0),
                    status="ok",
                )
            )
        return actions

    explicit_ui_cmd = intent == "ui_command" or "ui_command" in secondary_intents
    requested_view: Optional[str] = params.get("requested_view") or None
    open_signal_report: bool = bool(params.get("open_signal_report", False))

    # 1. Switch ticker action when user targets a different ticker than active screen
    if clean_resolved and clean_active and clean_resolved != clean_active and intent != "screener":
        auto_switch = bool(
            intent == "ui_command" and not open_signal_report
        )
        actions.append(
            {
                "type": "switch_ticker",
                "ticker": clean_resolved,
                "label": f"{clean_resolved} Ekranına Geç",
                "auto": auto_switch,
            }
        )

    # 2. Navigate view action (explicit command -> auto=True; analytical suggestion -> auto=False)
    if requested_view and requested_view in VIEW_ACTION_LABELS:
        actions.append(
            {
                "type": "navigate_view",
                "view_id": requested_view,
                "label": VIEW_ACTION_LABELS[requested_view],
                "auto": explicit_ui_cmd,
            }
        )
    elif intent in _INTENT_DEFAULT_VIEW:
        suggested_view = _INTENT_DEFAULT_VIEW[intent]
        actions.append(
            {
                "type": "navigate_view",
                "view_id": suggested_view,
                "label": VIEW_ACTION_LABELS[suggested_view],
                "auto": False,
            }
        )

    # 3. Apply custom stress shock action
    has_any_shock = any(
        params.get(k) is not None
        for k in (
            "fx_shock_pct",
            "interest_shock_bps",
            "demand_shock_pct",
            "energy_shock_pct",
            "inflation_shock_pct",
        )
    )
    if intent == "custom_stress" or has_any_shock:
        fx_val = float(params.get("fx_shock_pct") or 0.0)
        int_raw = float(params.get("interest_shock_bps") or 0.0)
        int_val: Any = int(round(int_raw)) if float(int_raw).is_integer() else round(int_raw, 2)
        dem_val = float(params.get("demand_shock_pct") or 0.0)
        eng_val = float(params.get("energy_shock_pct") or 0.0)
        inf_val = float(params.get("inflation_shock_pct") or 0.0)

        stress_action: Dict[str, Any] = {
            "type": "apply_stress_shock",
            "ticker": clean_resolved or clean_active or "THYAO",
            "fx_shock_pct": round(fx_val, 2),
            "interest_shock_bps": int_val,
            "demand_shock_pct": round(dem_val, 2),
            "energy_shock_pct": round(eng_val + inf_val, 2),
            "label": "Bu Şoku Stres Simülatöründe Uygula",
            "auto": False,
        }
        actions.append(stress_action)

    # 4. Open signal report modal / PDF action
    if open_signal_report:
        actions.append(
            {
                "type": "open_signal_report",
                "label": "Sinyal Raporunu Aç",
                "auto": explicit_ui_cmd,
            }
        )

    # 5. Open markets screener filter action
    if intent == "screener":
        sector_val = params.get("sector_filter") or ""
        actions.append(
            {
                "type": "open_markets_filter",
                "sector": sector_val,
                "bist30_only": bool(params.get("bist30_only", False)),
                "sort_by": params.get("sort_by"),
                "label": "Piyasalar Tablosunda Gör",
                "auto": False,
            }
        )

    # 6. Comparison secondary ticker quick-switch suggestions (non-auto)
    if intent == "compare" and len(clean_compared) >= 2:
        existing_switches = {a["ticker"] for a in actions if a.get("type") == "switch_ticker"}
        for ct in clean_compared:
            if ct != clean_active and ct not in existing_switches:
                actions.append(
                    {
                        "type": "switch_ticker",
                        "ticker": ct,
                        "label": f"{ct} Ekranına Geç",
                        "auto": False,
                    }
                )
                existing_switches.add(ct)

    if execution_trace is not None:
        action_types = ", ".join(a["type"] for a in actions) if actions else "yok"
        execution_trace.append(
            make_trace_entry(
                step="build_ui_actions",
                title="Arayüz Eylem Planlayıcı",
                detail=f"{len(actions)} arayüz komutu hazırlandı ({action_types})",
                duration_ms=_elapsed_ms(t0),
                status="ok",
            )
        )

    return actions
