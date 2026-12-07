"""
QuantFlux BIST Zaman Makinesi (Time Machine) — Gerçek Fiyatlı Portföy Yarışı Backtest Motoru.

SQLite `price_bars` tablosundaki gerçek günlük kapanış fiyatları üzerinden kullanıcının
seçtiği 1-5 BIST hissesinden oluşan portföyü `XU100` (BIST 100 Endeksi) ile yarıştırır:
- Al & Tut (`none`) ve Aylık Yeniden Dengeleme (`monthly`) modları
- Eksik BIST-100 hisseleri için canlı `sync_bist_ticker_full()` denemesi (asla sentetik fiyat üretmez)
- Ortak işlem günlerinde (`inner join`) tarih hizalaması ve 6 Ay / 1 Yıl / 2 Yıl pencere seçimi
- Günlük yarış serisi (`timeline`), kurumsal performans karnesi (`metrics`, NaN/Inf korumalı),
  hisse bazlı kâr/getiri katkı dağılımı (`asset_contributions`) ve tarihsel olay işaretçileri (`events`)
- 4 hazır yarış portföyü şablonu (`TIME_MACHINE_PRESETS`)
"""

from __future__ import annotations

from bisect import bisect_left
import copy
from datetime import date, datetime
import math
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from backend.bist100_universe import get_bist100_map
from backend.company_data import get_company_meta
import backend.database as db_module
from backend.models import FinancialStatement, PriceBar


# ---------------------------------------------------------------------------
# Constants & Validation Rules
# ---------------------------------------------------------------------------

BENCHMARK_TICKER = "XU100"
MIN_CAPITAL_TL = 1000.0
MAX_CAPITAL_TL = 100_000_000.0
DEFAULT_CAPITAL_TL = 100_000.0
ALLOWED_LOOKBACK_DAYS = (126, 252, 504)
DEFAULT_LOOKBACK_DAYS = 252
ALLOWED_REBALANCE_MODES = ("none", "monthly")
DEFAULT_REBALANCE_MODE = "none"
MIN_TICKER_PRICE_BARS = 30
MIN_OVERLAP_TRADING_DAYS = 20
TRADING_DAYS_PER_YEAR = 252.0
RISK_FREE_RATE_ANNUAL_PCT = 0.0

_TICKER_RE = re.compile(r"^[A-Z0-9]{3,8}$")


class TimeMachineError(ValueError):
    """Domain error raised for invalid Time Machine inputs or unavailable real price history."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# ---------------------------------------------------------------------------
# 4 Ready-Made Race Portfolios (TIME_MACHINE_PRESETS)
# ---------------------------------------------------------------------------

TIME_MACHINE_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "aviation_duo",
        "name": "Havacılık İkilisi",
        "description": "THYAO (%50) ve PGSUS (%50) ile yüksek betalı havacılık ikilisi yarışı.",
        "allocations": [
            {"ticker": "THYAO", "weight_pct": 50.0},
            {"ticker": "PGSUS", "weight_pct": 50.0},
        ],
        "default_lookback_days": 252,
        "default_rebalance": "none",
        "default_initial_capital": 100000.0,
    },
    {
        "id": "bluechip_mix",
        "name": "BIST Holding & Sanayi",
        "description": "KCHOL (%40), THYAO (%35) ve AGHOL (%25) ile büyük ölçekli BIST karması.",
        "allocations": [
            {"ticker": "KCHOL", "weight_pct": 40.0},
            {"ticker": "THYAO", "weight_pct": 35.0},
            {"ticker": "AGHOL", "weight_pct": 25.0},
        ],
        "default_lookback_days": 252,
        "default_rebalance": "none",
        "default_initial_capital": 100000.0,
    },
    {
        "id": "balanced_five",
        "name": "5'li Çekirdek Sepet",
        "description": "THYAO (%25), KCHOL (%25), PGSUS (%20), AGHOL (%15) ve BERA (%15) ile çeşitlendirilmiş çekirdek sepet.",
        "allocations": [
            {"ticker": "THYAO", "weight_pct": 25.0},
            {"ticker": "KCHOL", "weight_pct": 25.0},
            {"ticker": "PGSUS", "weight_pct": 20.0},
            {"ticker": "AGHOL", "weight_pct": 15.0},
            {"ticker": "BERA", "weight_pct": 15.0},
        ],
        "default_lookback_days": 252,
        "default_rebalance": "monthly",
        "default_initial_capital": 100000.0,
    },
    {
        "id": "single_leader",
        "name": "Tek Hisse Odak (THYAO %100)",
        "description": "Tüm başlangıç sermayesini THYAO (%100) hissesine odaklayarak XU100 endeksiyle yarıştırır.",
        "allocations": [
            {"ticker": "THYAO", "weight_pct": 100.0},
        ],
        "default_lookback_days": 252,
        "default_rebalance": "none",
        "default_initial_capital": 100000.0,
    },
]

TIME_MACHINE_PRESETS_BY_ID: Dict[str, Dict[str, Any]] = {
    preset["id"]: preset for preset in TIME_MACHINE_PRESETS
}


def get_time_machine_presets() -> List[Dict[str, Any]]:
    """Returns a safe deep copy of the 4 canonical Time Machine race presets."""
    return copy.deepcopy(TIME_MACHINE_PRESETS)


# ---------------------------------------------------------------------------
# Numeric & Sanitization Helpers
# ---------------------------------------------------------------------------

def _safe_float(value: Any, default: float = 0.0, ndigits: Optional[int] = None) -> float:
    """Converts value to a finite float (never NaN/Inf, normalizes -0.0 to 0.0)."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        num = default
    if not math.isfinite(num):
        num = default
    if ndigits is not None:
        num = round(num, ndigits)
    if num == 0.0:
        return 0.0
    return num


def _sanitize_payload(obj: Any) -> Any:
    """Recursively ensures every float in a nested structure is finite (no NaN/Inf)."""
    if isinstance(obj, float):
        return _safe_float(obj)
    if isinstance(obj, (np.floating,)):
        return _safe_float(float(obj))
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, dict):
        return {k: _sanitize_payload(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_payload(item) for item in obj]
    return obj


def _clean_ticker_strict(raw_ticker: Any) -> str:
    """Strictly cleans and validates a BIST ticker symbol without defaulting empty strings."""
    if not isinstance(raw_ticker, str):
        raise TimeMachineError(
            f"Geçersiz BIST hisse kodu: '{raw_ticker}'. 3-8 karakter alfanümerik kod girin (örn: THYAO).",
            status_code=400,
        )
    cleaned = raw_ticker.strip().upper()
    if cleaned.endswith(".IS"):
        cleaned = cleaned[:-3]
    if cleaned.startswith("^"):
        cleaned = cleaned[1:]
    if cleaned == "PEGASUS":
        cleaned = "PGSUS"

    if not cleaned or not _TICKER_RE.fullmatch(cleaned):
        raise TimeMachineError(
            f"Geçersiz BIST hisse kodu: '{raw_ticker}'. 3-8 karakter alfanümerik kod girin (örn: THYAO).",
            status_code=400,
        )
    if cleaned == BENCHMARK_TICKER:
        raise TimeMachineError(
            "XU100 kıyaslama (benchmark) endeksidir; portföy hissesi olarak seçilemez.",
            status_code=400,
        )
    return cleaned


def _normalize_allocations(
    allocations: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], bool]:
    """
    Validates 1-5 allocations, merges duplicate tickers while preserving order,
    and normalizes positive weights so they sum to exactly 100.0%.
    """
    if not isinstance(allocations, list) or len(allocations) == 0:
        raise TimeMachineError(
            "Portföyde en az 1, en fazla 5 BIST hissesi bulunmalıdır.",
            status_code=400,
        )
    if len(allocations) > 5:
        raise TimeMachineError(
            "Portföyde en fazla 5 BIST hissesi seçilebilir.",
            status_code=400,
        )

    merged: Dict[str, float] = {}
    ordered_tickers: List[str] = []

    for item in allocations:
        if not isinstance(item, dict):
            raise TimeMachineError(
                "Her portföy kalemi {'ticker': '...', 'weight_pct': ...} biçiminde olmalıdır.",
                status_code=400,
            )
        ticker = _clean_ticker_strict(item.get("ticker"))
        raw_weight = item.get("weight_pct")
        try:
            weight = float(raw_weight)
        except (TypeError, ValueError):
            raise TimeMachineError(
                f"{ticker} için ağırlık değeri geçerli bir sayı olmalıdır.",
                status_code=400,
            )
        if not math.isfinite(weight) or weight <= 0.0:
            raise TimeMachineError(
                f"{ticker} için ağırlık pozitif ve sonlu bir sayı olmalıdır (girilen: {raw_weight}).",
                status_code=400,
            )
        if ticker not in merged:
            ordered_tickers.append(ticker)
            merged[ticker] = weight
        else:
            merged[ticker] += weight

    if not (1 <= len(ordered_tickers) <= 5):
        raise TimeMachineError(
            "Portföyde en az 1, en fazla 5 benzersiz BIST hissesi bulunmalıdır.",
            status_code=400,
        )

    raw_sum = sum(merged[t] for t in ordered_tickers)
    if not math.isfinite(raw_sum) or raw_sum <= 0.0:
        raise TimeMachineError(
            "Portföy ağırlıklarının toplamı pozitif olmalıdır.",
            status_code=400,
        )

    was_normalized = abs(raw_sum - 100.0) > 1e-6

    # Exact fractions + display weight_pct summing strictly to 100.00
    rounded_weights: List[float] = []
    for idx, ticker in enumerate(ordered_tickers):
        if idx < len(ordered_tickers) - 1:
            w_pct = round((merged[ticker] / raw_sum) * 100.0, 2)
            rounded_weights.append(w_pct)
        else:
            residual = round(100.0 - sum(rounded_weights), 2)
            # Guard against degenerate rounding making the last weight <= 0
            if residual <= 0.0:
                residual = 0.01
                max_idx = int(np.argmax(rounded_weights))
                rounded_weights[max_idx] = round(rounded_weights[max_idx] - 0.01, 2)
            rounded_weights.append(residual)

    normalized: List[Dict[str, Any]] = []
    for ticker, w_pct in zip(ordered_tickers, rounded_weights):
        normalized.append(
            {
                "ticker": ticker,
                "raw_weight_pct": _safe_float(merged[ticker], ndigits=2),
                "weight_pct": _safe_float(w_pct, ndigits=2),
                "weight_fraction": _safe_float(w_pct / 100.0),
            }
        )

    return normalized, was_normalized


# ---------------------------------------------------------------------------
# Data Loading & Live BIST-100 Sync Fallback (Zero Synthetic Prices)
# ---------------------------------------------------------------------------

def _load_close_series(db: Session, ticker: str) -> pd.Series:
    """Loads daily adjusted close (or close) series indexed by trading date from SQLite `price_bars`."""
    rows = (
        db.query(PriceBar.timestamp, PriceBar.adj_close, PriceBar.close)
        .filter(PriceBar.ticker == ticker)
        .order_by(PriceBar.timestamp.asc())
        .all()
    )
    if not rows:
        return pd.Series(dtype=float)

    dates: List[date] = []
    prices: List[float] = []
    for ts, adj_close, close in rows:
        px = adj_close if (adj_close is not None and math.isfinite(float(adj_close)) and float(adj_close) > 0.0) else close
        if px is None:
            continue
        px_f = float(px)
        if not math.isfinite(px_f) or px_f <= 0.0:
            continue
        d_val = ts.date() if isinstance(ts, datetime) else ts
        dates.append(d_val)
        prices.append(px_f)

    if not dates:
        return pd.Series(dtype=float)

    series = pd.Series(prices, index=pd.Index(dates, name="date"), dtype=float)
    series = series[~series.index.duplicated(keep="last")].sort_index()
    return series


def _ensure_ticker_price_series(
    db: Session,
    ticker: str,
    bist100_map: Dict[str, Dict[str, Any]],
    is_benchmark: bool = False,
) -> Tuple[pd.Series, bool]:
    """
    Loads real daily closing prices from SQLite `price_bars`.
    If fewer than 30 bars exist:
      - For benchmark `XU100` or any ticker in `BIST_100_UNIVERSE`, attempts a live
        `sync_bist_ticker_full()` fetch from Yahoo Finance.
      - Never fabricates synthetic prices: raises `TimeMachineError(400)` on failure.
    Returns `(series, live_synced_flag)`.
    """
    series = _load_close_series(db, ticker)
    if len(series) >= MIN_TICKER_PRICE_BARS:
        return series, False

    if not is_benchmark and ticker not in bist100_map:
        raise TimeMachineError(
            f"Geçersiz veya desteklenmeyen BIST hisse kodu: '{ticker}'. "
            "Veritabanında yeterli fiyat geçmişi bulunamadı ve hisse BIST-100 evreninde yer almıyor.",
            status_code=400,
        )

    sync_error: Optional[str] = None
    try:
        from backend.pipeline import sync_bist_ticker_full

        sync_res = sync_bist_ticker_full(ticker, db=db, period="2y")
        if isinstance(sync_res, dict) and not sync_res.get("success"):
            sync_error = str(sync_res.get("error") or "canlı fiyat kaynağı yanıt vermedi")
    except Exception as exc:
        sync_error = str(exc)

    series = _load_close_series(db, ticker)
    if len(series) >= MIN_TICKER_PRICE_BARS:
        return series, True

    reason_suffix = f" ({sync_error})" if sync_error else ""
    if is_benchmark:
        raise TimeMachineError(
            f"XU100 endeksi için yeterli gerçek fiyat geçmişi bulunamadı (en az {MIN_TICKER_PRICE_BARS} işlem günü gerekli, "
            f"mevcut: {len(series)}){reason_suffix}.",
            status_code=400,
        )

    raise TimeMachineError(
        f"{ticker} için veritabanında yeterli gerçek fiyat geçmişi bulunamadı "
        f"(en az {MIN_TICKER_PRICE_BARS} gün gerekli, mevcut: {len(series)}) ve canlı BIST verisi çekilemedi"
        f"{reason_suffix}. Zaman Makinesi sentetik fiyat üretmez.",
        status_code=400,
    )


# ---------------------------------------------------------------------------
# Historical Event Markers
# ---------------------------------------------------------------------------

def _extract_earnings_events(
    db: Session,
    tickers: List[str],
    trading_dates: List[date],
    timeline_by_date: Dict[date, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Reads real KAP/UFRS `disclosure_date` values from SQLite `financial_statements`
    for the portfolio's tickers and snaps each disclosure within the backtest window
    to its matching (or next available) trading date on the timeline.
    """
    if not trading_dates:
        return []

    start_d = trading_dates[0]
    end_d = trading_dates[-1]

    rows = (
        db.query(
            FinancialStatement.ticker,
            FinancialStatement.period,
            FinancialStatement.disclosure_date,
        )
        .filter(FinancialStatement.ticker.in_(tickers))
        .order_by(FinancialStatement.disclosure_date.asc())
        .all()
    )

    events: List[Dict[str, Any]] = []
    seen_keys = set()

    for ticker, period, disc_dt in rows:
        if disc_dt is None:
            continue
        disc_date = disc_dt.date() if isinstance(disc_dt, datetime) else disc_dt
        if disc_date < start_d or disc_date > end_d:
            continue

        pos = bisect_left(trading_dates, disc_date)
        if pos >= len(trading_dates):
            continue
        matched_date = trading_dates[pos]
        dedup_key = (ticker, period, matched_date)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        point = timeline_by_date[matched_date]
        period_str = str(period or "")
        events.append(
            {
                "date": matched_date.isoformat(),
                "disclosure_date": disc_date.isoformat(),
                "type": "earnings",
                "ticker": ticker,
                "period": period_str,
                "label": f"{ticker} {period_str} Bilanço".strip(),
                "description": (
                    f"{ticker} {period_str} dönemi finansal sonuçları ilan edildi "
                    f"(günlük portföy getirisi: {point['daily_return_pct']:+.2f}%)."
                ),
                "portfolio_value": point["portfolio_value"],
                "portfolio_return_pct": point["portfolio_return_pct"],
                "return_pct": point["daily_return_pct"],
            }
        )

    return events


# ---------------------------------------------------------------------------
# Core Backtest Engine
# ---------------------------------------------------------------------------

def run_time_machine_backtest(
    allocations: List[Dict[str, Any]],
    initial_capital: float = DEFAULT_CAPITAL_TL,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    rebalance: str = DEFAULT_REBALANCE_MODE,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """
    Runs a real-price BIST portfolio race backtest against the `XU100` benchmark.

    Args:
        allocations: List of 1-5 dicts `{"ticker": "THYAO", "weight_pct": 50}`.
        initial_capital: Starting capital in TRY within `[1000.0, 100000000.0]`.
        lookback_days: `126` (6M), `252` (1Y), or `504` (2Y / Full History).
        rebalance: `"none"` (Buy & Hold) or `"monthly"` (Monthly Rebalancing).
        db: Optional SQLAlchemy Session.

    Returns:
        Full JSON-serializable backtest result with `timeline`, `metrics`,
        `asset_contributions`, `events`, and normalized `allocations`.
    """
    # 1. Validate scalar parameters
    try:
        capital = float(initial_capital)
    except (TypeError, ValueError):
        raise TimeMachineError("Başlangıç sermayesi geçerli bir sayı olmalıdır.", status_code=400)
    if not math.isfinite(capital) or capital < MIN_CAPITAL_TL or capital > MAX_CAPITAL_TL:
        raise TimeMachineError(
            f"Başlangıç sermayesi {MIN_CAPITAL_TL:,.0f} TL ile {MAX_CAPITAL_TL:,.0f} TL arasında olmalıdır.",
            status_code=400,
        )

    try:
        lookback = int(lookback_days)
    except (TypeError, ValueError):
        raise TimeMachineError(
            f"Geçersiz lookback_days değeri. Desteklenen değerler: {list(ALLOWED_LOOKBACK_DAYS)}.",
            status_code=400,
        )
    if lookback not in ALLOWED_LOOKBACK_DAYS:
        raise TimeMachineError(
            f"Geçersiz lookback_days: {lookback}. Desteklenen değerler: 126 (6 Ay), 252 (1 Yıl), 504 (2 Yıl).",
            status_code=400,
        )

    rebal_mode = str(rebalance or DEFAULT_REBALANCE_MODE).strip().lower()
    if rebal_mode not in ALLOWED_REBALANCE_MODES:
        raise TimeMachineError(
            f"Geçersiz rebalance modu: '{rebalance}'. Desteklenen değerler: 'none', 'monthly'.",
            status_code=400,
        )

    # 2. Validate & normalize allocations (1..5 tickers, weights summing to 100.0%)
    norm_allocs, weights_normalized = _normalize_allocations(allocations)
    tickers = [a["ticker"] for a in norm_allocs]
    target_weights = np.array([a["weight_fraction"] for a in norm_allocs], dtype=float)
    # Enforce exact unit sum in floating point
    target_weights = target_weights / float(np.sum(target_weights))

    # 3. Load real price series & align dates on inner join
    own_session = db is None
    session = db if db is not None else db_module.SessionLocal()
    try:
        bist100_map = get_bist100_map()
        live_synced_tickers: List[str] = []

        bench_series, bench_synced = _ensure_ticker_price_series(
            session, BENCHMARK_TICKER, bist100_map, is_benchmark=True
        )
        if bench_synced:
            live_synced_tickers.append(BENCHMARK_TICKER)

        asset_series_map: Dict[str, pd.Series] = {}
        asset_meta_map: Dict[str, Dict[str, Any]] = {}
        for alloc in norm_allocs:
            t = alloc["ticker"]
            ser, synced = _ensure_ticker_price_series(session, t, bist100_map, is_benchmark=False)
            if synced:
                live_synced_tickers.append(t)
            asset_series_map[t] = ser
            meta = get_company_meta(t, db=session)
            asset_meta_map[t] = meta
            alloc["name"] = meta.get("name", t)
            alloc["sector"] = meta.get("sector", "BIST")

        # Align all assets + XU100 on common trading dates (inner join)
        series_list = [bench_series.rename(BENCHMARK_TICKER)] + [
            asset_series_map[t].rename(t) for t in tickers
        ]
        aligned_df = pd.concat(series_list, axis=1, join="inner").dropna().sort_index()

        if len(aligned_df) < MIN_OVERLAP_TRADING_DAYS:
            raise TimeMachineError(
                f"Seçilen hisseler ({', '.join(tickers)}) ile XU100 arasında yeterli ortak işlem günü bulunamadı "
                f"(en az {MIN_OVERLAP_TRADING_DAYS} gün gerekli, mevcut: {len(aligned_df)}).",
                status_code=400,
            )

        # Slice the requested trailing window (or full available history if fewer bars)
        window_df = aligned_df.iloc[-lookback:].copy()
        trading_dates: List[date] = [
            d.date() if isinstance(d, datetime) else d for d in window_df.index
        ]
        n_days = len(trading_dates)
        n_assets = len(tickers)

        bench_prices = window_df[BENCHMARK_TICKER].to_numpy(dtype=float)
        asset_prices = window_df[tickers].to_numpy(dtype=float)  # shape: (n_days, n_assets)

        # 4. Run daily portfolio race simulation
        port_values = np.zeros(n_days, dtype=float)
        bench_values = capital * (bench_prices / bench_prices[0])
        bench_values[0] = capital

        # Per-asset cumulative TL P&L attribution (telescoping sum == net_profit_tl in both modes)
        asset_cum_pnl_tl = np.zeros(n_assets, dtype=float)
        rebalance_dates: List[str] = []

        # Initial allocation at t = 0
        shares = (capital * target_weights) / asset_prices[0]
        port_values[0] = capital
        final_asset_values = shares * asset_prices[0]

        for t in range(1, n_days):
            # Mark-to-market daily P&L using shares held from previous close
            price_diff = asset_prices[t] - asset_prices[t - 1]
            asset_cum_pnl_tl += shares * price_diff

            pos_values = shares * asset_prices[t]
            day_port_val = float(np.sum(pos_values))
            port_values[t] = day_port_val
            final_asset_values = pos_values

            # Monthly rebalancing at close on the first trading day of each new month
            if rebal_mode == "monthly" and (
                trading_dates[t].year != trading_dates[t - 1].year
                or trading_dates[t].month != trading_dates[t - 1].month
            ):
                if day_port_val > 0.0:
                    shares = (day_port_val * target_weights) / asset_prices[t]
                    rebalance_dates.append(trading_dates[t].isoformat())

        # 5. Build daily race timeline
        running_peak = np.maximum.accumulate(port_values)
        drawdowns = np.where(running_peak > 0.0, (port_values - running_peak) / running_peak, 0.0)
        drawdowns = np.minimum(0.0, drawdowns)

        daily_returns = np.zeros(n_days, dtype=float)
        if n_days > 1:
            prev_vals = port_values[:-1]
            daily_returns[1:] = np.where(prev_vals > 0.0, (port_values[1:] / prev_vals) - 1.0, 0.0)

        bench_daily_returns = np.zeros(n_days, dtype=float)
        if n_days > 1:
            prev_b = bench_values[:-1]
            bench_daily_returns[1:] = np.where(prev_b > 0.0, (bench_values[1:] / prev_b) - 1.0, 0.0)

        timeline: List[Dict[str, Any]] = []
        timeline_by_date: Dict[date, Dict[str, Any]] = {}
        for t in range(n_days):
            d_obj = trading_dates[t]
            p_val = _safe_float(port_values[t], ndigits=2)
            b_val = _safe_float(bench_values[t], ndigits=2)
            p_ret_pct = _safe_float((port_values[t] / capital - 1.0) * 100.0, ndigits=2)
            b_ret_pct = _safe_float((bench_values[t] / capital - 1.0) * 100.0, ndigits=2)
            alpha_pct = _safe_float(((port_values[t] - bench_values[t]) / capital) * 100.0, ndigits=2)
            dd_pct = _safe_float(min(0.0, float(drawdowns[t]) * 100.0), ndigits=2)
            d_ret_pct = _safe_float(daily_returns[t] * 100.0, ndigits=2)

            point = {
                "date": d_obj.isoformat(),
                "portfolio_value": p_val,
                "benchmark_value": b_val,
                "portfolio_return_pct": p_ret_pct,
                "benchmark_return_pct": b_ret_pct,
                "alpha_pct": alpha_pct,
                "drawdown_pct": dd_pct,
                "daily_return_pct": d_ret_pct,
            }
            timeline.append(point)
            timeline_by_date[d_obj] = point

        # Ensure exact initial capital on day 0
        timeline[0]["portfolio_value"] = _safe_float(capital, ndigits=2)
        timeline[0]["benchmark_value"] = _safe_float(capital, ndigits=2)
        timeline[0]["portfolio_return_pct"] = 0.0
        timeline[0]["benchmark_return_pct"] = 0.0
        timeline[0]["alpha_pct"] = 0.0
        timeline[0]["drawdown_pct"] = 0.0
        timeline[0]["daily_return_pct"] = 0.0

        # 6. Compute Institutional Performance Scorecard (metrics)
        r_p = daily_returns[1:]  # length n_days - 1
        r_b = bench_daily_returns[1:]
        n_ret = len(r_p)

        final_val = float(port_values[-1])
        bench_final_val = float(bench_values[-1])
        net_profit_tl = final_val - capital
        total_return_pct = (final_val / capital - 1.0) * 100.0
        benchmark_return_pct = (bench_final_val / capital - 1.0) * 100.0
        alpha_pct = ((final_val - bench_final_val) / capital) * 100.0
        beat_benchmark = bool(final_val > bench_final_val)

        years = max(n_ret / TRADING_DAYS_PER_YEAR, 1.0 / TRADING_DAYS_PER_YEAR)
        if final_val > 0.0 and capital > 0.0:
            cagr_pct = ((final_val / capital) ** (1.0 / years) - 1.0) * 100.0
        else:
            cagr_pct = -100.0

        mean_daily = float(np.mean(r_p)) if n_ret > 0 else 0.0
        std_daily = float(np.std(r_p, ddof=1)) if n_ret >= 2 else 0.0
        ann_vol_pct = std_daily * math.sqrt(TRADING_DAYS_PER_YEAR) * 100.0

        rf_daily = (RISK_FREE_RATE_ANNUAL_PCT / 100.0) / TRADING_DAYS_PER_YEAR
        excess_daily = mean_daily - rf_daily
        if std_daily > 1e-12:
            sharpe_ratio = (excess_daily / std_daily) * math.sqrt(TRADING_DAYS_PER_YEAR)
        else:
            sharpe_ratio = 0.0

        # Sortino ratio with MAR = 0% using Target Downside Deviation across all periods
        downside_sq = np.minimum(r_p - rf_daily, 0.0) ** 2
        downside_dev = math.sqrt(float(np.mean(downside_sq))) if n_ret > 0 else 0.0
        if downside_dev > 1e-12:
            sortino_ratio = (excess_daily / downside_dev) * math.sqrt(TRADING_DAYS_PER_YEAR)
        elif excess_daily > 0.0:
            sortino_ratio = 10.0  # Finite cap when zero downside days occurred
        else:
            sortino_ratio = 0.0

        trough_idx = int(np.argmin(drawdowns))
        max_dd_pct = min(0.0, float(drawdowns[trough_idx]) * 100.0)
        max_dd_date = trading_dates[trough_idx].isoformat()
        dd_peak_idx = int(np.argmax(port_values[: trough_idx + 1]))
        max_dd_peak_date = trading_dates[dd_peak_idx].isoformat()

        peak_idx = int(np.argmax(port_values))
        peak_value = float(port_values[peak_idx])
        peak_date = trading_dates[peak_idx].isoformat()

        win_days = int(np.sum(r_p > 0.0)) if n_ret > 0 else 0
        win_rate_pct = (win_days / n_ret) * 100.0 if n_ret > 0 else 0.0
        win_rate_pct = max(0.0, min(100.0, win_rate_pct))

        best_ret_pos = int(np.argmax(r_p)) if n_ret > 0 else 0
        worst_ret_pos = int(np.argmin(r_p)) if n_ret > 0 else 0
        best_day_idx = best_ret_pos + 1 if n_ret > 0 else 0
        worst_day_idx = worst_ret_pos + 1 if n_ret > 0 else 0

        best_day = {
            "date": trading_dates[best_day_idx].isoformat(),
            "return_pct": _safe_float(daily_returns[best_day_idx] * 100.0, ndigits=2),
        }
        worst_day = {
            "date": trading_dates[worst_day_idx].isoformat(),
            "return_pct": _safe_float(daily_returns[worst_day_idx] * 100.0, ndigits=2),
        }

        var_b = float(np.var(r_b, ddof=1)) if n_ret >= 2 else 0.0
        if var_b > 1e-12:
            cov_pb = float(np.cov(r_p, r_b, ddof=1)[0, 1])
            beta_vs_xu100 = cov_pb / var_b
        else:
            beta_vs_xu100 = 0.0

        metrics: Dict[str, Any] = {
            "final_value": _safe_float(final_val, ndigits=2),
            "benchmark_final_value": _safe_float(bench_final_val, ndigits=2),
            "net_profit_tl": _safe_float(net_profit_tl, ndigits=2),
            "total_return_pct": _safe_float(total_return_pct, ndigits=2),
            "benchmark_return_pct": _safe_float(benchmark_return_pct, ndigits=2),
            "alpha_pct": _safe_float(alpha_pct, ndigits=2),
            "beat_benchmark": beat_benchmark,
            "annualized_return_pct": _safe_float(cagr_pct, ndigits=2),
            "annualized_volatility_pct": _safe_float(ann_vol_pct, ndigits=2),
            "sharpe_ratio": _safe_float(sharpe_ratio, ndigits=2),
            "sharpe_note": "Yıllık risksiz faiz %0 bazlı fazla getiri / volatilite oranı",
            "risk_free_rate_pct": RISK_FREE_RATE_ANNUAL_PCT,
            "sortino_ratio": _safe_float(sortino_ratio, ndigits=2),
            "max_drawdown_pct": _safe_float(min(0.0, max_dd_pct), ndigits=2),
            "max_drawdown_date": max_dd_date,
            "max_drawdown_peak_date": max_dd_peak_date,
            "peak_value": _safe_float(peak_value, ndigits=2),
            "peak_date": peak_date,
            "win_rate_pct": _safe_float(win_rate_pct, ndigits=2),
            "best_day": best_day,
            "worst_day": worst_day,
            "beta_vs_xu100": _safe_float(beta_vs_xu100, ndigits=3),
        }

        # 7. Asset Contribution Breakdown (`asset_contributions`)
        asset_contributions: List[Dict[str, Any]] = []
        total_final_pos = float(np.sum(final_asset_values))
        for i, alloc in enumerate(norm_allocs):
            t = alloc["ticker"]
            start_px = float(asset_prices[0, i])
            end_px = float(asset_prices[-1, i])
            period_ret_pct = (end_px / start_px - 1.0) * 100.0 if start_px > 0.0 else 0.0
            contrib_tl = float(asset_cum_pnl_tl[i])
            return_contrib_pct = (contrib_tl / capital) * 100.0
            init_val_tl = capital * float(target_weights[i])
            fin_val_tl = float(final_asset_values[i])
            fin_weight_pct = (fin_val_tl / total_final_pos) * 100.0 if total_final_pos > 0.0 else 0.0

            asset_contributions.append(
                {
                    "ticker": t,
                    "name": alloc["name"],
                    "sector": alloc["sector"],
                    "initial_weight_pct": _safe_float(alloc["weight_pct"], ndigits=2),
                    "final_weight_pct": _safe_float(fin_weight_pct, ndigits=2),
                    "start_price": _safe_float(start_px, ndigits=4),
                    "end_price": _safe_float(end_px, ndigits=4),
                    "period_return_pct": _safe_float(period_ret_pct, ndigits=2),
                    "initial_value_tl": _safe_float(init_val_tl, ndigits=2),
                    "final_value_tl": _safe_float(fin_val_tl, ndigits=2),
                    "profit_contribution_tl": _safe_float(contrib_tl, ndigits=2),
                    "return_contribution_pct": _safe_float(return_contrib_pct, ndigits=2),
                }
            )

        # 8. Historical Event Markers (`events`)
        events: List[Dict[str, Any]] = _extract_earnings_events(
            db=session,
            tickers=tickers,
            trading_dates=trading_dates,
            timeline_by_date=timeline_by_date,
        )

        # Add worst single-day drop ("shock"), strongest rally ("rally"), peak ("peak"), max drawdown trough ("max_dd")
        shock_pt = timeline[worst_day_idx]
        events.append(
            {
                "date": shock_pt["date"],
                "type": "shock",
                "ticker": None,
                "label": "En Sert Günlük Düşüş",
                "description": (
                    f"Portföy tek günde {shock_pt['daily_return_pct']:+.2f}% ile dönem içi en sert düşüşünü yaşadı "
                    f"(portföy değeri: {shock_pt['portfolio_value']:,.2f} TL)."
                ),
                "portfolio_value": shock_pt["portfolio_value"],
                "portfolio_return_pct": shock_pt["portfolio_return_pct"],
                "return_pct": shock_pt["daily_return_pct"],
            }
        )

        rally_pt = timeline[best_day_idx]
        events.append(
            {
                "date": rally_pt["date"],
                "type": "rally",
                "ticker": None,
                "label": "En Güçlü Ralli Günü",
                "description": (
                    f"Portföy tek günde {rally_pt['daily_return_pct']:+.2f}% ile dönem içi en güçlü yükselişini kaydetti "
                    f"(portföy değeri: {rally_pt['portfolio_value']:,.2f} TL)."
                ),
                "portfolio_value": rally_pt["portfolio_value"],
                "portfolio_return_pct": rally_pt["portfolio_return_pct"],
                "return_pct": rally_pt["daily_return_pct"],
            }
        )

        peak_pt = timeline[peak_idx]
        events.append(
            {
                "date": peak_pt["date"],
                "type": "peak",
                "ticker": None,
                "label": "Portföy Zirvesi",
                "description": (
                    f"Portföy {peak_pt['portfolio_value']:,.2f} TL ({peak_pt['portfolio_return_pct']:+.2f}%) ile "
                    "dönem zirvesine ulaştı."
                ),
                "portfolio_value": peak_pt["portfolio_value"],
                "portfolio_return_pct": peak_pt["portfolio_return_pct"],
                "return_pct": peak_pt["portfolio_return_pct"],
            }
        )

        max_dd_pt = timeline[trough_idx]
        events.append(
            {
                "date": max_dd_pt["date"],
                "type": "max_dd",
                "ticker": None,
                "label": "Maksimum Düşüş Dibi",
                "description": (
                    f"Portföy zirveden {max_dd_pt['drawdown_pct']:.2f}% gerileyerek dönem içi en derin "
                    f"düşüş (MaxDD) noktasına indi ({max_dd_pt['portfolio_value']:,.2f} TL)."
                ),
                "portfolio_value": max_dd_pt["portfolio_value"],
                "portfolio_return_pct": max_dd_pt["portfolio_return_pct"],
                "return_pct": max_dd_pt["drawdown_pct"],
            }
        )

        events.sort(key=lambda e: (e["date"], e["type"], e.get("ticker") or ""))

        # Prepare clean normalized allocations list for response
        clean_allocs = [
            {
                "ticker": a["ticker"],
                "name": a["name"],
                "sector": a["sector"],
                "weight_pct": a["weight_pct"],
                "raw_weight_pct": a["raw_weight_pct"],
            }
            for a in norm_allocs
        ]

        payload: Dict[str, Any] = {
            "benchmark": BENCHMARK_TICKER,
            "initial_capital": _safe_float(capital, ndigits=2),
            "lookback_days": lookback,
            "actual_trading_days": n_days,
            "start_date": trading_dates[0].isoformat(),
            "end_date": trading_dates[-1].isoformat(),
            "rebalance": rebal_mode,
            "rebalance_count": len(rebalance_dates),
            "rebalance_dates": rebalance_dates,
            "weights_normalized": weights_normalized,
            "live_synced_tickers": live_synced_tickers,
            "data_source": "sqlite_price_bars",
            "allocations": clean_allocs,
            "metrics": metrics,
            "asset_contributions": asset_contributions,
            "events": events,
            "timeline": timeline,
        }
        return _sanitize_payload(payload)
    finally:
        if own_session:
            session.close()
