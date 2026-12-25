# QuantFlux v3.2 — BIST-100 Quantitative Financial Terminal & AI Decision Support

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?style=flat-square&logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-quantflux.db-003B57?style=flat-square&logo=sqlite&logoColor=white)
![AI](https://img.shields.io/badge/AI-Gemini%20%2B%20EvalOps-4285F4?style=flat-square&logo=google&logoColor=white)
![Tests](https://img.shields.io/badge/Pytest-176%20Passed-2EA44F?style=flat-square&logo=pytest&logoColor=white)

**QuantFlux**, Borsa İstanbul (**BIST-100**) verilerini canlı işleyen; ekonometrik risk modelleme, sektörel kriz bulaşma simülasyonu, çoklu-ajan yapay zekâ kurulu, tarihsel portföy backtest motoru ve **EvalOps** sayısal doğrulama katmanını tek arayüzde birleştiren tam yığın (full-stack) bir finansal analiz ve karar destek terminalidir.

---

## Temel Özellikler ve İmza Modüller

### 1. BIST-100 Kriz Domino Haritası (Makro Şok & Bulaşma Motoru)
- 100 BIST şirketini ağırlıklı **Squarified Treemap** ısı haritası üzerinde canlı görüntüler.
- **4 Makro Şok Kaldıracı:** USD/TRY Kur Şoku, Politika Faizi (bps), Enerji Maliyeti ve İç Talep değişimleriyle 5 hazır kriz senaryosu (Stagflasyon, Kur Şoku vb.) çalıştırır.
- **2 Dalgalı Etki Modeli:** 1. Dalga doğrudan sektör/şirket duyarlılığını gerçek bilanço kaldıraç ve likidite oranlarıyla kalibre eder; 2. Dalga sektörler arası bulaşma matrisiyle (ör. Bankacılık → Holding / Sanayi) ikincil domino etkisini hesaplar.

### 2. 3 Ajanlı Yatırım Kurulu (Multi-Agent Boardroom) & EvalOps
- Tekil bir sohbet botu yerine **Değer & Büyüme Analisti (Boğa)**, **Risk & Stres Direktörü (Ayı)** ve **Baş Stratejist & EvalOps Hakemi** rollerinde üç uzman yapay zekâ ajanı 5 turluk canlı tartışma yürütür.
- Canlı konsensüs ibresi, özel gündem/şok enjeksiyonu ve Markdown (`.md`) kurul tutanağı dışa aktarımı sunar.
- **EvalOps Doğrulama Katmanı:** Yapay zekâ çıktılarındaki tüm sayısal ifadeleri veritabanındaki gerçek finansal metriklerle çapraz kontrol ederek halüsinasyonları engeller ve güvenilirlik skoru üretir.

### 3. BIST Zaman Makinesi (Portföy Backtest & Yarış Motoru)
- 1 ila 5 BIST hissesiyle özel ağırlıklı portföy (veya 4 hazır sepet) kurarak 6 ay, 1 yıl ve 2 yıllık dönemlerde **BIST-100 (`XU100`)** endeksine karşı gerçek tarihsel fiyatlarla yarıştırır.
- **Al & Tut** veya **Aylık Dengeleme (Monthly Rebalance)** stratejileri, gerçek KAP bilanço açıklama olay işaretçileri, `-%15` Max Drawdown risk alarmı ve kurumsal karne (**CAGR, Sharpe, Sortino, MaxDD, Beta, Win Rate**) üretir.

### 4. Agentic AI Copilot v2.0 (Arayüz Kontrollü Asistan)
- BIST-100 tarama, çoklu şirket kıyaslama ve özel stres senaryolarını doğal dille yanıtlar.
- **UI Aksiyon Tetikleme:** Stres testi sorularında yalnızca metin yanıtı üretmez; kullanıcının tek tıkıyla stres simülatörü sürgülerini canlı olarak uygulayabilir.
- Canlı Gemini API erişimi olmadığında veya offline ortamda **deterministik yedek motorla** kesintisiz çalışmaya devam eder.

### 5. Kapsamlı Bilanço, Risk ve 4 Sayfalık Portal Mimarisi
- **Terminal (`index.html`):** Kârlılık & What-If şok simülatörü, Piotroski F-Score, Altman Z''-Score, CAPM Event Study (CAR) ve Student's t %99 VaR / CVaR risk analizleri, `⌘K` Komut Paleti, Dark / Light / Sepia tema desteği.
- **Piyasalar (`piyasalar.html`):** 100 şirketlik canlı BIST tarayıcı, 24 ön yüklü popüler BIST-30 hissesi + anlık Yahoo Finance senkronizasyonu, sektörel risk ve çarpan matrisi.
- **Medya & Akademi (`akademi.html`):** Finansal metrik ve ekonometrik formül rehberi.
- **Analiz Talebi & İletişim (`iletisim.html`):** İletişim ve özel analiz talep arayüzü.

---

## Sistem Mimarisi

```text
┌──────────────────────────────────────────────────────────────────────┐
│                   Frontend (pulsedata-ops/)                          │
│  index.html · piyasalar.html · akademi.html · iletisim.html          │
│  Vanilla JS (Modüler) · Chart.js · ⌘K Komut Paleti · 3 Tema          │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ REST API (/api/*)
┌───────────────────────────────▼──────────────────────────────────────┐
│                   Backend (FastAPI + Uvicorn)                        │
│  • terminal.py (Overview, Risk, Domino Map, Boardroom, Time Machine) │
│  • copilot/    (Gemini LLM + Deterministic Fallback + EvalOps Audit) │
│  • pipeline.py (Canlı BIST / Yahoo Finance Veri Senkronizasyonu)     │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ SQLAlchemy ORM
┌───────────────────────────────▼──────────────────────────────────────┐
│                   Veri Katmanı (SQLite)                              │
│  quantflux.db (24 Hazır BIST-30 Bilançosu + BIST-100 Fiyat Serileri) │
└──────────────────────────────────────────────────────────────────────┘
```

---

## Kurulum ve Çalıştırma

### 1. Ortamı Hazırlama
```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Ortam Değişkenleri (Opsiyonel — Canlı Gemini AI İçin)
```bash
cp .env.example .env
```
`.env` dosyası içine kendi `GEMINI_API_KEY` değerinizi girin. *(Anahtar girilmezse sistem yerleşik deterministik analiz motoruyla eksiksiz çalışır.)*

### 3. Sunucuyu Başlatma
```bash
uvicorn backend.fastapi_app:app --host 127.0.0.1 --port 8000
```
Tarayıcıdan **`http://127.0.0.1:8000`** adresine gidin.

*(Opsiyonel: Uzak cihazdan geçici HTTPS erişimi ile sunum yapmak için `./start_sunum.sh` scripti `cloudflared` veya `localhost.run` üzerinden otomatik tünel başlatır.)*

### 4. Otomatik Test Paketi
```bash
pytest -v
```
Kapsam: Backend finansal hesaplamalar, Kriz Domino motoru, 3 Ajanlı Yatırım Kurulu, Zaman Makinesi backtest motoru, AI Copilot/EvalOps doğrulaması ve HTTPS tünel uyumluluk testleri (**176 passed**).

---

## Ekran Görüntüleri

*(Proje arayüzünden alınan ekran görüntüleri `docs/screenshots/` klasörüne veya tanıtım videosunun son bölümüne eklenmiştir.)*

| Modül | Açıklama |
| :--- | :--- |
| **Kriz Domino Haritası** | 100 BIST şirketi üzerinde 2 dalgalı makro şok simülasyonu |
| **Şirket Genel Bakış** | Gerçek bilanço KPI'ları, trend projeksiyonları ve What-If sürgüleri |
| **Yatırım Kurulu (AI)** | 3 uzman ajan tartışması, konsensüs ibresi ve EvalOps doğrulama mührü |
| **BIST Zaman Makinesi** | Seçili portföyün BIST-100 endeksine karşı tarihsel getiri yarışı |

---

## Yol Haritası (v4.0)
- **Heterojen Çoklu-LLM Konseyi:** Yatırım Kurulu'nda 3 farklı model ailesinin (DeepSeek Risk, GPT Değerleme, Gemini EvalOps Hakemi) çapraz tartışması ve model yanlılığı kıyaslaması.
- **Kalıcı İzleme Listesi & Yan Yana Hisse Kıyaslama:** Kişiselleştirilmiş Watchlist ve radar grafikli Head-to-Head kıyas paneli.
- **Konteyner & Bulut Dağıtımı:** Docker ile tek tıkla bulut ortamına (Hugging Face Spaces / Render) kurulum.

---

## Geliştirici

**Bera Nur Yolcu** — Akdeniz Üniversitesi, Yönetim Bilişim Sistemleri
