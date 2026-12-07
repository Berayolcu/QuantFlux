"""
QuantFlux Terminal Overview Router (FastAPI)
Provides live KPI calculations, valuation multiples (F/K, PD/DD, FD/FAVÖK, Cari Oran, Net Borç/FAVÖK, ROE),
and annualized balance sheet items for the Overview dashboard.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Dict, Any, Optional
import os

from backend.company_data import (
    COMPANY_META,
    EXTENDED_COMPANY_META,
    get_company_data,
    get_company_meta,
    normalize_ticker_symbol,
    resolve_latest_price,
)
from backend.database import get_db
from backend.models import FinancialStatement, PriceBar
from backend.ratios import FinancialRatiosEngine, format_currency_tr

router = APIRouter(prefix="/api/terminal", tags=["Terminal Fundamental Analytics"])

# Unified reference to canonical metadata (no duplicated KCHOL/THYAO price copies)
COMPANY_DEFAULTS = {**EXTENDED_COMPANY_META, **COMPANY_META}


def _resolve_latest_price(db: Session, clean_ticker: str, fallback_price: float) -> tuple[float, str, Optional[str]]:
    """Delegates to the shared canonical price resolver in backend.company_data."""
    return resolve_latest_price(clean_ticker, db=db, fallback_price=fallback_price)


@router.get("/overview/{ticker}", summary="Terminal Genel Bakış Finansalları ve Çarpanlar")
def get_terminal_overview(
    ticker: str,
    price: Optional[float] = Query(None, description="Özel hisse fiyatı (boşsa canlı piyasa fiyatı kullanılır)"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Seçilen hisse için üst 4 metrik kartını, temel analiz çarpanlarını
    ve yıllıklandırılmış bilanço kalemleri tablosunu döndürür.
    """
    clean_ticker = normalize_ticker_symbol(ticker)
    meta = get_company_meta(clean_ticker, db=db)

    if price is not None and price > 0:
        current_price = float(price)
        price_source = "query_override"
        price_date = None
    else:
        current_price, price_source, price_date = _resolve_latest_price(db, clean_ticker, meta["price"])
    shares_count = meta["shares"]

    # 1. Fetch statements from DB; fall back to single-source-of-truth company_data
    db_statements = db.query(FinancialStatement).filter(
        FinancialStatement.ticker == clean_ticker
    ).order_by(FinancialStatement.period_end_date.desc()).all()
    price_bars_count = db.query(PriceBar).filter(PriceBar.ticker == clean_ticker).count()

    statements_data = []
    has_user_csv = False
    has_live_bist_stmt = False
    if db_statements:
        for s in db_statements:
            src = getattr(s, "data_source", None)
            fn = getattr(s, "source_filename", None) or ""
            if src in ("user_uploaded_csv", "csv_upload") or (
                fn and not str(fn).startswith("canonical_seed_") and str(fn) != "yfinance_bist_live"
            ):
                has_user_csv = True
            if src == "yfinance_bist_live" or str(fn) == "yfinance_bist_live":
                has_live_bist_stmt = True

            item: Dict[str, Any] = {
                "period": s.period,
                "disclosure_date": str(s.disclosure_date),
                "donen_varliklar": s.donen_varliklar,
                "duran_varliklar": s.duran_varliklar,
                "toplam_varliklar": s.toplam_varliklar,
                "kisa_vadeli_yuk": s.kisa_vadeli_yuk,
                "uzun_vadeli_yuk": s.uzun_vadeli_yuk,
                "ozkaynaklar": s.ozkaynaklar,
                "net_satislar": s.net_satislar,
                "favok": s.favok,
                "net_kar": s.net_kar,
            }
            if getattr(s, "brut_kar", None) is not None:
                item["brut_kar"] = s.brut_kar
            if getattr(s, "nakit", None) is not None:
                item["nakit"] = s.nakit
            if getattr(s, "isletme_nakit_akisi", None) is not None:
                item["isletme_nakit_akisi"] = s.isletme_nakit_akisi
            if src:
                item["data_source"] = src
            statements_data.append(item)
    else:
        canonical = get_company_data(clean_ticker, db=db)
        statements_data = list(canonical.get("statements") or []) if canonical else []

    has_live_bist_price = price_source == "sqlite_price_bars" and price_bars_count > 0
    has_live_bist = has_live_bist_stmt or meta.get("data_source") == "yfinance_bist_live"
    if has_user_csv and has_live_bist_price:
        resolved_data_source = "user_uploaded_csv"
        data_source_label = "KULLANICI BİLANÇOSU + CANLI BIST FİYAT"
    elif has_user_csv:
        resolved_data_source = "user_uploaded_csv"
        data_source_label = "KULLANICI BİLANÇOSU (CSV)"
    elif has_live_bist:
        resolved_data_source = "yfinance_bist_live"
        data_source_label = "CANLI BIST (Yahoo Finance)"
    elif has_live_bist_price and clean_ticker in COMPANY_META:
        resolved_data_source = "preloaded"
        data_source_label = "CANLI BIST (Yahoo Finance)"
    else:
        resolved_data_source = "preloaded" if clean_ticker in COMPANY_META else "synthetic_fallback"
        data_source_label = "YEREL DEMO"

    latest_period = statements_data[0].get("period") if statements_data else None
    latest_disclosure_date = str(statements_data[0].get("disclosure_date", ""))[:10] if statements_data else None

    # 2. Compute Ratios & Multiples
    analysis = FinancialRatiosEngine.compute_valuation_multiples(
        price=current_price,
        shares=shares_count,
        statements=statements_data
    )

    # 3. Derive Annualized Balance Sheet Table
    annualized_table = FinancialRatiosEngine.derive_ttm_and_annualized_table(statements_data)

    # 4. Compute Piotroski F-Score & Altman Z-Score
    from backend.scoring import BalanceSheetScoringEngine
    f_score = BalanceSheetScoringEngine.calculate_piotroski_f_score(statements_data)
    z_score = BalanceSheetScoringEngine.calculate_altman_z_score(statements_data)

    return {
        "ticker": clean_ticker,
        "name": meta["name"],
        "sector": meta["sector"],
        "bist": meta["bist"],
        "price": current_price,
        "price_source": price_source,
        "price_date": price_date,
        "price_bars_count": price_bars_count,
        "statements_count": len(statements_data),
        "latest_period": latest_period,
        "latest_disclosure_date": latest_disclosure_date,
        "data_source": resolved_data_source,
        "data_source_label": data_source_label,
        "has_user_csv": has_user_csv,
        "has_live_bist": has_live_bist or has_live_bist_price,
        "shares": shares_count,
        "market_cap": analysis.get("market_cap"),
        "market_cap_formatted": analysis.get("market_cap_formatted"),
        "enterprise_value": analysis.get("enterprise_value"),
        "enterprise_value_formatted": analysis.get("enterprise_value_formatted"),
        "kpis": analysis.get("kpis", {}),
        "multiples": analysis.get("multiples", {}),
        "annualized_balance_sheet": annualized_table,
        "scores": {
            "piotroski_f": f_score,
            "altman_z": z_score
        }
    }


@router.get("/scores/{ticker}", summary="Piotroski F-Score ve Altman Z-Score Kurumsal Risk Kartı")
def get_terminal_scores(ticker: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Hissenin bilanço kalitesini (Piotroski F-Score 0-9) ve
    iflas/temerrüt riskini (Altman Z''-Score) 9 kriterlik kontrol listesiyle döner.
    """
    overview_data = get_terminal_overview(ticker, price=None, db=db)
    return {
        "ticker": overview_data["ticker"],
        "name": overview_data["name"],
        "price": overview_data["price"],
        "piotroski_f": overview_data["scores"]["piotroski_f"],
        "altman_z": overview_data["scores"]["altman_z"]
    }


@router.get("/clustering/{ticker}", summary="BIST Şirket Kümeleme ve Sektör Haritası (K-Means)")
def get_terminal_clustering(ticker: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    BIST hisselerinin ROE, Satış Büyümesi, Borç/Özsermaye, F/K ve Cari Oran
    rasyolarına göre RobustScaler ve K-Means (k=4) ile kümelenmiş sektör haritasını,
    scatter plot ve radar chart verilerini döner.
    """
    from backend.clustering import FinancialClusterEngine
    return FinancialClusterEngine.get_sector_map_and_peers(ticker, db=db)


@router.get("/event-study/{ticker}", summary="Bilanço Olay Çalışması (Gerçek CAPM OLS Event Study)")
def get_terminal_event_study(
    ticker: str,
    quarter: Optional[str] = Query(None, description="Çeyrek dönemi (örn: 2026/06, 2025/12)"),
    event_window_half: Optional[int] = Query(None, ge=1, le=20, description="Olay penceresi yarı genişliği [-t, +t]"),
    estimation_window: Optional[int] = Query(None, ge=30, le=252, description="OLS tahmin penceresi gün sayısı"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    SQLite `price_bars` tablosundaki hisse ve XU100 günlük getirileri üzerinde
    [-120, -21] penceresinde gerçek statsmodels CAPM OLS regresyonu çalıştırır ve
    [-event_window_half, +event_window_half] aralığında AR, CAR ve t-stat hesaplar.
    """
    from backend.event_study import EventStudyEngine
    return EventStudyEngine.calculate_event_study(
        ticker=ticker,
        quarter=quarter,
        event_window_half=event_window_half,
        estimation_window=estimation_window,
        db=db,
    )


@router.get("/regression/{ticker}", summary="Çok Faktörlü Regresyon ve Özellik Önem Derecesi (Gerçek Statsmodels OLS + VIF)")
@router.get("/factors/{ticker}", summary="Çok Faktörlü Regresyon ve Özellik Önem Derecesi (Alias)")
def get_terminal_regression(
    ticker: str,
    vif_threshold: Optional[float] = Query(None, ge=1.1, le=20.0, description="VIF çoklu bağlantı filtreleme eşiği (boşsa aktif ModelConfig kullanılır)"),
    cov_type: Optional[str] = Query(None, description="Kovaryans tahmincisi: newey-west, white, ols"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    SQLite `price_bars` ve Point-in-Time bilanço rasyoları üzerinde gerçek statsmodels OLS
    ve variance_inflation_factor (VIF) analizi çalıştırır.
    """
    from backend.multifactor import MultiFactorRegressionEngine
    return MultiFactorRegressionEngine.run_regression_and_vif(
        ticker=ticker,
        vif_threshold=vif_threshold,
        cov_type=cov_type,
        db=db,
    )


@router.get("/timeseries/{ticker}", summary="Deterministik Zaman Serisi Tahmini (Statsmodels ARIMA / Exponential Smoothing)")
def get_terminal_timeseries(
    ticker: str,
    model: str = Query("lstm", description="Model tipi: lstm (Holt-Winters Damped), arima, prophet (Holt Trend)"),
    horizon: int = Query(30, ge=5, le=120, description="Tahmin ufku (işlem günü)"),
    lookback: int = Query(60, ge=20, le=252, description="Tarihsel görünüm penceresi (gün)"),
    ci: float = Query(0.95, ge=0.80, le=0.995, description="Güven aralığı seviyesi (örn. 0.95)"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    SQLite `price_bars` gerçek kapanış serisi üzerinden deterministik statsmodels tahmini,
    güven aralığı konisi, RMSE, AIC, R² ve Augmented Dickey-Fuller durağanlık testi döner.
    """
    from backend.forecasting import TimeSeriesForecastEngine
    return TimeSeriesForecastEngine.forecast(
        ticker=ticker,
        model_type=model,
        horizon=horizon,
        lookback=lookback,
        confidence_interval=ci,
        db=db,
    )


@router.get("/stress-test/{ticker}", summary="What-If Bilanço Stres Testi ve Duyarlılık Simülasyonu")
def get_terminal_stress_test(
    ticker: str,
    cogs: float = Query(0.0, description="Satış Maliyeti / Hammadde Artışı (%)"),
    fx: float = Query(0.0, description="USD/TRY Kur Şoku (%)"),
    rate: float = Query(0.0, description="Politika Faizi Değişimi (bps)"),
    demand: float = Query(0.0, description="Talep / Hasılat Daralması (%)"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Şirketin yabancı para net pozisyonu, girdi maliyetleri, değişken borç stoku
    ve talep esnekliği üzerinden What-If stres testini ve kâr erimesi şelale (waterfall) verisini döner.
    """
    from backend.stress_test import StressTestingEngine
    return StressTestingEngine.simulate_stress_scenario(
        ticker=ticker,
        cogs_increase_pct=cogs,
        fx_shock_pct=fx,
        interest_rate_hike_bps=rate,
        demand_contraction_pct=demand,
        db=db,
    )


@router.get("/risk/{ticker}", summary="Gerçek Fiyat Verisiyle Parametrik/Tarihsel VaR, CVaR, MaxDD ve 6x6 Korelasyon")
def get_terminal_risk(
    ticker: str,
    students_t_df: Optional[float] = Query(None, gt=2.0, le=50.0, description="Student's t serbestlik derecesi (boşsa aktif ModelConfig kullanılır)"),
    history_window: Optional[int] = Query(None, ge=30, le=1000, description="Tarihsel getiri penceresi (işlem günü)"),
    var_confidence: Optional[float] = Query(None, ge=0.90, le=0.999, description="VaR güven düzeyi (0.95 / 0.99)"),
    ewma_lambda: Optional[float] = Query(None, ge=0.80, le=0.99, description="EWMA volatilite sönüm katsayısı"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    SQLite `price_bars` gerçek günlük kapanış fiyatları üzerinden Normal & Student's t VaR,
    Tarihsel VaR, CVaR (Expected Shortfall), Max Drawdown, EWMA volatilite, CAPM risk ayrıştırması
    ve gerçek 6x6 Pearson korelasyon matrisini hesaplar.
    """
    from backend.risk_engine import RiskVaREngine
    return RiskVaREngine.analyze_ticker_risk(
        ticker=ticker,
        students_t_df=students_t_df,
        history_window=history_window,
        var_confidence=var_confidence,
        ewma_lambda=ewma_lambda,
        db=db,
    )


@router.get("/model-configs/active", summary="Aktif Model Hiperparametreleri ve Konfigürasyonu")
def get_model_config(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    LSTM, Risk & VaR (Student's t df), Event Study (pencere genişliği) ve
    Regresyon (VIF eşiği) için aktif hiperparametreleri döner.
    """
    from backend.model_config import get_active_model_config
    return get_active_model_config(db=db)


@router.post("/model-configs/save", summary="Model Hiperparametrelerini Kaydet ve Uygula")
def save_model_config_endpoint(payload: Dict[str, Any], db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Kullanıcı tarafından güncellenen hiperparametreleri doğrular ve veritabanına kaydeder.
    """
    from backend.model_config import save_model_config
    profile = payload.get("meta", {}).get("profile_name", "QuantFlux Production v3.2")
    saved = save_model_config(payload, profile_name=profile, db=db)
    return {
        "success": True,
        "message": "Model hiperparametreleri başarıyla veritabanına kaydedildi ve uygulandı.",
        "config": saved
    }


@router.post("/model-configs/reset", summary="Model Hiperparametrelerini Varsayılana Sıfırla")
def reset_model_config_endpoint(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Model konfigürasyonunu fabrika varsayılanlarına sıfırlar.
    """
    from backend.model_config import reset_model_config
    resetted = reset_model_config(db=db)
    return {
        "success": True,
        "message": "Model konfigürasyonu varsayılan fabrika ayarlarına sıfırlandı.",
        "config": resetted
    }


model_configs_router = APIRouter(prefix="/api/model-configs", tags=["Model Configuration"])


@model_configs_router.get("/active", summary="Aktif Model Hiperparametreleri (Alias)")
def get_model_config_root(db: Session = Depends(get_db)) -> Dict[str, Any]:
    return get_model_config(db=db)


@model_configs_router.post("/save", summary="Model Hiperparametrelerini Kaydet (Alias)")
def save_model_config_root(payload: Dict[str, Any], db: Session = Depends(get_db)) -> Dict[str, Any]:
    return save_model_config_endpoint(payload, db=db)


@model_configs_router.post("/reset", summary="Model Hiperparametrelerini Sıfırla (Alias)")
def reset_model_config_root(db: Session = Depends(get_db)) -> Dict[str, Any]:
    return reset_model_config_endpoint(db=db)







