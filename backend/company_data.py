"""
QuantFlux Shared Company Metadata & Data Access Layer (v3.3)
Single source of truth for BIST company metadata, canonical financial statements,
live price resolution, period normalization, and DB seeding across FastAPI routers
and quantitative engines.
"""

from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple
import re

from sqlalchemy.orm import Session

# Core BIST companies covered by QuantFlux (Single Source of Truth)
COMPANY_META: Dict[str, Dict[str, Any]] = {
    "THYAO": {
        "name": "Türk Hava Yolları A.O.",
        "sector": "Havacılık / Ulaştırma",
        "bist": "BIST 30",
        "price": 314.50,
        "shares": 1380000000,
    },
    "KCHOL": {
        "name": "Koç Holding A.Ş.",
        "sector": "Holding / Yatırım",
        "bist": "BIST 30",
        "price": 228.00,
        "shares": 2535900000,
    },
    "AGHOL": {
        "name": "AG Anadolu Grubu Holding A.Ş.",
        "sector": "Holding / İçecek & Perakende",
        "bist": "BIST 30",
        "price": 342.25,
        "shares": 2435345000,
    },
    "BERA": {
        "name": "Bera Holding A.Ş.",
        "sector": "İmalat / Çeşitlendirilmiş",
        "bist": "BIST 100",
        "price": 21.80,
        "shares": 683200000,
    },
    "PGSUS": {
        "name": "Pegasus Hava Taşımacılığı A.Ş.",
        "sector": "Havacılık / Ulaştırma",
        "bist": "BIST 30",
        "price": 248.50,
        "shares": 500000000,
    },
}

# Extended BIST 30 defaults for non-core tickers queried via terminal endpoints
EXTENDED_COMPANY_META: Dict[str, Dict[str, Any]] = {
    "ASELS": {
        "name": "Aselsan Elektronik San.",
        "sector": "Savunma / Teknoloji",
        "bist": "BIST 30",
        "price": 64.20,
        "shares": 4560000000,
    },
    "GARAN": {
        "name": "Garanti BBVA",
        "sector": "Bankacılık",
        "bist": "BIST 30",
        "price": 118.40,
        "shares": 4200000000,
    },
    "EREGL": {
        "name": "Ereğli Demir Çelik",
        "sector": "Demir Çelik / Metal",
        "bist": "BIST 30",
        "price": 52.80,
        "shares": 3500000000,
    },
    "TUPRS": {
        "name": "Tüpraş Rafinerileri",
        "sector": "Petrol / Kimya",
        "bist": "BIST 30",
        "price": 172.50,
        "shares": 1926795598,
    },
    "BIMAS": {
        "name": "BİM Birleşik Mağazalar",
        "sector": "Perakende",
        "bist": "BIST 30",
        "price": 485.00,
        "shares": 607200000,
    },
}

# Canonical KAP / UFRS financial statements (Single Source of Truth for DB seeding & fallback)
CANONICAL_STATEMENTS: Dict[str, List[Dict[str, Any]]] = {
    "THYAO": [
        {
            "period": "2026/06",
            "period_end_date": "2026-06-30",
            "disclosure_date": "2026-08-12 18:30:00",
            "donen_varliklar": 512191000000.0,
            "duran_varliklar": 1847846000000.0,
            "toplam_varliklar": 2360037000000.0,
            "kisa_vadeli_yuk": 566751000000.0,
            "uzun_vadeli_yuk": 774833000000.0,
            "ozkaynaklar": 1018453000000.0,
            "net_satislar": 585069000000.0,
            "favok": 109375000000.0,
            "net_kar": 18766000000.0,
            "source_filename": "canonical_seed_THYAO",
        },
        {
            "period": "2025/12",
            "period_end_date": "2025-12-31",
            "disclosure_date": "2026-03-04 18:45:00",
            "donen_varliklar": 436412000000.0,
            "duran_varliklar": 1560333000000.0,
            "toplam_varliklar": 1996745000000.0,
            "kisa_vadeli_yuk": 442076000000.0,
            "uzun_vadeli_yuk": 643413000000.0,
            "ozkaynaklar": 911256000000.0,
            "net_satislar": 955472000000.0,
            "favok": 186540000000.0,
            "net_kar": 118117000000.0,
            "source_filename": "canonical_seed_THYAO",
        },
        {
            "period": "2024/12",
            "period_end_date": "2024-12-31",
            "disclosure_date": "2025-03-06 18:40:00",
            "donen_varliklar": 341910000000.0,
            "duran_varliklar": 1057696000000.0,
            "toplam_varliklar": 1399606000000.0,
            "kisa_vadeli_yuk": 339533000000.0,
            "uzun_vadeli_yuk": 380061000000.0,
            "ozkaynaklar": 680012000000.0,
            "net_satislar": 745430000000.0,
            "favok": 142908000000.0,
            "net_kar": 113357000000.0,
            "source_filename": "canonical_seed_THYAO",
        },
        {
            "period": "2023/12",
            "period_end_date": "2023-12-31",
            "disclosure_date": "2024-03-08 18:45:00",
            "donen_varliklar": 253043000000.0,
            "duran_varliklar": 797048000000.0,
            "toplam_varliklar": 1050091000000.0,
            "kisa_vadeli_yuk": 267956000000.0,
            "uzun_vadeli_yuk": 325023000000.0,
            "ozkaynaklar": 457112000000.0,
            "net_satislar": 504398000000.0,
            "favok": 119446000000.0,
            "net_kar": 162998000000.0,
            "source_filename": "canonical_seed_THYAO",
        },
        {
            "period": "2022/12",
            "period_end_date": "2022-12-31",
            "disclosure_date": "2023-03-01 18:15:00",
            "donen_varliklar": 185000000000.0,
            "duran_varliklar": 620000000000.0,
            "toplam_varliklar": 805000000000.0,
            "kisa_vadeli_yuk": 140000000000.0,
            "uzun_vadeli_yuk": 380000000000.0,
            "ozkaynaklar": 285000000000.0,
            "net_satislar": 311000000000.0,
            "favok": 82000000000.0,
            "net_kar": 110000000000.0,
            "source_filename": "canonical_seed_THYAO",
        },
        {
            "period": "2021/12",
            "period_end_date": "2021-12-31",
            "disclosure_date": "2022-03-01 18:00:00",
            "donen_varliklar": 120000000000.0,
            "duran_varliklar": 410000000000.0,
            "toplam_varliklar": 530000000000.0,
            "kisa_vadeli_yuk": 110000000000.0,
            "uzun_vadeli_yuk": 260000000000.0,
            "ozkaynaklar": 160000000000.0,
            "net_satislar": 158000000000.0,
            "favok": 45000000000.0,
            "net_kar": 42000000000.0,
            "source_filename": "canonical_seed_THYAO",
        },
    ],
    "KCHOL": [
        {
            "period": "2026/06",
            "period_end_date": "2026-06-30",
            "disclosure_date": "2026-08-15 18:30:00",
            "donen_varliklar": 3615149000000.0,
            "duran_varliklar": 2618366000000.0,
            "toplam_varliklar": 6233515000000.0,
            "kisa_vadeli_yuk": 3995224000000.0,
            "uzun_vadeli_yuk": 946293000000.0,
            "ozkaynaklar": 1291998000000.0,
            "net_satislar": 1180496000000.0,
            "favok": 119963750000.0,
            "net_kar": 46868000000.0,
            "source_filename": "canonical_seed_KCHOL",
        },
        {
            "period": "2025/12",
            "period_end_date": "2025-12-31",
            "disclosure_date": "2026-03-10 18:30:00",
            "donen_varliklar": 3016408000000.0,
            "duran_varliklar": 2301192000000.0,
            "toplam_varliklar": 5317600000000.0,
            "kisa_vadeli_yuk": 3459611000000.0,
            "uzun_vadeli_yuk": 765416000000.0,
            "ozkaynaklar": 1092573000000.0,
            "net_satislar": 1838618000000.0,
            "favok": 147010000000.0,
            "net_kar": 34628000000.0,
            "source_filename": "canonical_seed_KCHOL",
        },
        {
            "period": "2024/12",
            "period_end_date": "2024-12-31",
            "disclosure_date": "2025-03-12 18:30:00",
            "donen_varliklar": 2338684000000.0,
            "duran_varliklar": 1569468000000.0,
            "toplam_varliklar": 3908152000000.0,
            "kisa_vadeli_yuk": 2604653000000.0,
            "uzun_vadeli_yuk": 444835000000.0,
            "ozkaynaklar": 858664000000.0,
            "net_satislar": 1611489000000.0,
            "favok": 109207500000.0,
            "net_kar": -5288000000.0,
            "source_filename": "canonical_seed_KCHOL",
        },
        {
            "period": "2023/12",
            "period_end_date": "2023-12-31",
            "disclosure_date": "2024-03-14 18:30:00",
            "donen_varliklar": 1712378000000.0,
            "duran_varliklar": 1146587000000.0,
            "toplam_varliklar": 2858965000000.0,
            "kisa_vadeli_yuk": 1865813000000.0,
            "uzun_vadeli_yuk": 318880000000.0,
            "ozkaynaklar": 674272000000.0,
            "net_satislar": 1219023000000.0,
            "favok": 278320000000.0,
            "net_kar": 117733000000.0,
            "source_filename": "canonical_seed_KCHOL",
        },
    ],
    "AGHOL": [
        {
            "period": "2026/06",
            "period_end_date": "2026-06-30",
            "disclosure_date": "2026-08-18 18:30:00",
            "donen_varliklar": 279305544000.0,
            "duran_varliklar": 536933810000.0,
            "toplam_varliklar": 816239354000.0,
            "kisa_vadeli_yuk": 294873188000.0,
            "uzun_vadeli_yuk": 153371880000.0,
            "ozkaynaklar": 367994286000.0,
            "net_satislar": 424932435000.0,
            "favok": 8048532500.0,
            "net_kar": 14495024000.0,
            "source_filename": "canonical_seed_AGHOL",
        },
        {
            "period": "2025/12",
            "period_end_date": "2025-12-31",
            "disclosure_date": "2026-03-15 18:30:00",
            "donen_varliklar": 220928042000.0,
            "duran_varliklar": 462296574000.0,
            "toplam_varliklar": 683224616000.0,
            "kisa_vadeli_yuk": 235538153000.0,
            "uzun_vadeli_yuk": 129560246000.0,
            "ozkaynaklar": 318126217000.0,
            "net_satislar": 707202498000.0,
            "favok": 17867381250.0,
            "net_kar": 19622092000.0,
            "source_filename": "canonical_seed_AGHOL",
        },
        {
            "period": "2024/12",
            "period_end_date": "2024-12-31",
            "disclosure_date": "2025-03-18 18:30:00",
            "donen_varliklar": 200137575000.0,
            "duran_varliklar": 343560832000.0,
            "toplam_varliklar": 543698407000.0,
            "kisa_vadeli_yuk": 196323033000.0,
            "uzun_vadeli_yuk": 102171128000.0,
            "ozkaynaklar": 245204246000.0,
            "net_satislar": 563782783000.0,
            "favok": 17739805000.0,
            "net_kar": 26699043000.0,
            "source_filename": "canonical_seed_AGHOL",
        },
        {
            "period": "2023/12",
            "period_end_date": "2023-12-31",
            "disclosure_date": "2024-03-20 18:30:00",
            "donen_varliklar": 146843226000.0,
            "duran_varliklar": 244956202000.0,
            "toplam_varliklar": 391799428000.0,
            "kisa_vadeli_yuk": 140181632000.0,
            "uzun_vadeli_yuk": 72036438000.0,
            "ozkaynaklar": 179581358000.0,
            "net_satislar": 375583477000.0,
            "favok": 22045423750.0,
            "net_kar": 49262597000.0,
            "source_filename": "canonical_seed_AGHOL",
        },
    ],
    "BERA": [
        {
            "period": "2026/06",
            "period_end_date": "2026-06-30",
            "disclosure_date": "2026-08-20 18:30:00",
            "donen_varliklar": 15824028634.0,
            "duran_varliklar": 33733727194.0,
            "toplam_varliklar": 49557755828.0,
            "kisa_vadeli_yuk": 5757660311.0,
            "uzun_vadeli_yuk": 4257193809.0,
            "ozkaynaklar": 39542901708.0,
            "net_satislar": 10203218695.0,
            "favok": 1042970611.25,
            "net_kar": 96161629.0,
            "source_filename": "canonical_seed_BERA",
        },
        {
            "period": "2025/12",
            "period_end_date": "2025-12-31",
            "disclosure_date": "2026-03-22 18:30:00",
            "donen_varliklar": 13420154406.0,
            "duran_varliklar": 29018677127.0,
            "toplam_varliklar": 42438831533.0,
            "kisa_vadeli_yuk": 4654278457.0,
            "uzun_vadeli_yuk": 3978949873.0,
            "ozkaynaklar": 33805603203.0,
            "net_satislar": 19129878696.0,
            "favok": 2688159718.75,
            "net_kar": 459374064.0,
            "source_filename": "canonical_seed_BERA",
        },
        {
            "period": "2024/12",
            "period_end_date": "2024-12-31",
            "disclosure_date": "2025-03-24 18:30:00",
            "donen_varliklar": 11483737083.0,
            "duran_varliklar": 22101945802.0,
            "toplam_varliklar": 33585682885.0,
            "kisa_vadeli_yuk": 4601534374.0,
            "uzun_vadeli_yuk": 3122782330.0,
            "ozkaynaklar": 25861366181.0,
            "net_satislar": 16663064327.0,
            "favok": 2678315398.75,
            "net_kar": 1158123424.0,
            "source_filename": "canonical_seed_BERA",
        },
        {
            "period": "2023/12",
            "period_end_date": "2023-12-31",
            "disclosure_date": "2024-03-26 18:30:00",
            "donen_varliklar": 8607837656.0,
            "duran_varliklar": 15387764317.0,
            "toplam_varliklar": 23995601973.0,
            "kisa_vadeli_yuk": 3606120353.0,
            "uzun_vadeli_yuk": 3095425511.0,
            "ozkaynaklar": 17294056109.0,
            "net_satislar": 12853052610.0,
            "favok": 1922632921.25,
            "net_kar": 3321920681.0,
            "source_filename": "canonical_seed_BERA",
        },
    ],
    "PGSUS": [
        {
            "period": "2026/06",
            "period_end_date": "2026-06-30",
            "disclosure_date": "2026-08-14 18:30:00",
            "donen_varliklar": 91421290000.0,
            "duran_varliklar": 349052366000.0,
            "toplam_varliklar": 440473656000.0,
            "kisa_vadeli_yuk": 108239055000.0,
            "uzun_vadeli_yuk": 219574337000.0,
            "ozkaynaklar": 112660264000.0,
            "net_satislar": 78468731000.0,
            "favok": -4888592250.0,
            "net_kar": -12551835000.0,
            "source_filename": "canonical_seed_PGSUS",
        },
        {
            "period": "2025/12",
            "period_end_date": "2025-12-31",
            "disclosure_date": "2026-03-04 18:30:00",
            "donen_varliklar": 90234819051.0,
            "duran_varliklar": 319933391626.0,
            "toplam_varliklar": 410168210677.0,
            "kisa_vadeli_yuk": 88019782755.0,
            "uzun_vadeli_yuk": 205294556815.0,
            "ozkaynaklar": 116853871107.0,
            "net_satislar": 154127554444.0,
            "favok": 14634426368.75,
            "net_kar": 13750218852.0,
            "source_filename": "canonical_seed_PGSUS",
        },
        {
            "period": "2024/12",
            "period_end_date": "2024-12-31",
            "disclosure_date": "2025-03-05 18:30:00",
            "donen_varliklar": 69511513150.0,
            "duran_varliklar": 213808263691.0,
            "toplam_varliklar": 283319776841.0,
            "kisa_vadeli_yuk": 54463615723.0,
            "uzun_vadeli_yuk": 153937068322.0,
            "ozkaynaklar": 74919092796.0,
            "net_satislar": 111822522278.0,
            "favok": 26009026218.75,
            "net_kar": 13285437677.0,
            "source_filename": "canonical_seed_PGSUS",
        },
        {
            "period": "2023/12",
            "period_end_date": "2023-12-31",
            "disclosure_date": "2024-03-06 18:30:00",
            "donen_varliklar": 48001577327.0,
            "duran_varliklar": 153953502230.0,
            "toplam_varliklar": 201955079557.0,
            "kisa_vadeli_yuk": 37183794680.0,
            "uzun_vadeli_yuk": 110102098656.0,
            "ozkaynaklar": 54669186221.0,
            "net_satislar": 70531531601.0,
            "favok": 16359186265.0,
            "net_kar": 20907501797.0,
            "source_filename": "canonical_seed_PGSUS",
        },
    ],
}

DYNAMIC_COMPANIES: Dict[str, Dict[str, Any]] = {}
DYNAMIC_META: Dict[str, Dict[str, Any]] = {}
BENCHMARK_TICKERS = {"XU100", "XU030", "XBANK", "XUSIN"}


def normalize_ticker_symbol(ticker: Optional[str]) -> str:
    t = str(ticker or "THYAO").strip().upper()
    if t.endswith(".IS"):
        t = t[:-3]
    if t.startswith("^"):
        t = t[1:]
    if t == "PEGASUS":
        return "PGSUS"
    return t


def _get_static_meta_fallback(clean: str) -> Dict[str, Any]:
    if clean in COMPANY_META:
        return dict(COMPANY_META[clean])
    if clean in EXTENDED_COMPANY_META:
        return dict(EXTENDED_COMPANY_META[clean])
    if clean in DYNAMIC_COMPANIES:
        dv = DYNAMIC_COMPANIES[clean]
        return {
            "name": dv.get("name", f"{clean} A.Ş."),
            "sector": dv.get("sector", "Özel Analiz / BIST"),
            "bist": dv.get("bist", "PORTFÖY"),
            "price": float(dv.get("price", 100.0)),
            "shares": float(dv.get("shares", 1000000000)),
        }
    return {
        "name": f"{clean} A.Ş.",
        "sector": "BIST Genel",
        "bist": "BIST",
        "price": 100.0,
        "shares": 1000000000,
    }


def upsert_dynamic_company_meta(
    ticker: str,
    name: Optional[str] = None,
    sector: Optional[str] = None,
    shares: Optional[float] = None,
    price: Optional[float] = None,
    bist: Optional[str] = None,
    data_source: str = "yfinance_bist_live",
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """
    Updates in-memory `DYNAMIC_META` and persists dynamic BIST company metadata
    (`longName`, `sector`, `sharesOutstanding`, `last_price`) into SQLite `company_metadata`.
    """
    clean = normalize_ticker_symbol(ticker)
    base = _get_static_meta_fallback(clean)
    existing_mem = DYNAMIC_META.get(clean, {})

    resolved_name = (name or "").strip() or existing_mem.get("name") or base["name"]
    resolved_sector = (sector or "").strip() or existing_mem.get("sector") or base["sector"]
    resolved_bist = (bist or "").strip() or existing_mem.get("bist") or base.get("bist", "BIST")
    resolved_shares = (
        float(shares)
        if (shares is not None and float(shares) > 0)
        else float(existing_mem.get("shares") or base["shares"])
    )
    resolved_price = (
        float(price)
        if (price is not None and float(price) > 0)
        else float(existing_mem.get("price") or base["price"])
    )

    entry = {
        "name": resolved_name,
        "sector": resolved_sector,
        "bist": resolved_bist,
        "shares": resolved_shares,
        "price": round(resolved_price, 4),
        "data_source": data_source,
    }
    DYNAMIC_META[clean] = dict(entry)

    try:
        from backend.database import SessionLocal, init_db
        from backend.models import CompanyMetadata

        own_session = db is None
        if own_session:
            init_db()
        session = db if db is not None else SessionLocal()
        try:
            row = session.query(CompanyMetadata).filter(CompanyMetadata.ticker == clean).first()
            if row is None:
                row = CompanyMetadata(
                    ticker=clean,
                    name=resolved_name,
                    sector=resolved_sector,
                    bist=resolved_bist,
                    shares=resolved_shares,
                    last_price=round(resolved_price, 4),
                    data_source=data_source,
                )
                session.add(row)
            else:
                row.name = resolved_name
                row.sector = resolved_sector
                row.bist = resolved_bist
                row.shares = resolved_shares
                row.last_price = round(resolved_price, 4)
                row.data_source = data_source
            session.commit()
        except Exception:
            session.rollback()
        finally:
            if own_session:
                session.close()
    except Exception:
        pass

    return entry


def get_company_meta(ticker: str, db: Optional[Session] = None) -> Dict[str, Any]:
    """Single source of truth for company metadata across routers and engines (dynamic DB/memory + static fallback)."""
    clean = normalize_ticker_symbol(ticker)
    base = _get_static_meta_fallback(clean)

    # 1. In-memory dynamic metadata (live fetched during current process)
    if clean in DYNAMIC_META:
        dm = DYNAMIC_META[clean]
        merged = dict(base)
        if dm.get("name"):
            merged["name"] = dm["name"]
        if dm.get("sector"):
            merged["sector"] = dm["sector"]
        if dm.get("bist"):
            merged["bist"] = dm["bist"]
        if dm.get("shares") and float(dm["shares"]) > 0:
            merged["shares"] = float(dm["shares"])
        if dm.get("price") and float(dm["price"]) > 0:
            merged["price"] = float(dm["price"])
        if dm.get("data_source"):
            merged["data_source"] = dm["data_source"]
        return merged

    # 2. Persisted dynamic metadata from SQLite `company_metadata`
    try:
        from backend.database import SessionLocal
        from backend.models import CompanyMetadata

        own_session = db is None
        session = db if db is not None else SessionLocal()
        try:
            row = session.query(CompanyMetadata).filter(CompanyMetadata.ticker == clean).first()
            if row is not None:
                merged = dict(base)
                if row.name:
                    merged["name"] = row.name
                if row.sector:
                    merged["sector"] = row.sector
                if row.bist:
                    merged["bist"] = row.bist
                if row.shares and float(row.shares) > 0:
                    merged["shares"] = float(row.shares)
                if row.last_price and float(row.last_price) > 0:
                    merged["price"] = float(row.last_price)
                if row.data_source:
                    merged["data_source"] = row.data_source
                return merged
        finally:
            if own_session:
                session.close()
    except Exception:
        pass

    return base


def resolve_latest_price(
    ticker: str,
    db: Optional[Session] = None,
    fallback_price: Optional[float] = None,
) -> Tuple[float, str, Optional[str]]:
    """
    Canonical price resolver: prefers the latest SQLite `price_bars` adjusted/close price,
    falling back to `COMPANY_META` / `EXTENDED_COMPANY_META` when no bars exist.
    Returns: (price, price_source, price_date)
    """
    clean = normalize_ticker_symbol(ticker)
    default_px = float(fallback_price) if fallback_price is not None else float(get_company_meta(clean, db=db)["price"])

    try:
        from backend.database import SessionLocal
        from backend.models import PriceBar

        own_session = db is None
        session = db if db is not None else SessionLocal()
        try:
            latest_bar = (
                session.query(PriceBar)
                .filter(PriceBar.ticker == clean)
                .order_by(PriceBar.timestamp.desc())
                .first()
            )
            if latest_bar is not None:
                bar_px = (
                    latest_bar.adj_close
                    if (latest_bar.adj_close is not None and latest_bar.adj_close > 0)
                    else latest_bar.close
                )
                if bar_px is not None and bar_px > 0:
                    return round(float(bar_px), 2), "sqlite_price_bars", str(latest_bar.timestamp)
        finally:
            if own_session:
                session.close()
    except Exception:
        pass

    return default_px, "company_default", None


def parse_period_sort_key(period_str: Any) -> int:
    if not period_str:
        return 0
    m = re.search(r"(\d{4})[^\d]?(\d{1,2})?", str(period_str).strip())
    if not m:
        return 0
    y = int(m.group(1))
    q = int(m.group(2)) if m.group(2) else 12
    return y * 100 + q


def derive_dates_from_period(period_str: Any):
    str_val = str(period_str or "2026/06").strip()
    m = re.search(r"(\d{4})[^\d]?(\d{1,2})?", str_val)
    year = int(m.group(1)) if m else 2026
    month = int(m.group(2)) if m and m.group(2) else 6
    if month <= 3:
        return f"{year}-03-31", f"{year}-05-10"
    elif month <= 6:
        return f"{year}-06-30", f"{year}-08-14"
    elif month <= 9:
        return f"{year}-09-30", f"{year}-11-08"
    else:
        return f"{year}-12-31", f"{year + 1}-03-04"


def seed_canonical_statements(db: Optional[Session] = None) -> Dict[str, int]:
    """
    Ensures `THYAO`, `KCHOL`, `AGHOL`, `BERA`, `PGSUS` have consistent canonical
    balance sheet records in the SQLite `financial_statements` table.
    Idempotent: inserts missing (ticker, period) records without overwriting
    user-uploaded rows, and ensures cached ratios use interim annualization.
    """
    from backend.database import SessionLocal, init_db
    from backend.models import FinancialStatement

    init_db()
    own_session = db is None
    session = db if db is not None else SessionLocal()
    inserted = 0
    existing_count = 0

    try:
        for ticker, records in CANONICAL_STATEMENTS.items():
            for rec in records:
                existing = (
                    session.query(FinancialStatement)
                    .filter(
                        FinancialStatement.ticker == ticker,
                        FinancialStatement.period == rec["period"],
                    )
                    .first()
                )
                if existing is not None:
                    existing_count += 1
                    continue

                p_end = date.fromisoformat(str(rec["period_end_date"])[:10])
                disc_str = str(rec["disclosure_date"])
                if len(disc_str) <= 10:
                    p_disc = datetime.fromisoformat(f"{disc_str}T18:30:00")
                else:
                    p_disc = datetime.fromisoformat(disc_str.replace(" ", "T"))

                stmt = FinancialStatement(
                    ticker=ticker,
                    period=rec["period"],
                    period_end_date=p_end,
                    disclosure_date=p_disc,
                    donen_varliklar=float(rec["donen_varliklar"]),
                    duran_varliklar=float(rec["duran_varliklar"]),
                    toplam_varliklar=float(rec["toplam_varliklar"]),
                    kisa_vadeli_yuk=float(rec["kisa_vadeli_yuk"]),
                    uzun_vadeli_yuk=float(rec["uzun_vadeli_yuk"]),
                    ozkaynaklar=float(rec["ozkaynaklar"]),
                    net_satislar=float(rec["net_satislar"]),
                    favok=float(rec["favok"]),
                    net_kar=float(rec["net_kar"]),
                    is_balanced=True,
                    source_filename=rec.get("source_filename", f"canonical_seed_{ticker}"),
                    data_source="canonical_seed",
                )
                stmt.calculate_ratios()
                session.add(stmt)
                inserted += 1

        if inserted > 0:
            session.commit()
        return {"inserted": inserted, "existing": existing_count}
    except Exception:
        session.rollback()
        raise
    finally:
        if own_session:
            session.close()


def normalize_company_data(raw: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    Universal Data Contract Normalizer.
    Guarantees statements are sorted strictly descending (newest quarter at index 0)
    and financial keys follow a consistent contract.
    """
    if not raw:
        return None
    from backend.ratios import parse_period_year_month

    ticker = normalize_ticker_symbol(raw.get("ticker") or raw.get("symbol") or "GENERIC")
    name = raw.get("name") or f"{ticker} A.Ş."
    sector = raw.get("sector") or "BIST Genel"
    bist = raw.get("bist") or "BIST 100"
    price = float(raw.get("price", 100.0))
    shares = float(raw.get("shares", 1000000000))

    raw_stmts = raw.get("statements") or raw.get("data") or raw.get("records") or []
    norm_stmts: List[Dict[str, Any]] = []

    for idx, s in enumerate(raw_stmts):
        p = str(s.get("period") or f"Dönem {idx + 1}").strip()
        def_end, def_disc = derive_dates_from_period(p)
        p_end = str(s.get("period_end_date") or def_end)[:10]
        p_disc = str(s.get("disclosure_date") or def_disc)[:19]
        _, months = parse_period_year_month(p)
        ann_factor = (12.0 / float(months)) if (months and months < 12) else 1.0

        ca = float(s.get("donen_varliklar", s.get("currentAssets", 0.0)) or 0.0)
        fa = float(s.get("duran_varliklar", s.get("fixedAssets", 0.0)) or 0.0)
        ta = float(s.get("toplam_varliklar", s.get("totalAssets", 0.0)) or 0.0)
        if ta <= 0:
            ta = ca + fa

        stl = float(s.get("kisa_vadeli_yuk", s.get("shortTermLiab", 0.0)) or 0.0)
        ltl = float(s.get("uzun_vadeli_yuk", s.get("longTermLiab", 0.0)) or 0.0)
        total_liab = float(s.get("totalLiab", 0.0) or (stl + ltl))
        eq = float(s.get("ozkaynaklar", s.get("equity", 0.0)) or 0.0)
        rev = float(s.get("net_satislar", s.get("revenue", 0.0)) or 0.0)
        ni = float(s.get("net_kar", s.get("netIncome", 0.0)) or 0.0)

        fav_raw = s.get("favok", s.get("ebitda"))
        if fav_raw is not None:
            fav = float(fav_raw)
        else:
            fav = ni * 1.25 if ni != 0 else rev * 0.20

        stmt_obj = {
            "period": p,
            "period_end_date": p_end,
            "disclosure_date": p_disc,
            "donen_varliklar": ca,
            "duran_varliklar": fa,
            "toplam_varliklar": ta,
            "kisa_vadeli_yuk": stl,
            "uzun_vadeli_yuk": ltl,
            "totalLiab": total_liab,
            "ozkaynaklar": eq,
            "net_satislar": rev,
            "favok": fav,
            "net_kar": ni,
            "currentAssets": ca,
            "fixedAssets": fa,
            "totalAssets": ta,
            "shortTermLiab": stl,
            "longTermLiab": ltl,
            "equity": eq,
            "revenue": rev,
            "ebitda": fav,
            "netIncome": ni,
            "currentRatio": round(ca / stl, 2) if stl > 0 else None,
            "debtToEquity": round(total_liab / eq, 2) if eq > 0 else None,
            "roe": round(((ni * ann_factor) / eq) * 100, 1) if eq > 0 else None,
            "netMargin": round((ni / rev) * 100, 1) if rev > 0 else None,
        }
        gp_raw = s.get("brut_kar", s.get("grossProfit"))
        if gp_raw is not None:
            stmt_obj["brut_kar"] = float(gp_raw)
            stmt_obj["grossProfit"] = float(gp_raw)
        cash_raw = s.get("nakit", s.get("nakit_ve_benzerleri", s.get("cashAndEquivalents")))
        if cash_raw is not None:
            stmt_obj["nakit"] = float(cash_raw)
            stmt_obj["nakit_ve_benzerleri"] = float(cash_raw)
        cfo_raw = s.get("isletme_nakit_akisi", s.get("faaliyet_nakit_akisi", s.get("operatingCashFlow")))
        if cfo_raw is not None:
            stmt_obj["isletme_nakit_akisi"] = float(cfo_raw)
            stmt_obj["faaliyet_nakit_akisi"] = float(cfo_raw)
        if s.get("data_source"):
            stmt_obj["data_source"] = str(s["data_source"])
        norm_stmts.append(stmt_obj)

    norm_stmts.sort(key=lambda item: parse_period_sort_key(item.get("period")), reverse=True)
    periods = [st["period"] for st in norm_stmts]

    return {
        "ticker": ticker,
        "name": name,
        "sector": sector,
        "bist": bist,
        "price": price,
        "shares": shares,
        "periods": periods,
        "statements": norm_stmts,
        "data": norm_stmts,
    }


def generate_generic_company_data(
    ticker: str, name: Optional[str] = None, sector: Optional[str] = None
) -> Dict[str, Any]:
    t = normalize_ticker_symbol(ticker or "GENERIC")
    meta = get_company_meta(t)
    n = name or meta.get("name", f"{t} Sanayi ve Ticaret A.Ş.")
    s = sector or meta.get("sector", "BIST İmalat / Genel")
    p = meta.get("price", 85.50)
    sh = meta.get("shares", 1200000000)

    if t in CANONICAL_STATEMENTS:
        raw_statements = [dict(row) for row in CANONICAL_STATEMENTS[t]]
    else:
        raw_statements = [
            {
                "period": "2026/06",
                "period_end_date": "2026-06-30",
                "disclosure_date": "2026-08-14 18:30:00",
                "donen_varliklar": 245000000000.0,
                "duran_varliklar": 380000000000.0,
                "toplam_varliklar": 625000000000.0,
                "kisa_vadeli_yuk": 210000000000.0,
                "uzun_vadeli_yuk": 165000000000.0,
                "ozkaynaklar": 250000000000.0,
                "net_satislar": 290000000000.0,
                "favok": 62000000000.0,
                "net_kar": 38500000000.0,
            },
            {
                "period": "2025/12",
                "period_end_date": "2025-12-31",
                "disclosure_date": "2026-03-02 18:45:00",
                "donen_varliklar": 215000000000.0,
                "duran_varliklar": 330000000000.0,
                "toplam_varliklar": 545000000000.0,
                "kisa_vadeli_yuk": 185000000000.0,
                "uzun_vadeli_yuk": 145000000000.0,
                "ozkaynaklar": 215000000000.0,
                "net_satislar": 480000000000.0,
                "favok": 98000000000.0,
                "net_kar": 54000000000.0,
            },
            {
                "period": "2024/12",
                "period_end_date": "2024-12-31",
                "disclosure_date": "2025-03-04 18:40:00",
                "donen_varliklar": 170000000000.0,
                "duran_varliklar": 260000000000.0,
                "toplam_varliklar": 430000000000.0,
                "kisa_vadeli_yuk": 150000000000.0,
                "uzun_vadeli_yuk": 110000000000.0,
                "ozkaynaklar": 170000000000.0,
                "net_satislar": 360000000000.0,
                "favok": 72000000000.0,
                "net_kar": 41000000000.0,
            },
            {
                "period": "2023/12",
                "period_end_date": "2023-12-31",
                "disclosure_date": "2024-03-05 18:45:00",
                "donen_varliklar": 125000000000.0,
                "duran_varliklar": 195000000000.0,
                "toplam_varliklar": 320000000000.0,
                "kisa_vadeli_yuk": 115000000000.0,
                "uzun_vadeli_yuk": 85000000000.0,
                "ozkaynaklar": 120000000000.0,
                "net_satislar": 250000000000.0,
                "favok": 51000000000.0,
                "net_kar": 29000000000.0,
            },
        ]

    return normalize_company_data({
        "ticker": t,
        "name": n,
        "sector": s,
        "bist": meta.get("bist", "BIST 100"),
        "price": p,
        "shares": sh,
        "statements": raw_statements,
    })


def get_company_data(ticker: str, db: Optional[Session] = None) -> Dict[str, Any]:
    ticker_clean = normalize_ticker_symbol(ticker)
    meta = get_company_meta(ticker_clean, db=db)
    resolved_price, _, _ = resolve_latest_price(ticker_clean, db=db, fallback_price=meta["price"])

    # 1. Check SQLAlchemy DB if session provided or available
    try:
        from backend.database import SessionLocal
        from backend.models import FinancialStatement

        own_session = db is None
        session = db if db is not None else SessionLocal()
        try:
            rows = (
                session.query(FinancialStatement)
                .filter(FinancialStatement.ticker == ticker_clean)
                .order_by(FinancialStatement.period_end_date.desc())
                .all()
            )
            if rows:
                stmts = []
                for r in rows:
                    item: Dict[str, Any] = {
                        "period": r.period,
                        "period_end_date": str(r.period_end_date),
                        "disclosure_date": str(r.disclosure_date),
                        "donen_varliklar": r.donen_varliklar,
                        "duran_varliklar": r.duran_varliklar,
                        "toplam_varliklar": r.toplam_varliklar,
                        "kisa_vadeli_yuk": r.kisa_vadeli_yuk,
                        "uzun_vadeli_yuk": r.uzun_vadeli_yuk,
                        "ozkaynaklar": r.ozkaynaklar,
                        "net_satislar": r.net_satislar,
                        "favok": r.favok,
                        "net_kar": r.net_kar,
                    }
                    if getattr(r, "brut_kar", None) is not None:
                        item["brut_kar"] = r.brut_kar
                    if getattr(r, "nakit", None) is not None:
                        item["nakit"] = r.nakit
                    if getattr(r, "isletme_nakit_akisi", None) is not None:
                        item["isletme_nakit_akisi"] = r.isletme_nakit_akisi
                    if getattr(r, "data_source", None):
                        item["data_source"] = r.data_source
                    stmts.append(item)
                return normalize_company_data({
                    "ticker": ticker_clean,
                    "name": meta["name"],
                    "sector": meta["sector"],
                    "bist": meta["bist"],
                    "price": resolved_price,
                    "shares": meta["shares"],
                    "statements": stmts,
                })
        finally:
            if own_session:
                session.close()
    except Exception:
        pass

    # 2. Canonical core statements fallback (identical to DB seed)
    if ticker_clean in CANONICAL_STATEMENTS:
        return normalize_company_data({
            "ticker": ticker_clean,
            "name": meta["name"],
            "sector": meta["sector"],
            "bist": meta["bist"],
            "price": resolved_price,
            "shares": meta["shares"],
            "statements": [dict(row) for row in CANONICAL_STATEMENTS[ticker_clean]],
        })

    # 3. In-memory dynamic companies cache
    if ticker_clean in DYNAMIC_COMPANIES:
        return DYNAMIC_COMPANIES[ticker_clean]

    # 4. Fallback universal synthetic company dataset
    data = generate_generic_company_data(ticker_clean)
    data["price"] = resolved_price
    return data


def _classify_company_source(
    ticker: str,
    stmt_sources: set,
    stmt_filenames: set,
    meta_source: Optional[str],
    price_bars_count: int,
) -> Tuple[str, str]:
    """
    Maps a ticker's persistence origin to standardized user-facing source labels:
      - 'CANLI BIST'   ('yfinance_bist_live')
      - 'KULLANICI CSV' ('csv_upload')
      - 'ÖN YÜKLÜ'     ('preloaded')
    """
    has_user_csv = (
        "user_uploaded_csv" in stmt_sources
        or "csv_upload" in stmt_sources
        or any(
            fn and not str(fn).startswith("canonical_seed_") and str(fn) != "yfinance_bist_live"
            for fn in stmt_filenames
        )
    )
    if has_user_csv:
        return "KULLANICI CSV", "user_uploaded_csv"

    if "yfinance_bist_live" in stmt_sources or "yfinance_bist_live" in stmt_filenames or meta_source == "yfinance_bist_live":
        return "CANLI BIST", "yfinance_bist_live"

    if ticker in COMPANY_META:
        return "ÖN YÜKLÜ", "preloaded"

    if price_bars_count > 0:
        return "CANLI BIST", "yfinance_bist_live"

    return "KULLANICI CSV", "user_uploaded_csv"


def list_companies(db: Optional[Session] = None) -> List[Dict[str, Any]]:
    """
    Lists all available companies across preloaded core companies, SQLite `financial_statements`,
    SQLite `price_bars`, SQLite `company_metadata`, and dynamic in-memory caches, enriched with
    real company name, sector, latest price, and source badge (`CANLI BIST` / `KULLANICI CSV` / `ÖN YÜKLÜ`).
    """
    stmt_counts: Dict[str, int] = {}
    stmt_sources: Dict[str, set] = {}
    stmt_filenames: Dict[str, set] = {}
    price_counts: Dict[str, int] = {}
    meta_rows: Dict[str, Dict[str, Any]] = {}

    ordered_tickers: List[str] = list(COMPANY_META.keys())
    seen = set(ordered_tickers)

    own_session = db is None
    session = None
    try:
        from sqlalchemy import func as sa_func
        from backend.database import SessionLocal
        from backend.models import CompanyMetadata, FinancialStatement, PriceBar

        session = db if db is not None else SessionLocal()

        # 1. Financial statements stats & sources
        for row in session.query(
            FinancialStatement.ticker,
            FinancialStatement.data_source,
            FinancialStatement.source_filename,
        ).all():
            if not row or not row[0]:
                continue
            t_up = normalize_ticker_symbol(row[0])
            if t_up in BENCHMARK_TICKERS or t_up == "CUSTOM":
                continue
            stmt_counts[t_up] = stmt_counts.get(t_up, 0) + 1
            if row[1]:
                stmt_sources.setdefault(t_up, set()).add(str(row[1]))
            if row[2]:
                stmt_filenames.setdefault(t_up, set()).add(str(row[2]))
            if t_up not in seen:
                seen.add(t_up)
                ordered_tickers.append(t_up)

        # 2. Price bars counts per ticker (excluding benchmark indices like XU100)
        for t_raw, cnt in (
            session.query(PriceBar.ticker, sa_func.count(PriceBar.id))
            .group_by(PriceBar.ticker)
            .all()
        ):
            if not t_raw:
                continue
            t_up = normalize_ticker_symbol(t_raw)
            if t_up in BENCHMARK_TICKERS or t_up == "CUSTOM":
                continue
            price_counts[t_up] = int(cnt or 0)
            if t_up not in seen:
                seen.add(t_up)
                ordered_tickers.append(t_up)

        # 3. Persisted CompanyMetadata rows
        try:
            for cm in session.query(CompanyMetadata).all():
                t_up = normalize_ticker_symbol(cm.ticker)
                if t_up in BENCHMARK_TICKERS or t_up == "CUSTOM":
                    continue
                meta_rows[t_up] = {
                    "name": cm.name,
                    "sector": cm.sector,
                    "bist": cm.bist,
                    "shares": cm.shares,
                    "price": cm.last_price,
                    "data_source": cm.data_source,
                }
                if t_up not in seen:
                    seen.add(t_up)
                    ordered_tickers.append(t_up)
        except Exception:
            pass
    except Exception:
        pass

    # 4. In-memory DYNAMIC_META and DYNAMIC_COMPANIES
    for dk in list(DYNAMIC_META.keys()) + list(DYNAMIC_COMPANIES.keys()):
        t_up = normalize_ticker_symbol(dk)
        if t_up not in seen and t_up != "CUSTOM" and t_up not in BENCHMARK_TICKERS:
            seen.add(t_up)
            ordered_tickers.append(t_up)

    companies: List[Dict[str, Any]] = []
    try:
        for t_up in ordered_tickers:
            meta = get_company_meta(t_up, db=session)
            live_price, _, _ = resolve_latest_price(t_up, db=session, fallback_price=meta["price"])
            meta_src = (
                DYNAMIC_META.get(t_up, {}).get("data_source")
                or meta_rows.get(t_up, {}).get("data_source")
                or meta.get("data_source")
            )
            source_label, source_code = _classify_company_source(
                ticker=t_up,
                stmt_sources=stmt_sources.get(t_up, set()),
                stmt_filenames=stmt_filenames.get(t_up, set()),
                meta_source=meta_src,
                price_bars_count=price_counts.get(t_up, 0),
            )
            companies.append({
                "ticker": t_up,
                "name": meta["name"],
                "sector": meta["sector"],
                "bist": meta["bist"],
                "price": live_price,
                "shares": meta["shares"],
                "data_source": source_label,
                "source_code": source_code,
                "statements_count": stmt_counts.get(t_up, 0),
                "price_bars_count": price_counts.get(t_up, 0),
                "has_financials": stmt_counts.get(t_up, 0) > 0 or t_up in CANONICAL_STATEMENTS,
                "has_prices": price_counts.get(t_up, 0) > 0,
            })
    finally:
        if own_session and session is not None:
            session.close()

    return companies
