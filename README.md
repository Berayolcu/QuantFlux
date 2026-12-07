# ⚡ QuantFlux — Algorithmic Risk Engine & Quantitative BIST Terminal (v3.2)

QuantFlux, Borsa İstanbul (BIST) şirketlerinin **Point-in-Time UFRS bilanço verilerini**, **Yahoo Finance (`yfinance`) gerçek günlük fiyat serilerini** ve **statsmodels ekonometrik motorlarını** tek bir FastAPI mimarisinde birleştiren tam yığın (full-stack) bir **Kantitatif Araştırma ve Risk Yönetim Terminali**dir.

> **Akademik Değerlendirme ve Teknoloji Kullanımı Hakkında Bilgilendirme (Web Programlama Vize Projesi)**
>
> Bu proje, Web Programlama dersi vize sınavı kapsamında hazırlanmıştır. Dersin öğretim elemanının **onayı ve izni doğrultusunda**, ödevin temelini oluşturan saf **HTML5, CSS3 ve JavaScript** yapısına ek olarak **Python (`backend/`)** ve **TypeScript / React şablonları (`docs/react_templates/`)** tamamlayıcı modüller olarak projede yer almaktadır.
>
> - **Zorunlu Web Programlama Gereksinimleri (`pulsedata-ops/`):** Anasayfa dahil 4 bağlantılı HTML sayfası (`index.html`, `piyasalar.html`, `akademi.html`, `iletisim.html`), tutarlı menü ve tema sistemi (Dark/Light/Sepia), yerel resim (`<img>`), video (`<video>`), ses (`<audio>`), sıralanabilir/birleştirilmiş tablolar (`<table>`), gömülü çerçeveler (`<iframe>`) ve etkileşimli HTML5 form (`<form>`).
> - **Bağımsız Çalışma Garantisi:** Web arayüzü (`pulsedata-ops/index.html`) istenirse sunucusuz doğrudan tarayıcıda açılabilir veya tekil FastAPI sunucusu üzerinden (`http://localhost:8000/`) canlı ekonometrik backend ile birlikte çalıştırılabilir.

---

## 🏛️ Mimari ve Aktif Modüller

1. **Tekilleştirilmiş FastAPI Sunucusu (`backend/fastapi_app.py`):**
   - Tüm API uç noktalarını tek bir FastAPI uygulamasında toplar.
   - Yalnızca `pulsedata-ops/` klasörünü güvenli `StaticFiles` olarak dışarı açar (`quantflux.db`, `backend/*.py` ve kök dizin dosyaları dışarıya kapalıdır).
   - Dinamik UTC `/health` kontrolü ve güvenli CORS politikası (`ALLOWED_ORIGINS`) içerir.

2. **Gerçek Pazar Verisi Boru Hattı (`backend/pipeline.py` & `yfinance`):**
   - `yfinance` üzerinden BIST hisselerinin (`THYAO.IS`, `KCHOL.IS`, `AGHOL.IS`, `BERA.IS`, `PGSUS.IS`) ve benchmark `XU100.IS` endeksinin 2 yıllık günlük OHLCV verilerini çekerek SQLite `price_bars` tablosuna kaydeder (`POST /api/pipeline/sync-bist100`).

3. **Point-in-Time Bilanço, Rasyo ve Skorlama Motorları (`backend/ratios.py`, `backend/scoring.py`, `backend/parser.py`):**
   - CSV/XLS bilanço yükleme (`POST /api/financials/upload-csv`, 5 MB boyut sınırı, Türkçe sayı/tarih normalizasyonu ve SQLAlchemy ORM kaydı).
   - Ara dönem gelir tablosu kalemleri için otomatik yıllıklandırma (örn. `2026/06` için 2x çarpan), zarar eden şirketlerde `F/K = N/A` (`None`).
   - **Piotroski F-Score** (FAVÖK nakit akışı proxy şeffaflığı, hisse adedi eksikliğinde `crit_7 = unavailable` ve dinamik `max_score`) ve **Altman Z''-Score** (Gelişmekte Olan Piyasalar kalibrasyonu).

4. **Ekonometrik Motorlar (`statsmodels`):**
   - **Event Study CAPM OLS (`backend/event_study.py`):** SQLite `price_bars` ve `XU100` günlük getirileri üzerinde `[-120, -21]` pencerede gerçek `statsmodels.api.OLS` ($R_i = \alpha + \beta R_m$) kalibrasyonu ve yapılandırılabilir `[-t, +t]` olay penceresinde `AR`, `CAR`, `t-stat`, `p-value`.
   - **Çok Faktörlü Regresyon & VIF (`backend/multifactor.py`):** `statsmodels.api.OLS` (Newey-West HAC / White HC1 / OLS) ve `variance_inflation_factor` ile iteratif `VIF > eşik` elemesi.
   - **Deterministik Zaman Serisi Tahmini (`backend/forecasting.py`):** `ARIMA`, `ExponentialSmoothing` (Holt-Winters Damped Trend / Holt Trend), `adfuller` durağanlık testi ve analitik güven konisi (`GET /api/terminal/timeseries/{ticker}`).

5. **Tekil What-If Stres Testi Motoru (`backend/stress_test.py`):**
   - `GET /api/terminal/stress-test/{ticker}` ve `POST /api/stress-test` uç noktaları aynı kanonik aktarım modelini kullanır; döviz kuru, girdi maliyeti, faiz (bps) ve talep daralması şoklarının kâr/likidite etkisini ve Waterfall köprüsünü üretir.

6. **Grounded AI Copilot (`backend/routers/copilot.py`):**
   - `POST /api/copilot/chat` uç noktası aktif hissenin doğrulanmış metriklerini (F/K, ROE, Piotroski, Altman Z'', Event Study CAR, Stres Testi ve 30G tahmin) JSON bağlamı olarak toplar.
   - Ortam değişkeninde `GEMINI_API_KEY` veya `OPENAI_API_KEY` tanımlıysa anti-halüsinasyon guardrail prompt ile LLM yanıtı üretir; anahtar yoksa aynı doğrulanmış verilerle deterministik analist yanıtı döner.

---

## 📁 Proje Klasör Yapısı

```text
.
├── backend/
│   ├── fastapi_app.py          # Tekil FastAPI uygulaması ve güvenli StaticFiles mount
│   ├── database.py             # SQLAlchemy Engine, SessionLocal ve init_db()
│   ├── models.py               # FinancialStatement, PriceBar, ModelConfig ORM modelleri
│   ├── company_data.py         # Paylaşılan BIST şirket varsayılanları ve bilanço erişimi
│   ├── parser.py               # KAP/CSV/XLS ayrıştırıcı ve Türkçe sayı dönüştürücü
│   ├── ratios.py               # Yıllıklandırılmış rasyo ve değerleme çarpanları motoru
│   ├── scoring.py              # Piotroski F-Score & Altman Z''-Score motoru
│   ├── stress_test.py          # Kanonik What-If makro stres testi motoru
│   ├── pipeline.py             # yfinance BIST günlük OHLCV senkronizasyon motoru
│   ├── event_study.py          # Gerçek CAPM OLS Event Study motoru (statsmodels)
│   ├── multifactor.py          # Gerçek çok faktörlü OLS + VIF regresyon motoru
│   ├── forecasting.py          # Deterministik ARIMA / Exponential Smoothing & ADF motoru
│   ├── clustering.py           # RobustScaler + K-Means (k=4) sektör kümeleme
│   ├── model_config.py         # SQLAlchemy tabanlı hiperparametre kalıcılığı
│   └── routers/
│       ├── financials.py       # /api/financials/* (CSV yükleme, PIT sorgular)
│       ├── pipeline.py         # /api/pipeline/* (yfinance sync, durum, loglar)
│       ├── terminal.py         # /api/terminal/* ve /api/model-configs/*
│       └── copilot.py          # /api/copilot/chat (Grounded AI Copilot)
├── pulsedata-ops/              # Ana web arayüzü (HTML5 / CSS3 / Vanilla JS / Chart.js / Plotly)
│   ├── index.html              # Terminal anasayfası
│   ├── piyasalar.html          # BIST karşılaştırma tabloları ve iframe modülü
│   ├── akademi.html            # Medya, video/ses bültenleri ve formül rehberi
│   ├── iletisim.html           # Analiz talebi HTML5 formu
│   ├── css/style.css           # Tema ve responsive stiller
│   └── js/                     # app.js, charts.js, data.js, i18n.js
├── docs/react_templates/       # Arşivlenmiş referans TypeScript/React bileşen şablonları
├── tests/                      # Otomatik pytest birim & entegrasyon test paketi
├── requirements.txt            # Birleştirilmiş Python bağımlılıkları
└── README.md
```

---

## 🚀 Kurulum ve Çalıştırma

### 1. Sanal Ortam ve Bağımlılıklar
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. (Opsiyonel) AI Copilot API Anahtarı
Gerçek LLM analisti yanıtları için aşağıdaki değişkenlerden birini tanımlayabilirsiniz (tanımlanmazsa Copilot aynı doğrulanmış verilerle deterministik analist modunda çalışır):
```bash
export GEMINI_API_KEY="your-gemini-api-key"
# veya
export OPENAI_API_KEY="your-openai-api-key"
```

### 3. FastAPI Sunucusunu Başlatın
```bash
uvicorn backend.fastapi_app:app --reload --port 8000
```

### 4. Uygulamaya ve API Dokümantasyonuna Erişin
- **Web Terminali:** `http://localhost:8000/`
- **Swagger / OpenAPI:** `http://localhost:8000/docs`
- **Sağlık Kontrolü:** `http://localhost:8000/health`
- **Gerçek BIST Fiyat Senkronizasyonu:** `POST http://localhost:8000/api/pipeline/sync-bist100`

---

## 🧪 Otomatik Test Paketi (`pytest`)

CSV ayrıştırıcı, rasyo/yıllıklandırma, Piotroski & Altman Z'', stres testi tutarlılığı, güvenlik sınırları, ekonometrik uç noktalar ve Grounded AI Copilot testlerini çalıştırmak için:

```bash
pytest -v
```
