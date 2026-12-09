#!/usr/bin/env bash
# =============================================================================
# QuantFlux v3.2 — Tek Komutluk Sunum & HTTPS Tünel Başlatıcısı
# Kullanım: ./start_sunum.sh
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

HOST="127.0.0.1"
PORT="8000"
PYTHON_BIN="$SCRIPT_DIR/.venv/bin/python"
STATUS_URL="http://${HOST}:${PORT}/api/copilot/status"
UVICORN_LOG="/tmp/quantflux_sunum_uvicorn.log"
TUNNEL_LOG="/tmp/quantflux_sunum_tunnel.log"

# Renk kodları
C_RESET='\033[0m'
C_BOLD='\033[1m'
C_CYAN='\033[1;36m'
C_GREEN='\033[1;32m'
C_YELLOW='\033[1;33m'
C_RED='\033[1;31m'
C_DIM='\033[2m'

UVICORN_PID=""
TUNNEL_PID=""
TUNNEL_FIFO=""
CLEANED_UP=0

cleanup() {
    if [[ "$CLEANED_UP" -eq 1 ]]; then
        return
    fi
    CLEANED_UP=1
    echo ""
    echo -e "${C_YELLOW}[QuantFlux] Kapatılıyor (Ctrl+C)...${C_RESET}"

    if [[ -n "$TUNNEL_PID" ]] && kill -0 "$TUNNEL_PID" 2>/dev/null; then
        kill "$TUNNEL_PID" 2>/dev/null || true
        wait "$TUNNEL_PID" 2>/dev/null || true
        echo -e "  ${C_GREEN}✓${C_RESET} HTTPS tüneli kapatıldı (PID: $TUNNEL_PID)"
    fi

    if [[ -n "$UVICORN_PID" ]] && kill -0 "$UVICORN_PID" 2>/dev/null; then
        kill "$UVICORN_PID" 2>/dev/null || true
        for _ in 1 2 3 4 5; do
            if ! kill -0 "$UVICORN_PID" 2>/dev/null; then
                break
            fi
            sleep 0.2
        done
        if kill -0 "$UVICORN_PID" 2>/dev/null; then
            kill -9 "$UVICORN_PID" 2>/dev/null || true
        fi
        wait "$UVICORN_PID" 2>/dev/null || true
        echo -e "  ${C_GREEN}✓${C_RESET} Uvicorn sunucusu kapatıldı (PID: $UVICORN_PID)"
    fi

    if [[ -n "$TUNNEL_FIFO" && -p "$TUNNEL_FIFO" ]]; then
        rm -f "$TUNNEL_FIFO"
    fi

    echo -e "${C_CYAN}[QuantFlux] Tüm süreçler temizce sonlandırıldı. İyi sunumlar!${C_RESET}"
}

trap cleanup INT TERM EXIT

echo -e "${C_CYAN}=================================================================${C_RESET}"
echo -e "${C_BOLD}  QuantFlux v3.2 — Güvenli HTTPS Sunum Tüneli Başlatıcısı${C_RESET}"
echo -e "${C_CYAN}=================================================================${C_RESET}"

if [[ ! -x "$PYTHON_BIN" ]]; then
    echo -e "${C_RED}[HATA] Sanal ortam bulunamadı: $PYTHON_BIN${C_RESET}"
    echo "Lütfen proje kök dizininde .venv kurulu olduğundan emin olun."
    exit 1
fi

# -----------------------------------------------------------------------------
# 1. Port 8000'deki eski Uvicorn / dinleyici sürecini temizce kapat
# -----------------------------------------------------------------------------
echo -e "${C_YELLOW}[1/4] Port ${PORT} kontrol ediliyor...${C_RESET}"
EXISTING_PIDS="$(lsof -tiTCP:${PORT} -sTCP:LISTEN 2>/dev/null || true)"
if [[ -n "$EXISTING_PIDS" ]]; then
    echo -e "  Eski dinleyici süreçler kapatılıyor (PID: ${EXISTING_PIDS//$'\n'/, })..."
    while IFS= read -r pid; do
        [[ -z "$pid" ]] && continue
        kill "$pid" 2>/dev/null || true
    done <<< "$EXISTING_PIDS"

    for _ in 1 2 3 4 5 6 7 8 9 10; do
        STILL_UP="$(lsof -tiTCP:${PORT} -sTCP:LISTEN 2>/dev/null || true)"
        [[ -z "$STILL_UP" ]] && break
        sleep 0.25
    done

    STILL_UP="$(lsof -tiTCP:${PORT} -sTCP:LISTEN 2>/dev/null || true)"
    if [[ -n "$STILL_UP" ]]; then
        while IFS= read -r pid; do
            [[ -z "$pid" ]] && continue
            kill -9 "$pid" 2>/dev/null || true
        done <<< "$STILL_UP"
        sleep 0.3
    fi
    echo -e "  ${C_GREEN}✓${C_RESET} Port ${PORT} temizlendi."
else
    echo -e "  ${C_GREEN}✓${C_RESET} Port ${PORT} boş."
fi

# -----------------------------------------------------------------------------
# 2. Uvicorn'u HTTPS reverse-proxy başlıklarıyla başlat
# -----------------------------------------------------------------------------
echo -e "${C_YELLOW}[2/4] FastAPI / Uvicorn başlatılıyor (--proxy-headers)...${C_RESET}"
: > "$UVICORN_LOG"
"$PYTHON_BIN" -m uvicorn backend.fastapi_app:app \
    --host "$HOST" \
    --port "$PORT" \
    --proxy-headers \
    --forwarded-allow-ips="*" \
    >"$UVICORN_LOG" 2>&1 &
UVICORN_PID=$!

# -----------------------------------------------------------------------------
# 3. /api/copilot/status 200 dönene kadar bekle ve Gemini LLM durumunu raporla
# -----------------------------------------------------------------------------
echo -e "${C_YELLOW}[3/4] Sunucu hazır olana kadar bekleniyor (${STATUS_URL})...${C_RESET}"
READY=0
STATUS_JSON=""
for _ in $(seq 1 60); do
    if ! kill -0 "$UVICORN_PID" 2>/dev/null; then
        echo -e "${C_RED}[HATA] Uvicorn beklenmedik şekilde sonlandı. Son loglar:${C_RESET}"
        tail -n 30 "$UVICORN_LOG" || true
        exit 1
    fi

    HTTP_BODY_AND_CODE="$(curl -sS --max-time 2 -w "\n%{http_code}" "$STATUS_URL" 2>/dev/null || true)"
    HTTP_CODE="$(printf '%s\n' "$HTTP_BODY_AND_CODE" | tail -n 1)"
    if [[ "$HTTP_CODE" == "200" ]]; then
        STATUS_JSON="$(printf '%s\n' "$HTTP_BODY_AND_CODE" | sed '$d')"
        READY=1
        break
    fi
    sleep 0.5
done

if [[ "$READY" -ne 1 ]]; then
    echo -e "${C_RED}[HATA] Sunucu 30 saniye içinde 200 yanıtı vermedi.${C_RESET}"
    tail -n 30 "$UVICORN_LOG" || true
    exit 1
fi

echo -e "  ${C_GREEN}✓${C_RESET} QuantFlux yerel sunucusu aktif: http://${HOST}:${PORT}"
"$PYTHON_BIN" - "$STATUS_JSON" <<'PYEOF'
import json, sys
try:
    data = json.loads(sys.argv[1])
except Exception:
    print("  • Copilot durumu: 200 OK (JSON ayrıştırılamadı)")
    sys.exit(0)

mode = data.get("engine_mode", "unknown")
model = data.get("active_model", "N/A")
llm_ok = data.get("llm_configured", False)
coverage = data.get("bist100_coverage", 100)
tools_cnt = len(data.get("supported_tools") or [])

if mode == "llm_gemini":
    label = f"AKTİF — Gemini LLM ({model})"
elif mode == "llm_openai":
    label = f"AKTİF — OpenAI LLM ({model})"
else:
    label = f"Deterministik Kantitatif Motor ({model})"

print(f"  • AI Copilot / LLM Durumu : {label}")
print(f"  • LLM Yapılandırması      : {'Hazır (anahtar gizli)' if llm_ok else 'Çevrimdışı / Deterministik'}")
print(f"  • BIST Kapsamı & Araçlar  : BIST-{coverage} · {tools_cnt} Agentic Araç")
PYEOF

# -----------------------------------------------------------------------------
# 4. HTTPS Tünelini Başlat (Önce cloudflared, yoksa localhost.run SSH yedeği)
# -----------------------------------------------------------------------------
TUNNEL_FIFO="$(mktemp -u /tmp/quantflux_tunnel_fifo.XXXXXX)"
mkfifo "$TUNNEL_FIFO"
: > "$TUNNEL_LOG"

if command -v cloudflared >/dev/null 2>&1; then
    TUNNEL_TOOL="cloudflared"
    echo -e "${C_YELLOW}[4/4] Cloudflare Quick Tunnel (cloudflared) başlatılıyor...${C_RESET}"
    cloudflared tunnel --url "http://${HOST}:${PORT}" >"$TUNNEL_FIFO" 2>&1 &
    TUNNEL_PID=$!
else
    TUNNEL_TOOL="localhost.run"
    echo -e "${C_YELLOW}[4/4] 'cloudflared' kurulu değil — kurulumsuz HTTPS yedeği (localhost.run) başlatılıyor...${C_RESET}"
    if command -v brew >/dev/null 2>&1; then
        echo -e "  ${C_DIM}(İsteğe bağlı: Cloudflare tüneli için 'brew install cloudflared' çalıştırabilirsiniz.)${C_RESET}"
    fi
    ssh -T \
        -o StrictHostKeyChecking=no \
        -o UserKnownHostsFile=/dev/null \
        -o ExitOnForwardFailure=yes \
        -o ServerAliveInterval=30 \
        -R "80:${HOST}:${PORT}" \
        nokey@localhost.run </dev/null >"$TUNNEL_FIFO" 2>&1 &
    TUNNEL_PID=$!
fi

URL_PRINTED=0
while IFS= read -r line; do
    printf '%s\n' "$line" >> "$TUNNEL_LOG"

    # Tünel çıktısından public HTTPS adresini yakala ve belirgin kutu içinde göster
    if [[ "$URL_PRINTED" -eq 0 ]]; then
        PUBLIC_URL=""
        if [[ "$TUNNEL_TOOL" == "cloudflared" ]]; then
            if [[ "$line" =~ (https://[a-zA-Z0-9-]+\.trycloudflare\.com) ]]; then
                if [[ "${BASH_REMATCH[1]}" != "https://api.trycloudflare.com" ]]; then
                    PUBLIC_URL="${BASH_REMATCH[1]}"
                fi
            fi
        else
            if [[ "$line" =~ (https://[a-zA-Z0-9-]+\.lhr\.life) ]]; then
                PUBLIC_URL="${BASH_REMATCH[1]}"
            fi
        fi

        if [[ -n "$PUBLIC_URL" ]]; then
            URL_PRINTED=1
            echo ""
            echo -e "${C_GREEN}╔═══════════════════════════════════════════════════════════════╗${C_RESET}"
            echo -e "${C_GREEN}║  CANLI SUNUM ADRESİ (WhatsApp / Sunum Bilgisayarı İçin)       ║${C_RESET}"
            echo -e "${C_GREEN}╠═══════════════════════════════════════════════════════════════╣${C_RESET}"
            echo -e "${C_GREEN}║${C_RESET}  ${C_BOLD}${C_CYAN}${PUBLIC_URL}${C_RESET}"
            echo -e "${C_GREEN}╠═══════════════════════════════════════════════════════════════╣${C_RESET}"
            echo -e "${C_GREEN}║${C_RESET}  Sağlayıcı : ${TUNNEL_TOOL}   |   Kapatmak için: Ctrl + C"
            echo -e "${C_GREEN}╚═══════════════════════════════════════════════════════════════╝${C_RESET}"
            echo ""
        fi
    fi

    # Bilgi satırlarını kompakt göster (QR/ASCII gürültüsü hariç temel satırlar)
    if [[ "$TUNNEL_TOOL" == "cloudflared" ]]; then
        if [[ "$line" == *"trycloudflare.com"* || "$line" == *"ERR"* || "$line" == *"Error"* || "$line" == *"error"* || "$line" == *"Registered tunnel"* ]]; then
            echo -e "${C_DIM}[${TUNNEL_TOOL}] ${line}${C_RESET}"
        fi
    else
        if [[ "$line" == *"https://"* || "$line" == *"tunneled"* || "$line" == *"Permission"* || "$line" == *"error"* || "$line" == *"Error"* || "$line" == *"Connection"* || "$line" == *"Could not resolve"* ]]; then
            echo -e "${C_DIM}[${TUNNEL_TOOL}] ${line}${C_RESET}"
        fi
    fi
done < "$TUNNEL_FIFO"

if [[ "$URL_PRINTED" -eq 0 ]]; then
    echo -e "${C_RED}[HATA] HTTPS tüneli (${TUNNEL_TOOL}) public adres almadan sonlandı. Son loglar:${C_RESET}"
    tail -n 15 "$TUNNEL_LOG" || true
    if [[ "$TUNNEL_TOOL" == "localhost.run" ]] && command -v brew >/dev/null 2>&1; then
        echo -e "${C_YELLOW}Öneri: Daha kararlı Cloudflare tüneli için 'brew install cloudflared' kurabilirsiniz.${C_RESET}"
    fi
    exit 1
fi
