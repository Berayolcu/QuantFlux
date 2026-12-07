"""
QuantFlux Econometric Event Study Engine (v3.2)
Computes real MacKinlay (1997) CAPM OLS Event Studies directly from SQLite `price_bars`:
- Estimation Window: [-120, -21] trading days (OLS regression: R_i = alpha + beta * R_m via statsmodels)
- Event Window: [-event_window_half, +event_window_half] trading days around disclosure date t_0
- Benchmark: XU100 (BIST 100 Index from `price_bars`)
- Outputs real AR, CAR, 95% Confidence Interval, exact Student-t statistic, and p-value.
"""

from datetime import date, datetime
import math
from typing import List, Dict, Any, Optional, Tuple

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats as scipy_stats
from sqlalchemy.orm import Session

from backend.database import SessionLocal, init_db
from backend.models import PriceBar, FinancialStatement
from backend.pipeline import normalize_ticker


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


def _load_price_series(db: Session, ticker: str) -> pd.Series:
    """Loads daily adjusted close series indexed by trading date from SQLite `price_bars`."""
    clean = normalize_ticker(ticker)
    rows = (
        db.query(PriceBar.timestamp, PriceBar.adj_close, PriceBar.close)
        .filter(PriceBar.ticker == clean)
        .order_by(PriceBar.timestamp.asc())
        .all()
    )
    if not rows:
        return pd.Series(dtype=float)

    dates = [r[0] for r in rows]
    prices = [float(r[1] if (r[1] is not None and r[1] > 0) else r[2]) for r in rows]
    ser = pd.Series(prices, index=pd.Index(dates, name="date"), dtype=float)
    ser = ser[~ser.index.duplicated(keep="last")].sort_index()
    return ser


def _load_company_events(db: Session, ticker: str) -> List[Dict[str, Any]]:
    """
    Loads company quarterly/annual disclosure metadata from SQLite `financial_statements`
    or falls back to `backend.company_data` (real KAP disclosure dates & net income).
    """
    clean = normalize_ticker(ticker)
    stmts: List[Dict[str, Any]] = []

    db_rows = (
        db.query(FinancialStatement)
        .filter(FinancialStatement.ticker == clean)
        .order_by(FinancialStatement.period_end_date.desc())
        .all()
    )
    if db_rows:
        for s in db_rows:
            stmts.append({
                "period": s.period,
                "disclosure_date": str(s.disclosure_date)[:10],
                "net_kar": float(s.net_kar or 0.0),
            })
    else:
        try:
            from backend.company_data import get_company_data
            c_data = get_company_data(clean)
            if c_data and c_data.get("statements"):
                for s in c_data["statements"]:
                    stmts.append({
                        "period": s.get("period", ""),
                        "disclosure_date": str(s.get("disclosure_date", ""))[:10],
                        "net_kar": float(s.get("net_kar", 0.0) or 0.0),
                    })
        except Exception:
            pass

    if not stmts:
        return []

    # Build earnings surprise relative to prior reported period (transparent baseline)
    events: List[Dict[str, Any]] = []
    net_incomes = [float(s.get("net_kar", 0.0)) for s in stmts]
    ni_std = float(np.std(net_incomes, ddof=1)) if len(net_incomes) >= 2 else 0.0

    for idx, s in enumerate(stmts[:6]):
        actual = float(s.get("net_kar", 0.0))
        if idx + 1 < len(stmts) and abs(stmts[idx + 1]["net_kar"]) > 0:
            prev_ni = float(stmts[idx + 1]["net_kar"])
            # Annualize/scale comparison if period month differs (e.g. 06 vs 12)
            p_curr = str(s.get("period", ""))
            p_prev = str(stmts[idx + 1].get("period", ""))
            m_curr = int(p_curr.split("/")[1]) if "/" in p_curr and p_curr.split("/")[1].isdigit() else 12
            m_prev = int(p_prev.split("/")[1]) if "/" in p_prev and p_prev.split("/")[1].isdigit() else 12
            estimate = prev_ni * (m_curr / m_prev) if m_prev > 0 else prev_ni
        else:
            estimate = actual

        surprise_amt = actual - estimate
        surprise_pct = round((surprise_amt / abs(estimate)) * 100.0, 2) if abs(estimate) > 0 else 0.0
        if ni_std > 0:
            sue = round(max(-5.0, min(5.0, surprise_amt / ni_std)), 2)
        else:
            sue = round(max(-5.0, min(5.0, surprise_pct / 15.0)), 2)

        events.append({
            "quarter": s.get("period", f"Dönem-{idx + 1}"),
            "disclosure_date": s.get("disclosure_date", ""),
            "estimate_net_income": round(estimate, 2),
            "actual_net_income": round(actual, 2),
            "surprise_amount": round(surprise_amt, 2),
            "surprise_pct": surprise_pct,
            "sue": sue,
        })

    return events


class EventStudyEngine:
    """
    Real CAPM OLS Event Study Engine backed by SQLite `price_bars` and `statsmodels`.
    """

    @classmethod
    def get_available_quarters(cls, ticker: str = "THYAO", db: Optional[Session] = None) -> List[Dict[str, Any]]:
        init_db()
        owns_session = db is None
        session = db if db is not None else SessionLocal()
        try:
            events = _load_company_events(session, ticker)
            return [
                {
                    "quarter": ev["quarter"],
                    "disclosure_date": ev["disclosure_date"],
                    "surprise_pct": ev["surprise_pct"],
                    "label": f"{ev['quarter']} (İlan: {ev['disclosure_date']} | %{ev['surprise_pct']:+.1f} Sürpriz)",
                }
                for ev in events
            ]
        finally:
            if owns_session:
                session.close()

    @classmethod
    def _find_event_index(
        cls,
        dates: List[date],
        target_date: Optional[date],
        event_half: int,
        min_est_obs: int = 30
    ) -> Tuple[int, date, bool]:
        """
        Finds trading-day index t_0 on or immediately after target_date.
        Ensures enough history before t_0 for OLS estimation and post-event bars.
        Returns (t0_idx, aligned_date, was_clamped).
        """
        n = len(dates)
        max_idx = max(min_est_obs + 5, n - 1 - event_half)
        min_idx = min(max_idx, min_est_obs + 20)

        if target_date is None:
            idx = max_idx
            return idx, dates[idx], True

        # First trading date >= target_date
        found_idx = None
        for i, d in enumerate(dates):
            if d >= target_date:
                found_idx = i
                break

        was_clamped = False
        if found_idx is None:
            # Target date is in the future relative to latest price bar -> anchor to latest valid window
            found_idx = max_idx
            was_clamped = True
        elif found_idx > n - 1 - event_half:
            found_idx = max(0, n - 1 - event_half)
            was_clamped = True
        elif found_idx < min_idx:
            found_idx = min_idx
            was_clamped = True

        return found_idx, dates[found_idx], was_clamped

    @classmethod
    def calculate_event_study(
        cls,
        ticker: str = "THYAO",
        quarter: Optional[str] = None,
        event_window_half: Optional[int] = None,
        estimation_window: Optional[int] = None,
        benchmark: str = "XU100",
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """
        Runs a real CAPM OLS Event Study using daily returns from SQLite `price_bars`:
        1. Aligns stock returns R_i and XU100 benchmark returns R_m by trading date.
        2. Estimates CAPM Market Model R_i = alpha + beta * R_m on [-estimation_window-20, -21] via statsmodels OLS.
        3. Computes AR, CAR, 95% confidence bounds, Student-t statistic, and p-value on [-event_window_half, +event_window_half].
        """
        init_db()
        owns_session = db is None
        session = db if db is not None else SessionLocal()

        try:
            ticker_clean = normalize_ticker(ticker)
            bench_clean = normalize_ticker(benchmark or "XU100")

            # Load defaults from active ModelConfig if not explicitly passed
            if event_window_half is None or estimation_window is None:
                try:
                    from backend.model_config import get_active_model_config
                    cfg = get_active_model_config(db=session)
                    es_cfg = cfg.get("event_study", {})
                    if event_window_half is None:
                        event_window_half = int(es_cfg.get("event_window_half", 5))
                    if estimation_window is None:
                        estimation_window = int(es_cfg.get("estimation_window", 100))
                except Exception:
                    event_window_half = event_window_half or 5
                    estimation_window = estimation_window or 100

            event_half = max(1, min(20, int(event_window_half)))
            est_len = max(30, min(252, int(estimation_window)))

            events = _load_company_events(session, ticker_clean)
            if events:
                if quarter:
                    event = next((ev for ev in events if ev["quarter"] == quarter), events[0])
                else:
                    event = events[0]
            else:
                event = {
                    "quarter": quarter or "Son Dönem",
                    "disclosure_date": "",
                    "estimate_net_income": 0.0,
                    "actual_net_income": 0.0,
                    "surprise_amount": 0.0,
                    "surprise_pct": 0.0,
                    "sue": 0.0,
                }

            stock_prices = _load_price_series(session, ticker_clean)
            bench_prices = _load_price_series(session, bench_clean)

            if len(stock_prices) < 50 or len(bench_prices) < 50:
                return {
                    "ticker": ticker_clean,
                    "benchmark": bench_clean,
                    "quarter": event["quarter"],
                    "disclosure_date": event["disclosure_date"],
                    "available_quarters": [ev["quarter"] for ev in events],
                    "data_source": "insufficient_price_bars",
                    "error": (
                        f"{ticker_clean} veya {bench_clean} için SQLite `price_bars` tablosunda yeterli günlük fiyat yok "
                        f"({len(stock_prices)} / {len(bench_prices)} bar). Önce POST /api/pipeline/sync-bist100 çalıştırın."
                    ),
                    "surprise": {
                        "estimate_net_income": event["estimate_net_income"],
                        "actual_net_income": event["actual_net_income"],
                        "surprise_amount": event["surprise_amount"],
                        "surprise_pct": event["surprise_pct"],
                        "sue": event["sue"],
                        "status": "Pozitif Sürpriz" if event["surprise_pct"] >= 0 else "Negatif Sürpriz",
                    },
                    "econometrics": None,
                    "curve": [],
                }

            # Align stock & benchmark on common trading days and compute daily simple returns
            df = pd.DataFrame({"stock": stock_prices, "bench": bench_prices}).dropna()
            rets = df.pct_change().dropna()

            if len(rets) < 40 + 2 * event_half:
                return {
                    "ticker": ticker_clean,
                    "benchmark": bench_clean,
                    "quarter": event["quarter"],
                    "disclosure_date": event["disclosure_date"],
                    "available_quarters": [ev["quarter"] for ev in events],
                    "data_source": "insufficient_aligned_returns",
                    "error": f"Ortak işlem günü yetersiz ({len(rets)} gün).",
                    "surprise": {
                        "estimate_net_income": event["estimate_net_income"],
                        "actual_net_income": event["actual_net_income"],
                        "surprise_amount": event["surprise_amount"],
                        "surprise_pct": event["surprise_pct"],
                        "sue": event["sue"],
                        "status": "Pozitif Sürpriz" if event["surprise_pct"] >= 0 else "Negatif Sürpriz",
                    },
                    "econometrics": None,
                    "curve": [],
                }

            dates_list = list(rets.index)
            target_dt = _parse_date(event.get("disclosure_date"))
            t0_idx, aligned_event_date, was_clamped = cls._find_event_index(
                dates_list, target_dt, event_half, min_est_obs=30
            )

            # Estimation window: [t0 - est_len - 20, t0 - 20) -> classic [-120, -21] when est_len=100
            gap_days = max(event_half + 1, 20)
            est_end_exclusive = max(30, t0_idx - gap_days)
            est_start = max(0, est_end_exclusive - est_len)
            est_df = rets.iloc[est_start:est_end_exclusive]

            if len(est_df) < 25:
                est_end_exclusive = max(25, t0_idx - event_half)
                est_start = max(0, est_end_exclusive - est_len)
                est_df = rets.iloc[est_start:est_end_exclusive]

            # Real CAPM OLS via statsmodels: R_i = alpha + beta * R_m + eps
            y_est = est_df["stock"].to_numpy(dtype=float)
            x_est = sm.add_constant(est_df["bench"].to_numpy(dtype=float), has_constant="add")
            ols_model = sm.OLS(y_est, x_est).fit()

            alpha = float(ols_model.params[0])
            beta = float(ols_model.params[1]) if len(ols_model.params) > 1 else 1.0
            r2 = float(ols_model.rsquared) if not math.isnan(ols_model.rsquared) else 0.0
            sigma_eps = float(math.sqrt(max(float(ols_model.mse_resid), 1e-10)))
            est_obs = int(ols_model.nobs)
            df_resid = max(1, est_obs - 2)

            # Event window: [t0 - event_half, t0 + event_half]
            win_start = max(0, t0_idx - event_half)
            win_end = min(len(rets) - 1, t0_idx + event_half)
            ev_df = rets.iloc[win_start:win_end + 1]

            car_running = 0.0
            cum_benchmark = 0.0
            curve_data: List[Dict[str, Any]] = []

            for step_idx, (bar_dt, row) in enumerate(ev_df.iterrows()):
                rel_day = (win_start + step_idx) - t0_idx
                r_i = float(row["stock"])
                r_m = float(row["bench"])

                expected_return = alpha + (beta * r_m)
                abnormal_return = r_i - expected_return
                car_running += abnormal_return
                cum_benchmark += r_m

                days_acc = step_idx + 1
                se_car = sigma_eps * math.sqrt(days_acc)
                ci_half = 1.96 * se_car

                curve_data.append({
                    "day": rel_day,
                    "date": str(bar_dt),
                    "day_label": "t₀" if rel_day == 0 else (f"+{rel_day}" if rel_day > 0 else f"{rel_day}"),
                    "is_event_day": (rel_day == 0),
                    "actual_return_pct": round(r_i * 100.0, 2),
                    "expected_return_pct": round(expected_return * 100.0, 2),
                    "ar_pct": round(abnormal_return * 100.0, 2),
                    "car_pct": round(car_running * 100.0, 2),
                    "ci_upper_pct": round((car_running + ci_half) * 100.0, 2),
                    "ci_lower_pct": round((car_running - ci_half) * 100.0, 2),
                    "benchmark_pct": round(cum_benchmark * 100.0, 2),
                })

            total_days = max(1, len(curve_data))
            total_car = car_running
            total_se_car = sigma_eps * math.sqrt(total_days)
            t_stat = (total_car / total_se_car) if total_se_car > 0 else 0.0
            p_value = float(2.0 * scipy_stats.t.sf(abs(t_stat), df=df_resid))

            t0_point = next((p for p in curve_data if p["day"] == 0), curve_data[0])
            day0_reaction_pct = t0_point["ar_pct"]

            if p_value < 0.05 and total_car > 0.03:
                signal = "STRONG_BUY"
                signal_text = "GÜÇLÜ POZİTİF (STRONG BUY)"
            elif total_car > 0.01:
                signal = "BUY"
                signal_text = "POZİTİF (BUY)"
            elif total_car < -0.02 and p_value < 0.10:
                signal = "SELL"
                signal_text = "NEGATİF (SELL)"
            else:
                signal = "HOLD"
                signal_text = "NÖTR / BEKLE (HOLD)"

            est_start_rel = est_start - t0_idx
            est_end_rel = (est_end_exclusive - 1) - t0_idx

            return {
                "ticker": ticker_clean,
                "benchmark": bench_clean,
                "quarter": event["quarter"],
                "disclosure_date": event["disclosure_date"] or str(aligned_event_date),
                "aligned_event_date": str(aligned_event_date),
                "date_aligned_note": (
                    f"İlan tarihi ({event['disclosure_date']}) fiyat aralığı dışında olduğu için en yakın işlem gününe ({aligned_event_date}) hizalandı."
                    if was_clamped else f"İlan tarihi ({aligned_event_date}) doğrudan işlem günüyle eşleşti."
                ),
                "data_source": "sqlite_price_bars_capm_ols",
                "available_quarters": [ev["quarter"] for ev in events],
                "surprise": {
                    "estimate_net_income": event["estimate_net_income"],
                    "actual_net_income": event["actual_net_income"],
                    "surprise_amount": event["surprise_amount"],
                    "surprise_pct": event["surprise_pct"],
                    "sue": event["sue"],
                    "status": "Pozitif Sürpriz" if event["surprise_pct"] >= 0 else "Negatif Sürpriz",
                },
                "econometrics": {
                    "estimation_window": f"[{est_start_rel}, {est_end_rel}] İşlem Günü",
                    "estimation_days": est_obs,
                    "event_window": f"[-{event_half}, +{event_half}] Gün",
                    "event_window_half": event_half,
                    "capm_alpha": round(alpha, 5),
                    "capm_beta": round(beta, 3),
                    "capm_r2": round(r2, 3),
                    "residual_std_pct": round(sigma_eps * 100.0, 2),
                    "day0_reaction_pct": day0_reaction_pct,
                    "total_car_pct": round(total_car * 100.0, 2),
                    "t_stat": round(t_stat, 2),
                    "p_value": round(p_value, 4),
                    "is_statistically_significant": (p_value < 0.05),
                    "signal": signal,
                    "signal_text": signal_text,
                    "ols_engine": "statsmodels.api.OLS",
                },
                "curve": curve_data,
            }
        finally:
            if owns_session:
                session.close()
