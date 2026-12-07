"""
QuantFlux Unified Server Launcher (Deprecated Legacy Entrypoint)
Delegates to the unified FastAPI application (`backend.fastapi_app:app`).
Run directly with: uvicorn backend.fastapi_app:app --reload --port 8000
"""

import os
import sys

WORKSPACE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if WORKSPACE_DIR not in sys.path:
    sys.path.insert(0, WORKSPACE_DIR)

# Re-export shared data access helpers for backwards compatibility
from backend.company_data import (  # noqa: E402, F401
    COMPANY_META,
    DYNAMIC_COMPANIES,
    generate_generic_company_data,
    get_company_data,
    list_companies,
    normalize_company_data,
)


def run():
    import uvicorn

    port = int(os.environ.get("PORT", 8000))
    print(
        f"[QuantFlux] Starting unified FastAPI server on http://localhost:{port} "
        "(use `uvicorn backend.fastapi_app:app --reload --port 8000` directly)."
    )
    uvicorn.run("backend.fastapi_app:app", host="0.0.0.0", port=port, reload=True)


if __name__ == "__main__":
    run()
