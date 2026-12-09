"""
HTTPS Presentation Tunnel Compatibility & External Exposure Security Tests.

Verifies:
1. Simulated HTTPS tunnel requests (`*.trycloudflare.com`, `*.lhr.life`) succeed
   with proper CORS headers across pages, GET APIs, OPTIONS preflight, and POST
   quantitative engines (Domino Map, Boardroom, Time Machine).
2. Security headers allow SAMEORIGIN iframes while blocking unauthorized origins.
3. Sensitive workspace files (`.env`, `quantflux.db`, `backend/*.py`, dotfiles)
   strictly return HTTP 404 (zero secret/database leakage).
4. Static frontend audit ensures zero hardcoded `http://127.0.0.1` or
   `http://localhost` API calls and zero HTTP mixed-content CDN links.
"""

from pathlib import Path
import re

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "pulsedata-ops"
FRONTEND_JS_DIR = FRONTEND_DIR / "js"

TUNNEL_HOST = "quantflux-demo.trycloudflare.com"
TUNNEL_ORIGIN = f"https://{TUNNEL_HOST}"
TUNNEL_HEADERS = {
    "Host": TUNNEL_HOST,
    "Origin": TUNNEL_ORIGIN,
    "X-Forwarded-Proto": "https",
}


class TestTunnelPagesAndIframes:
    """Verify multi-page HTML navigation and SAMEORIGIN iframes behind an HTTPS tunnel."""

    @pytest.mark.parametrize(
        "path",
        [
            "/",
            "/piyasalar.html",
            "/akademi.html",
            "/iletisim.html",
            "/frames/bist-ozet.html",
            "/frames/ekonomik-takvim.html",
            "/frames/formul-rehberi.html",
            "/frames/konum-iletisim.html",
        ],
    )
    def test_frontend_pages_and_iframes_accessible_via_tunnel(self, client, path):
        res = client.get(path, headers=TUNNEL_HEADERS)
        assert res.status_code == 200, f"{path} failed under tunnel headers: {res.status_code}"
        assert "text/html" in res.headers.get("content-type", "").lower()
        assert res.headers.get("x-frame-options", "").upper() == "SAMEORIGIN"

    def test_piyasalar_uses_relative_iframe_paths(self, client):
        res = client.get("/piyasalar.html", headers=TUNNEL_HEADERS)
        assert res.status_code == 200
        body = res.text
        assert 'src="frames/bist-ozet.html"' in body
        assert 'data-frame-src="frames/ekonomik-takvim.html"' in body


class TestTunnelCorsAndApiEndpoints:
    """Verify GET, OPTIONS preflight, and POST quantitative routes over HTTPS tunnels."""

    def test_get_bist100_via_tunnel(self, client):
        res = client.get("/api/bist100", headers=TUNNEL_HEADERS)
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == TUNNEL_ORIGIN
        payload = res.json()
        assert "companies" in payload
        assert len(payload["companies"]) >= 100

    def test_get_copilot_status_via_tunnel(self, client):
        res = client.get("/api/copilot/status", headers=TUNNEL_HEADERS)
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == TUNNEL_ORIGIN
        payload = res.json()
        assert payload.get("status") == "online"
        assert "engine_mode" in payload
        assert "supported_tools" in payload
        # Ensure API key material is never exposed in status payload
        serialized = res.text.lower()
        assert "aiza" not in serialized
        assert "sk-" not in serialized

    @pytest.mark.parametrize(
        "origin",
        [
            "https://quantflux-demo.trycloudflare.com",
            "https://quantflux-sunum.lhr.life",
            "https://demo.localhost.run",
            "https://quantflux.ngrok-free.app",
        ],
    )
    def test_cors_preflight_options_domino_map_allowed_tunnel_domains(self, client, origin):
        host = origin.replace("https://", "")
        res = client.options(
            "/api/terminal/domino-map",
            headers={
                "Host": host,
                "Origin": origin,
                "X-Forwarded-Proto": "https",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == origin
        assert "POST" in res.headers.get("access-control-allow-methods", "").upper()

    def test_cors_rejects_untrusted_external_origin(self, client):
        evil_origin = "https://malicious-site.example.com"
        res = client.options(
            "/api/terminal/domino-map",
            headers={
                "Host": TUNNEL_HOST,
                "Origin": evil_origin,
                "X-Forwarded-Proto": "https",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert res.headers.get("access-control-allow-origin") != evil_origin

    def test_post_domino_map_via_tunnel(self, client):
        res = client.post(
            "/api/terminal/domino-map",
            headers=TUNNEL_HEADERS,
            json={
                "fx_shock_pct": 25.0,
                "interest_shock_bps": 250.0,
                "energy_shock_pct": 10.0,
                "demand_shock_pct": -5.0,
            },
        )
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == TUNNEL_ORIGIN
        data = res.json()
        assert data.get("universe_count") == 100
        assert "stocks" in data and len(data["stocks"]) == 100
        assert "summary" in data

    def test_post_boardroom_thyao_via_tunnel(self, client):
        res = client.post(
            "/api/terminal/boardroom/THYAO",
            headers=TUNNEL_HEADERS,
            json={"use_llm": False},
        )
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == TUNNEL_ORIGIN
        data = res.json()
        assert data.get("ticker") == "THYAO"
        assert "transcript" in data and len(data["transcript"]) == 5
        assert "consensus" in data
        assert "evalops" in data

    def test_post_time_machine_via_tunnel(self, client):
        res = client.post(
            "/api/terminal/time-machine",
            headers=TUNNEL_HEADERS,
            json={
                "allocations": [
                    {"ticker": "THYAO", "weight_pct": 60.0},
                    {"ticker": "KCHOL", "weight_pct": 40.0},
                ],
                "initial_capital": 100000.0,
                "lookback_days": 252,
                "rebalance": "none",
            },
        )
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == TUNNEL_ORIGIN
        data = res.json()
        assert data.get("benchmark") == "XU100"
        assert "timeline" in data and len(data["timeline"]) == 252
        assert "metrics" in data and "final_value" in data["metrics"]


class TestExternalExposureSecurity:
    """Verify secrets, database files, dotfiles, and backend source are strictly 404."""

    @pytest.mark.parametrize(
        "sensitive_path",
        [
            "/.env",
            "/backend/quantflux.db",
            "/quantflux.db",
            "/../.env",
            "/..%2f.env",
            "/backend/fastapi_app.py",
            "/.DS_Store",
            "/pulsedata-ops/.DS_Store",
            "/pulsedata-ops/../.env",
        ],
    )
    def test_sensitive_files_return_404(self, client, sensitive_path):
        res = client.get(sensitive_path, headers=TUNNEL_HEADERS)
        assert res.status_code == 404, (
            f"SECURITY VIOLATION: {sensitive_path} returned {res.status_code} instead of 404"
        )


class TestFrontendStaticTunnelAudit:
    """Static analysis ensuring zero hardcoded localhost URLs or HTTP mixed-content assets."""

    def test_no_hardcoded_localhost_or_127_api_urls_in_frontend_js(self):
        js_files = sorted(FRONTEND_JS_DIR.glob("*.js"))
        assert len(js_files) >= 11, f"Expected at least 11 JS files, found {len(js_files)}"

        forbidden_patterns = [
            re.compile(r"https?://127\.0\.0\.1", re.IGNORECASE),
            re.compile(r"https?://localhost", re.IGNORECASE),
            re.compile(r"wss?://127\.0\.0\.1", re.IGNORECASE),
            re.compile(r"wss?://localhost", re.IGNORECASE),
            re.compile(r"hostname\s*===?\s*['\"](127\.0\.0\.1|localhost)['\"]", re.IGNORECASE),
        ]

        violations = []
        for js_path in js_files:
            content = js_path.read_text(encoding="utf-8")
            for lineno, line in enumerate(content.splitlines(), start=1):
                for pat in forbidden_patterns:
                    if pat.search(line):
                        violations.append(f"{js_path.name}:{lineno}: {line.strip()}")

        assert not violations, (
            "Hardcoded local API/hostname references found in frontend JS:\n"
            + "\n".join(violations)
        )

    def test_no_mixed_content_or_localhost_urls_in_frontend_html(self):
        html_files = sorted(FRONTEND_DIR.glob("*.html")) + sorted((FRONTEND_DIR / "frames").glob("*.html"))
        assert len(html_files) >= 8

        http_url_re = re.compile(r"(?:src|href|value)\s*=\s*['\"](?:http://|ws://)", re.IGNORECASE)
        violations = []
        for html_path in html_files:
            content = html_path.read_text(encoding="utf-8")
            for lineno, line in enumerate(content.splitlines(), start=1):
                if http_url_re.search(line):
                    violations.append(f"{html_path.relative_to(FRONTEND_DIR)}:{lineno}: {line.strip()}")

        assert not violations, (
            "Insecure http:// or ws:// URLs (Mixed Content risk) found in HTML:\n"
            + "\n".join(violations)
        )
