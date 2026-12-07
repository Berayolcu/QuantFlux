"""
QuantFlux Big Data Stream & Pipeline Router (FastAPI)
Exposes endpoints for:
  - Triggering BIST 100 Background ETL Tasks
  - Polling Real-Time Active Data Source Status (KAP, Yahoo, WebSocket)
  - Streaming Terminal Console Logs
  - Fetching Ingested Disclosures
"""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session
from typing import Dict, Any, List, Optional
import uuid

from backend.bist100_universe import BIST_100_UNIVERSE
from backend.database import get_db
from backend.models import CompanyMetadata, FinancialStatement, PriceBar
from backend.pipeline import (
    BIST100_UNIVERSE,
    BIST_POPULAR_TICKERS,
    CORE_SYNC_TICKERS,
    TICKER_REGEX,
    log_bus,
    pipeline_instance,
    sync_bist100_quick_quotes,
    sync_bist_ticker_full,
)

router = APIRouter(prefix="/api/pipeline", tags=["Big Data Pipeline"])
bist100_router = APIRouter(tags=["BIST-100 Universe"])


@router.get("/status", summary="Aktif Veri Kaynakları ve Pipeline Durumu")
def get_pipeline_status(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    KAP Scraper, Yahoo Finance API ve BIST WebSocket bağlantı sağlık durumlarını,
    pipeline ilerlemesini ve son çekilen bilançoları döndürür.
    """
    return pipeline_instance.get_data_sources_status(db=db)


@router.post("/sync-bist100", summary="BIST Hisselerini yfinance ile Gerçek Veriden Güncelle")
def trigger_bist100_sync(
    background_tasks: BackgroundTasks,
    tickers: Optional[str] = Query(None, description="Virgülle ayrılmış hisse kodları (boşsa THYAO,KCHOL,AGHOL,BERA,PGSUS,XU100)"),
    period: str = Query("2y", description="yfinance geçmiş veri aralığı (örn: 1y, 2y)")
) -> Dict[str, Any]:
    """
    yfinance üzerinden BIST hisselerinin ve XU100 endeksinin günlük OHLCV barlarını
    arka planda çekip SQLite `price_bars` tablosuna kaydeden gerçek pipeline görevini tetikler.
    """
    if pipeline_instance.is_running:
        return {
            "success": False,
            "status": "already_running",
            "message": "Halihazırda devam eden bir senkronizasyon görevi bulunmaktadır.",
            "current_task_id": pipeline_instance.current_task_id,
            "progress": pipeline_instance.progress_percent
        }

    task_id = str(uuid.uuid4())
    ticker_list = [t.strip().upper() for t in tickers.split(",") if t.strip()] if tickers else None

    # Dispatch to FastAPI BackgroundTasks worker
    background_tasks.add_task(pipeline_instance.run_sync_task, task_id, ticker_list, period)

    return {
        "success": True,
        "status": "started",
        "task_id": task_id,
        "period": period,
        "message": "BIST gerçek yfinance veri senkronizasyonu başlatıldı.",
        "target_tickers": ticker_list if ticker_list else list(CORE_SYNC_TICKERS)
    }


@router.get("/logs", summary="Akan Veri Loglarını Getir")
def get_stream_logs(limit: int = Query(60, ge=1, le=200)) -> Dict[str, Any]:
    """
    Terminal konsolunda anlık akması için bellek içi ring-buffer loglarını döndürür.
    """
    logs = log_bus.get_logs(limit=limit)
    return {
        "count": len(logs),
        "is_running": pipeline_instance.is_running,
        "progress": pipeline_instance.progress_percent,
        "logs": logs
    }


@router.post("/clear-logs", summary="Terminal Konsol Loglarını Temizle")
def clear_stream_logs():
    """Terminal log tampon belleğini sıfırlar."""
    log_bus.clear()
    log_bus.append("TERMINAL", "Log tampon belleği kullanıcı tarafından temizlendi.", "INFO")
    return {"success": True, "message": "Loglar temizlendi."}


@router.post("/fetch-bist/{ticker}", summary="Herhangi Bir BIST Hissesi İçin Canlı Fiyat + Bilanço Çek")
def fetch_bist_ticker(
    ticker: str,
    period: str = Query("2y", description="yfinance geçmiş fiyat aralığı (örn: 1y, 2y, 5y)"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Verilen BIST hisse kodu (örn: ASELS, MGROS, KONTR, MIATK, TUPRS, EREGL, BIMAS, SISE)
    için yfinance üzerinden canlı günlük OHLCV barları, çeyreklik/yıllık bilançoları ve
    şirket meta verilerini çekip SQLite veritabanına upsert eder ve Copilot önbelleğini temizler.
    """
    clean_ticker = (ticker or "").strip().upper()
    if not TICKER_REGEX.fullmatch(clean_ticker):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Geçersiz BIST hisse kodu: '{ticker}'. "
                "Kod yalnızca büyük harf/rakam ve 3-8 karakter uzunluğunda olmalıdır (^[A-Z0-9]{3,8}$)."
            ),
        )

    result = sync_bist_ticker_full(ticker=clean_ticker, db=db, period=period)
    if not result.get("success"):
        raise HTTPException(
            status_code=404,
            detail=result.get("error") or f"{clean_ticker} için canlı BIST verisi çekilemedi.",
        )

    # Clear Copilot TTL grounding cache so the newly fetched data is immediately active
    try:
        from backend.routers.copilot import clear_copilot_context_cache

        clear_copilot_context_cache(clean_ticker)
    except Exception:
        pass

    return {
        "success": True,
        "ticker": result["ticker"],
        "symbol": result["symbol"],
        "name": result["name"],
        "sector": result["sector"],
        "bist": result["bist"],
        "shares": result["shares"],
        "price_bars_count": result["price_bars_total"],
        "price_bars_inserted": result["price_bars_inserted"],
        "price_bars_updated": result["price_bars_updated"],
        "statements_count": result["statements_total"],
        "statements_inserted": result["statements_inserted"],
        "statements_updated": result["statements_updated"],
        "periods": result["periods"],
        "latest_price": result["latest_price"],
        "latest_price_date": result["latest_price_date"],
        "benchmark_synced": result["benchmark_synced"],
        "data_source": result["data_source"],
        "data_source_label": "CANLI BIST",
        "copilot_cache_cleared": True,
        "errors": result.get("errors", []),
        "message": (
            f"{result['ticker']} ({result['name']}) canlı BIST verileri senkronize edildi: "
            f"{result['price_bars_total']} fiyat barı, {result['statements_total']} bilanço dönemi."
        ),
    }


@router.post("/sync-bist100-quotes", summary="BIST-100 Hızlı Toplu Fiyat ve Günlük Değişim Senkronizasyonu")
def sync_bist100_quotes_endpoint(
    batch_size: int = Query(50, ge=1, le=100, description="Yahoo Finance parti boyutu (varsayılan 50)"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    `BIST_100_UNIVERSE` içindeki 100 hisse için 50'şerlik partiler halinde `yf.download`
    çalıştırarak güncel fiyat, günlük % değişim ve hacim verilerini `company_metadata`
    tablosuna upsert eder ve özet rapor döndürür.
    """
    return sync_bist100_quick_quotes(db=db, batch_size=batch_size)


@bist100_router.get("/api/bist100", summary="BIST-100 Master Evreni ve Canlı/Referans Fiyat Tablosu")
def get_bist100_companies(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Tam 100 BIST-100 şirketini canlı fiyat, günlük değişim, hacim, bilanço kapsama durumu
    (`has_full_data`), fiyat barı sayısı ve veri kaynağı etiketiyle döndürür.
    """
    meta_map: Dict[str, CompanyMetadata] = {
        row.ticker.upper(): row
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

    companies: List[Dict[str, Any]] = []
    live_quotes_count = 0
    full_data_count = 0
    latest_quote_ts: Optional[str] = None

    for entry in BIST_100_UNIVERSE:
        ticker = entry["ticker"]
        meta = meta_map.get(ticker)
        has_full_data = stmt_counts.get(ticker, 0) > 0
        price_bars_count = bar_counts.get(ticker, 0)

        price: float = float(entry["fallback_price"])
        daily_change_pct: Optional[float] = None
        daily_volume: Optional[float] = None
        quote_source = "REFERANS"
        quote_updated_at: Optional[str] = None

        has_live_meta = (
            meta is not None
            and meta.last_price is not None
            and float(meta.last_price) > 0
            and (
                meta.quote_updated_at is not None
                or (meta.data_source or "").startswith("yfinance")
            )
        )

        if has_live_meta and meta is not None:
            price = round(float(meta.last_price), 2)
            daily_change_pct = (
                round(float(meta.daily_change_pct), 2)
                if meta.daily_change_pct is not None
                else None
            )
            daily_volume = (
                round(float(meta.daily_volume), 2)
                if meta.daily_volume is not None
                else None
            )
            quote_source = "CANLI BIST"
            ts_obj = meta.quote_updated_at or meta.updated_at
            quote_updated_at = ts_obj.isoformat() if ts_obj is not None else None

        # Enrich from price_bars if available (either as fallback live price or missing daily change)
        if price_bars_count > 0 and (not has_live_meta or daily_change_pct is None):
            latest_bars = (
                db.query(PriceBar)
                .filter(PriceBar.ticker == ticker)
                .order_by(PriceBar.timestamp.desc())
                .limit(2)
                .all()
            )
            if latest_bars:
                latest_bar = latest_bars[0]
                if not has_live_meta and latest_bar.close is not None and float(latest_bar.close) > 0:
                    price = round(float(latest_bar.close), 2)
                    quote_source = "CANLI BIST"
                    if latest_bar.timestamp is not None:
                        quote_updated_at = latest_bar.timestamp.isoformat()
                if daily_change_pct is None and len(latest_bars) >= 2:
                    prev_close = float(latest_bars[1].close or 0.0)
                    cur_close = float(latest_bar.close or 0.0)
                    if prev_close > 0 and cur_close > 0:
                        daily_change_pct = round(((cur_close - prev_close) / prev_close) * 100.0, 2)
                if daily_volume is None and latest_bar.volume is not None:
                    daily_volume = round(float(latest_bar.volume), 2)

        if quote_source == "CANLI BIST":
            live_quotes_count += 1
        if has_full_data:
            full_data_count += 1
        if quote_updated_at and (latest_quote_ts is None or quote_updated_at > latest_quote_ts):
            latest_quote_ts = quote_updated_at

        companies.append(
            {
                "ticker": ticker,
                "name": entry["name"],
                "sector": entry["sector"],
                "bist30": bool(entry["bist30"]),
                "price": price,
                "daily_change_pct": daily_change_pct,
                "daily_volume": daily_volume,
                "has_full_data": has_full_data,
                "price_bars_count": price_bars_count,
                "quote_source": quote_source,
                "quote_updated_at": quote_updated_at,
            }
        )

    return {
        "count": len(companies),
        "bist30_count": sum(1 for c in companies if c["bist30"]),
        "live_quotes_count": live_quotes_count,
        "full_data_count": full_data_count,
        "quote_updated_at": latest_quote_ts,
        "companies": companies,
    }


@router.get("/universe", summary="BIST 100 Takip Edilen Hisse Evreni")
def get_bist_universe():
    """Pipeline tarafından periyodik olarak taranan hisse listesini ve popüler hızlı başlangıç kodlarını döner."""
    return {
        "count": len(BIST100_UNIVERSE),
        "universe": BIST100_UNIVERSE,
        "popular_tickers": BIST_POPULAR_TICKERS,
    }
