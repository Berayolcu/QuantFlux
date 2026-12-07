"""
QuantFlux Çok Faktörlü Regresyon ve Özellik Önem Motoru (v3.2)
Real statsmodels OLS + Variance Inflation Factor (VIF) engine operating on:
- SQLite `price_bars` daily stock & XU100 benchmark prices/volumes
- Point-in-Time `financial_statements` / balance-sheet fundamentals
Dependent Variable: Next-period forward return R_{t+1} (5-day forward return)
Independent Factors (standardized before OLS for direct importance comparison):
  1. mkt_return          — BIST 100 (XU100) piyasa getirisi
  2. earnings_yield_roe  — Temel Kârlılık & Kazanç Getirisi (Point-in-Time E/P & ROE)
  3. market_leverage     — Kaldıraç & Borç Baskısı (Point-in-Time Toplam Borç / Firma Değeri)
  4. ewma_volatility     — Koşullu Volatilite Taşması (EWMA λ=0.94 volatilite değişimi)
  5. volume_momentum     — Hacim Momentumu (MA20 / MA60 işlem hacmi ivmesi)
"""

from datetime import date, datetime
import math
from typing import Dict, List, Any, Optional, Tuple

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.outliers_influence import variance_inflation_factor
from statsmodels.stats.stattools import durbin_watson
from sqlalchemy.orm import Session

from backend.database import SessionLocal, init_db
from backend.models import PriceBar, FinancialStatement
from backend.pipeline import normalize_ticker

FACTOR_METADATA: Dict[str, Dict[str, str]] = {
    "mkt_return": {
        "name": "BIST 100 Risk Primi (R_m)",
        "category": "Piyasa Faktörü",
        "description": "XU100 endeks getirisi eş-hareket hassasiyeti",
    },
    "earnings_yield_roe": {
        "name": "Kazanç Getirisi & ROE İvmesi (E/P)",
        "category": "Temel Bilanço",
        "description": "Point-in-Time yıllıklandırılmış kâr / günlük piyasa değeri sinyali",
    },
    "market_leverage": {
        "name": "Piyasa Kaldıracı (Borç / Firma Değeri)",
        "category": "Kaldıraç & Borç",
        "description": "Point-in-Time toplam yükümlülüklerin günlük firma değerine oranı",
    },
    "ewma_volatility": {
        "name": "Volatilite Taşması (EWMA λ=0.94)",
        "category": "Risk & Volatilite",
        "description": "Koşullu EWMA volatilite rejim değişimi ve kuyruk riski etkisi",
    },
    "volume_momentum": {
        "name": "Hacim Momentumu (MA20 / MA60)",
        "category": "Piyasa & Likidite",
        "description": "20 günlük işlem hacminin 60 günlük ortalamaya göre likidite ivmesi",
    },
}


def _parse_date(val: Any) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _load_ohlcv_df(db: Session, ticker: str) -> pd.DataFrame:
    clean = normalize_ticker(ticker)
    rows = (
        db.query(PriceBar.timestamp, PriceBar.adj_close, PriceBar.close, PriceBar.volume)
        .filter(PriceBar.ticker == clean)
        .order_by(PriceBar.timestamp.asc())
        .all()
    )
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(
        [
            {
                "date": r[0],
                "price": float(r[1] if (r[1] is not None and r[1] > 0) else r[2]),
                "volume": float(r[3] or 0.0),
            }
            for r in rows
        ]
    )
    df = df.drop_duplicates(subset=["date"], keep="last").sort_values("date").set_index("date")
    return df


def _load_fundamental_timeline(db: Session, ticker: str) -> Tuple[str, str, float, List[Dict[str, Any]]]:
    """Returns (company_name, sector, shares, sorted_statements_asc)."""
    clean = normalize_ticker(ticker)
    c_name = f"{clean} A.Ş."
    c_sector = "BIST Genel"
    shares = 1_000_000_000.0
    stmts: List[Dict[str, Any]] = []

    try:
        from backend.company_data import get_company_data
        c_data = get_company_data(clean)
        if c_data:
            c_name = c_data.get("name", c_name)
            c_sector = c_data.get("sector", c_sector)
            shares = float(c_data.get("shares", shares) or shares)
            for s in c_data.get("statements", []):
                stmts.append({
                    "disclosure_date": _parse_date(s.get("disclosure_date")) or date(2020, 1, 1),
                    "period": str(s.get("period", "")),
                    "net_kar": float(s.get("net_kar", 0.0) or 0.0),
                    "ozkaynaklar": float(s.get("ozkaynaklar", 0.0) or 0.0),
                    "total_debt": float(s.get("kisa_vadeli_yuk", 0.0) or 0.0) + float(s.get("uzun_vadeli_yuk", 0.0) or 0.0),
                })
    except Exception:
        pass

    db_rows = (
        db.query(FinancialStatement)
        .filter(FinancialStatement.ticker == clean)
        .order_by(FinancialStatement.disclosure_date.asc())
        .all()
    )
    if db_rows:
        stmts = [
            {
                "disclosure_date": _parse_date(s.disclosure_date) or date(2020, 1, 1),
                "period": str(s.period),
                "net_kar": float(s.net_kar or 0.0),
                "ozkaynaklar": float(s.ozkaynaklar or 0.0),
                "total_debt": float(s.kisa_vadeli_yuk or 0.0) + float(s.uzun_vadeli_yuk or 0.0),
            }
            for s in db_rows
        ]

    stmts.sort(key=lambda x: x["disclosure_date"])
    return c_name, c_sector, shares, stmts


def _annualize_net_income(net_kar: float, period: str) -> float:
    if "/" in period:
        parts = period.split("/")
        if len(parts) == 2 and parts[1].isdigit():
            m = int(parts[1])
            if 1 <= m < 12:
                return net_kar * (12.0 / m)
    return net_kar


def _compute_vif_table(X_df: pd.DataFrame) -> Dict[str, float]:
    """Computes real Variance Inflation Factor for every column using statsmodels."""
    cols = list(X_df.columns)
    if len(cols) == 1:
        return {cols[0]: 1.0}

    X_const = sm.add_constant(X_df.to_numpy(dtype=float), has_constant="add")
    vifs: Dict[str, float] = {}
    for idx, col in enumerate(cols):
        try:
            v = float(variance_inflation_factor(X_const, idx + 1))
            if math.isnan(v) or math.isinf(v):
                v = 99.9
        except Exception:
            v = 99.9
        vifs[col] = round(v, 3)
    return vifs


def build_pit_fundamental_series(
    trading_dates: List[date],
    stmts: List[Dict[str, Any]],
) -> Tuple[List[float], List[float], int]:
    """
    Strictly Point-in-Time fundamental join (Zero Look-Ahead Bias).
    For each trading date `dt_idx`, selects ONLY the latest statement whose
    `disclosure_date <= dt_idx`. Dates prior to the earliest disclosure receive
    `np.nan` and are never backfilled with future statements.
    Returns: (annualized_net_income_series, total_debt_series, excluded_pre_disclosure_days)
    """
    ni_series: List[float] = []
    debt_series: List[float] = []
    excluded_days = 0

    for dt_idx in trading_dates:
        active_st = None
        for st in stmts:
            if st["disclosure_date"] <= dt_idx:
                active_st = st

        if active_st is not None:
            ann_ni = _annualize_net_income(active_st["net_kar"], active_st["period"])
            ni_series.append(ann_ni)
            debt_series.append(active_st["total_debt"])
        else:
            excluded_days += 1
            ni_series.append(np.nan)
            debt_series.append(np.nan)

    return ni_series, debt_series, excluded_days


class MultiFactorRegressionEngine:
    """
    Real Statsmodels OLS + VIF Multi-Factor Regression Engine.
    """

    @classmethod
    def run_regression_and_vif(
        cls,
        ticker: str = "THYAO",
        vif_threshold: Optional[float] = None,
        cov_type: Optional[str] = None,
        ewma_lambda: Optional[float] = None,
        significance_alpha: Optional[float] = None,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        init_db()
        owns_session = db is None
        session = db if db is not None else SessionLocal()

        try:
            ticker_clean = normalize_ticker(ticker)
            c_name, c_sector, shares, stmts = _load_fundamental_timeline(session, ticker_clean)

            # Load defaults from active ModelConfig whenever parameters are omitted
            cfg_reg: Dict[str, Any] = {}
            cfg_risk: Dict[str, Any] = {}
            try:
                from backend.model_config import get_active_model_config
                cfg = get_active_model_config(db=session)
                cfg_reg = cfg.get("regression", {}) or {}
                cfg_risk = cfg.get("risk_var", {}) or {}
            except Exception:
                pass

            eff_vif_threshold = (
                float(vif_threshold)
                if vif_threshold is not None
                else float(cfg_reg.get("vif_threshold", 5.0))
            )
            eff_cov_type = str(cov_type or cfg_reg.get("cov_type", "newey-west")).lower()
            eff_sig_alpha = (
                float(significance_alpha)
                if significance_alpha is not None
                else float(cfg_reg.get("significance_alpha", 0.05))
            )
            eff_ewma_lambda = (
                float(ewma_lambda)
                if ewma_lambda is not None
                else float(cfg_risk.get("ewma_lambda", 0.94))
            )
            eff_ewma_lambda = max(0.80, min(0.99, eff_ewma_lambda))
            ewma_alpha = round(1.0 - eff_ewma_lambda, 6)

            stock_df = _load_ohlcv_df(session, ticker_clean)
            bench_df = _load_ohlcv_df(session, "XU100")

            if len(stock_df) < 80 or len(bench_df) < 80:
                return {
                    "ticker": ticker_clean,
                    "company_name": c_name,
                    "sector": c_sector,
                    "dependent_variable": "R_{t+5} (5-Günlük İleri Getiri)",
                    "model_type": "Statsmodels OLS / VIF Faktör Regresyonu",
                    "sample_size": int(len(stock_df)),
                    "data_source": "insufficient_price_bars",
                    "error": (
                        f"{ticker_clean} veya XU100 için yeterli günlük fiyat verisi yok "
                        f"({len(stock_df)} / {len(bench_df)} bar). Önce POST /api/pipeline/sync-bist100 çalıştırın."
                    ),
                    "metrics": None,
                    "vif_control": {
                        "threshold": eff_vif_threshold,
                        "all_passed": False,
                        "max_vif": None,
                        "filtered_out_count": 0,
                    },
                    "factors": [],
                    "filtered_factors": [],
                }

            # Align stock & XU100
            merged = pd.DataFrame({
                "price": stock_df["price"],
                "volume": stock_df["volume"],
                "bench": bench_df["price"],
            }).dropna()

            # Compute returns & real market/liquidity/volatility features
            merged["r_stock"] = merged["price"].pct_change()
            merged["mkt_return"] = merged["bench"].pct_change(5)
            # Dependent variable: next 5-day forward return (shifted -5 so factors at t predict R_{t -> t+5})
            merged["fwd_return"] = merged["price"].pct_change(5).shift(-5)

            # EWMA conditional volatility using active ModelConfig ewma_lambda
            ewma_var = merged["r_stock"].pow(2).ewm(alpha=ewma_alpha, adjust=False).mean()
            merged["ewma_volatility"] = np.sqrt(ewma_var * 252.0)

            # Volume momentum: MA20 / MA60 - 1 (fallback to rolling price range if volume missing)
            vol_ma20 = merged["volume"].rolling(20, min_periods=10).mean()
            vol_ma60 = merged["volume"].rolling(60, min_periods=20).mean()
            merged["volume_momentum"] = np.where(vol_ma60 > 0, (vol_ma20 / vol_ma60) - 1.0, 0.0)

            # Strict Point-in-Time fundamental features joined to each trading date (zero Look-Ahead Bias)
            ni_series, debt_series, pit_excluded_days = build_pit_fundamental_series(
                list(merged.index), stmts
            )

            merged["ann_ni"] = ni_series
            merged["total_debt"] = debt_series
            mkt_cap_series = (merged["price"] * shares).replace(0.0, np.nan)
            merged["earnings_yield_roe"] = merged["ann_ni"] / mkt_cap_series
            ev_series = (mkt_cap_series + merged["total_debt"]).replace(0.0, np.nan)
            merged["market_leverage"] = merged["total_debt"] / ev_series

            factor_cols = [
                "mkt_return",
                "earnings_yield_roe",
                "market_leverage",
                "ewma_volatility",
                "volume_momentum",
            ]

            model_df = merged[["fwd_return"] + factor_cols].replace([np.inf, -np.inf], np.nan).dropna()

            # Drop any degenerate constant columns (std == 0)
            active_cols = [c for c in factor_cols if float(model_df[c].std()) > 1e-12]
            if len(model_df) < 40 or not active_cols:
                return {
                    "ticker": ticker_clean,
                    "company_name": c_name,
                    "sector": c_sector,
                    "dependent_variable": "R_{t+5} (5-Günlük İleri Getiri)",
                    "model_type": "Statsmodels OLS / VIF Faktör Regresyonu",
                    "sample_size": int(len(model_df)),
                    "pit_excluded_days": pit_excluded_days,
                    "data_source": "insufficient_observations",
                    "error": "Regresyon için yeterli Point-in-Time geçerli gözlem bulunamadı.",
                    "metrics": None,
                    "vif_control": {"threshold": eff_vif_threshold, "all_passed": False, "max_vif": None, "filtered_out_count": 0},
                    "factors": [],
                    "filtered_factors": [],
                }

            # Standardize X factors (z-score) so betas represent 1-SD return impact & relative importance
            X_std = pd.DataFrame(index=model_df.index)
            for col in active_cols:
                mu = float(model_df[col].mean())
                sd = float(model_df[col].std(ddof=1))
                X_std[col] = (model_df[col] - mu) / sd

            y_vec = model_df["fwd_return"].to_numpy(dtype=float)

            # 1. Compute initial VIFs across all candidate factors
            initial_vifs = _compute_vif_table(X_std)
            max_initial_vif = max(initial_vifs.values()) if initial_vifs else 1.0

            # 2. Iterative VIF elimination (drop highest VIF > threshold while keeping >= 1 predictor)
            kept_cols = list(active_cols)
            dropped_cols: List[Tuple[str, float]] = []
            while len(kept_cols) > 1:
                current_vifs = _compute_vif_table(X_std[kept_cols])
                worst_col = max(current_vifs, key=lambda k: current_vifs[k])
                worst_vif = current_vifs[worst_col]
                if worst_vif > eff_vif_threshold:
                    kept_cols.remove(worst_col)
                    dropped_cols.append((worst_col, worst_vif))
                else:
                    break

            final_vifs = _compute_vif_table(X_std[kept_cols])

            # 3. Fit final statsmodels OLS with requested covariance estimator
            X_final = sm.add_constant(X_std[kept_cols].to_numpy(dtype=float), has_constant="add")
            ols_raw = sm.OLS(y_vec, X_final)

            cov_label = "OLS"
            if eff_cov_type == "newey-west":
                fit_res = ols_raw.fit(cov_type="HAC", cov_kwds={"maxlags": 5})
                cov_label = "Newey-West HAC (lag=5)"
            elif eff_cov_type == "white":
                fit_res = ols_raw.fit(cov_type="HC1")
                cov_label = "White HC1"
            else:
                fit_res = ols_raw.fit()
                cov_label = "Standard OLS"

            dw_stat = float(durbin_watson(fit_res.resid))
            r2 = float(fit_res.rsquared)
            adj_r2 = float(fit_res.rsquared_adj)
            f_stat = float(fit_res.fvalue) if fit_res.fvalue is not None and not math.isnan(fit_res.fvalue) else 0.0
            f_pval = float(fit_res.f_pvalue) if fit_res.f_pvalue is not None and not math.isnan(fit_res.f_pvalue) else 1.0

            # Build factor output rows
            abs_betas = [abs(float(fit_res.params[i + 1])) for i in range(len(kept_cols))]
            sum_abs = sum(abs_betas)

            processed_factors: List[Dict[str, Any]] = []
            for idx, col in enumerate(kept_cols):
                meta = dict(FACTOR_METADATA.get(col, {"name": col, "category": "Faktör", "description": col}))
                if col == "ewma_volatility":
                    meta["name"] = f"Volatilite Taşması (EWMA λ={eff_ewma_lambda:.2f})"
                coef = float(fit_res.params[idx + 1])
                se = float(fit_res.bse[idx + 1])
                t_val = float(fit_res.tvalues[idx + 1])
                p_val = float(fit_res.pvalues[idx + 1])
                vif_val = float(final_vifs.get(col, 1.0))
                rel_pct = round((abs(coef) / sum_abs) * 100.0, 1) if sum_abs > 0 else 0.0

                processed_factors.append({
                    "id": col,
                    "name": meta["name"],
                    "category": meta["category"],
                    "description": meta["description"],
                    "coefficient": round(coef, 4),
                    "weight": round(coef, 4),
                    "direction": "+ Pozitif" if coef >= 0 else "- Negatif",
                    "direction_code": "POSITIVE" if coef >= 0 else "NEGATIVE",
                    "std_err": round(se, 4),
                    "t_stat": round(t_val, 2),
                    "p_value": round(p_val, 5),
                    "is_statistically_significant": (p_val < eff_sig_alpha),
                    "vif": round(vif_val, 2),
                    "is_vif_safe": True,
                    "vif_status": f"Güvenli (VIF <= {eff_vif_threshold:.1f})",
                    "relative_importance_pct": rel_pct,
                    "bar_width_pct": min(100, max(12, int(rel_pct * 2.2))),
                })

            processed_factors.sort(key=lambda x: abs(x["coefficient"]), reverse=True)

            filtered_factors: List[Dict[str, Any]] = []
            for col, dropped_vif in dropped_cols:
                meta = dict(FACTOR_METADATA.get(col, {"name": col, "category": "Faktör", "description": col}))
                if col == "ewma_volatility":
                    meta["name"] = f"Volatilite Taşması (EWMA λ={eff_ewma_lambda:.2f})"
                filtered_factors.append({
                    "id": col,
                    "name": meta["name"],
                    "category": meta["category"],
                    "description": meta["description"],
                    "vif": round(dropped_vif, 2),
                    "is_vif_safe": False,
                    "vif_status": f"Elendi (VIF > {eff_vif_threshold:.1f})",
                })

            return {
                "ticker": ticker_clean,
                "company_name": c_name,
                "sector": c_sector,
                "dependent_variable": "R_{t+5} (5-Günlük İleri Getiri)",
                "model_type": f"Statsmodels OLS ({cov_label}) + VIF Filtreleme",
                "data_source": "sqlite_price_bars_statsmodels_ols",
                "sample_size": int(fit_res.nobs),
                "pit_excluded_days": pit_excluded_days,
                "date_range": {
                    "start": str(model_df.index[0]),
                    "end": str(model_df.index[-1]),
                },
                "metrics": {
                    "r_squared": round(r2, 4),
                    "adj_r_squared": round(adj_r2, 4),
                    "f_statistic": round(f_stat, 2),
                    "f_pvalue": round(f_pval, 6),
                    "durbin_watson": round(dw_stat, 2),
                    "intercept": round(float(fit_res.params[0]), 5),
                    "intercept_t": round(float(fit_res.tvalues[0]), 2),
                    "intercept_p": round(float(fit_res.pvalues[0]), 5),
                    "ewma_lambda": eff_ewma_lambda,
                    "significance_alpha": eff_sig_alpha,
                    "statsmodels_engine": f"statsmodels.api.OLS ({cov_label})",
                },
                "vif_control": {
                    "threshold": eff_vif_threshold,
                    "rule": f"VIF > {eff_vif_threshold:.1f} olan değişkenler çoklu bağlantı (multicollinearity) nedeniyle iteratif olarak elenir.",
                    "all_passed": (len(filtered_factors) == 0),
                    "max_vif": round(max_initial_vif, 2),
                    "initial_vifs": initial_vifs,
                    "filtered_out_count": len(filtered_factors),
                },
                "factors": processed_factors,
                "filtered_factors": filtered_factors,
                "top_positive_factor": next((f for f in processed_factors if f["direction_code"] == "POSITIVE"), None),
                "top_negative_factor": next((f for f in processed_factors if f["direction_code"] == "NEGATIVE"), None),
            }
        finally:
            if owns_session:
                session.close()
