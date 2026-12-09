"""
QuantFlux Terminal Overview Router (FastAPI)
Provides live KPI calculations, valuation multiples (F/K, PD/DD, FD/FAVÖK, Cari Oran, Net Borç/FAVÖK, ROE),
and annualized balance sheet items for the Overview dashboard.
"""

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session
from typing import Dict, Any, List, Literal, Optional
import math
import os
import re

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


def _safe_finite_float(val: Any, default: Optional[float] = 0.0) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return default
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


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
                "donen_varliklar": _safe_finite_float(s.donen_varliklar, 0.0),
                "duran_varliklar": _safe_finite_float(s.duran_varliklar, 0.0),
                "toplam_varliklar": _safe_finite_float(s.toplam_varliklar, 0.0),
                "kisa_vadeli_yuk": _safe_finite_float(s.kisa_vadeli_yuk, 0.0),
                "uzun_vadeli_yuk": _safe_finite_float(s.uzun_vadeli_yuk, 0.0),
                "ozkaynaklar": _safe_finite_float(s.ozkaynaklar, 0.0),
                "net_satislar": _safe_finite_float(s.net_satislar, 0.0),
                "favok": _safe_finite_float(s.favok, 0.0),
                "net_kar": _safe_finite_float(s.net_kar, 0.0),
            }
            brut_kar_v = _safe_finite_float(getattr(s, "brut_kar", None), None)
            if brut_kar_v is not None:
                item["brut_kar"] = brut_kar_v
            nakit_v = _safe_finite_float(getattr(s, "nakit", None), None)
            if nakit_v is not None:
                item["nakit"] = nakit_v
            cfo_v = _safe_finite_float(getattr(s, "isletme_nakit_akisi", None), None)
            if cfo_v is not None:
                item["isletme_nakit_akisi"] = cfo_v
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


class DominoShockRequest(BaseModel):
    """BIST-100 Kriz Domino & Sektörel Bulaşma simülasyonu güvenli girdi şeması."""

    fx_shock_pct: float = Field(
        0.0,
        ge=-30.0,
        le=60.0,
        description="USD/TRY Kur Şoku (%) [-30, +60]",
    )
    interest_shock_bps: float = Field(
        0.0,
        ge=-1000.0,
        le=1500.0,
        description="Politika Faizi Şoku (bps) [-1000, +1500]",
    )
    energy_shock_pct: float = Field(
        0.0,
        ge=-40.0,
        le=80.0,
        description="Enerji / Petrol Fiyat Şoku (%) [-40, +80]",
    )
    demand_shock_pct: float = Field(
        0.0,
        ge=-40.0,
        le=30.0,
        description="İç Talep / Büyüme Şoku (%) [-40, +30]",
    )
    scenario_name: Optional[str] = Field(
        None,
        max_length=120,
        description="Opsiyonel senaryo adı",
    )
    preset_id: Optional[str] = Field(
        None,
        max_length=64,
        description="Opsiyonel hazır kriz senaryosu kimliği (örn: energy_crisis, stagflation)",
    )

    @field_validator("fx_shock_pct", "interest_shock_bps", "energy_shock_pct", "demand_shock_pct")
    @classmethod
    def validate_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Şok parametresi sonlu (finite) bir sayı olmalıdır.")
        return value


@router.get("/domino-map/presets", summary="BIST-100 Domino Kriz Senaryosu Hazır Paketleri")
def get_domino_map_presets() -> Dict[str, Any]:
    """BIST-100 Kriz Domino & Bulaşma motoru için 5 hazır makro şok senaryosunu döndürür."""
    from backend.domino_engine import get_domino_presets

    presets = get_domino_presets()
    return {
        "count": len(presets),
        "presets": presets,
    }


@router.post("/domino-map", summary="BIST-100 2 Dalgalı Makro Şok ve Domino Bulaşma Simülasyonu")
def run_domino_map_simulation(
    payload: DominoShockRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Tam 100 BIST-100 şirketi üzerinde 1. dalga doğrudan makro şok ve 2. dalga
    sektörler arası domino bulaşma (contagion) simülasyonunu çalıştırır.
    """
    from backend.domino_engine import DOMINO_PRESETS_BY_ID, simulate_domino_shock

    fx = payload.fx_shock_pct
    rate = payload.interest_shock_bps
    energy = payload.energy_shock_pct
    demand = payload.demand_shock_pct
    scenario_name = payload.scenario_name

    if payload.preset_id:
        preset = DOMINO_PRESETS_BY_ID.get(payload.preset_id)
        if not preset:
            raise HTTPException(
                status_code=400,
                detail=f"Geçersiz preset_id: '{payload.preset_id}'. Geçerli değerler: {sorted(DOMINO_PRESETS_BY_ID.keys())}",
            )
        fx = float(preset["fx_shock_pct"])
        rate = float(preset["interest_shock_bps"])
        energy = float(preset["energy_shock_pct"])
        demand = float(preset["demand_shock_pct"])
        if not scenario_name:
            scenario_name = preset["name"]

    return simulate_domino_shock(
        fx_shock_pct=fx,
        interest_shock_bps=rate,
        energy_shock_pct=energy,
        demand_shock_pct=demand,
        scenario_name=scenario_name,
        db=db,
    )


_BOARDROOM_TICKER_RE = re.compile(r"^[A-Z0-9]{3,8}$")


class BoardroomRequest(BaseModel):
    """Çoklu Ajanlı Yatırım Kurulu (Multi-Agent Boardroom) opsiyonel girdi şeması."""

    custom_question: Optional[str] = Field(
        None,
        max_length=500,
        description="Kurula yöneltilecek opsiyonel özel soru (örn: 'Dolar %30 artarsa kurul kararı ne olur?')",
    )
    fx_shock_pct: Optional[float] = Field(
        None,
        ge=-50.0,
        le=150.0,
        description="Opsiyonel USD/TRY Kur Şoku (%)",
    )
    interest_shock_bps: Optional[float] = Field(
        None,
        ge=-2000.0,
        le=5000.0,
        description="Opsiyonel Politika Faizi Şoku (bps)",
    )
    demand_shock_pct: Optional[float] = Field(
        None,
        ge=-80.0,
        le=80.0,
        description="Opsiyonel Talep / Hasılat Şoku (% — negatif değer daralma ifade eder, örn. -20)",
    )
    use_llm: bool = Field(
        True,
        description="GEMINI_API_KEY mevcutsa hibrit LLM tartışması kullanılsın mı (False: saf deterministik)",
    )

    @field_validator("fx_shock_pct", "interest_shock_bps", "demand_shock_pct")
    @classmethod
    def validate_finite_optional(cls, value: Optional[float]) -> Optional[float]:
        if value is not None and not math.isfinite(value):
            raise ValueError("Şok parametresi sonlu (finite) bir sayı olmalıdır.")
        return value


@router.post("/boardroom/{ticker}", summary="Çoklu Ajanlı Yatırım Kurulu (Multi-Agent Boardroom)")
def run_terminal_boardroom(
    ticker: str,
    payload: Optional[BoardroomRequest] = Body(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Seçilen BIST hissesi için 3 uzman ajanın (Değer & Büyüme Analisti, Risk & Stres Direktörü,
    Baş Stratejist & EvalOps Hakemi) 5 turluk tartışma yürütüp EvalOps hakemliğinde kurumsal
    karar destek kanaati ürettiği Yatırım Kurulu motorunu çalıştırır.
    """
    clean_ticker = (ticker or "").strip().upper()
    if not _BOARDROOM_TICKER_RE.fullmatch(clean_ticker):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Geçersiz BIST hisse kodu: '{ticker}'. "
                "Kod yalnızca büyük harf/rakam ve 3-8 karakter uzunluğunda olmalıdır (^[A-Z0-9]{3,8}$)."
            ),
        )

    req = payload or BoardroomRequest()
    from backend.boardroom_engine import run_boardroom_session

    return run_boardroom_session(
        ticker=clean_ticker,
        db=db,
        custom_question=req.custom_question,
        fx_shock_pct=req.fx_shock_pct,
        interest_shock_bps=req.interest_shock_bps,
        demand_shock_pct=req.demand_shock_pct,
        use_llm=req.use_llm,
    )


class TimeMachineAllocationItem(BaseModel):
    """BIST Zaman Makinesi tekil hisse tahsis kalemi."""

    ticker: str = Field(
        ...,
        min_length=1,
        max_length=16,
        description="BIST hisse kodu (örn: THYAO, PGSUS)",
    )
    weight_pct: float = Field(
        ...,
        gt=0.0,
        description="Pozitif ağırlık değeri (toplam 100'den farklıysa otomatik 100.0'a normalize edilir)",
    )

    @field_validator("ticker")
    @classmethod
    def validate_ticker(cls, value: str) -> str:
        cleaned = (value or "").strip().upper()
        if cleaned.endswith(".IS"):
            cleaned = cleaned[:-3]
        if cleaned.startswith("^"):
            cleaned = cleaned[1:]
        if not cleaned or not _BOARDROOM_TICKER_RE.fullmatch(cleaned):
            raise ValueError(
                f"Geçersiz BIST hisse kodu: '{value}'. 3-8 karakter alfanümerik kod girin (örn: THYAO)."
            )
        return cleaned

    @field_validator("weight_pct")
    @classmethod
    def validate_weight_finite(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError("Hisse ağırlığı pozitif ve sonlu bir sayı olmalıdır.")
        return value


class TimeMachineRequest(BaseModel):
    """BIST Zaman Makinesi (Time Machine) portföy yarışı backtest istek şeması."""

    allocations: List[TimeMachineAllocationItem] = Field(
        ...,
        min_length=1,
        max_length=5,
        description="1 ile 5 arası BIST hissesi ve ağırlık dağılımı",
    )
    initial_capital: float = Field(
        100000.0,
        ge=1000.0,
        le=100000000.0,
        description="Başlangıç sermayesi (TL) [1.000 - 100.000.000]",
    )
    lookback_days: Literal[126, 252, 504] = Field(
        252,
        description="Geriye dönük pencere: 126 (6 Ay), 252 (1 Yıl) veya 504 (2 Yıl / Tüm Geçmiş)",
    )
    rebalance: Literal["none", "monthly"] = Field(
        "none",
        description="Yeniden dengeleme stratejisi: 'none' (Al & Tut) veya 'monthly' (Aylık)",
    )

    @field_validator("initial_capital")
    @classmethod
    def validate_capital_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Başlangıç sermayesi sonlu bir sayı olmalıdır.")
        return value


@router.get("/time-machine/presets", summary="BIST Zaman Makinesi Hazır Portföy Şablonları")
def get_terminal_time_machine_presets() -> Dict[str, Any]:
    """BIST Zaman Makinesi portföy yarışı için 4 hazır portföy şablonunu döndürür."""
    from backend.time_machine_engine import get_time_machine_presets

    presets = get_time_machine_presets()
    return {
        "count": len(presets),
        "presets": presets,
    }


@router.post("/time-machine", summary="BIST Zaman Makinesi — Gerçek Fiyatlı Portföy Yarışı Backtesti")
def run_terminal_time_machine(
    payload: TimeMachineRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    SQLite `price_bars` gerçek günlük kapanış fiyatları üzerinden seçilen 1-5 BIST hissesini
    `XU100` endeksiyle yarıştırır; günlük portföy eğrisi, kurumsal performans karnesi,
    hisse katkı dağılımı ve tarihsel olay işaretçilerini döndürür.
    """
    from backend.time_machine_engine import TimeMachineError, run_time_machine_backtest

    try:
        return run_time_machine_backtest(
            allocations=[
                {"ticker": item.ticker, "weight_pct": item.weight_pct}
                for item in payload.allocations
            ],
            initial_capital=payload.initial_capital,
            lookback_days=payload.lookback_days,
            rebalance=payload.rebalance,
            db=db,
        )
    except TimeMachineError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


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







