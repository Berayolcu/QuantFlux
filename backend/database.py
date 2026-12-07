"""
QuantFlux Database Engine & Session Management
Supports both SQLite (local/embedded) and PostgreSQL (production).
"""

import os
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker, declarative_base

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./quantflux.db")

# For SQLite, enable check_same_thread=False
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    echo=False,
    pool_pre_ping=True
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    """FastAPI Dependency for database session management."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def _ensure_financial_statement_columns(target_engine) -> None:
    """Idempotently adds new optional columns to existing financial_statements tables."""
    try:
        inspector = inspect(target_engine)
        if "financial_statements" not in inspector.get_table_names():
            return
        existing_cols = {col["name"] for col in inspector.get_columns("financial_statements")}
        migrations = [
            ("brut_kar", "FLOAT"),
            ("nakit", "FLOAT"),
            ("isletme_nakit_akisi", "FLOAT"),
            ("data_source", "VARCHAR(64)"),
        ]
        with target_engine.begin() as conn:
            for col_name, col_type in migrations:
                if col_name not in existing_cols:
                    conn.execute(text(f"ALTER TABLE financial_statements ADD COLUMN {col_name} {col_type}"))
    except Exception:
        pass


def _ensure_company_metadata_columns(target_engine) -> None:
    """Idempotently adds quick-quote columns to existing company_metadata tables."""
    try:
        inspector = inspect(target_engine)
        if "company_metadata" not in inspector.get_table_names():
            return
        existing_cols = {col["name"] for col in inspector.get_columns("company_metadata")}
        dt_type = (
            "TIMESTAMP WITH TIME ZONE"
            if target_engine.dialect.name == "postgresql"
            else "DATETIME"
        )
        migrations = [
            ("daily_change_pct", "FLOAT"),
            ("daily_volume", "FLOAT"),
            ("quote_updated_at", dt_type),
        ]
        with target_engine.begin() as conn:
            for col_name, col_type in migrations:
                if col_name not in existing_cols:
                    conn.execute(text(f"ALTER TABLE company_metadata ADD COLUMN {col_name} {col_type}"))
    except Exception:
        pass


def init_db():
    """Create all database tables and apply safe idempotent column migrations."""
    from backend import models
    Base.metadata.create_all(bind=engine)
    _ensure_financial_statement_columns(engine)
    _ensure_company_metadata_columns(engine)
