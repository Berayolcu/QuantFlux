"""
Shared pytest fixtures for QuantFlux API & quantitative engine tests.
Strict DB Isolation:
- Creates an in-memory SQLite database (`sqlite:///:memory:` with `StaticPool`)
- Overrides FastAPI `app.dependency_overrides[get_db]` and rebinds `SessionLocal`
  so tests NEVER read from or write to the live `quantflux.db` in the project root.
- Seeds canonical `financial_statements` (THYAO, KCHOL, AGHOL, BERA, PGSUS)
  and deterministic `price_bars` for econometric & stress-test coverage.
"""

from datetime import date, timedelta
import math
import os
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import backend.database as db_module
from backend.company_data import COMPANY_META, seed_canonical_statements
from backend.database import Base, get_db
from backend.fastapi_app import app
from backend.models import PriceBar

# Isolated in-memory SQLite engine shared across connections in the test session
TEST_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=TEST_ENGINE)


def _seed_deterministic_price_bars(session) -> None:
    """Seeds ~300 deterministic trading days of OHLCV bars for core BIST tickers + XU100."""
    base_prices = {
        "XU100": 9800.0,
        "THYAO": COMPANY_META["THYAO"]["price"],
        "KCHOL": COMPANY_META["KCHOL"]["price"],
        "AGHOL": COMPANY_META["AGHOL"]["price"],
        "BERA": COMPANY_META["BERA"]["price"],
        "PGSUS": COMPANY_META["PGSUS"]["price"],
    }
    # Deterministic trading calendar spanning 2025-07-01 .. 2026-09-30 (~325 weekdays)
    trading_days = []
    cur = date(2025, 7, 1)
    end_d = date(2026, 9, 30)
    while cur <= end_d:
        if cur.weekday() < 5:
            trading_days.append(cur)
        cur += timedelta(days=1)

    bars = []
    for t_idx, (ticker, start_px) in enumerate(base_prices.items()):
        px = float(start_px)
        for day_i, d in enumerate(trading_days):
            # Deterministic smooth + multi-harmonic daily return (~1.5%-2.2% daily vol, zero randomness)
            mkt_component = 0.0004 + 0.011 * math.sin(day_i * 0.27) + 0.006 * math.cos(day_i * 0.63)
            idio = 0.007 * math.sin((day_i + 1) * (0.41 + 0.09 * t_idx)) + 0.004 * math.cos((day_i + 3) * (0.83 + 0.05 * t_idx))
            daily_ret = mkt_component if ticker == "XU100" else (0.95 * mkt_component + idio)
            px = max(1.0, px * math.exp(daily_ret))
            high_px = px * 1.012
            low_px = px * 0.988
            vol = 1_500_000.0 * (1.0 + 0.35 * abs(math.sin(day_i * 0.19 + t_idx)))
            bars.append(
                PriceBar(
                    ticker=ticker,
                    timestamp=d,
                    open=round(px * 0.998, 4),
                    high=round(high_px, 4),
                    low=round(low_px, 4),
                    close=round(px, 4),
                    adj_close=round(px, 4),
                    volume=round(vol, 2),
                )
            )
    session.bulk_save_objects(bars)
    session.commit()


def _override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="session", autouse=True)
def isolated_test_database():
    """
    Isolates the entire pytest session from live `quantflux.db` by:
      1. Creating schema & seeding canonical data in in-memory SQLite (`TEST_ENGINE`)
      2. Setting `app.dependency_overrides[get_db]`
      3. Rebinding module-level `engine` / `SessionLocal` references for direct engine unit tests
    """
    orig_engine = db_module.engine
    orig_session_local = db_module.SessionLocal

    # Rebind database module & any modules that imported SessionLocal at import time
    db_module.engine = TEST_ENGINE
    db_module.SessionLocal = TestingSessionLocal

    patched_modules = []
    for mod_name in (
        "backend.pipeline",
        "backend.model_config",
        "backend.event_study",
        "backend.multifactor",
        "backend.forecasting",
        "backend.risk_engine",
    ):
        try:
            mod = __import__(mod_name, fromlist=["SessionLocal"])
            if hasattr(mod, "SessionLocal"):
                patched_modules.append((mod, "SessionLocal", getattr(mod, "SessionLocal")))
                setattr(mod, "SessionLocal", TestingSessionLocal)
        except Exception:
            pass

    Base.metadata.drop_all(bind=TEST_ENGINE)
    Base.metadata.create_all(bind=TEST_ENGINE)

    seed_db = TestingSessionLocal()
    try:
        seed_canonical_statements(db=seed_db)
        _seed_deterministic_price_bars(seed_db)
    finally:
        seed_db.close()

    app.dependency_overrides[get_db] = _override_get_db

    yield TestingSessionLocal

    app.dependency_overrides.pop(get_db, None)
    for mod, attr, orig in patched_modules:
        setattr(mod, attr, orig)
    db_module.engine = orig_engine
    db_module.SessionLocal = orig_session_local
    Base.metadata.drop_all(bind=TEST_ENGINE)


@pytest.fixture()
def db_session(isolated_test_database):
    db = isolated_test_database()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def client(isolated_test_database):
    with TestClient(app) as tc:
        yield tc
