"""
Lightweight project `.env` loader for QuantFlux.
Uses `python-dotenv` when installed, and falls back to a zero-dependency `.env` parser
so API keys (`GEMINI_API_KEY`, `OPENAI_API_KEY`, etc.) placed in the project root `.env`
file are loaded automatically at startup.
"""

import os
from typing import Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DOTENV_PATH = os.path.join(PROJECT_ROOT, ".env")


def _parse_and_load_dotenv_fallback(env_path: str, override: bool = False) -> bool:
    """Zero-dependency `.env` file parser handling comments, `export`, and quoted values."""
    if not os.path.isfile(env_path):
        return False

    try:
        with open(env_path, "r", encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("export "):
                    line = line[7:].strip()
                if "=" not in line:
                    continue

                key, raw_val = line.split("=", 1)
                key = key.strip()
                if not key:
                    continue

                val = raw_val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                    quote_char = val[0]
                    val = val[1:-1]
                    if quote_char == '"':
                        val = val.replace("\\n", "\n").replace('\\"', '"')
                else:
                    # Strip unquoted inline comment preceded by whitespace
                    hash_idx = val.find(" #")
                    if hash_idx != -1:
                        val = val[:hash_idx].rstrip()

                if override or key not in os.environ:
                    os.environ[key] = val
        return True
    except OSError:
        return False


def load_project_dotenv(dotenv_path: Optional[str] = None, override: bool = False) -> bool:
    """
    Loads environment variables from the project root `.env` file (or `dotenv_path`).
    Prefers `python-dotenv` if installed, otherwise uses the built-in fallback reader.
    """
    target_path = dotenv_path or DEFAULT_DOTENV_PATH
    if not os.path.isfile(target_path):
        return False

    try:
        from dotenv import load_dotenv  # type: ignore

        return bool(load_dotenv(dotenv_path=target_path, override=override))
    except ImportError:
        return _parse_and_load_dotenv_fallback(target_path, override=override)
