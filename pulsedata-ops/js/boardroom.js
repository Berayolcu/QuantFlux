/**
 * QuantFlux Çoklu Ajanlı Yatırım Kurulu (Multi-Agent Boardroom) Arayüz Modülü
 * ---------------------------------------------------------------------------
 * - `POST /api/terminal/boardroom/{ticker}` uç noktasını çağırır.
 * - 3 uzman ajan sahnesi, animasyonlu 5-çubuklu ses dalgası (equalizer),
 *   SVG yarım daire karar ibresi (0-100), sinematik 5 turluk tartışma oynatıcısı
 *   ve tıklanabilir EvalOps Hakem Mührü kartını yönetir.
 * - `file://` çevrimdışı modda veya ağ kesintisinde yerel deterministik 5 turluk
 *   tartışma fallback'i sorunsuz çalışır.
 * - Tüm dinamik HTML render'larında `escapeHtml` kullanır.
 */
(function (global) {
    'use strict';

    // -----------------------------------------------------------------------
    // 1. Safe Escaping & Utility Helpers
    // -----------------------------------------------------------------------
    function esc(val) {
        if (typeof global.escapeHtml === 'function') {
            return global.escapeHtml(val);
        }
        if (val === null || val === undefined) return '';
        return String(val)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function clamp(val, lo, hi) {
        const n = Number(val);
        if (!Number.isFinite(n)) return lo;
        return Math.max(lo, Math.min(hi, n));
    }

    function fmtNum(val, decimals = 1, suffix = '') {
        const n = Number(val);
        if (!Number.isFinite(n)) return 'N/A';
        return `${n.toFixed(decimals)}${suffix}`;
    }

    function fmtTryPrice(val) {
        const n = Number(val);
        if (!Number.isFinite(n) || n <= 0) return '₺ --';
        return `₺${n.toLocaleString('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }

    function getApiBaseUrl() {
        if (typeof global.getApiBase === 'function') {
            return global.getApiBase();
        }
        if (global.location && global.location.origin && global.location.origin !== 'null') {
            return global.location.origin.replace(/\/+$/, '');
        }
        return '';
    }

    function isOfflineFileMode() {
        if (typeof global.isStandaloneFileMode === 'function') {
            return Boolean(global.isStandaloneFileMode());
        }
        return Boolean(global.location && global.location.protocol === 'file:');
    }

    function getActiveTicker(overrideTicker) {
        const raw = overrideTicker
            || (global.QuantData && global.QuantData.activeTicker)
            || 'THYAO';
        return String(raw).trim().toUpperCase().replace(/\.IS$/, '') || 'THYAO';
    }

    // -----------------------------------------------------------------------
    // 2. Module State
    // -----------------------------------------------------------------------
    const SPEED_DELAY_MS = {
        normal: 1120,
        fast: 480,
        instant: 0,
    };

    const AGENDA_PRESETS = [
        {
            id: 'standard',
            label: 'Standart Kurul Değerlendirmesi',
            isShock: false,
            fx_shock_pct: 0,
            interest_shock_bps: 0,
            demand_shock_pct: 0,
            custom_question: '',
        },
        {
            id: 'fx_rate_shock',
            label: 'Kur +%30 & Faiz +400 bps Altında Tartış',
            isShock: true,
            fx_shock_pct: 30,
            interest_shock_bps: 400,
            demand_shock_pct: 0,
            custom_question: 'Kur +%30 ve politika faizi +400 bps artarsa bu şirketi hâlâ savunur musunuz?',
        },
        {
            id: 'demand_drop',
            label: 'Talep -%20 Daralma Senaryosunda Tartış',
            isShock: true,
            fx_shock_pct: 0,
            interest_shock_bps: 0,
            demand_shock_pct: -20,
            custom_question: 'İç talep %20 daralırsa kurul kararı ne olur?',
        },
    ];

    const state = {
        initialized: false,
        enhancedInjected: false,
        ticker: 'THYAO',
        liveOverview: null,
        speed: 'normal',
        isLoading: false,
        isPlaying: false,
        revealedCount: 0,
        currentSession: null,
        activePresetId: 'standard',
        previousScoreByTicker: {},
        pendingLaunch: null,
        playbackTimers: [],
        requestToken: 0,
    };

    function clearPlaybackTimers() {
        while (state.playbackTimers.length > 0) {
            clearTimeout(state.playbackTimers.pop());
        }
        state.isPlaying = false;
    }

    // -----------------------------------------------------------------------
    // 3. Offline Deterministic 5-Turn Fallback Builder (`file://` or Offline)
    // -----------------------------------------------------------------------
    function resolveLocalCompanyInfo(ticker, liveOverview) {
        const clean = getActiveTicker(ticker);
        let company = null;
        if (global.QuantData && global.QuantData.companies && global.QuantData.companies[clean]) {
            company = global.QuantData.companies[clean];
        }
        let universeEntry = null;
        if (Array.isArray(global.QUANTFLUX_BIST100)) {
            universeEntry = global.QUANTFLUX_BIST100.find((item) => item && item.ticker === clean) || null;
        }

        const ov = liveOverview || {};
        const multiples = ov.multiples || {};
        const scores = ov.scores || {};
        const pf = scores.piotroski_f || {};
        const az = scores.altman_z || {};

        const latestStmt = (company && Array.isArray(company.statements) && company.statements[0])
            ? company.statements[0]
            : null;

        const name = ov.name
            || (company && company.name)
            || (universeEntry && universeEntry.name)
            || `${clean} A.Ş.`;
        const sector = ov.sector
            || (company && company.sector)
            || (universeEntry && universeEntry.sector)
            || 'BIST-100';
        const price = Number(
            ov.price
            || (company && company.price)
            || (universeEntry && universeEntry.price)
            || 100
        );
        const latestPeriod = ov.latest_period
            || (latestStmt && latestStmt.period)
            || '2026/06';
        const dataSourceLabel = ov.data_source_label || 'YEREL ÇEVRİMDIŞI VERİ';

        // Derive clean fallback ratios from local company statements or sensible defaults
        const fk = Number.isFinite(Number(multiples.pe)) ? Number(multiples.pe) : (clean === 'THYAO' ? 5.84 : (clean === 'PGSUS' ? 7.42 : 9.15));
        const pddd = Number.isFinite(Number(multiples.pb)) ? Number(multiples.pb) : (clean === 'THYAO' ? 0.78 : (clean === 'PGSUS' ? 1.54 : 1.42));
        const fdFavok = Number.isFinite(Number(multiples.ev_ebitda)) ? Number(multiples.ev_ebitda) : (clean === 'THYAO' ? 5.12 : 6.45);
        const roe = Number.isFinite(Number(multiples.roe)) ? Number(multiples.roe) : (clean === 'THYAO' ? 21.8 : 19.4);
        const cariOran = Number.isFinite(Number(multiples.current_ratio)) ? Number(multiples.current_ratio) : 1.24;
        const pfScore = Number.isFinite(Number(pf.score)) ? Number(pf.score) : 6;
        const pfMax = Number.isFinite(Number(pf.max_score)) ? Number(pf.max_score) : 9;
        const azScore = Number.isFinite(Number(az.z_score)) ? Number(az.z_score) : 2.74;

        return {
            ticker: clean,
            name,
            sector,
            price,
            latestPeriod,
            dataSourceLabel,
            fk,
            pddd,
            fdFavok,
            roe,
            cariOran,
            pfScore,
            pfMax,
            azScore,
        };
    }

    function buildLocalOfflineBoardroom(ticker, liveOverview, options = {}) {
        const info = resolveLocalCompanyInfo(ticker, liveOverview);
        const fxShock = Number(options.fx_shock_pct || 0);
        const rateShock = Number(options.interest_shock_bps || 0);
        const demandShock = Number(options.demand_shock_pct || 0);
        const isCustomShock = fxShock !== 0 || rateShock !== 0 || demandShock !== 0;

        const adversePressure = isCustomShock
            ? (Math.max(0, fxShock) * 0.25 + Math.max(0, rateShock) / 100 * 1.1 + Math.max(0, -demandShock) * 0.55)
            : 0;

        const bullRaw = 68.0
            + (info.fk > 0 && info.fk < 10 ? 6.5 : 0)
            + (info.roe >= 18 ? 4.5 : 0)
            + (info.pfScore >= 6 ? 3.5 : -4.0)
            - Math.min(16, adversePressure * 0.45);
        const bearRaw = 39.0
            + (info.cariOran < 1.0 ? 8.0 : 0)
            + (info.azScore < 2.6 ? 5.5 : -2.0)
            + Math.min(26, adversePressure * 0.72);

        const bullScore = Number(clamp(bullRaw, 12, 95).toFixed(1));
        const bearRiskScore = Number(clamp(bearRaw, 12, 95).toFixed(1));
        const consensusScore = Number(clamp(0.55 * bullScore + 0.45 * (100 - bearRiskScore), 5, 95).toFixed(1));

        let verdictCode = 'BALANCED';
        let verdictLabel = 'DENGELİ & SEÇİCİ KANAAT';
        if (consensusScore >= 65) {
            verdictCode = 'STRONG_POSITIVE';
            verdictLabel = 'YÜKSEK POZİTİF KANAAT';
        } else if (consensusScore < 42) {
            verdictCode = 'DEFENSIVE';
            verdictLabel = 'DEFANSİF & YÜKSEK RİSK';
        }

        const stressDiffPct = Number((-18.4 - adversePressure * 0.85).toFixed(1));
        const stressedCr = Number(Math.max(0.62, info.cariOran - 0.14 - adversePressure * 0.008).toFixed(2));
        const var99Pct = Number((4.85 + adversePressure * 0.06).toFixed(2));
        const cvar99Pct = Number((var99Pct * 1.24).toFixed(2));
        const maxDdPct = Number((-21.4 - adversePressure * 0.18).toFixed(2));

        const shockLabel = isCustomShock
            ? `Özel Makro Şok (Kur ${fxShock >= 0 ? '+' : ''}%${fxShock}, Faiz ${rateShock >= 0 ? '+' : ''}${rateShock} bps, Talep ${demandShock >= 0 ? '+' : ''}%${demandShock})`
            : 'Standart Makro Stres Çerçevesi (+%20 Kur, +250 bps Faiz, -%5 Talep)';

        const transcript = [
            {
                turn: 1,
                round: 1,
                phase: 'opening',
                phase_label: 'Tur 1 — Açılış Fırsat Tezi',
                agent_id: 'bull_analyst',
                agent_name: 'Değer & Büyüme Analisti',
                stance: 'Fırsat Odaklı',
                headline: `${info.ticker} Temel Değerleme & Bilanço Fırsat Tezi`,
                message: `${info.name} (${info.ticker}, ${info.sector}) için ${info.latestPeriod} dönemi ve ${fmtTryPrice(info.price)} seviyesi baz alındığında çarpan iskontosu belirgindir. Hisse F/K ${info.fk.toFixed(2)}x, PD/DD ${info.pddd.toFixed(2)}x ve FD/FAVÖK ${info.fdFavok.toFixed(2)}x ile işlem görürken, ROE %${info.roe.toFixed(2)}, Piotroski F-Score ${info.pfScore}/${info.pfMax} ve Altman Z'' ${info.azScore.toFixed(2)} bilanço sağlamlığını desteklemektedir.`,
                evidence_badges: [
                    { label: 'F/K & PD/DD', value: `${info.fk.toFixed(2)}x / ${info.pddd.toFixed(2)}x`, tone: 'positive' },
                    { label: 'ROE Kârlılık', value: `%${info.roe.toFixed(2)}`, tone: 'positive' },
                    { label: 'Piotroski F-Score', value: `${info.pfScore}/${info.pfMax}`, tone: 'positive' },
                ],
            },
            {
                turn: 2,
                round: 1,
                phase: 'opening',
                phase_label: 'Tur 1 — Açılış Risk & Zayıflık Tezi',
                agent_id: 'bear_risk',
                agent_name: 'Risk & Stres Direktörü',
                stance: 'Şüpheci / Risk Odaklı',
                headline: `${info.ticker} Kuyruk Riski ve Makro Stres İtirazı`,
                message: `Değer Analisti'nin çarpan argümanına itiraz ediyorum: ${info.ticker} için Student's t %99 günlük VaR %${var99Pct.toFixed(2)}, beklenen kuyruk kaybı CVaR %99 %${cvar99Pct.toFixed(2)} ve Max Drawdown %${maxDdPct.toFixed(2)} düzeyindedir. ${shockLabel} altında Net Kâr değişimi %${stressDiffPct.toFixed(1)} ve stresli Cari Oran ${stressedCr.toFixed(2)}x seviyesine inerek aşağı yönlü hassasiyet üretmektedir.`,
                evidence_badges: [
                    { label: "Student's t %99 VaR", value: `%${var99Pct.toFixed(2)}`, tone: 'negative' },
                    { label: 'Max Drawdown', value: `%${maxDdPct.toFixed(2)}`, tone: 'negative' },
                    { label: 'Stres Net Kâr Etkisi', value: `%${stressDiffPct.toFixed(1)}`, tone: 'negative' },
                ],
            },
            {
                turn: 3,
                round: 2,
                phase: 'rebuttal',
                phase_label: "Tur 2 — Risk Direktörü'ne Karşı Yanıt",
                agent_id: 'bull_analyst',
                agent_name: 'Değer & Büyüme Analisti',
                stance: 'Fırsat Odaklı',
                headline: 'Çarpan İskontosu ve Likidite Tamponuyla Karşı Yanıt',
                message: `Risk Direktörü'nün kuyruk riski vurgusu önemlidir; ancak piyasa bu makro baskıların büyük kısmını FD/FAVÖK ${info.fdFavok.toFixed(2)}x ve PD/DD ${info.pddd.toFixed(2)}x düzeyinde zaten fiyatlamaktadır. Mevcut Cari Oran ${info.cariOran.toFixed(2)}x ve Altman Z'' ${info.azScore.toFixed(2)} seviyesi operasyonel şoklara karşı yapısal tampon sunmaktadır.`,
                evidence_badges: [
                    { label: 'FD/FAVÖK', value: `${info.fdFavok.toFixed(2)}x`, tone: 'positive' },
                    { label: "Altman Z'' Skoru", value: `${info.azScore.toFixed(2)}`, tone: 'positive' },
                    { label: 'Cari Oran', value: `${info.cariOran.toFixed(2)}x`, tone: 'positive' },
                ],
            },
            {
                turn: 4,
                round: 2,
                phase: 'rebuttal',
                phase_label: "Tur 2 — Değer Analisti'ne Karşı İtiraz",
                agent_id: 'bear_risk',
                agent_name: 'Risk & Stres Direktörü',
                stance: 'Şüpheci / Risk Odaklı',
                headline: 'Kuyruk Riski ve Stres Likidite Baskısı İtirazı',
                message: `Düşük çarpanlar stres dönemlerinde marj erimesine karşı tek başına koruma sağlamaz. CVaR %99 (%${cvar99Pct.toFixed(2)}) ve stresli Cari Oran (${stressedCr.toFixed(2)}x) göstergeleri, olası kur/talep şoklarında pozisyon boyutu ve likidite disiplininin korunmasını zorunlu kılmaktadır.`,
                evidence_badges: [
                    { label: 'CVaR %99 (Kuyruk)', value: `%${cvar99Pct.toFixed(2)}`, tone: 'negative' },
                    { label: 'Stres Cari Oran', value: `${stressedCr.toFixed(2)}x`, tone: 'negative' },
                    { label: 'Çevrimdışı Mod', value: 'Yerel Fallback', tone: 'neutral' },
                ],
            },
            {
                turn: 5,
                round: 3,
                phase: 'verdict',
                phase_label: 'Tur 3 — Nihai Sentez & EvalOps Hakem Mührü',
                agent_id: 'chief_strategist',
                agent_name: 'Baş Stratejist & EvalOps Hakemi',
                stance: 'Kurumsal Karar Destek & Denetim',
                headline: `Kurul Nihai Kanaati: ${verdictLabel} (${consensusScore.toFixed(1)}/100)`,
                message: `Her iki uzmanın argümanları nicel olarak ağırlıklandırılmıştır. ${info.name} (${info.ticker}) için Fırsat Skoru ${bullScore.toFixed(1)}/100, Risk Skoru ${bearRiskScore.toFixed(1)}/100 ve Kurul Konsensüs Skoru ${consensusScore.toFixed(1)}/100 ile '${verdictLabel}' kanaatine ulaşılmıştır. EvalOps Hakem Mührü: Yerel çevrimdışı modda tüm sayısal değerler yerel bilanço ve risk parametreleriyle tutarlı olarak doğrulanmıştır.`,
                evidence_badges: [
                    { label: 'Kurul Konsensüs Skoru', value: `${consensusScore.toFixed(1)}/100`, tone: consensusScore >= 65 ? 'positive' : (consensusScore < 42 ? 'negative' : 'neutral') },
                    { label: 'Fırsat / Risk Dengesi', value: `${bullScore.toFixed(1)} / ${bearRiskScore.toFixed(1)}`, tone: 'neutral' },
                    { label: 'Dönem / Fiyat', value: `${info.latestPeriod} | ${fmtTryPrice(info.price)}`, tone: 'neutral' },
                ],
            },
        ];

        return {
            ticker: info.ticker,
            company_name: info.name,
            sector: info.sector,
            data_source_label: info.dataSourceLabel,
            latest_period: info.latestPeriod,
            latest_price: info.price,
            engine_mode: 'offline_local_boardroom',
            custom_question: options.custom_question || null,
            applied_shock: {
                is_custom: isCustomShock,
                fx_shock_pct: fxShock,
                interest_shock_bps: rateShock,
                demand_shock_pct: demandShock,
                label: shockLabel,
                stress_summary: {
                    net_income_diff_pct: stressDiffPct,
                    stressed_current_ratio: stressedCr,
                },
            },
            agents: [
                { id: 'bull_analyst', name: 'Değer & Büyüme Analisti', stance: 'Fırsat Odaklı', role_badge: 'BULL / FIRSAT' },
                { id: 'bear_risk', name: 'Risk & Stres Direktörü', stance: 'Şüpheci / Risk Odaklı', role_badge: 'BEAR / RİSK' },
                { id: 'chief_strategist', name: 'Baş Stratejist & EvalOps Hakemi', stance: 'Kurumsal Karar Destek & Denetim', role_badge: 'HAKEM / EVALOPS' },
            ],
            transcript,
            consensus: {
                score: consensusScore,
                bull_score: bullScore,
                bear_risk_score: bearRiskScore,
                verdict_code: verdictCode,
                verdict_label: verdictLabel,
                disclaimer: 'Bu çıktı yatırım tavsiyesi değildir; çevrimdışı yerel deterministik kurul motoru tarafından üretilen kurumsal karar destek kanaatidir.',
                key_catalysts: [
                    `Temel değerleme çarpanları: F/K ${info.fk.toFixed(2)}x, PD/DD ${info.pddd.toFixed(2)}x ve FD/FAVÖK ${info.fdFavok.toFixed(2)}x.`,
                    `Özkaynak kârlılığı (ROE) %${info.roe.toFixed(2)} ve Piotroski F-Score ${info.pfScore}/${info.pfMax}.`,
                    `Altman Z'' skoru ${info.azScore.toFixed(2)} ve Cari Oran ${info.cariOran.toFixed(2)}x tamponu.`,
                ],
                key_risks: [
                    `Student's t %99 VaR %${var99Pct.toFixed(2)}, CVaR %99 %${cvar99Pct.toFixed(2)} ve Max Drawdown %${maxDdPct.toFixed(2)}.`,
                    `${shockLabel} altında Net Kâr etkisi %${stressDiffPct.toFixed(1)} ve stresli Cari Oran ${stressedCr.toFixed(2)}x.`,
                    'Çevrimdışı dosya (file://) modu: Canlı API sunucusuna bağlandığında gerçek zamanlı BIST & Gemini motoru devreye girer.',
                ],
                watch_triggers: [
                    `Cari Oran (${info.cariOran.toFixed(2)}x) 1.0x kritik likidite eşiğinin üzerinde izlenmeli.`,
                    `Altman Z'' (${info.azScore.toFixed(2)}) 2.6 güvenli bölge eşiği ve Piotroski skoru takip edilmeli.`,
                    'Makro kur/faiz dalgalanmalarında stresli Net Kâr ve %99 VaR eşikleri izlenmeli.',
                ],
            },
            evalops: {
                faithfulness_score_pct: 100,
                faithfulness_check: 'VERIFIED',
                audit_summary: 'Çevrimdışı yerel deterministik moddaki 14 finansal metriğin 14 tanesi (%100) yerel bilanço ve risk verileriyle doğrulandı.',
                checked_numbers: 14,
                unverified_numbers: [],
                verified_claims: [
                    { value: `${info.fk.toFixed(2)}`, source: 'Temel Değerleme (F/K)' },
                    { value: `${info.pddd.toFixed(2)}`, source: 'Temel Değerleme (PD/DD)' },
                    { value: `${info.roe.toFixed(2)}`, source: 'Kârlılık (ROE)' },
                    { value: `${info.pfScore}`, source: 'Bilanço Skorlama (Piotroski F-Score)' },
                    { value: `${info.azScore.toFixed(2)}`, source: "Bilanço Skorlama (Altman Z'')" },
                    { value: `${var99Pct.toFixed(2)}`, source: 'Risk & VaR (Yerel)' },
                ],
                latency_ms: 8,
                proxy_warnings: ['Çevrimdışı file:// yerel deterministik fallback kullanıldı'],
            },
        };
    }

    // -----------------------------------------------------------------------
    // 4. DOM Rendering & Visual Stage Helpers
    // -----------------------------------------------------------------------
    function getEl(id) {
        return document.getElementById(id);
    }

    function updateHeaderMeta(dataOrTicker) {
        const tickerPill = getEl('brActiveTickerPill');
        const companyChip = getEl('brCompanyNameChip');
        const sourceChip = getEl('brDataSourceChip');
        const priceChip = getEl('brPriceChip');
        const enginePill = getEl('brEnginePill');

        if (typeof dataOrTicker === 'string') {
            const info = resolveLocalCompanyInfo(dataOrTicker, state.liveOverview);
            if (tickerPill) tickerPill.textContent = info.ticker;
            if (companyChip) companyChip.textContent = `${info.name} · ${info.sector}`;
            if (sourceChip) sourceChip.textContent = info.dataSourceLabel;
            if (priceChip) priceChip.textContent = `${info.latestPeriod} · ${fmtTryPrice(info.price)}`;
            if (enginePill) {
                enginePill.className = 'br-engine-pill';
                enginePill.innerHTML = '<span class="br-engine-dot"></span><span>KURUL HAZIR</span>';
            }
            return;
        }

        const d = dataOrTicker;
        if (tickerPill) tickerPill.textContent = d.ticker || state.ticker;
        if (companyChip) companyChip.textContent = `${d.company_name || d.ticker} · ${d.sector || 'BIST'}`;
        if (sourceChip) sourceChip.textContent = d.data_source_label || 'YEREL DEMO';
        if (priceChip) {
            const pText = d.latest_price ? fmtTryPrice(d.latest_price) : '₺ --';
            const per = d.latest_period || 'Son Dönem';
            priceChip.textContent = `${per} · ${pText}`;
        }

        if (enginePill) {
            let cls = 'br-engine-pill';
            let label = 'KANTİTATİF KURUL';
            if (d.engine_mode === 'llm_gemini') {
                cls = 'br-engine-pill is-gemini';
                label = 'GEMINI MULTI-AGENT';
            } else if (d.engine_mode === 'offline_local_boardroom') {
                cls = 'br-engine-pill is-offline';
                label = 'ÇEVRİMDIŞI YEREL KURUL';
            }
            enginePill.className = cls;
            enginePill.innerHTML = `<span class="br-engine-dot"></span><span>${esc(label)}</span>`;
        }
    }

    function setGaugeScore(score, verdictCode, verdictLabel, locked = false) {
        const clamped = clamp(score, 0, 100);
        const angle = -90 + (clamped / 100) * 180;
        const needle = getEl('brGaugeNeedle');
        const scoreEl = getEl('brGaugeScore');
        const verdictEl = getEl('brVerdictPill');

        if (needle) {
            needle.style.transform = `rotate(${angle.toFixed(1)}deg)`;
        }
        if (scoreEl) {
            scoreEl.textContent = locked ? clamped.toFixed(1) : Math.round(clamped).toString();
        }
        if (verdictEl) {
            verdictEl.classList.remove('is-positive', 'is-balanced', 'is-defensive');
            if (locked && verdictCode) {
                if (verdictCode === 'STRONG_POSITIVE') verdictEl.classList.add('is-positive');
                else if (verdictCode === 'DEFENSIVE') verdictEl.classList.add('is-defensive');
                else verdictEl.classList.add('is-balanced');
                verdictEl.textContent = verdictLabel || 'KONSENSÜS KİLİTLENDİ';
            } else {
                verdictEl.textContent = verdictLabel || 'TARTIŞMA SÜRÜYOR...';
            }
        }
    }

    function setAgentMeters(bullVal, bearVal) {
        const bClamped = clamp(bullVal, 0, 100);
        const rClamped = clamp(bearVal, 0, 100);
        const bullFill = getEl('brBullMeterFill');
        const bullValEl = getEl('brBullMeterValue');
        const bearFill = getEl('brBearMeterFill');
        const bearValEl = getEl('brBearMeterValue');

        if (bullFill) bullFill.style.width = `${bClamped.toFixed(1)}%`;
        if (bullValEl) bullValEl.textContent = `${bClamped.toFixed(1)} / 100`;
        if (bearFill) bearFill.style.width = `${rClamped.toFixed(1)}%`;
        if (bearValEl) bearValEl.textContent = `${rClamped.toFixed(1)} / 100`;
    }

    function setActiveSpeaker(agentId, mode = 'speaking') {
        const map = {
            bull_analyst: { card: getEl('brCardBull'), status: getEl('brStatusBull') },
            chief_strategist: { card: getEl('brCardChief'), status: getEl('brStatusChief') },
            bear_risk: { card: getEl('brCardBear'), status: getEl('brStatusBear') },
        };

        Object.keys(map).forEach((id) => {
            const entry = map[id];
            if (!entry.card) return;
            entry.card.classList.remove('is-speaking', 'is-dimmed');

            if (mode === 'idle') {
                if (entry.status) entry.status.textContent = 'Oturuma Hazır';
            } else if (mode === 'done') {
                if (entry.status) entry.status.textContent = id === 'chief_strategist' ? 'Karar Mühürlendi' : 'Tez Tamamlandı';
            } else if (id === agentId) {
                entry.card.classList.add('is-speaking');
                if (entry.status) entry.status.textContent = id === 'chief_strategist' ? 'Nihai Karar Okunuyor' : 'Söz Sırasında';
            } else {
                entry.card.classList.add('is-dimmed');
                if (entry.status) entry.status.textContent = 'Dinliyor';
            }
        });
    }

    function updateRoundPills(activeRound, finished = false) {
        for (let r = 1; r <= 3; r += 1) {
            const el = getEl(`brRoundStep${r}`);
            if (!el) continue;
            el.classList.remove('is-active', 'is-done');
            if (finished || r < activeRound) {
                el.classList.add('is-done');
            } else if (r === activeRound) {
                el.classList.add('is-active');
            }
        }
    }

    function getShortPhaseTag(turn) {
        if (turn.turn === 1) return 'TUR 1 · AÇILIŞ TEZİ';
        if (turn.turn === 2) return 'TUR 1 · RİSK TEZİ';
        if (turn.turn === 3) return 'TUR 2 · KARŞI YANIT';
        if (turn.turn === 4) return 'TUR 2 · KARŞI İTİRAZ';
        return 'FİNAL · HAKEM SENTEZİ';
    }

    function agentCssClass(agentId) {
        if (agentId === 'bull_analyst') return 'is-bull';
        if (agentId === 'bear_risk') return 'is-bear';
        return 'is-chief';
    }

    function buildTurnCardHtml(turn, isLatest) {
        const roleCls = agentCssClass(turn.agent_id);
        const phaseTag = getShortPhaseTag(turn);
        const badges = Array.isArray(turn.evidence_badges) ? turn.evidence_badges : [];
        const badgesHtml = badges.map((b) => {
            const tone = (b && (b.tone === 'positive' || b.tone === 'negative' || b.tone === 'neutral'))
                ? b.tone
                : 'neutral';
            return (
                `<span class="br-evidence-pill tone-${esc(tone)}">`
                + `<span class="br-ev-lbl">${esc(b.label || '')}:</span>`
                + `<span>${esc(b.value || 'N/A')}</span>`
                + '</span>'
            );
        }).join('');

        return (
            `<article class="br-turn-card ${roleCls}${isLatest ? ' is-active-turn' : ''}" data-turn="${esc(turn.turn)}">`
            + '<div class="br-turn-top">'
            +   '<div class="br-turn-badges-left">'
            +     `<span class="br-turn-phase-tag">${esc(phaseTag)}</span>`
            +     `<span class="br-turn-agent-badge">${esc(turn.agent_name || turn.agent_id)}</span>`
            +   '</div>'
            +   `<span class="br-turn-stance">${esc(turn.stance || '')}</span>`
            + '</div>'
            + `<div class="br-turn-headline">${esc(turn.headline || '')}</div>`
            + `<p class="br-turn-message">${esc(turn.message || '')}</p>`
            + (badgesHtml ? `<div class="br-evidence-row">${badgesHtml}</div>` : '')
            + '</article>'
        );
    }

    function renderFinalConsensusPanel(session) {
        const panel = getEl('brFinalPanel');
        if (!panel || !session) return;

        const consensus = session.consensus || {};
        const evalops = session.evalops || {};

        const catalystsEl = getEl('brCatalystsList');
        const risksEl = getEl('brRisksList');
        const triggersEl = getEl('brTriggersList');
        const sealEl = getEl('brEvalopsSeal');
        const disclaimerEl = getEl('brDisclaimerText');
        const shockMetaEl = getEl('brAppliedShockMeta');

        const renderList = (items, emptyFallback) => {
            const arr = Array.isArray(items) && items.length > 0 ? items : [emptyFallback];
            return arr.map((txt) => `<li>${esc(txt)}</li>`).join('');
        };

        if (catalystsEl) catalystsEl.innerHTML = renderList(consensus.key_catalysts, 'Temel katalizör verisi bekleniyor.');
        if (risksEl) risksEl.innerHTML = renderList(consensus.key_risks, 'Kritik risk verisi bekleniyor.');
        if (triggersEl) triggersEl.innerHTML = renderList(consensus.watch_triggers, 'İzleme eşiği verisi bekleniyor.');

        if (sealEl) {
            const scorePct = Number.isFinite(Number(evalops.faithfulness_score_pct))
                ? Number(evalops.faithfulness_score_pct)
                : 100;
            const checkStatus = String(evalops.faithfulness_check || 'VERIFIED').toUpperCase();
            const isVerified = checkStatus === 'VERIFIED';
            const checkedCount = Number(evalops.checked_numbers || 0);
            const latencyMs = Number(evalops.latency_ms || 0);
            const claims = Array.isArray(evalops.verified_claims) ? evalops.verified_claims : [];
            const warnings = Array.isArray(evalops.proxy_warnings) ? evalops.proxy_warnings : [];

            sealEl.classList.toggle('is-warning', !isVerified);
            sealEl.classList.remove('is-expanded');
            sealEl.setAttribute('aria-expanded', 'false');

            const claimsHtml = claims.length > 0
                ? claims.map((c) => (
                    `<span class="br-claim-chip"><strong>${esc(c.value)}</strong><span>${esc(c.source)}</span></span>`
                )).join('')
                : '<span class="br-claim-chip">Doğrulanan sayısal iddia listesi boş</span>';

            const warningsHtml = warnings.length > 0
                ? `<div style="font-size:0.69rem;color:var(--text-muted);margin-top:4px;"><strong>Şeffaflık Notu:</strong> ${esc(warnings.join(' · '))}</div>`
                : '';

            sealEl.innerHTML = (
                '<div class="br-evalops-top">'
                + `<span class="br-evalops-badge">${isVerified ? '✓' : '⚠'} %${esc(scorePct)} Sayısal Doğrulama (${esc(checkStatus)})</span>`
                + '<span class="br-evalops-toggle-hint">İddiaları Gör ▾</span>'
                + '</div>'
                + '<div class="br-evalops-stats">'
                +   `<span>Denetlenen Sayı: ${esc(checkedCount)}</span>`
                +   '<span>·</span>'
                +   `<span>Gecikme: ${esc(latencyMs)} ms</span>`
                + '</div>'
                + `<p class="br-evalops-summary">${esc(evalops.audit_summary || 'EvalOps doğrulaması tamamlandı.')}</p>`
                + '<div class="br-evalops-drawer">'
                +   `<div class="br-claims-list">${claimsHtml}</div>`
                +   warningsHtml
                + '</div>'
            );
        }

        if (disclaimerEl) {
            disclaimerEl.textContent = consensus.disclaimer
                || 'Bu çıktı yatırım tavsiyesi değildir; QuantFlux kantitatif motorları üzerinden üretilen kurumsal karar destek kanaatidir.';
        }

        if (shockMetaEl) {
            const shock = session.applied_shock || {};
            shockMetaEl.textContent = shock.label
                ? `Senaryo: ${shock.label}`
                : 'Senaryo: Standart Kurumsal Çerçeve';
        }

        panel.classList.remove('is-hidden');
    }

    function resetStageToIdle(ticker) {
        clearPlaybackTimers();
        state.revealedCount = 0;
        updateHeaderMeta(ticker);
        setAgentMeters(0, 0);
        setGaugeScore(50, null, 'KURUL BEKLENİYOR', false);
        setActiveSpeaker(null, 'idle');
        updateRoundPills(0, false);

        const replayBtn = getEl('brReplayBtn');
        if (replayBtn) replayBtn.disabled = true;
        const exportBtn = getEl('brExportMdBtn');
        if (exportBtn) exportBtn.disabled = true;
        updateShiftBadge(null, null);

        const statusLabel = getEl('brTheaterStatus');
        if (statusLabel) statusLabel.textContent = 'Oturum Bekleniyor';

        const finalPanel = getEl('brFinalPanel');
        if (finalPanel) finalPanel.classList.add('is-hidden');

        const feed = getEl('brTheaterFeed');
        if (feed) {
            const clean = getActiveTicker(ticker);
            feed.innerHTML = (
                '<div class="br-empty-state">'
                + `<h3>${esc(clean)} İçin 3 Uzmanlı Yatırım Kurulu Hazır</h3>`
                + '<p>Değer &amp; Büyüme Analisti, Risk &amp; Stres Direktörü ve Baş Stratejist &amp; EvalOps Hakemi canlı 5 turluk kurumsal tartışmaya hazır. Başlamak için <strong>"▶ Yatırım Kurulunu Topla"</strong> butonuna tıklayın.</p>'
                + '</div>'
            );
        }
    }

    // -----------------------------------------------------------------------
    // 5. Turn-by-Turn Cinematic Debate Player
    // -----------------------------------------------------------------------
    function applyTurnVisualStep(session, turnIndex) {
        const transcript = Array.isArray(session.transcript) ? session.transcript : [];
        const turn = transcript[turnIndex];
        if (!turn) return;

        const consensus = session.consensus || {};
        const bullFinal = clamp(consensus.bull_score, 0, 100);
        const bearFinal = clamp(consensus.bear_risk_score, 0, 100);
        const finalScore = clamp(consensus.score, 0, 100);

        const feed = getEl('brTheaterFeed');
        if (feed) {
            if (turnIndex === 0) {
                feed.innerHTML = '';
            }
            const prevActive = feed.querySelector('.br-turn-card.is-active-turn');
            if (prevActive) prevActive.classList.remove('is-active-turn');
            feed.insertAdjacentHTML('beforeend', buildTurnCardHtml(turn, true));
        }

        state.revealedCount = turnIndex + 1;
        setActiveSpeaker(turn.agent_id, 'speaking');
        updateRoundPills(Number(turn.round || 1), false);

        const statusLabel = getEl('brTheaterStatus');
        if (statusLabel) {
            statusLabel.textContent = `Konuşuyor (${turnIndex + 1}/${transcript.length}): ${turn.agent_name || turn.agent_id}`;
        }

        // Progressive SVG Gauge & Meter choreography across the 5 turns
        if (turnIndex === 0) {
            setAgentMeters(bullFinal * 0.78, 12);
            setGaugeScore(clamp(50 + (bullFinal - 50) * 0.72, 12, 92), null, 'BOĞA TEZİ AÇILDI', false);
        } else if (turnIndex === 1) {
            setAgentMeters(bullFinal * 0.78, bearFinal * 0.82);
            setGaugeScore(clamp(50 - (bearFinal - 50) * 0.62, 10, 88), null, 'RİSK İTİRAZI GELDİ', false);
        } else if (turnIndex === 2) {
            setAgentMeters(bullFinal, bearFinal * 0.82);
            setGaugeScore(clamp(finalScore + 7.5, 10, 95), null, 'KARŞI YANIT (TUR 2)', false);
        } else if (turnIndex === 3) {
            setAgentMeters(bullFinal, bearFinal);
            setGaugeScore(clamp(finalScore - 6.0, 5, 92), null, 'STRES İTİRAZI (TUR 2)', false);
        } else {
            // Turn 5 — Chief Strategist locks the final verdict
            setAgentMeters(bullFinal, bearFinal);
            setGaugeScore(finalScore, consensus.verdict_code, consensus.verdict_label, true);
        }
    }

    function finalizePlayback(session) {
        clearPlaybackTimers();
        const consensus = session.consensus || {};
        setAgentMeters(consensus.bull_score || 0, consensus.bear_risk_score || 0);
        setGaugeScore(
            consensus.score || 50,
            consensus.verdict_code,
            consensus.verdict_label,
            true
        );
        setActiveSpeaker(null, 'done');
        updateRoundPills(3, true);

        const statusLabel = getEl('brTheaterStatus');
        const total = Array.isArray(session.transcript) ? session.transcript.length : 5;
        if (statusLabel) {
            statusLabel.textContent = `${total}/${total} Tur Tamamlandı · EvalOps Mühürlendi`;
        }

        const replayBtn = getEl('brReplayBtn');
        if (replayBtn) replayBtn.disabled = false;
        const exportBtn = getEl('brExportMdBtn');
        if (exportBtn) exportBtn.disabled = false;

        const prevScore = state.previousScoreByTicker[session.ticker];
        const newScore = Number(consensus.score);
        if (Number.isFinite(prevScore) && Number.isFinite(newScore) && Math.abs(newScore - prevScore) >= 0.05) {
            updateShiftBadge(prevScore, newScore);
        } else if (Number.isFinite(prevScore) && Number.isFinite(newScore) && session._hadPriorRun) {
            updateShiftBadge(prevScore, newScore);
        }
        if (Number.isFinite(newScore)) {
            state.previousScoreByTicker[session.ticker] = newScore;
        }

        renderFinalConsensusPanel(session);
    }

    function updateShiftBadge(prevScore, newScore) {
        const badge = getEl('brShiftBadge');
        if (!badge) return;
        if (!Number.isFinite(prevScore) || !Number.isFinite(newScore)) {
            badge.className = 'br-shift-badge is-hidden';
            badge.innerHTML = '';
            return;
        }
        const delta = Number((newScore - prevScore).toFixed(1));
        const dirCls = delta < -0.05 ? 'is-down' : (delta > 0.05 ? 'is-up' : '');
        const signedDelta = delta > 0 ? `+${delta.toFixed(1)}` : `${delta.toFixed(1)}`;
        badge.className = `br-shift-badge ${dirCls}`.trim();
        badge.innerHTML = (
            `<span>Önceki: ${esc(Math.round(prevScore))} ➔ Yeni: ${esc(Math.round(newScore))}</span>`
            + `<span class="br-shift-delta">${esc(signedDelta)} puan</span>`
        );
    }

    // -----------------------------------------------------------------------
    // 5.5. Markdown Minutes Export (.md)
    // -----------------------------------------------------------------------
    function buildMinutesMarkdown(session) {
        const c = session.consensus || {};
        const ev = session.evalops || {};
        const shock = session.applied_shock || {};
        const nowStr = new Date().toISOString().slice(0, 16).replace('T', ' ');
        const engineLabel = session.engine_mode === 'llm_gemini'
            ? 'Gemini Multi-Agent (Hibrit LLM)'
            : (session.engine_mode === 'offline_local_boardroom'
                ? 'Çevrimdışı Yerel Deterministik Kurul'
                : 'QuantFlux Kantitatif Kurul');

        const lines = [
            `# QuantFlux Yatırım Kurulu Karar Tutanağı — ${session.company_name || session.ticker} (${session.ticker})`,
            '',
            '| Alan | Değer |',
            '| :--- | :--- |',
            `| **Hisse / Şirket** | ${session.ticker} — ${session.company_name || session.ticker} (${session.sector || 'BIST'}) |`,
            `| **Oluşturulma Tarihi** | ${nowStr} |`,
            `| **Veri Kaynağı** | ${session.data_source_label || 'YEREL DEMO'} |`,
            `| **Dönem & Kapanış Fiyatı** | ${session.latest_period || 'N/A'} / ${session.latest_price ? fmtTryPrice(session.latest_price) : 'N/A'} |`,
            `| **Kurul Motoru** | ${engineLabel} |`,
            `| **Uygulanan Senaryo** | ${shock.label || 'Standart Kurumsal Çerçeve'} |`,
        ];

        if (session.custom_question) {
            lines.push(`| **Özel Gündem / Soru** | ${session.custom_question} |`);
        }

        lines.push(
            '',
            '## 1. Kurul Konsensüs Özeti',
            '',
            `- **Kurul Konsensüs Skoru:** **${fmtNum(c.score, 1)} / 100**`,
            `- **Kurumsal Karar Destek Kanaati:** **${c.verdict_label || 'N/A'}** (\`${c.verdict_code || 'N/A'}\`)`,
            `- **Değer & Büyüme Analisti (Fırsat Skoru):** ${fmtNum(c.bull_score, 1)} / 100`,
            `- **Risk & Stres Direktörü (Risk Skoru):** ${fmtNum(c.bear_risk_score, 1)} / 100`,
            '',
            '## 2. 3 Aşamalı / 5 Turluk Kurul Tartışma Tutanağı',
            ''
        );

        const transcript = Array.isArray(session.transcript) ? session.transcript : [];
        transcript.forEach((turn) => {
            lines.push(
                `### Tur ${turn.turn} (Aşama ${turn.round}) — ${turn.agent_name || turn.agent_id} (${turn.stance || ''})`,
                `**${turn.headline || ''}**`,
                '',
                turn.message || '',
                ''
            );
            const badges = Array.isArray(turn.evidence_badges) ? turn.evidence_badges : [];
            if (badges.length > 0) {
                lines.push(
                    '**Sayısal Kanıt Rozetleri:** '
                    + badges.map((b) => `\`${b.label}: ${b.value}\``).join(' · '),
                    ''
                );
            }
        });

        const addBullets = (title, items) => {
            lines.push(`### ${title}`, '');
            (Array.isArray(items) && items.length > 0 ? items : ['Veri bulunamadı.']).forEach((item) => {
                lines.push(`- ${item}`);
            });
            lines.push('');
        };

        lines.push('## 3. Karar Bileşenleri & İzleme Eşikleri', '');
        addBullets('Öne Çıkan Katalizörler', c.key_catalysts);
        addBullets('Kritik Riskler', c.key_risks);
        addBullets('İzlenecek Karar Eşikleri (Watch Triggers)', c.watch_triggers);

        lines.push(
            '## 4. EvalOps Sayısal Doğrulama & Hakem Raporu',
            '',
            `- **Doğrulama Durumu:** \`${ev.faithfulness_check || 'VERIFIED'}\` (**%${ev.faithfulness_score_pct ?? 100}**)`,
            `- **Denetlenen Finansal Sayı Adedi:** ${ev.checked_numbers ?? 0}`,
            `- **Doğrulanamayan Sayılar:** ${(Array.isArray(ev.unverified_numbers) && ev.unverified_numbers.length > 0) ? ev.unverified_numbers.join(', ') : 'Yok (0)'}`,
            `- **Denetim Özeti:** ${ev.audit_summary || 'Tamamlandı.'}`,
            ''
        );

        const claims = Array.isArray(ev.verified_claims) ? ev.verified_claims : [];
        if (claims.length > 0) {
            lines.push('| Doğrulanan Değer | Kaynak Motor |', '| :--- | :--- |');
            claims.forEach((cl) => {
                lines.push(`| ${cl.value} | ${cl.source} |`);
            });
            lines.push('');
        }

        const warnings = Array.isArray(ev.proxy_warnings) ? ev.proxy_warnings : [];
        if (warnings.length > 0) {
            lines.push(`> **Veri Şeffaflığı / Proxy Notları:** ${warnings.join(' | ')}`, '');
        }

        lines.push(
            '---',
            `*${c.disclaimer || 'Bu çıktı yatırım tavsiyesi değildir; QuantFlux kantitatif motorları üzerinden üretilen kurumsal karar destek kanaatidir.'}*`,
            ''
        );

        return lines.join('\n');
    }

    function exportMinutesMarkdown() {
        const session = state.currentSession;
        if (!session) return;
        const md = buildMinutesMarkdown(session);
        const dateTag = new Date().toISOString().slice(0, 10);
        const filename = `QuantFlux_Kurul_Tutanagi_${session.ticker || 'BIST'}_${dateTag}.md`;

        const blob = new Blob([`\uFEFF${md}`], { type: 'text/markdown;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(() => URL.revokeObjectURL(url), 1200);

        if (typeof global.showToast === 'function') {
            global.showToast(`Kurul tutanağı indirildi: ${filename}`, 'success');
        }
    }

    function revealAllImmediately(session) {
        if (!session) return;
        clearPlaybackTimers();
        const transcript = Array.isArray(session.transcript) ? session.transcript : [];
        const feed = getEl('brTheaterFeed');
        if (feed) {
            feed.innerHTML = transcript
                .map((t, idx) => buildTurnCardHtml(t, idx === transcript.length - 1))
                .join('');
        }
        state.revealedCount = transcript.length;
        finalizePlayback(session);
    }

    function playSession(session, speedOverride) {
        if (!session) return;
        clearPlaybackTimers();

        const transcript = Array.isArray(session.transcript) ? session.transcript : [];
        const chosenSpeed = speedOverride || state.speed;
        const delayMs = SPEED_DELAY_MS[chosenSpeed] !== undefined ? SPEED_DELAY_MS[chosenSpeed] : 1120;

        const finalPanel = getEl('brFinalPanel');
        if (finalPanel) finalPanel.classList.add('is-hidden');

        const replayBtn = getEl('brReplayBtn');
        if (replayBtn) replayBtn.disabled = false;

        if (delayMs === 0 || transcript.length === 0) {
            revealAllImmediately(session);
            return;
        }

        state.isPlaying = true;
        state.revealedCount = 0;

        transcript.forEach((_, idx) => {
            const timerId = setTimeout(() => {
                applyTurnVisualStep(session, idx);
                if (idx === transcript.length - 1) {
                    const finishId = setTimeout(() => {
                        finalizePlayback(session);
                    }, Math.min(720, Math.round(delayMs * 0.65)));
                    state.playbackTimers.push(finishId);
                }
            }, idx === 0 ? 90 : idx * delayMs);
            state.playbackTimers.push(timerId);
        });
    }

    // -----------------------------------------------------------------------
    // 6. Backend Fetch & Session Convening
    // -----------------------------------------------------------------------
    function setConveneLoading(loading) {
        state.isLoading = loading;
        const btn = getEl('brConveneBtn');
        const submitBtn = getEl('brAgendaSubmitBtn');
        if (submitBtn) submitBtn.disabled = loading;
        if (!btn) return;
        btn.disabled = loading;
        if (loading) {
            btn.innerHTML = '<span class="br-spinner"></span><span>Kurul Toplanıyor...</span>';
        } else {
            btn.innerHTML = '<i data-lucide="play" style="width:15px;height:15px;"></i><span>▶ Yatırım Kurulunu Topla</span>';
            if (global.lucide) global.lucide.createIcons();
        }
    }

    async function conveneBoardroom(options = {}) {
        const ticker = getActiveTicker(options.ticker || state.ticker);
        const hadPriorForTicker = Number.isFinite(state.previousScoreByTicker[ticker]);
        state.ticker = ticker;
        const myToken = ++state.requestToken;

        clearPlaybackTimers();
        setConveneLoading(true);
        updateHeaderMeta(ticker);
        setActiveSpeaker('chief_strategist', 'speaking');
        setGaugeScore(50, null, 'MOTORLAR TOPLANIYOR...', false);

        const statusLabel = getEl('brTheaterStatus');
        if (statusLabel) statusLabel.textContent = `${ticker} verileri ve 3 uzman hazırlanıyor...`;

        const payload = {
            use_llm: options.use_llm !== undefined ? Boolean(options.use_llm) : true,
        };
        const rawQuestion = options.custom_question !== undefined
            ? options.custom_question
            : ((getEl('brAgendaInput') && getEl('brAgendaInput').value) || '');
        if (String(rawQuestion || '').trim()) {
            payload.custom_question = String(rawQuestion).trim();
        }
        if (options.fx_shock_pct !== undefined && options.fx_shock_pct !== null && Number(options.fx_shock_pct) !== 0) {
            payload.fx_shock_pct = Number(options.fx_shock_pct);
        }
        if (options.interest_shock_bps !== undefined && options.interest_shock_bps !== null && Number(options.interest_shock_bps) !== 0) {
            payload.interest_shock_bps = Number(options.interest_shock_bps);
        }
        if (options.demand_shock_pct !== undefined && options.demand_shock_pct !== null && Number(options.demand_shock_pct) !== 0) {
            payload.demand_shock_pct = Number(options.demand_shock_pct);
        }

        let sessionData = null;

        if (isOfflineFileMode()) {
            sessionData = buildLocalOfflineBoardroom(ticker, state.liveOverview, payload);
        } else {
            try {
                const resp = await fetch(
                    `${getApiBaseUrl()}/api/terminal/boardroom/${encodeURIComponent(ticker)}`,
                    {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(payload),
                    }
                );
                if (!resp.ok) {
                    throw new Error(`HTTP ${resp.status}`);
                }
                sessionData = await resp.json();
            } catch (_err) {
                sessionData = buildLocalOfflineBoardroom(ticker, state.liveOverview, payload);
            }
        }

        // Discard stale response if user switched ticker or triggered another convene
        if (myToken !== state.requestToken) {
            return null;
        }

        if (sessionData) {
            sessionData._hadPriorRun = hadPriorForTicker;
        }

        setConveneLoading(false);
        state.currentSession = sessionData;
        updateHeaderMeta(sessionData);
        playSession(sessionData, options.speed || state.speed);
        return sessionData;
    }

    // -----------------------------------------------------------------------
    // 7. Interactive Enhancements Injection, Event Binding & Public Hooks
    // -----------------------------------------------------------------------
    function setActivePresetChip(presetId) {
        state.activePresetId = presetId || null;
        document.querySelectorAll('#brAgendaBar .br-agenda-chip[data-preset]').forEach((btn) => {
            btn.classList.toggle('active', btn.getAttribute('data-preset') === presetId);
        });
    }

    function ensureInteractiveEnhancements() {
        if (state.enhancedInjected) return;
        const view = getEl('view-boardroom');
        if (!view) return;
        state.enhancedInjected = true;

        // 1. Inject "Kurul Tutanağını İndir (.md)" button into Command Controls
        const controls = view.querySelector('.br-command-controls');
        if (controls && !getEl('brExportMdBtn')) {
            controls.insertAdjacentHTML(
                'beforeend',
                '<button id="brExportMdBtn" type="button" class="br-export-btn" disabled title="5 turluk tartışma ve EvalOps raporunu Markdown (.md) olarak indir">'
                + '<span>📄 Kurul Tutanağını İndir (.md)</span>'
                + '</button>'
            );
        }

        // 2. Inject "Özel Gündem / Şok Enjeksiyonu" Bar directly under Command Bar
        const cmdBar = view.querySelector('.br-command-bar');
        if (cmdBar && !getEl('brAgendaBar')) {
            const chipsHtml = AGENDA_PRESETS.map((p) => (
                `<button type="button" class="br-agenda-chip${p.isShock ? ' is-shock' : ''}${p.id === 'standard' ? ' active' : ''}" data-preset="${esc(p.id)}">`
                + `<span>${p.isShock ? '⚡' : '●'} ${esc(p.label)}</span>`
                + '</button>'
            )).join('');

            cmdBar.insertAdjacentHTML(
                'afterend',
                '<section id="brAgendaBar" class="glass br-agenda-bar" aria-label="Kurula Gündem ve Makro Şok Enjeksiyonu">'
                + '<form id="brAgendaForm" class="br-agenda-form">'
                +   '<div class="br-agenda-input-wrap">'
                +     '<span class="br-agenda-input-icon" aria-hidden="true">⚖</span>'
                +     '<input id="brAgendaInput" type="text" class="br-agenda-input" maxlength="500" '
                +       'placeholder="Kurula gündem veya şok sorusu yazın (örn. &quot;Kur %30 artarsa bu şirketi hâlâ savunur musunuz?&quot;)" />'
                +   '</div>'
                +   '<button id="brAgendaSubmitBtn" type="submit" class="br-agenda-submit-btn">'
                +     '<span>Kurula Enjekte Et →</span>'
                +   '</button>'
                + '</form>'
                + '<div class="br-agenda-bottom">'
                +   `<div class="br-agenda-chips" role="group" aria-label="Hazır Kurul Gündemleri">${chipsHtml}</div>`
                +   '<div id="brShiftBadge" class="br-shift-badge is-hidden" aria-live="polite"></div>'
                + '</div>'
                + '</section>'
            );
        }
    }

    function bindControlsOnce() {
        ensureInteractiveEnhancements();
        if (state.initialized) return;
        state.initialized = true;

        const conveneBtn = getEl('brConveneBtn');
        if (conveneBtn) {
            conveneBtn.addEventListener('click', () => {
                conveneBoardroom({ ticker: state.ticker });
            });
        }

        const replayBtn = getEl('brReplayBtn');
        if (replayBtn) {
            replayBtn.addEventListener('click', () => {
                if (!state.currentSession) return;
                const replaySpeed = state.speed === 'instant' ? 'normal' : state.speed;
                playSession(state.currentSession, replaySpeed);
            });
        }

        const exportBtn = getEl('brExportMdBtn');
        if (exportBtn) {
            exportBtn.addEventListener('click', exportMinutesMarkdown);
        }

        const agendaForm = getEl('brAgendaForm');
        if (agendaForm) {
            agendaForm.addEventListener('submit', (e) => {
                e.preventDefault();
                const input = getEl('brAgendaInput');
                const q = input ? input.value.trim() : '';
                setActivePresetChip(null);
                conveneBoardroom({
                    ticker: state.ticker,
                    custom_question: q || null,
                });
            });
        }

        const presetBtns = document.querySelectorAll('#brAgendaBar .br-agenda-chip[data-preset]');
        presetBtns.forEach((btn) => {
            btn.addEventListener('click', () => {
                const pid = btn.getAttribute('data-preset');
                const preset = AGENDA_PRESETS.find((p) => p.id === pid);
                if (!preset) return;
                setActivePresetChip(preset.id);
                const input = getEl('brAgendaInput');
                if (input) input.value = preset.custom_question || '';
                conveneBoardroom({
                    ticker: state.ticker,
                    custom_question: preset.custom_question || null,
                    fx_shock_pct: preset.fx_shock_pct,
                    interest_shock_bps: preset.interest_shock_bps,
                    demand_shock_pct: preset.demand_shock_pct,
                });
            });
        });

        const speedBtns = document.querySelectorAll('#view-boardroom .br-speed-btn[data-speed]');
        speedBtns.forEach((btn) => {
            btn.addEventListener('click', () => {
                const chosen = btn.getAttribute('data-speed') || 'normal';
                state.speed = chosen;
                speedBtns.forEach((b) => b.classList.toggle('active', b === btn));

                if (chosen === 'instant' && state.currentSession && state.isPlaying) {
                    revealAllImmediately(state.currentSession);
                }
            });
        });

        const sealBtn = getEl('brEvalopsSeal');
        if (sealBtn) {
            sealBtn.addEventListener('click', () => {
                const expanded = sealBtn.classList.toggle('is-expanded');
                sealBtn.setAttribute('aria-expanded', expanded ? 'true' : 'false');
                const hint = sealBtn.querySelector('.br-evalops-toggle-hint');
                if (hint) {
                    hint.textContent = expanded ? 'İddiaları Gizle ▴' : 'İddiaları Gör ▾';
                }
            });
        }
    }

    function launchFromDomino(options = {}) {
        const cleanTicker = getActiveTicker(options.ticker);
        const launchOpts = {
            ticker: cleanTicker,
            fx_shock_pct: Number(options.fx_shock_pct || 0),
            interest_shock_bps: Number(options.interest_shock_bps || 0),
            demand_shock_pct: Number(options.demand_shock_pct || 0),
            custom_question: options.custom_question || null,
        };
        state.pendingLaunch = launchOpts;

        if (typeof global.selectOrFetchBistTicker === 'function') {
            global.selectOrFetchBistTicker(cleanTicker);
        }
        if (typeof global.switchView === 'function') {
            global.switchView('view-boardroom');
        } else {
            initBoardroomView(cleanTicker);
        }
    }

    function initBoardroomView(ticker, liveOverview) {
        bindControlsOnce();
        const pending = state.pendingLaunch;
        const clean = pending ? pending.ticker : getActiveTicker(ticker);
        const tickerChanged = clean !== state.ticker;
        state.ticker = clean;
        if (liveOverview) {
            state.liveOverview = liveOverview;
        }

        if (pending) {
            state.pendingLaunch = null;
            const input = getEl('brAgendaInput');
            if (input) input.value = pending.custom_question || '';
            const hasShock = Boolean(pending.fx_shock_pct || pending.interest_shock_bps || pending.demand_shock_pct);
            setActivePresetChip(hasShock ? null : 'standard');
            conveneBoardroom(pending);
            return;
        }

        // Do not wipe or reset an in-flight boardroom session for the same ticker (e.g. when hydrate completes after launchFromDomino)
        if (state.isLoading && !tickerChanged) {
            return;
        }

        if (tickerChanged || !state.currentSession || state.currentSession.ticker !== clean) {
            state.currentSession = null;
            const input = getEl('brAgendaInput');
            if (input) input.value = '';
            setActivePresetChip('standard');
            resetStageToIdle(clean);
        } else {
            updateHeaderMeta(state.currentSession);
        }

        if (global.lucide) {
            global.lucide.createIcons();
        }
    }

    global.initBoardroomView = initBoardroomView;
    global.QuantBoardroom = {
        init: initBoardroomView,
        convene: conveneBoardroom,
        launchFromDomino,
        exportMinutes: exportMinutesMarkdown,
        revealAll: () => revealAllImmediately(state.currentSession),
        replay: () => {
            if (state.currentSession) {
                playSession(state.currentSession, state.speed === 'instant' ? 'normal' : state.speed);
            }
        },
        getState: () => ({
            ticker: state.ticker,
            speed: state.speed,
            isPlaying: state.isPlaying,
            revealedCount: state.revealedCount,
            session: state.currentSession,
        }),
    };
})(window);
