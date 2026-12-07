"""
QuantFlux Institutional Statistical Risk & VaR Engine (v3.3)
Computes real market risk metrics directly from SQLite `price_bars` daily closing prices:
- Parametric Normal VaR (95% & 99%)
- Parametric Student's t VaR (95% & 99%) using `scipy.stats.t.ppf` and exact
  unit-variance scaling sqrt((df - 2) / df) with active ModelConfig `students_t_df`
- Historical Simulation VaR (95% & 99%) & Expected Shortfall / CVaR (95% & 99%)
- Maximum Drawdown (MaxDD <= 0) with peak/trough dates
- Annualized Historical Volatility & RiskMetrics EWMA Volatility
- Real 6x6 Pearson Correlation Matrix across all BIST symbols + XU100
- CAPM Systematic vs. Idiosyncratic Variance Decomposition (strictly summing to 100%)
- Empirical Return Histogram + Normal & Student's t PDF curve coordinates
"""

from typing import Any, Dict, List, Optional, Tuple
import math

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats
from sqlalchemy.orm import Session

from backend.company_data import normalize_ticker_symbol
from backend.database import SessionLocal, init_db
from backend.model_config import get_active_model_config
from backend.models import PriceBar

CORE_CORRELATION_TICKERS = ["THYAO", "KCHOL", "AGHOL", "BERA", "PGSUS", "XU100"]


def _load_close_series(db: Session, ticker: str) -> pd.Series:
    """Loads daily adjusted close (or close) series indexed by trading date from SQLite `price_bars`."""
    clean = normalize_ticker_symbol(ticker)
    rows = (
        db.query(PriceBar.timestamp, PriceBar.adj_close, PriceBar.close)
        .filter(PriceBar.ticker == clean)
        .order_by(PriceBar.timestamp.asc())
        .all()
    )
    if not rows:
        return pd.Series(dtype=float)

    dates = [r[0] for r in rows]
    prices = [
        float(r[1] if (r[1] is not None and r[1] > 0) else r[2])
        for r in rows
    ]
    ser = pd.Series(prices, index=pd.Index(dates, name="date"), dtype=float)
    ser = ser[~ser.index.duplicated(keep="last")].sort_index()
    ser = ser[ser > 0]
    return ser


def _compute_ewma_volatility(returns: np.ndarray, lam: float = 0.94) -> float:
    """Computes RiskMetrics EWMA daily volatility (decimal)."""
    if len(returns) < 2:
        return 0.0
    var_t = float(np.var(returns, ddof=1))
    for r in returns:
        var_t = lam * var_t + (1.0 - lam) * float(r * r)
    return math.sqrt(max(0.0, var_t))


def _compute_max_drawdown(price_series: pd.Series) -> Tuple[float, Optional[str], Optional[str]]:
    """
    Computes Maximum Drawdown as a non-positive percentage (MaxDD <= 0.0)
    along with its peak and trough dates.
    """
    if len(price_series) < 2:
        return 0.0, None, None

    vals = price_series.to_numpy(dtype=float)
    idx = price_series.index
    running_peak = np.maximum.accumulate(vals)
    drawdowns = (vals - running_peak) / running_peak  # <= 0.0 everywhere
    trough_pos = int(np.argmin(drawdowns))
    max_dd = float(drawdowns[trough_pos])  # <= 0.0
    if max_dd >= 0.0:
        return 0.0, None, None

    peak_pos = int(np.argmax(vals[: trough_pos + 1]))
    return round(max_dd * 100.0, 2), str(idx[peak_pos]), str(idx[trough_pos])


def _compute_capm_risk_decomposition(
    ticker_clean: str,
    stock_returns: pd.Series,
    market_returns: pd.Series,
) -> Dict[str, Any]:
    """
    Decomposes total return variance into Systematic Market Risk (XU100 β²σ_m²)
    and Idiosyncratic / Company-Specific Risk (σ_ε²) summing strictly to 100.0%.
    """
    if ticker_clean == "XU100":
        return {
            "systematic_risk_pct": 100.0,
            "idiosyncratic_risk_pct": 0.0,
            "market_beta": 1.0,
            "r_squared": 1.0,
            "benchmark": "XU100",
            "observations": int(len(stock_returns)),
        }

    if len(stock_returns) < 20 or len(market_returns) < 20:
        return {
            "systematic_risk_pct": 50.0,
            "idiosyncratic_risk_pct": 50.0,
            "market_beta": 1.0,
            "r_squared": 0.5,
            "benchmark": "XU100",
            "observations": 0,
        }

    aligned = pd.concat(
        [stock_returns.rename("stock"), market_returns.rename("mkt")],
        axis=1,
    ).dropna()

    if len(aligned) < 20:
        return {
            "systematic_risk_pct": 50.0,
            "idiosyncratic_risk_pct": 50.0,
            "market_beta": 1.0,
            "r_squared": 0.5,
            "benchmark": "XU100",
            "observations": int(len(aligned)),
        }

    s_vals = aligned["stock"].to_numpy(dtype=float)
    m_vals = aligned["mkt"].to_numpy(dtype=float)
    var_s = float(np.var(s_vals, ddof=1))
    var_m = float(np.var(m_vals, ddof=1))

    if var_s <= 1e-14 or var_m <= 1e-14:
        return {
            "systematic_risk_pct": 0.0,
            "idiosyncratic_risk_pct": 100.0,
            "market_beta": 0.0,
            "r_squared": 0.0,
            "benchmark": "XU100",
            "observations": int(len(aligned)),
        }

    cov_sm = float(np.cov(s_vals, m_vals, ddof=1)[0, 1])
    beta = cov_sm / var_m
    corr = cov_sm / math.sqrt(var_s * var_m)
    r_sq = max(0.0, min(1.0, corr * corr))
    sys_pct = round(r_sq * 100.0, 1)
    idio_pct = round(100.0 - sys_pct, 1)

    return {
        "systematic_risk_pct": sys_pct,
        "idiosyncratic_risk_pct": idio_pct,
        "market_beta": round(beta, 3),
        "r_squared": round(r_sq, 4),
        "benchmark": "XU100",
        "observations": int(len(aligned)),
    }


def _compute_correlation_matrix(
    db: Session,
    active_ticker: str,
    window: int,
) -> Dict[str, Any]:
    """
    Computes the real Pearson correlation matrix from daily simple returns in `price_bars`
    across the 6 core symbols (`THYAO`, `KCHOL`, `AGHOL`, `BERA`, `PGSUS`, `XU100`)
    plus `active_ticker` if it has bars and isn't already in the list.
    """
    tickers = list(CORE_CORRELATION_TICKERS)
    if active_ticker not in tickers:
        tickers.insert(0, active_ticker)

    series_map: Dict[str, pd.Series] = {}
    for t in tickers:
        px = _load_close_series(db, t)
        if len(px) >= 21:
            rets = px.pct_change().dropna().tail(window)
            if len(rets) >= 20:
                series_map[t] = rets

    valid_tickers = [t for t in tickers if t in series_map]
    if not valid_tickers:
        return {"tickers": [], "matrix": [], "observations": 0}

    df = pd.DataFrame(series_map)[valid_tickers]
    aligned_df = df.dropna()
    corr_df = aligned_df.corr(method="pearson") if len(aligned_df) >= 20 else df.corr(method="pearson", min_periods=10)

    matrix: List[List[float]] = []
    for i, t_row in enumerate(valid_tickers):
        row_vals: List[float] = []
        for j, t_col in enumerate(valid_tickers):
            if i == j:
                row_vals.append(1.0)
            else:
                val = corr_df.loc[t_row, t_col]
                if pd.isna(val):
                    row_vals.append(0.0)
                else:
                    row_vals.append(round(max(-1.0, min(1.0, float(val))), 4))
        matrix.append(row_vals)

    return {
        "tickers": valid_tickers,
        "matrix": matrix,
        "observations": int(len(aligned_df) if len(aligned_df) >= 20 else len(df)),
    }


def _build_distribution_curves(
    returns_pct: np.ndarray,
    mu_pct: float,
    sigma_pct: float,
    df: float,
    num_bins: int = 28,
) -> Dict[str, Any]:
    """
    Builds empirical return histogram density and smooth Normal & unit-variance-scaled
    Student's t PDF curves over the return range (in daily percentage units).
    """
    if len(returns_pct) < 5 or sigma_pct <= 1e-9:
        return {
            "bin_centers_pct": [],
            "histogram_density": [],
            "normal_pdf": [],
            "student_t_pdf": [],
        }

    lo = min(float(np.min(returns_pct)), mu_pct - 4.0 * sigma_pct)
    hi = max(float(np.max(returns_pct)), mu_pct + 4.0 * sigma_pct)
    if hi <= lo:
        hi = lo + 1.0

    edges = np.linspace(lo, hi, num_bins + 1)
    hist_density, _ = np.histogram(returns_pct, bins=edges, density=True)
    centers = 0.5 * (edges[:-1] + edges[1:])

    norm_pdf = scipy_stats.norm.pdf(centers, loc=mu_pct, scale=sigma_pct)
    t_scale = sigma_pct * math.sqrt((df - 2.0) / df)
    t_pdf = scipy_stats.t.pdf(centers, df=df, loc=mu_pct, scale=t_scale)

    return {
        "bin_centers_pct": [round(float(x), 2) for x in centers],
        "histogram_density": [round(float(y), 5) for y in hist_density],
        "normal_pdf": [round(float(y), 5) for y in norm_pdf],
        "student_t_pdf": [round(float(y), 5) for y in t_pdf],
    }


class RiskVaREngine:
    """
    Real Statistical Market Risk, VaR, CVaR, Max Drawdown & Correlation Engine
    powered by SQLite `price_bars` and `scipy.stats`.
    """

    @classmethod
    def analyze_ticker_risk(
        cls,
        ticker: str = "THYAO",
        students_t_df: Optional[float] = None,
        history_window: Optional[int] = None,
        var_confidence: Optional[float] = None,
        ewma_lambda: Optional[float] = None,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        init_db()
        own_session = db is None
        session = db if db is not None else SessionLocal()

        try:
            clean = normalize_ticker_symbol(ticker)
            cfg = get_active_model_config(db=session).get("risk_var", {})

            df = float(students_t_df if students_t_df is not None else cfg.get("students_t_df", 5.0))
            df = max(2.05, min(50.0, df))  # Strictly > 2 for finite variance

            window = int(history_window if history_window is not None else cfg.get("history_window", 252))
            window = max(30, min(1000, window))

            conf = float(var_confidence if var_confidence is not None else cfg.get("var_confidence", 0.99))
            if conf not in (0.95, 0.99, 0.999):
                conf = 0.99

            lam = float(ewma_lambda if ewma_lambda is not None else cfg.get("ewma_lambda", 0.94))
            lam = max(0.80, min(0.99, lam))

            price_series = _load_close_series(session, clean)
            if len(price_series) < 25:
                return {
                    "ticker": clean,
                    "available": False,
                    "data_source": "insufficient_price_bars",
                    "error": f"{clean} için Risk & VaR hesaplamasına yetecek günlük fiyat verisi (en az 25 bar) bulunamadı.",
                    "observations": int(len(price_series)),
                }

            # Slice to configured history_window + 1 prices -> `window` daily returns
            window_prices = price_series.tail(window + 1)
            simple_rets_ser = window_prices.pct_change().dropna()
            log_rets_ser = np.log(window_prices / window_prices.shift(1)).dropna()

            rets = simple_rets_ser.to_numpy(dtype=float)
            log_rets = log_rets_ser.to_numpy(dtype=float)
            n_obs = len(rets)

            mu = float(np.mean(rets))
            sigma = float(np.std(rets, ddof=1))
            log_sigma = float(np.std(log_rets, ddof=1))
            ewma_sigma = _compute_ewma_volatility(rets, lam=lam)

            # 1. Parametric Normal VaR (95% & 99%) — positive loss magnitude in %
            z_95 = float(scipy_stats.norm.ppf(0.05))  # -1.64485
            z_99 = float(scipy_stats.norm.ppf(0.01))  # -2.32635
            param_var_95_normal = max(0.0, -(mu + z_95 * sigma)) * 100.0
            param_var_99_normal = max(0.0, -(mu + z_99 * sigma)) * 100.0

            # 2. Parametric Student's t VaR (95% & 99%) with exact unit-variance scaling sqrt((df - 2) / df)
            unit_var_scale = math.sqrt((df - 2.0) / df)
            t_95 = float(scipy_stats.t.ppf(0.05, df=df))
            t_99 = float(scipy_stats.t.ppf(0.01, df=df))
            param_var_95_t = max(0.0, -(mu + sigma * unit_var_scale * t_95)) * 100.0
            param_var_99_t = max(0.0, -(mu + sigma * unit_var_scale * t_99)) * 100.0

            # Active configured confidence Student's t VaR
            t_conf = float(scipy_stats.t.ppf(1.0 - conf, df=df))
            active_param_var_t = max(0.0, -(mu + sigma * unit_var_scale * t_conf)) * 100.0

            # 3. Historical Simulation VaR (95% & 99%) & Expected Shortfall (CVaR 95% & 99%)
            q_05 = float(np.percentile(rets, 5.0))
            q_01 = float(np.percentile(rets, 1.0))
            hist_var_95 = max(0.0, -q_05) * 100.0
            hist_var_99 = max(0.0, -q_01) * 100.0

            tail_05 = rets[rets <= q_05]
            if len(tail_05) == 0:
                tail_05 = np.sort(rets)[:1]
            cvar_95 = max(hist_var_95, max(0.0, -float(np.mean(tail_05))) * 100.0)

            tail_01 = rets[rets <= q_01]
            if len(tail_01) == 0:
                tail_01 = np.sort(rets)[:1]
            cvar_99 = max(hist_var_99, max(0.0, -float(np.mean(tail_01))) * 100.0)

            # 4. Maximum Drawdown (<= 0.0 %)
            max_dd_pct, dd_peak_date, dd_trough_date = _compute_max_drawdown(window_prices)

            # 5. CAPM Systematic vs. Idiosyncratic Risk Decomposition (100% total)
            xu100_prices = _load_close_series(session, "XU100").tail(window + 1)
            xu100_rets = xu100_prices.pct_change().dropna()
            risk_decomp = _compute_capm_risk_decomposition(clean, simple_rets_ser, xu100_rets)

            # 6. Real 6x6 Pearson Correlation Matrix
            corr_matrix = _compute_correlation_matrix(session, clean, window=window)

            # 7. Distribution Histogram + Normal & Student's t PDF Curves
            rets_pct = rets * 100.0
            dist = _build_distribution_curves(
                returns_pct=rets_pct,
                mu_pct=mu * 100.0,
                sigma_pct=sigma * 100.0,
                df=df,
            )
            dist["var_99_normal_cutoff_pct"] = round(-param_var_99_normal, 2)
            dist["var_99_student_t_cutoff_pct"] = round(-param_var_99_t, 2)
            dist["hist_var_95_cutoff_pct"] = round(-hist_var_95, 2)
            dist["hist_var_99_cutoff_pct"] = round(-hist_var_99, 2)

            return {
                "ticker": clean,
                "available": True,
                "data_source": "sqlite_price_bars",
                "observations": int(n_obs),
                "date_range": {
                    "start": str(window_prices.index[0]),
                    "end": str(window_prices.index[-1]),
                },
                "parameters": {
                    "students_t_df": round(df, 2),
                    "unit_variance_scale": round(unit_var_scale, 4),
                    "history_window": window,
                    "var_confidence": conf,
                    "ewma_lambda": round(lam, 3),
                },
                "metrics": {
                    "mean_daily_return_pct": round(mu * 100.0, 4),
                    "daily_volatility_pct": round(sigma * 100.0, 3),
                    "daily_log_volatility_pct": round(log_sigma * 100.0, 3),
                    "annualized_volatility_pct": round(sigma * math.sqrt(252.0) * 100.0, 2),
                    "ewma_daily_volatility_pct": round(ewma_sigma * 100.0, 3),
                    "ewma_annualized_volatility_pct": round(ewma_sigma * math.sqrt(252.0) * 100.0, 2),
                    # Parametric Normal VaR (positive loss %)
                    "param_var_95_normal_pct": round(param_var_95_normal, 2),
                    "param_var_99_normal_pct": round(param_var_99_normal, 2),
                    # Parametric Student's t VaR (positive loss %)
                    "param_var_95_student_t_pct": round(param_var_95_t, 2),
                    "param_var_99_student_t_pct": round(param_var_99_t, 2),
                    "active_param_var_pct": round(active_param_var_t, 2),
                    # Historical Simulation VaR & CVaR (positive loss %)
                    "hist_var_95_pct": round(hist_var_95, 2),
                    "hist_var_99_pct": round(hist_var_99, 2),
                    "cvar_95_pct": round(cvar_95, 2),
                    "cvar_99_pct": round(cvar_99, 2),
                    # Maximum Drawdown (<= 0.0 %)
                    "max_drawdown_pct": max_dd_pct,
                    "max_drawdown_peak_date": dd_peak_date,
                    "max_drawdown_trough_date": dd_trough_date,
                    # Higher moments
                    "skewness": round(float(scipy_stats.skew(rets)), 3),
                    "excess_kurtosis": round(float(scipy_stats.kurtosis(rets)), 3),
                },
                "risk_decomposition": risk_decomp,
                "correlation_matrix": corr_matrix,
                "distribution": dist,
            }
        finally:
            if own_session:
                session.close()
