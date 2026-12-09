"""
QuantFlux Algorithmic Risk Engine & Big Data Stream (v3.2)
Unified FastAPI Python Application
Run with: uvicorn backend.fastapi_app:app --reload --port 8000
"""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import os

from backend.env_loader import load_project_dotenv

# Automatically load project-root `.env` (`GEMINI_API_KEY`, `OPENAI_API_KEY`, etc.) on startup
load_project_dotenv()

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.company_data import get_company_data, list_companies, seed_canonical_statements
from backend.database import get_db, init_db
from backend.routers.copilot import router as copilot_router
from backend.routers.financials import router as financials_router
from backend.routers.pipeline import (
    bist100_router,
    router as pipeline_router,
)
from backend.routers.terminal import (
    model_configs_router,
    router as terminal_router,
)

WORKSPACE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.path.join(WORKSPACE_DIR, "pulsedata-ops")


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        init_db()
        seed_canonical_statements()
    except Exception as e:
        print(f"Database init error: {e}")
    yield


app = FastAPI(
    title="QuantFlux Algorithmic Risk Engine API",
    version="3.2",
    description="Big Data Stream, Financial Statement Analytics, Event Study, and Multi-Factor Econometrics API.",
    lifespan=lifespan,
)

# Secure CORS configuration: never combine wildcard '*' with allow_credentials=True
_raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "http://localhost:8000,http://127.0.0.1:8000,http://localhost:3000,http://127.0.0.1:3000",
)
ALLOWED_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip()]
ALLOW_CREDENTIALS = "*" not in ALLOWED_ORIGINS
ALLOWED_ORIGIN_REGEX = os.getenv(
    "ALLOWED_ORIGIN_REGEX",
    r"^https://([a-z0-9-]+\.)?(trycloudflare\.com|lhr\.life|localhost\.run|ngrok-free\.app)$",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=ALLOWED_ORIGIN_REGEX,
    allow_credentials=ALLOW_CREDENTIALS,
    allow_methods=["*"],
    allow_headers=["*"],
)

_BLOCKED_EXTENSIONS = (".env", ".db", ".sqlite", ".sqlite3", ".py", ".pyc")


@app.middleware("http")
async def security_and_cache_headers(request: Request, call_next):
    raw_path = request.url.path or "/"
    path_lower = raw_path.lower()
    segments = [seg for seg in path_lower.split("/") if seg]

    # Defense-in-depth: never expose dotfiles (.env, .DS_Store, .git), DB files, or backend Python source
    if (
        ".." in segments
        or any(seg.startswith(".") for seg in segments)
        or (not path_lower.startswith("/api/") and path_lower.endswith(_BLOCKED_EXTENSIONS))
    ):
        return JSONResponse(status_code=404, content={"detail": "Not Found"})

    response = await call_next(request)
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    if path_lower == "/" or path_lower.endswith((".html", ".css", ".js")):
        response.headers["Cache-Control"] = "no-cache"
    return response

# Mount API Routers BEFORE StaticFiles
app.include_router(financials_router)
app.include_router(pipeline_router)
app.include_router(bist100_router)
app.include_router(terminal_router)
app.include_router(model_configs_router)
app.include_router(copilot_router)


class MacroStressRequest(BaseModel):
    ticker: str = "THYAO"
    fxShock: float = 0.0      # USD/TRY change %
    costShock: float = 0.0    # COGS change %
    rateShock: float = 0.0    # Policy rate shock in bps
    revShock: float = 0.0     # Volume/Revenue shock %


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "engine": "QuantFlux v3.2 Risk Engine",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/companies")
def get_companies(db: Session = Depends(get_db)):
    return list_companies(db=db)


@app.post("/api/stress-test")
def run_stress_test(req: MacroStressRequest, db: Session = Depends(get_db)):
    """Canonical stress test wrapper delegating directly to StressTestingEngine."""
    from backend.stress_test import StressTestingEngine

    # req.revShock uses negative values for revenue contraction (e.g. -20 => 20% contraction)
    sim = StressTestingEngine.simulate_stress_scenario(
        ticker=req.ticker,
        cogs_increase_pct=req.costShock,
        fx_shock_pct=req.fxShock,
        interest_rate_hike_bps=req.rateShock,
        demand_contraction_pct=-req.revShock,
        db=db,
    )
    kpis = sim["kpis"]
    return {
        "ticker": sim["ticker"],
        "baseNetIncome": kpis["base_net_income_raw"],
        "stressedNetIncome": kpis["stressed_net_income_raw"],
        "netIncomeChangePct": kpis["net_income_diff_pct"],
        "stressedVaR99": kpis["stressed_var_99_raw"],
        "stressedCVaR": kpis["stressed_cvar_99_raw"],
        "liquidityStatus": kpis["liquidity_status"],
        "simulation": sim,
    }


# Secure StaticFiles mounts: ONLY expose pulsedata-ops/, never the workspace root, DB, or backend/
if os.path.isdir(FRONTEND_DIR):
    app.mount(
        "/pulsedata-ops",
        StaticFiles(directory=FRONTEND_DIR, html=True),
        name="frontend-legacy",
    )
    app.mount(
        "/",
        StaticFiles(directory=FRONTEND_DIR, html=True),
        name="frontend",
    )


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("backend.fastapi_app:app", host="0.0.0.0", port=port, reload=True)
