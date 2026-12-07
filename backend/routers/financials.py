"""
QuantFlux Financials Router (FastAPI)
CSV Upload, Validation, Bulk Insertion, and Point-in-Time Data Access.
"""

from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import select, and_
from typing import Optional, List, Dict, Any
from datetime import date, datetime
import io

from backend.database import get_db
from backend.models import FinancialStatement, PriceBar
from backend.schemas import CSVUploadResult, FinancialStatementResponse, PointInTimeQuery
from backend.parser import parse_financials_csv, parse_date_flexible

router = APIRouter(prefix="/api/financials", tags=["Financial Statements"])

MAX_CSV_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB limit


def _to_orm_fields(rec: Dict[str, Any]) -> Dict[str, Any]:
    """Map parser dictionary keys strictly to FinancialStatement ORM columns and Python date/datetime types."""
    raw_end = rec.get("period_end_date")
    if isinstance(raw_end, date) and not isinstance(raw_end, datetime):
        period_end_val = raw_end
    elif isinstance(raw_end, datetime):
        period_end_val = raw_end.date()
    else:
        parsed_end = parse_date_flexible(raw_end)
        period_end_val = parsed_end.date() if parsed_end else date.today()

    raw_disc = rec.get("disclosure_date")
    if isinstance(raw_disc, datetime):
        disclosure_val = raw_disc
    elif isinstance(raw_disc, date):
        disclosure_val = datetime.combine(raw_disc, datetime.min.time())
    else:
        parsed_disc = parse_date_flexible(raw_disc)
        disclosure_val = parsed_disc if parsed_disc else datetime.combine(period_end_val, datetime.min.time())

    donen = float(rec.get("donen_varliklar", rec.get("currentAssets", 0.0)) or 0.0)
    duran = float(rec.get("duran_varliklar", rec.get("fixedAssets", 0.0)) or 0.0)
    toplam = float(rec.get("toplam_varliklar", rec.get("totalAssets", 0.0)) or 0.0)
    if toplam <= 0 and (donen > 0 or duran > 0):
        toplam = donen + duran

    return {
        "ticker": str(rec.get("ticker", "CUSTOM")).upper(),
        "period": str(rec.get("period", "")).strip(),
        "period_end_date": period_end_val,
        "disclosure_date": disclosure_val,
        "donen_varliklar": donen,
        "duran_varliklar": duran,
        "toplam_varliklar": toplam,
        "kisa_vadeli_yuk": float(rec.get("kisa_vadeli_yuk", rec.get("shortTermLiab", 0.0)) or 0.0),
        "uzun_vadeli_yuk": float(rec.get("uzun_vadeli_yuk", rec.get("longTermLiab", 0.0)) or 0.0),
        "ozkaynaklar": float(rec.get("ozkaynaklar", rec.get("equity", 0.0)) or 0.0),
        "net_satislar": float(rec.get("net_satislar", rec.get("revenue", 0.0)) or 0.0),
        "favok": float(rec.get("favok", rec.get("ebitda", 0.0)) or 0.0),
        "net_kar": float(rec.get("net_kar", rec.get("netIncome", 0.0)) or 0.0),
        "brut_kar": float(rec["brut_kar"]) if rec.get("brut_kar") is not None else None,
        "nakit": float(rec["nakit"]) if rec.get("nakit") is not None else None,
        "isletme_nakit_akisi": float(rec["isletme_nakit_akisi"]) if rec.get("isletme_nakit_akisi") is not None else None,
        "is_balanced": bool(rec.get("is_balanced", True)),
        "source_filename": rec.get("source_filename"),
        "data_source": rec.get("data_source") or "user_uploaded_csv",
    }

# KAP Uyumlu Örnek THYAO Bilanço CSV Şablonu
SAMPLE_THYAO_CSV = """period,disclosure_date,donen_varliklar,duran_varliklar,toplam_varliklar,kisa_vadeli_yuk,uzun_vadeli_yuk,ozkaynaklar,net_satislar,favok,net_kar
2026/06,2026-08-12 18:30:00,512191000000,1847846000000,2360037000000,566751000000,774833000000,1018453000000,585069000000,109375000000,18766000000
2025/12,2026-03-04 18:45:00,436412000000,1560333000000,1996745000000,442076000000,643413000000,911256000000,955472000000,186540000000,118117000000
2024/12,2025-03-06 18:40:00,341910000000,1057696000000,1399606000000,339533000000,380061000000,680012000000,745430000000,142908000000,113357000000
2023/12,2024-03-08 18:45:00,253043000000,797048000000,1050091000000,267956000000,325023000000,457112000000,504398000000,119446000000,162998000000
2022/12,2023-03-01 18:15:00,185000000000,620000000000,805000000000,140000000000,380000000000,285000000000,311000000000,82000000000,110000000000
2021/12,2022-03-01 18:00:00,120000000000,410000000000,530000000000,110000000000,260000000000,160000000000,158000000000,45000000000,42000000000
"""

@router.get("/sample-csv", summary="KAP Formatında Örnek THYAO Bilanço CSV Şablonu İndir")
def get_sample_csv():
    """
    Kullanıcının terminal arayüzünden indirebileceği standart CSV şablonunu üretir.
    Türkiye muhasebe standartlarına ve KAP formatına tam uyumludur.
    """
    return Response(
        content=SAMPLE_THYAO_CSV.strip(),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="THYAO_bilanco_sample.csv"'
        }
    )

@router.post("/upload-csv", response_model=CSVUploadResult, summary="Bilanço CSV Dosyasını Doğrula ve Veritabanına Yükle")
async def upload_financials_csv(
    file: UploadFile = File(...),
    ticker: Optional[str] = Form(None),
    db: Session = Depends(get_db)
):
    """
    Yüklenen CSV dosyasını ayrıştırır, doğrular ve veritabanına bulk-insert / upsert eder.
    Look-Ahead Bias denetimi ve Muhasebe Eşitliği doğrulaması içerir.
    """
    filename = file.filename or "uploaded.csv"
    if not filename.lower().endswith(('.csv', '.txt')):
        raise HTTPException(
            status_code=400, 
            detail="Geçersiz dosya formatı. Lütfen .csv uzantılı dosya yükleyin."
        )

    try:
        content_bytes = await file.read(MAX_CSV_UPLOAD_BYTES + 1)
        if len(content_bytes) > MAX_CSV_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Dosya boyutu çok büyük. Maksimum izin verilen boyut: {MAX_CSV_UPLOAD_BYTES // (1024 * 1024)} MB."
            )
        # Türkçe Excel CSV desteği: önce katı UTF-8-SIG dene, başarısızsa cp1254 (Windows-1254) fallback uygula
        try:
            content = content_bytes.decode('utf-8-sig')
        except UnicodeDecodeError:
            try:
                content = content_bytes.decode('cp1254')
            except UnicodeDecodeError:
                content = content_bytes.decode('latin-1', errors='replace')
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Dosya okuma hatası: {str(e)}")

    # Default ticker resolution (from form or filename)
    inferred_ticker = ticker
    if not inferred_ticker:
        inferred_ticker = filename.split('_')[0].split('.')[0].upper()
        if not inferred_ticker or len(inferred_ticker) > 10:
            inferred_ticker = "THYAO"

    # Execute parser engine
    records, errors, warnings = parse_financials_csv(
        csv_content=content,
        default_ticker=inferred_ticker,
        source_filename=filename
    )

    if not records and errors:
        return CSVUploadResult(
            success=False,
            filename=filename,
            ticker=inferred_ticker,
            rows_parsed=0,
            rows_inserted=0,
            rows_updated=0,
            warnings=warnings,
            errors=errors
        )

    # Bulk-Upsert Database Execution (strict ORM column mapping)
    inserted_count = 0
    updated_count = 0

    for rec in records:
        orm_data = _to_orm_fields(rec)
        existing = db.query(FinancialStatement).filter(
            FinancialStatement.ticker == orm_data['ticker'],
            FinancialStatement.period == orm_data['period']
        ).first()

        if existing:
            for k, v in orm_data.items():
                setattr(existing, k, v)
            existing.calculate_ratios()
            updated_count += 1
        else:
            statement = FinancialStatement(**orm_data)
            statement.calculate_ratios()
            db.add(statement)
            inserted_count += 1

    try:
        db.commit()
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Veritabanı kayıt hatası: {str(e)}")

    affected_tickers = sorted({str(r.get("ticker", inferred_ticker)).upper() for r in records})

    # If an uploaded BIST ticker has no daily price bars yet, try auto-fetching {TICKER}.IS via yfinance
    # so Event Study, Time Series, and Risk & VaR charts work with live prices immediately.
    auto_price_synced = False
    try:
        from backend.pipeline import (
            TICKER_REGEX,
            YFINANCE_AVAILABLE,
            _ensure_xu100_benchmark_fresh,
            pipeline_instance,
        )

        if YFINANCE_AVAILABLE:
            for t in affected_tickers:
                if t == "CUSTOM" or not TICKER_REGEX.fullmatch(t):
                    continue
                existing_bars = db.query(PriceBar).filter(PriceBar.ticker == t).count()
                if existing_bars == 0:
                    sync_res = pipeline_instance.sync_ticker_prices(t, period="2y", db=db)
                    if sync_res.get("error") is None and sync_res.get("total_bars", 0) > 0:
                        auto_price_synced = True
                        if t != "XU100":
                            _ensure_xu100_benchmark_fresh(db=db, period="2y")
    except Exception:
        pass

    # Invalidate Copilot TTL cache for affected tickers so uploaded financials + live prices appear immediately
    try:
        from backend.routers.copilot import clear_copilot_context_cache

        for t in affected_tickers:
            clear_copilot_context_cache(t)
    except Exception:
        pass

    primary_ticker = affected_tickers[0] if affected_tickers else str(inferred_ticker).upper()
    all_ticker_stmts = (
        db.query(FinancialStatement)
        .filter(FinancialStatement.ticker == primary_ticker)
        .order_by(FinancialStatement.period_end_date.desc())
        .all()
    )
    merged_periods = [s.period for s in all_ticker_stmts]
    primary_price_bars = db.query(PriceBar).filter(PriceBar.ticker == primary_ticker).count()

    sample_preview = [dict(s) for s in records[:4]]
    for s in sample_preview:
        s['period_end_date'] = str(s['period_end_date'])
        s['disclosure_date'] = str(s['disclosure_date'])

    return CSVUploadResult(
        success=True,
        filename=filename,
        ticker=primary_ticker,
        rows_parsed=len(records),
        rows_inserted=inserted_count,
        rows_updated=updated_count,
        warnings=warnings,
        errors=errors,
        sample_records=sample_preview,
        total_statements_for_ticker=len(all_ticker_stmts),
        merged_periods=merged_periods,
        price_bars_count=primary_price_bars,
        auto_price_synced=auto_price_synced,
        data_source="user_uploaded_csv",
    )

@router.get("/statements/{ticker}", response_model=List[FinancialStatementResponse], summary="Şirketin Bilanço Geçmişini Getir")
def get_financial_statements(ticker: str, db: Session = Depends(get_db)):
    """Veritabanındaki çeyreklik bilançoları kronolojik olarak listeler."""
    statements = db.query(FinancialStatement).filter(
        FinancialStatement.ticker == ticker.upper()
    ).order_by(FinancialStatement.period_end_date.desc()).all()
    return statements

@router.get("/point-in-time", summary="Point-in-Time Bilanço Sorgusu (Look-Ahead Bias Önleme)")
def get_point_in_time_financials(
    ticker: str = Query(..., examples=["THYAO"]),
    as_of_date: date = Query(..., examples=["2024-04-15"], description="Stratejinin çalıştığı an"),
    db: Session = Depends(get_db)
):
    """
    Belirli bir işlem gününde ('as_of_date') piyasanın YALNIZCA kamuya açık olarak
    bildiği en güncel bilançoyu döndürür (disclosure_date <= as_of_date).
    Look-Ahead Bias'ı kesin olarak bertaraf eder.
    """
    as_of_dt = datetime.combine(as_of_date, datetime.max.time())
    
    statement = db.query(FinancialStatement).filter(
        and_(
            FinancialStatement.ticker == ticker.upper(),
            FinancialStatement.disclosure_date <= as_of_dt
        )
    ).order_by(FinancialStatement.disclosure_date.desc()).first()

    if not statement:
        raise HTTPException(
            status_code=404, 
            detail=f"{ticker} için {as_of_date} tarihinde henüz kamuya açıklanmış (KAP) bir bilanço bulunamadı."
        )

    return {
        "ticker": ticker.upper(),
        "as_of_date": as_of_date,
        "latest_known_period": statement.period,
        "disclosure_date": statement.disclosure_date,
        "days_since_disclosure": (as_of_date - statement.disclosure_date.date()).days,
        "financial_data": {
            "net_satislar": statement.net_satislar,
            "favok": statement.favok,
            "net_kar": statement.net_kar,
            "ozkaynaklar": statement.ozkaynaklar,
            "current_ratio": statement.current_ratio,
            "debt_to_equity": statement.debt_to_equity,
            "roe": statement.roe
        }
    }


@router.get("/{ticker}", summary="Şirketin Normalize Edilmiş Bilanço ve Temel Verilerini Getir")
def get_company_financials(ticker: str, db: Session = Depends(get_db)):
    """Şirketin veritabanı veya normalize edilmiş finansal tablo verisini döndürür."""
    from backend.company_data import get_company_data
    data = get_company_data(ticker, db=db)
    if not data:
        raise HTTPException(status_code=404, detail=f"Ticker {ticker} not found")
    return data
