/**
 * QuantFlux BIST-100 Kriz Domino Haritası & Canlı Squarified Treemap Modülü
 * -------------------------------------------------------------------------
 * - Backend API (`POST /api/terminal/domino-map` & `GET /api/terminal/domino-map/presets`)
 *   üzerinden tam 100 şirketi canlı olarak simüle eder.
 * - `file://` çevrimdışı modda veya API erişilemediğinde `window.QUANTFLUX_BIST100`
 *   üzerinden eksiksiz yerel 2 dalgalı domino bulaşma hesaplama fallback'i çalıştırır.
 * - Tüm dinamik HTML render'larında `escapeHtml` uygular.
 */
(function (global) {
    'use strict';

    // -----------------------------------------------------------------------
    // 1. Safe HTML Escaping & Formatting Helpers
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

    function clamp(v, lo, hi) {
        const n = Number(v);
        if (!Number.isFinite(n)) return 0;
        return Math.max(lo, Math.min(hi, n));
    }

    function fmtSignedPct(val, decimals = 1) {
        const n = Number(val);
        if (!Number.isFinite(n)) return '0.0%';
        const fixed = Math.abs(n) < 0.005 ? (0).toFixed(decimals) : n.toFixed(decimals);
        if (Number(fixed) > 0) return `+${fixed}%`;
        return `${fixed}%`;
    }

    function fmtTryPrice(val) {
        const n = Number(val);
        if (!Number.isFinite(n) || n <= 0) return '₺ --';
        return `₺${n.toLocaleString('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }

    function normalizeTr(str) {
        return String(str || '')
            .toLowerCase()
            .replace(/ı/g, 'i')
            .replace(/ğ/g, 'g')
            .replace(/ü/g, 'u')
            .replace(/ş/g, 's')
            .replace(/ö/g, 'o')
            .replace(/ç/g, 'c');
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

    function isOfflineFileProtocol() {
        if (typeof global.isStandaloneFileMode === 'function') {
            return Boolean(global.isStandaloneFileMode());
        }
        return Boolean(global.location && global.location.protocol === 'file:');
    }

    // -----------------------------------------------------------------------
    // 2. Local Offline Fallback Model (Mirrors backend/domino_engine.py)
    // -----------------------------------------------------------------------
    const DEFAULT_PRESETS = [
        {
            id: 'fx_surge',
            name: 'Dolar +%30 Kur Şoku',
            shortLabel: 'Dolar +%30',
            fx_shock_pct: 30,
            interest_shock_bps: 250,
            energy_shock_pct: 10,
            demand_shock_pct: -5,
        },
        {
            id: 'rate_hike',
            name: 'Sert Faiz Artışı (+500 bps)',
            shortLabel: 'Faiz +500 bps',
            fx_shock_pct: -8,
            interest_shock_bps: 500,
            energy_shock_pct: 0,
            demand_shock_pct: -12,
        },
        {
            id: 'energy_crisis',
            name: 'Küresel Enerji & Petrol Krizi',
            shortLabel: 'Enerji Krizi',
            fx_shock_pct: 15,
            interest_shock_bps: 100,
            energy_shock_pct: 45,
            demand_shock_pct: -10,
        },
        {
            id: 'stagflation',
            name: 'Stagflasyon Fırtınası',
            shortLabel: 'Stagflasyon',
            fx_shock_pct: 25,
            interest_shock_bps: 400,
            energy_shock_pct: 25,
            demand_shock_pct: -20,
        },
        {
            id: 'bull_rally',
            name: 'Küresel Risk İştahı & Ralli',
            shortLabel: 'Küresel Ralli',
            fx_shock_pct: -5,
            interest_shock_bps: -250,
            energy_shock_pct: -10,
            demand_shock_pct: 18,
        },
    ];

    const LOCAL_SECTOR_SENS = {
        'Aracı Kurum / Finans': { fx: 0.05, rate: -0.85, energy: -0.04, demand: 0.70 },
        'Bankacılık': { fx: -0.08, rate: -1.15, energy: -0.05, demand: 0.65 },
        'Cam / Sanayi': { fx: 0.20, rate: -0.95, energy: -0.28, demand: 0.52 },
        'Dayanıklı Tüketim': { fx: 0.14, rate: -1.45, energy: -0.16, demand: 0.70 },
        'Demir Çelik': { fx: 0.26, rate: -0.70, energy: -0.22, demand: 0.62 },
        'Enerji': { fx: 0.10, rate: -0.95, energy: 0.34, demand: 0.24 },
        'Enerji / Teknoloji': { fx: 0.16, rate: -1.10, energy: 0.28, demand: 0.38 },
        'GYO': { fx: -0.15, rate: -2.20, energy: -0.08, demand: 0.72 },
        'Gıda': { fx: -0.12, rate: -0.80, energy: -0.12, demand: 0.20 },
        'Gıda / Perakende': { fx: -0.10, rate: -0.55, energy: -0.12, demand: 0.45 },
        'Havacılık': { fx: 0.22, rate: -0.75, energy: -0.42, demand: 0.55 },
        'Holding': { fx: 0.08, rate: -0.85, energy: -0.05, demand: 0.55 },
        'Kimya': { fx: 0.22, rate: -0.75, energy: -0.24, demand: 0.45 },
        'Kimya / Polyester': { fx: -0.24, rate: -1.90, energy: -0.28, demand: 0.55 },
        'Kimya / Tarım': { fx: -0.18, rate: -1.55, energy: -0.26, demand: 0.30 },
        'Madencilik': { fx: 0.40, rate: 0.50, energy: -0.06, demand: 0.10 },
        'Madencilik / Enerji': { fx: 0.34, rate: 0.40, energy: 0.14, demand: 0.12 },
        'Metal / Sanayi': { fx: 0.28, rate: -0.85, energy: -0.15, demand: 0.55 },
        'Otomotiv': { fx: 0.14, rate: -1.35, energy: -0.14, demand: 0.68 },
        'Otomotiv / Savunma': { fx: 0.28, rate: -0.85, energy: -0.10, demand: 0.36 },
        'Otomotiv Yan Sanayi': { fx: 0.34, rate: -0.60, energy: -0.16, demand: 0.55 },
        'Perakende': { fx: -0.05, rate: 0.25, energy: -0.10, demand: 0.22 },
        'Perakende / Teknoloji': { fx: -0.28, rate: -1.50, energy: -0.08, demand: 0.78 },
        'Perakende / Tekstil': { fx: -0.08, rate: -0.75, energy: -0.08, demand: 0.62 },
        'Petrol / Kimya': { fx: 0.22, rate: -0.15, energy: 0.28, demand: 0.35 },
        'Savunma / Teknoloji': { fx: 0.32, rate: -0.35, energy: -0.04, demand: 0.15 },
        'Sağlık': { fx: -0.08, rate: -0.45, energy: -0.06, demand: 0.14 },
        'Sağlık / İlaç': { fx: -0.14, rate: -0.35, energy: -0.06, demand: 0.12 },
        'Sigorta': { fx: -0.04, rate: 1.15, energy: -0.03, demand: 0.25 },
        'Teknoloji': { fx: 0.10, rate: -1.20, energy: -0.04, demand: 0.42 },
        'Teknoloji / Enerji': { fx: 0.12, rate: -1.35, energy: 0.24, demand: 0.45 },
        'Telekomünikasyon': { fx: -0.10, rate: -0.60, energy: -0.08, demand: 0.16 },
        'Çimento': { fx: -0.06, rate: -1.25, energy: -0.30, demand: 0.60 },
        'İnşaat / Enerji': { fx: 0.34, rate: 0.65, energy: 0.12, demand: 0.22 },
        'İçecek': { fx: 0.10, rate: -0.65, energy: -0.12, demand: 0.28 },
    };

    const LOCAL_COMPANY_OVERRIDES = {
        TUPRS: { fx: 0.28, rate: 0.35, energy: 0.44, demand: 0.28 },
        PETKM: { fx: 0.06, rate: -1.35, energy: -0.24, demand: 0.52 },
        THYAO: { fx: 0.24, rate: -0.70, energy: -0.44, demand: 0.52 },
        PGSUS: { fx: 0.20, rate: -0.88, energy: -0.46, demand: 0.58 },
        TAVHL: { fx: 0.30, rate: -0.65, energy: -0.18, demand: 0.50 },
        CLEBI: { fx: 0.32, rate: -0.45, energy: -0.16, demand: 0.48 },
        FROTO: { fx: 0.36, rate: -0.75, energy: -0.12, demand: 0.45 },
        DOAS: { fx: -0.34, rate: -1.65, energy: -0.14, demand: 0.82 },
        TOASO: { fx: 0.06, rate: -1.25, energy: -0.14, demand: 0.70 },
        TTRAK: { fx: 0.22, rate: -1.15, energy: -0.12, demand: 0.52 },
        KCHOL: { fx: 0.22, rate: 0.15, energy: 0.08, demand: 0.45 },
        AGHOL: { fx: -0.16, rate: -1.15, energy: -0.10, demand: 0.48 },
        SAHOL: { fx: 0.08, rate: -0.75, energy: 0.05, demand: 0.52 },
        DOHOL: { fx: 0.20, rate: 0.55, energy: 0.04, demand: 0.35 },
        ALARK: { fx: 0.14, rate: -0.65, energy: 0.20, demand: 0.38 },
        BERA: { fx: -0.14, rate: -1.20, energy: -0.14, demand: 0.58 },
        ZOREN: { fx: -0.20, rate: -1.90, energy: 0.24, demand: 0.28 },
        ODAS: { fx: -0.12, rate: -1.45, energy: 0.32, demand: 0.26 },
        GWIND: { fx: 0.24, rate: -0.35, energy: 0.36, demand: 0.18 },
        ASTOR: { fx: 0.24, rate: -0.45, energy: 0.32, demand: 0.30 },
        ENJSA: { fx: 0.04, rate: -0.80, energy: 0.30, demand: 0.20 },
        AKSEN: { fx: 0.22, rate: -0.85, energy: 0.38, demand: 0.22 },
        BIMAS: { fx: -0.04, rate: 0.38, energy: -0.08, demand: 0.20 },
        MGROS: { fx: -0.05, rate: 0.28, energy: -0.10, demand: 0.24 },
        ALGYO: { fx: 0.18, rate: -0.85, energy: -0.05, demand: 0.45 },
        REEDR: { fx: -0.26, rate: -1.45, energy: -0.06, demand: 0.72 },
        LOGO: { fx: 0.18, rate: -0.60, energy: -0.02, demand: 0.32 },
        CCOLA: { fx: 0.18, rate: -0.55, energy: -0.10, demand: 0.26 },
    };

    const LOCAL_WEIGHT_SCORES = {
        THYAO: 9.2, BIMAS: 6.8, KCHOL: 6.4, TUPRS: 6.1, AKBNK: 5.8,
        GARAN: 5.4, ISCTR: 5.1, ASELS: 4.9, YKBNK: 4.4, SAHOL: 4.1,
        TCELL: 3.8, FROTO: 3.5, EREGL: 3.3, SISE: 2.9, ENKAI: 2.7,
        PGSUS: 2.4, MGROS: 2.1, AEFES: 1.9, ASTOR: 1.8, TTKOM: 1.7,
        SASA: 1.6, TOASO: 1.6, EKGYO: 1.5, PETKM: 1.3, KOZAL: 1.3,
        KRDMD: 1.2, ULKER: 1.2, AGHOL: 1.1, ALARK: 1.1, HEKTS: 1.0,
    };

    const LOCAL_CONTAGION_EDGES = [
        { src: 'Bankacılık', tgt: 'GYO', w: 0.34, ch: 'credit', sl: 'Bankacılık kredi daralması → GYO konut/proje finansmanı sıkışması', rl: 'Bankacılık kredi genişlemesi → GYO konut talebi desteği' },
        { src: 'Bankacılık', tgt: 'Holding', w: 0.24, ch: 'credit', sl: 'Bankacılık stresi → Holding iştirak finansmanı ve NAD baskısı', rl: 'Bankacılık rallisi → Holding finans iştirak değeri artışı' },
        { src: 'Bankacılık', tgt: 'Otomotiv', w: 0.22, ch: 'credit', sl: 'Bankacılık kredi sıkılaşması → Otomotiv taşıt kredisi daralması', rl: 'Bankacılık kredi gevşemesi → Otomotiv iç pazar canlanması' },
        { src: 'Bankacılık', tgt: 'Dayanıklı Tüketim', w: 0.22, ch: 'credit', sl: 'Bankacılık tüketici kredisi baskısı → Dayanıklı tüketim yavaşlaması', rl: 'Bankacılık kredi genişlemesi → Beyaz eşya talep artışı' },
        { src: 'Bankacılık', tgt: 'Enerji', w: 0.18, ch: 'credit', sl: 'Bankacılık finansman maliyeti → Enerji proje kredisi baskısı', rl: 'Bankacılık kredi erişimi → Enerji yatırım finansmanı rahatlaması' },
        { src: 'Bankacılık', tgt: 'Aracı Kurum / Finans', w: 0.28, ch: 'credit', sl: 'Bankacılık risk iştahı düşüşü → Aracı kurum hacim daralması', rl: 'Bankacılık likidite artışı → Aracı kurum işlem hacmi yükselişi' },
        { src: 'Petrol / Kimya', tgt: 'Havacılık', w: 0.36, ch: 'cost_push', sl: 'Petrol/rafineri şoku → Havacılık jet yakıtı maliyet domino etkisi', rl: 'Petrol fiyat gevşemesi → Havacılık yakıt marjı rahatlaması' },
        { src: 'Enerji', tgt: 'Çimento', w: 0.30, ch: 'cost_push', sl: 'Enerji fiyat sıçraması → Çimento fırın yakıt/elektrik marj erimesi', rl: 'Enerji maliyet düşüşü → Çimento üretim marjı iyileşmesi' },
        { src: 'Enerji', tgt: 'Demir Çelik', w: 0.26, ch: 'cost_push', sl: 'Enerji şoku → Demir-çelik ark ocağı/elektrik girdi maliyeti artışı', rl: 'Enerji ucuzlaması → Demir-çelik üretim maliyeti rahatlaması' },
        { src: 'Enerji', tgt: 'Cam / Sanayi', w: 0.28, ch: 'cost_push', sl: 'Enerji/doğalgaz şoku → Cam sanayi fırın işletme maliyeti sıçraması', rl: 'Enerji ucuzlaması → Cam sanayi marj toparlanması' },
        { src: 'Petrol / Kimya', tgt: 'Kimya / Polyester', w: 0.30, ch: 'cost_push', sl: 'Petrol türevleri şoku → Polyester/petrokimya hammadde marj daralması', rl: 'Petrol gevşemesi → Polyester hammadde maliyeti iyileşmesi' },
        { src: 'Otomotiv', tgt: 'Otomotiv Yan Sanayi', w: 0.38, ch: 'supply_chain', sl: 'Otomotiv üretim daralması → Yan sanayi sipariş zinciri bulaşması', rl: 'Otomotiv talep artışı → Yan sanayi kapasite kullanımı artışı' },
        { src: 'Otomotiv', tgt: 'Demir Çelik', w: 0.20, ch: 'supply_chain', sl: 'Otomotiv yavaşlaması → Yassı çelik sipariş daralması', rl: 'Otomotiv canlanması → Yassı çelik talep desteği' },
        { src: 'Demir Çelik', tgt: 'Metal / Sanayi', w: 0.34, ch: 'supply_chain', sl: 'Demir-çelik daralması → Metal/boru yan sanayi bulaşması', rl: 'Demir-çelik güçlenmesi → Metal sanayi sipariş genişlemesi' },
        { src: 'Demir Çelik', tgt: 'Holding', w: 0.16, ch: 'holding_equity', sl: 'Ağır sanayi daralması → Holding sanayi portföyü değer kaybı', rl: 'Sanayi canlanması → Holding iştirak değerlemesi artışı' },
        { src: 'GYO', tgt: 'Çimento', w: 0.30, ch: 'supply_chain', sl: 'GYO proje yavaşlaması → Çimento iç pazar talep daralması', rl: 'GYO inşaat hızlanması → Çimento hacim artışı' },
        { src: 'GYO', tgt: 'Bankacılık', w: 0.16, ch: 'credit', sl: 'GYO değer kaybı → Bankacılık gayrimenkul teminat riski artışı', rl: 'GYO varlık değer artışı → Bankacılık teminat kalitesi iyileşmesi' },
        { src: 'Havacılık', tgt: 'Holding', w: 0.12, ch: 'holding_equity', sl: 'Havacılık/turizm şoku → Ulaştırma bağlantılı holding baskısı', rl: 'Havacılık rallisi → Holding portföy desteği' },
        { src: 'Perakende', tgt: 'Gıda', w: 0.22, ch: 'supply_chain', sl: 'Perakende sepet daralması → Gıda üretici raf hacmi baskısı', rl: 'Perakende büyümesi → Gıda satış hacmi desteği' },
        { src: 'Perakende', tgt: 'İçecek', w: 0.18, ch: 'supply_chain', sl: 'Perakende talep baskısı → İçecek kanal hacmi yavaşlaması', rl: 'Perakende tüketim artışı → İçecek kanal genişlemesi' },
    ];

    function deterministicDailyChange(ticker, idx) {
        let h = idx * 31 + 17;
        for (let i = 0; i < ticker.length; i++) {
            h = (h * 37 + ticker.charCodeAt(i)) % 1009;
        }
        return Number((((h / 1009) - 0.48) * 5.8).toFixed(2));
    }

    function classifyTier(v) {
        if (v <= -10) return 'SEVERE_LOSS';
        if (v <= -2) return 'LOSS';
        if (v >= 10) return 'STRONG_GAIN';
        if (v >= 2) return 'GAIN';
        return 'NEUTRAL';
    }

    function simulateDominoLocally(shocks, scenarioName) {
        const universe = Array.isArray(global.QUANTFLUX_BIST100) ? global.QUANTFLUX_BIST100 : [];
        const fx = clamp(shocks.fx_shock_pct, -30, 60);
        const rateBps = clamp(shocks.interest_shock_bps, -1000, 1500);
        const energy = clamp(shocks.energy_shock_pct, -40, 80);
        const demand = clamp(shocks.demand_shock_pct, -40, 30);
        const isZero = fx === 0 && rateBps === 0 && energy === 0 && demand === 0;
        const rateUnits = rateBps / 100;

        // Normalize weights
        const rawW = universe.map((item) => {
            if (LOCAL_WEIGHT_SCORES[item.ticker]) return LOCAL_WEIGHT_SCORES[item.ticker];
            if (item.bist30) return 1.2;
            const px = Math.max(1, Number(item.fallback_price || 25));
            return 0.36 + 0.05 * Math.min(4, Math.log10(px));
        });
        const sumRawW = rawW.reduce((a, b) => a + b, 0) || 1;
        const weights = rawW.map((w) => Number(((w / sumRawW) * 100).toFixed(3)));

        const secW1 = {};
        const secEngW1 = {};
        const secWSum = {};
        const coreFull = new Set(['THYAO', 'PGSUS', 'KCHOL', 'AGHOL', 'BERA']);

        const w1 = universe.map((item, idx) => {
            const base = LOCAL_SECTOR_SENS[item.sector] || { fx: 0.05, rate: -0.8, energy: -0.1, demand: 0.45 };
            const ov = LOCAL_COMPANY_OVERRIDES[item.ticker] || {};
            const sens = {
                fx: ov.fx !== undefined ? ov.fx : base.fx,
                rate: ov.rate !== undefined ? ov.rate : base.rate,
                energy: ov.energy !== undefined ? ov.energy : base.energy,
                demand: ov.demand !== undefined ? ov.demand : base.demand,
            };

            const fxE = isZero ? 0 : clamp(fx * sens.fx, -55, 55);
            const rateE = isZero ? 0 : clamp(rateUnits * sens.rate, -55, 55);
            const energyE = isZero ? 0 : clamp(energy * sens.energy, -55, 55);
            const demandE = isZero ? 0 : clamp(demand * sens.demand, -55, 55);
            const direct = isZero ? 0 : clamp(fxE + rateE + energyE + demandE, -65, 65);
            const w = weights[idx];

            secW1[item.sector] = (secW1[item.sector] || 0) + direct * w;
            secEngW1[item.sector] = (secEngW1[item.sector] || 0) + energyE * w;
            secWSum[item.sector] = (secWSum[item.sector] || 0) + w;

            return { item, idx, w, fxE, rateE, energyE, demandE, direct };
        });

        const secW1Avg = {};
        const secEngAvg = {};
        Object.keys(secWSum).forEach((s) => {
            secW1Avg[s] = secWSum[s] > 0 ? secW1[s] / secWSum[s] : 0;
            secEngAvg[s] = secWSum[s] > 0 ? secEngW1[s] / secWSum[s] : 0;
        });

        const secContagion = {};
        Object.keys(secWSum).forEach((s) => { secContagion[s] = 0; });
        const links = [];

        if (!isZero) {
            LOCAL_CONTAGION_EDGES.forEach((edge) => {
                if (secW1Avg[edge.src] === undefined || secContagion[edge.tgt] === undefined) return;
                let transmitted = 0;
                if (edge.ch === 'cost_push') {
                    const se = secEngAvg[edge.src] || 0;
                    if (Math.abs(se) < 0.05) return;
                    transmitted = -se * edge.w * (se > 0 ? 1.0 : 0.65);
                } else {
                    const si = secW1Avg[edge.src] || 0;
                    if (Math.abs(si) < 0.05) return;
                    transmitted = si * edge.w * (si < 0 ? 1.0 : 0.60);
                }
                transmitted = clamp(transmitted, -20, 20);
                secContagion[edge.tgt] += transmitted;
                if (Math.abs(transmitted) >= 0.35) {
                    links.push({
                        source_sector: edge.src,
                        target_sector: edge.tgt,
                        intensity: Number(Math.abs(transmitted).toFixed(2)),
                        impact_pct: Number(transmitted.toFixed(2)),
                        channel: edge.ch,
                        label: transmitted < 0 ? edge.sl : edge.rl,
                    });
                }
            });
        }
        links.sort((a, b) => b.intensity - a.intensity);

        const stocks = w1.map((rec) => {
            const direct = isZero ? 0 : Number(rec.direct.toFixed(2));
            const contagion = isZero ? 0 : Number(clamp(secContagion[rec.item.sector] || 0, -25, 25).toFixed(2));
            const total = isZero ? 0 : Number(clamp(direct + contagion, -80, 80).toFixed(2));
            let waveOrder = 0;
            if (!isZero && total <= -1.5) {
                waveOrder = (contagion < -0.5 && (direct > -1.0 || Math.abs(contagion) >= 0.4 * Math.max(Math.abs(direct), 0.1))) ? 2 : 1;
            }
            return {
                ticker: rec.item.ticker,
                name: rec.item.name,
                sector: rec.item.sector,
                bist30: Boolean(rec.item.bist30),
                weight: rec.w,
                price: Number(rec.item.fallback_price || 10),
                daily_change_pct: deterministicDailyChange(rec.item.ticker, rec.idx),
                quote_source: 'ÇEVRİMDIŞI REFERANS',
                has_full_data: coreFull.has(rec.item.ticker),
                direct_impact_pct: direct,
                contagion_impact_pct: contagion,
                total_impact_pct: total,
                breakdown: {
                    fx: Number(rec.fxE.toFixed(2)),
                    rate: Number(rec.rateE.toFixed(2)),
                    energy: Number(rec.energyE.toFixed(2)),
                    demand: Number(rec.demandE.toFixed(2)),
                },
                wave_order: waveOrder,
                stress_tier: classifyTier(total),
            };
        });

        const sectorBuckets = {};
        let wSum = 0;
        let wTot = 0;
        let wDir = 0;
        let wCtg = 0;
        stocks.forEach((s) => {
            if (!sectorBuckets[s.sector]) sectorBuckets[s.sector] = [];
            sectorBuckets[s.sector].push(s);
            wSum += s.weight;
            wTot += s.total_impact_pct * s.weight;
            wDir += s.direct_impact_pct * s.weight;
            wCtg += s.contagion_impact_pct * s.weight;
        });

        const sectors = Object.keys(sectorBuckets).map((sec) => {
            const members = sectorBuckets[sec];
            const sw = members.reduce((a, m) => a + m.weight, 0) || 1;
            const avg = members.reduce((a, m) => a + m.total_impact_pct * m.weight, 0) / sw;
            return {
                sector: sec,
                company_count: members.length,
                avg_impact_pct: Number(avg.toFixed(2)),
                total_weight: Number(sw.toFixed(3)),
            };
        }).sort((a, b) => a.avg_impact_pct - b.avg_impact_pct);

        const sortedLoss = [...stocks].sort((a, b) => a.total_impact_pct - b.total_impact_pct);
        const sortedGain = [...stocks].sort((a, b) => b.total_impact_pct - a.total_impact_pct);

        return {
            scenario_name: scenarioName || (isZero ? 'Baz Senaryo (Canlı Günlük Mod)' : 'Özel Makro Şok (Yerel)'),
            shocks: { fx_shock_pct: fx, interest_shock_bps: rateBps, energy_shock_pct: energy, demand_shock_pct: demand },
            universe_count: stocks.length,
            full_data_count: stocks.filter((s) => s.has_full_data).length,
            live_quotes_count: 0,
            _sourceMode: 'offline_local',
            summary: {
                index_impact_pct: wSum > 0 ? Number((wTot / wSum).toFixed(2)) : 0,
                direct_index_impact_pct: wSum > 0 ? Number((wDir / wSum).toFixed(2)) : 0,
                contagion_index_impact_pct: wSum > 0 ? Number((wCtg / wSum).toFixed(2)) : 0,
                total_companies: stocks.length,
                winners_count: stocks.filter((s) => s.total_impact_pct >= 2).length,
                losers_count: stocks.filter((s) => s.total_impact_pct <= -2).length,
                neutral_count: stocks.filter((s) => s.total_impact_pct > -2 && s.total_impact_pct < 2).length,
                top_losers: sortedLoss.slice(0, 3),
                top_winners: sortedGain.slice(0, 3),
                most_impacted_sector: sectors[0] || null,
            },
            sectors,
            contagion_links: links.slice(0, 18),
            stocks,
        };
    }

    // -----------------------------------------------------------------------
    // 3. Continuous Heat Map Color Scale (Theme-Aware & High Contrast)
    // -----------------------------------------------------------------------
    function lerp(a, b, t) {
        return a + (b - a) * t;
    }

    function getThemeNeutralRgb() {
        const theme = document.body.getAttribute('data-theme') || 'dark';
        if (theme === 'light') return [221, 229, 239];
        if (theme === 'sepia') return [228, 215, 188];
        return [33, 39, 52];
    }

    function heatColorForPct(pct, isLiveDailyMode) {
        const scaleMax = isLiveDailyMode ? 5.5 : 22.0;
        const norm = clamp(Number(pct || 0) / scaleMax, -1, 1);
        const neutral = getThemeNeutralRgb();

        const stops = [
            { t: -1.00, rgb: [136, 19, 55] },   // Deep crimson (#881337)
            { t: -0.58, rgb: [220, 38, 38] },   // Strong crimson (#dc2626)
            { t: -0.22, rgb: [234, 88, 12] },   // Burnt orange (#ea580c)
            { t:  0.00, rgb: neutral },          // Theme neutral glass
            { t:  0.22, rgb: [5, 150, 105] },   // Emerald (#059669)
            { t:  0.60, rgb: [16, 185, 129] },  // Bright emerald (#10b981)
            { t:  1.00, rgb: [34, 197, 94] },   // Vibrant neon green (#22c55e)
        ];

        let lo = stops[0];
        let hi = stops[stops.length - 1];
        for (let i = 0; i < stops.length - 1; i++) {
            if (norm >= stops[i].t && norm <= stops[i + 1].t) {
                lo = stops[i];
                hi = stops[i + 1];
                break;
            }
        }
        const span = (hi.t - lo.t) || 1;
        const localT = clamp((norm - lo.t) / span, 0, 1);
        const r = Math.round(lerp(lo.rgb[0], hi.rgb[0], localT));
        const g = Math.round(lerp(lo.rgb[1], hi.rgb[1], localT));
        const b = Math.round(lerp(lo.rgb[2], hi.rgb[2], localT));

        // Relative luminance for automatic crisp foreground contrast
        const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
        const theme = document.body.getAttribute('data-theme') || 'dark';
        const fg = lum > 0.62 ? (theme === 'sepia' ? '#3b2b16' : '#0f172a') : '#ffffff';
        const subFg = lum > 0.62 ? 'rgba(15, 23, 42, 0.78)' : 'rgba(255, 255, 255, 0.88)';
        return {
            bg: `rgb(${r}, ${g}, ${b})`,
            fg,
            subFg,
        };
    }

    // -----------------------------------------------------------------------
    // 4. Squarified Treemap Layout Algorithm (Bruls, Huizing & van Wijk)
    // -----------------------------------------------------------------------
    function squarifyLayout(items, x, y, w, h) {
        if (!items || !items.length || w <= 0 || h <= 0) return [];
        const sorted = items
            .map((it) => ({ value: Math.max(0.0001, Number(it.value) || 0.0001), data: it.data }))
            .sort((a, b) => b.value - a.value);

        const totalVal = sorted.reduce((acc, it) => acc + it.value, 0);
        if (totalVal <= 0) return [];

        const totalArea = w * h;
        const scaled = sorted.map((it) => ({
            area: (it.value / totalVal) * totalArea,
            data: it.data,
        }));

        const rects = [];
        let rx = x;
        let ry = y;
        let rw = w;
        let rh = h;
        let idx = 0;

        function worstAspect(row, sideLen) {
            if (!row.length || sideLen <= 0) return Infinity;
            let sum = 0;
            let maxA = 0;
            let minA = Infinity;
            for (let i = 0; i < row.length; i++) {
                const a = row[i].area;
                sum += a;
                if (a > maxA) maxA = a;
                if (a < minA) minA = a;
            }
            if (minA <= 0 || sum <= 0) return Infinity;
            const s2 = sideLen * sideLen;
            return Math.max((s2 * maxA) / (sum * sum), (sum * sum) / (s2 * minA));
        }

        function commitRow(row, vertical) {
            const sum = row.reduce((a, b) => a + b.area, 0);
            if (vertical) {
                const colW = rh > 0 ? sum / rh : 0;
                let cy = ry;
                for (let i = 0; i < row.length; i++) {
                    const itemH = colW > 0 ? row[i].area / colW : 0;
                    rects.push({ x: rx, y: cy, w: colW, h: itemH, data: row[i].data });
                    cy += itemH;
                }
                rx += colW;
                rw = Math.max(0, rw - colW);
            } else {
                const rowH = rw > 0 ? sum / rw : 0;
                let cx = rx;
                for (let i = 0; i < row.length; i++) {
                    const itemW = rowH > 0 ? row[i].area / rowH : 0;
                    rects.push({ x: cx, y: ry, w: itemW, h: rowH, data: row[i].data });
                    cx += itemW;
                }
                ry += rowH;
                rh = Math.max(0, rh - rowH);
            }
        }

        while (idx < scaled.length && rw > 0.5 && rh > 0.5) {
            const vertical = rw >= rh;
            const shortSide = vertical ? rh : rw;
            const row = [scaled[idx++]];
            let currentWorst = worstAspect(row, shortSide);

            while (idx < scaled.length) {
                const nextRow = row.concat([scaled[idx]]);
                const nextWorst = worstAspect(nextRow, shortSide);
                if (nextWorst <= currentWorst) {
                    row.push(scaled[idx++]);
                    currentWorst = nextWorst;
                } else {
                    break;
                }
            }
            commitRow(row, vertical);
        }

        return rects;
    }

    // -----------------------------------------------------------------------
    // 5. Module State & DOM Management
    // -----------------------------------------------------------------------
    const state = {
        initialized: false,
        initPromise: null,
        shocks: {
            fx_shock_pct: 0,
            interest_shock_bps: 0,
            energy_shock_pct: 0,
            demand_shock_pct: 0,
        },
        activePresetId: null,
        scenarioName: null,
        filterScope: 'all', // 'all' | 'bist30'
        searchQuery: '',
        focusedTicker: null,
        presets: DEFAULT_PRESETS.slice(),
        lastData: null,
        abortController: null,
        debounceTimer: null,
        resizeObserver: null,
        themeObserver: null,
        tooltipEl: null,
        selectedStockTicker: null,
        pendingWaveAnim: false,
        waveTimers: [],
    };

    function isZeroShock() {
        const s = state.shocks;
        return (
            Number(s.fx_shock_pct) === 0 &&
            Number(s.interest_shock_bps) === 0 &&
            Number(s.energy_shock_pct) === 0 &&
            Number(s.demand_shock_pct) === 0
        );
    }

    function getStockDisplayPct(stock, liveMode) {
        if (liveMode) {
            if (stock.daily_change_pct !== null && stock.daily_change_pct !== undefined && Number.isFinite(Number(stock.daily_change_pct))) {
                return Number(stock.daily_change_pct);
            }
            return 0;
        }
        return Number(stock.total_impact_pct || 0);
    }

    function ensureTooltipElement() {
        if (state.tooltipEl && document.body.contains(state.tooltipEl)) {
            return state.tooltipEl;
        }
        let el = document.getElementById('dominoTooltip');
        if (!el) {
            el = document.createElement('div');
            el.id = 'dominoTooltip';
            el.className = 'domino-tooltip';
            el.setAttribute('role', 'tooltip');
            document.body.appendChild(el);
        }
        state.tooltipEl = el;
        return el;
    }

    function renderBreakdownMiniBarsHtml(bd) {
        const safe = bd || { fx: 0, rate: 0, energy: 0, demand: 0 };
        const items = [
            { label: 'Kur', val: Number(safe.fx || 0) },
            { label: 'Faiz', val: Number(safe.rate || 0) },
            { label: 'Enerji', val: Number(safe.energy || 0) },
            { label: 'Talep', val: Number(safe.demand || 0) },
        ];
        const maxAbs = Math.max(8, ...items.map((i) => Math.abs(i.val)));
        return items.map((it) => {
            const pctWidth = clamp((Math.abs(it.val) / maxAbs) * 50, 0, 50);
            const cls = it.val > 0.05 ? 'pos' : (it.val < -0.05 ? 'neg' : 'neu');
            const fillHtml = pctWidth >= 0.8
                ? `<div class="domino-tt-bar-fill ${cls}" style="width:${pctWidth.toFixed(1)}%;"></div>`
                : '';
            return `
                <div class="domino-tt-bar-row">
                    <span class="domino-tt-bar-lbl">${esc(it.label)}</span>
                    <div class="domino-tt-bar-track">
                        <div class="domino-tt-bar-center"></div>
                        ${fillHtml}
                    </div>
                    <span class="domino-tt-bar-num ${cls}">${esc(fmtSignedPct(it.val, 1))}</span>
                </div>
            `;
        }).join('');
    }

    function showStockTooltip(stock, clientX, clientY) {
        const el = ensureTooltipElement();
        const liveMode = isZeroShock();
        const val = getStockDisplayPct(stock, liveMode);
        const cls = val > 0.05 ? 'pos' : (val < -0.05 ? 'neg' : 'neu');
        const waveText = liveMode
            ? 'Canlı Piyasa Modu'
            : (stock.wave_order === 1
                ? '1. Dalga (Doğrudan Makro Darbe)'
                : (stock.wave_order === 2 ? '2. Dalga (Domino Bulaşması)' : 'Defansif / Fırsat'));
        const calText = stock.has_full_data ? '● Gerçek Bilanço Kalibreli' : '○ Sektör Duyarlılık Profili';
        const bd = stock.breakdown || { fx: 0, rate: 0, energy: 0, demand: 0 };

        el.innerHTML = `
            <div class="domino-tt-head">
                <span class="domino-tt-ticker">${esc(stock.ticker)}${stock.bist30 ? ' <small style="color:#22d3ee;font-size:0.65rem;">BIST30</small>' : ''}</span>
                <span class="domino-tt-impact ${cls}">${esc(fmtSignedPct(val, 2))}</span>
            </div>
            <div class="domino-tt-name">${esc(stock.name)} · <strong>${esc(stock.sector)}</strong></div>
            <div class="domino-tt-grid">
                <div class="domino-tt-kv"><span class="domino-tt-k">Fiyat</span><span class="domino-tt-v">${esc(fmtTryPrice(stock.price))}</span></div>
                <div class="domino-tt-kv"><span class="domino-tt-k">Ağırlık</span><span class="domino-tt-v">%${esc(Number(stock.weight || 0).toFixed(2))}</span></div>
                <div class="domino-tt-kv"><span class="domino-tt-k">1. Dalga</span><span class="domino-tt-v">${esc(fmtSignedPct(stock.direct_impact_pct, 2))}</span></div>
                <div class="domino-tt-kv"><span class="domino-tt-k">2. Domino</span><span class="domino-tt-v">${esc(fmtSignedPct(stock.contagion_impact_pct, 2))}</span></div>
            </div>
            <div class="domino-tt-bars">
                ${renderBreakdownMiniBarsHtml(bd)}
            </div>
            <div class="domino-tt-foot">
                <span>${esc(waveText)}</span>
                <span>${esc(calText)}</span>
            </div>
        `;

        const pad = 14;
        const rectW = el.offsetWidth || 290;
        const rectH = el.offsetHeight || 245;
        let left = clientX + 16;
        let top = clientY + 16;
        if (left + rectW > global.innerWidth - pad) {
            left = Math.max(pad, clientX - rectW - 16);
        }
        if (top + rectH > global.innerHeight - pad) {
            top = Math.max(pad, clientY - rectH - 16);
        }
        el.style.left = `${left}px`;
        el.style.top = `${top}px`;
        el.classList.add('visible');
    }

    function hideStockTooltip() {
        if (state.tooltipEl) {
            state.tooltipEl.classList.remove('visible');
        }
    }

    // -----------------------------------------------------------------------
    // 6. Sync Command Console Sliders, Badges & Preset Active States
    // -----------------------------------------------------------------------
    function updateSliderVisuals() {
        const s = state.shocks;
        const mappings = [
            { inputId: 'dominoSliderFx', valId: 'dominoValFx', cardId: 'dominoCardFx', val: s.fx_shock_pct, fmt: (v) => `${v > 0 ? '+' : ''}${v}%`, kind: (v) => (v > 0 ? 'warn' : (v < 0 ? 'pos' : '')) },
            { inputId: 'dominoSliderRate', valId: 'dominoValRate', cardId: 'dominoCardRate', val: s.interest_shock_bps, fmt: (v) => `${v > 0 ? '+' : ''}${v} bps`, kind: (v) => (v > 0 ? 'neg' : (v < 0 ? 'pos' : '')) },
            { inputId: 'dominoSliderEnergy', valId: 'dominoValEnergy', cardId: 'dominoCardEnergy', val: s.energy_shock_pct, fmt: (v) => `${v > 0 ? '+' : ''}${v}%`, kind: (v) => (v > 0 ? 'warn' : (v < 0 ? 'pos' : '')) },
            { inputId: 'dominoSliderDemand', valId: 'dominoValDemand', cardId: 'dominoCardDemand', val: s.demand_shock_pct, fmt: (v) => `${v > 0 ? '+' : ''}${v}%`, kind: (v) => (v < 0 ? 'neg' : (v > 0 ? 'pos' : '')) },
        ];

        mappings.forEach((m) => {
            const inp = document.getElementById(m.inputId);
            if (inp && Number(inp.value) !== Number(m.val)) {
                inp.value = String(m.val);
            }
            const badge = document.getElementById(m.valId);
            if (badge) {
                badge.textContent = m.fmt(Number(m.val));
                badge.classList.remove('pos', 'neg', 'warn');
                const cls = m.kind(Number(m.val));
                if (cls) badge.classList.add(cls);
            }
            const card = document.getElementById(m.cardId);
            if (card) {
                card.classList.toggle('has-shock', Number(m.val) !== 0);
            }
        });

        // Preset buttons highlight
        document.querySelectorAll('.domino-preset-btn[data-preset-id]').forEach((btn) => {
            btn.classList.toggle('active', btn.getAttribute('data-preset-id') === state.activePresetId);
        });

        const resetBtn = document.getElementById('dominoResetBtn');
        if (resetBtn) {
            resetBtn.classList.toggle('is-live-active', isZeroShock());
        }

        // Update legend scale labels
        const liveMode = isZeroShock();
        const legendMin = document.getElementById('dominoLegendMin');
        const legendMax = document.getElementById('dominoLegendMax');
        if (legendMin) legendMin.textContent = liveMode ? '-5%' : '-20%';
        if (legendMax) legendMax.textContent = liveMode ? '+5%' : '+20%';
    }

    // -----------------------------------------------------------------------
    // 7. Render Layer 2: 4 Live Summary KPIs
    // -----------------------------------------------------------------------
    function renderKpiStrip(data, filteredStocks) {
        const liveMode = isZeroShock();
        const stocks = filteredStocks && filteredStocks.length ? filteredStocks : (data.stocks || []);

        // Compute weighted index impact on visible subset
        let wSum = 0;
        let wVal = 0;
        let wDir = 0;
        let wCtg = 0;
        let posCount = 0;
        let negCount = 0;
        let neuCount = 0;

        stocks.forEach((st) => {
            const v = getStockDisplayPct(st, liveMode);
            const w = Number(st.weight || 0.5);
            wSum += w;
            wVal += v * w;
            wDir += Number(st.direct_impact_pct || 0) * w;
            wCtg += Number(st.contagion_impact_pct || 0) * w;

            const threshold = liveMode ? 0.25 : 2.0;
            if (v >= threshold) posCount++;
            else if (v <= -threshold) negCount++;
            else neuCount++;
        });

        const idxImpact = wSum > 0 ? wVal / wSum : 0;
        const dirImpact = wSum > 0 ? wDir / wSum : 0;
        const ctgImpact = wSum > 0 ? wCtg / wSum : 0;

        // Mode pill in header
        const modePill = document.getElementById('dominoModePill');
        if (modePill) {
            modePill.classList.remove('is-crisis', 'is-rally');
            if (liveMode) {
                modePill.innerHTML = '<span class="domino-mode-dot"></span><span>CANLI GÜNLÜK BIST MODU</span>';
            } else if (idxImpact >= 1.5) {
                modePill.classList.add('is-rally');
                modePill.innerHTML = `<span class="domino-mode-dot"></span><span>RALLİ SİMÜLASYONU · ${esc(data.scenario_name || 'Özel Şok')}</span>`;
            } else {
                modePill.classList.add('is-crisis');
                modePill.innerHTML = `<span class="domino-mode-dot"></span><span>KRİZ SİMÜLASYONU · ${esc(data.scenario_name || 'Özel Şok')}</span>`;
            }
        }

        const sourceChip = document.getElementById('dominoSourceChip');
        if (sourceChip) {
            const fullCnt = Number(data.full_data_count || 0);
            const liveCnt = Number(data.live_quotes_count || 0);
            const label = data._sourceMode === 'offline_local'
                ? `Çevrimdışı Yerel Motor · ${stocks.length} Hisse`
                : `Canlı Motor · ${liveCnt} Canlı Fiyat · ${fullCnt} Gerçek Bilanço`;
            sourceChip.textContent = label;
        }

        // KPI 1: Index Impact
        const idxTitle = document.getElementById('dominoKpiIndexTitle');
        if (idxTitle) {
            idxTitle.textContent = liveMode
                ? 'BIST-100 CANLI GÜNLÜK DEĞİŞİM'
                : 'BIST-100 SİMÜLE ENDEKS ETKİSİ';
        }
        const idxValEl = document.getElementById('dominoKpiIndexValue');
        if (idxValEl) {
            const cls = idxImpact > 0.05 ? 'is-pos' : (idxImpact < -0.05 ? 'is-neg' : 'is-flat');
            const arrow = idxImpact > 0.05 ? '▲' : (idxImpact < -0.05 ? '▼' : '●');
            idxValEl.className = `domino-index-impact-val ${cls}`;
            idxValEl.innerHTML = `<span class="domino-index-arrow">${arrow}</span><span>${esc(fmtSignedPct(idxImpact, 2))}</span>`;
        }
        const idxSubEl = document.getElementById('dominoKpiIndexSub');
        if (idxSubEl) {
            idxSubEl.innerHTML = liveMode
                ? `<span>Ağırlıklı Günlük Ortalama (${esc(String(stocks.length))} Hisse)</span>`
                : `<span>1. Dalga: <strong>${esc(fmtSignedPct(dirImpact, 2))}</strong></span><span>2. Domino: <strong>${esc(fmtSignedPct(ctgImpact, 2))}</strong></span>`;
        }

        // KPI 2: Positive / Negative Ratio Power Bar
        const totalN = stocks.length || 1;
        const posPct = (posCount / totalN) * 100;
        const neuPct = (neuCount / totalN) * 100;
        const negPct = (negCount / totalN) * 100;

        const ratioNumbers = document.getElementById('dominoKpiRatioNumbers');
        if (ratioNumbers) {
            ratioNumbers.innerHTML = `
                <span class="domino-ratio-pos">+${esc(String(posCount))} Pozitif</span>
                <span class="domino-ratio-mid">${esc(String(neuCount))} Nötr</span>
                <span class="domino-ratio-neg">-${esc(String(negCount))} Negatif</span>
            `;
        }
        const barPos = document.getElementById('dominoBarPos');
        const barNeu = document.getElementById('dominoBarNeu');
        const barNeg = document.getElementById('dominoBarNeg');
        if (barPos) barPos.style.width = `${posPct.toFixed(1)}%`;
        if (barNeu) barNeu.style.width = `${neuPct.toFixed(1)}%`;
        if (barNeg) barNeg.style.width = `${negPct.toFixed(1)}%`;

        // KPI 3 & 4: Top 3 Losers & Top 3 Winners (clickable chips)
        const rankedAsc = [...stocks].sort((a, b) => getStockDisplayPct(a, liveMode) - getStockDisplayPct(b, liveMode));
        const rankedDesc = [...stocks].sort((a, b) => getStockDisplayPct(b, liveMode) - getStockDisplayPct(a, liveMode));
        const losers = rankedAsc.slice(0, 3);
        const winners = rankedDesc.slice(0, 3);

        const losersEl = document.getElementById('dominoTopLosersChips');
        if (losersEl) {
            losersEl.innerHTML = losers.map((st) => {
                const v = getStockDisplayPct(st, liveMode);
                return `<button type="button" class="domino-mover-chip loser" data-focus-ticker="${esc(st.ticker)}" title="${esc(st.name)} (${esc(st.sector)}) — Haritada odakla">
                    <span class="domino-chip-dot"></span>
                    <span>${esc(st.ticker)}</span>
                    <span>${esc(fmtSignedPct(v, 1))}</span>
                </button>`;
            }).join('');
        }

        const winnersEl = document.getElementById('dominoTopWinnersChips');
        if (winnersEl) {
            winnersEl.innerHTML = winners.map((st) => {
                const v = getStockDisplayPct(st, liveMode);
                return `<button type="button" class="domino-mover-chip winner" data-focus-ticker="${esc(st.ticker)}" title="${esc(st.name)} (${esc(st.sector)}) — Haritada odakla">
                    <span class="domino-chip-dot"></span>
                    <span>${esc(st.ticker)}</span>
                    <span>${esc(fmtSignedPct(v, 1))}</span>
                </button>`;
            }).join('');
        }
    }

    // -----------------------------------------------------------------------
    // 8. Render Layer 3: 100-Company Sectoral Squarified Treemap
    // -----------------------------------------------------------------------
    function getFilteredStocks(data) {
        const all = (data && Array.isArray(data.stocks)) ? data.stocks : [];
        const q = normalizeTr(state.searchQuery).trim();
        return all.filter((st) => {
            if (state.filterScope === 'bist30' && !st.bist30) return false;
            if (!q) return true;
            return (
                normalizeTr(st.ticker).includes(q) ||
                normalizeTr(st.name).includes(q) ||
                normalizeTr(st.sector).includes(q)
            );
        });
    }

    function renderTreemap(data, filteredStocks, retryCount = 0) {
        const canvas = document.getElementById('dominoTreemapCanvas');
        if (!canvas) return;

        const rect = canvas.getBoundingClientRect();
        const width = Math.floor(rect.width || canvas.clientWidth || 0);
        const height = Math.floor(rect.height || canvas.clientHeight || 0);
        if (width < 40 || height < 40) {
            const viewEl = document.getElementById('view-domino');
            if (viewEl && viewEl.classList.contains('active') && retryCount < 6) {
                requestAnimationFrame(() => {
                    if (state.lastData === data) {
                        renderTreemap(data, filteredStocks, retryCount + 1);
                    }
                });
            }
            return;
        }

        const liveMode = isZeroShock();
        if (!filteredStocks.length) {
            canvas.innerHTML = `
                <div class="domino-empty-state">
                    <strong>Filtreyle eşleşen BIST-100 hissesi bulunamadı.</strong>
                    <span>Arama metnini temizleyerek tüm 100 şirketi görüntüleyebilirsiniz.</span>
                </div>
            `;
            return;
        }

        // Group filtered stocks by sector
        const bySector = {};
        filteredStocks.forEach((st) => {
            if (!bySector[st.sector]) bySector[st.sector] = [];
            bySector[st.sector].push(st);
        });

        const sectorItems = Object.keys(bySector).map((secName) => {
            const members = bySector[secName];
            const totalWeight = members.reduce((a, m) => a + Math.max(0.15, Number(m.weight || 0.4)), 0);
            const avgPct = totalWeight > 0
                ? members.reduce((a, m) => a + getStockDisplayPct(m, liveMode) * Math.max(0.15, Number(m.weight || 0.4)), 0) / totalWeight
                : 0;
            return {
                value: totalWeight,
                data: { sector: secName, members, totalWeight, avgPct },
            };
        });

        const sectorRects = squarifyLayout(sectorItems, 2, 2, width - 4, height - 4);
        const stockMap = {};
        filteredStocks.forEach((st) => { stockMap[st.ticker] = st; });

        // Top 3 Losers & Top 3 Winners marker sets (active in shock simulation mode)
        const topLoserSet = new Set();
        const topWinnerSet = new Set();
        if (!liveMode && data && data.summary) {
            (data.summary.top_losers || []).forEach((s) => {
                if (s && s.ticker && Number(s.total_impact_pct) < -1.0) topLoserSet.add(s.ticker);
            });
            (data.summary.top_winners || []).forEach((s) => {
                if (s && s.ticker && Number(s.total_impact_pct) > 1.0) topWinnerSet.add(s.ticker);
            });
        }

        const fragments = [];
        const pad = 2;

        sectorRects.forEach((sr) => {
            const sx = Math.round(sr.x + pad / 2);
            const sy = Math.round(sr.y + pad / 2);
            const sw = Math.max(8, Math.round(sr.w - pad));
            const sh = Math.max(8, Math.round(sr.h - pad));
            const secData = sr.data;
            const showHeader = sh >= 38 && sw >= 54;
            const headerH = showHeader ? 20 : 0;

            const avgCls = secData.avgPct > 0.05 ? 'pos' : (secData.avgPct < -0.05 ? 'neg' : 'neu');
            const headerHtml = showHeader
                ? `<div class="domino-sector-head">
                        <span class="domino-sector-name">${esc(secData.sector)}</span>
                        ${sw >= 96 ? `<span class="domino-sector-avg ${avgCls}">${esc(fmtSignedPct(secData.avgPct, 1))}</span>` : ''}
                   </div>`
                : '';

            const innerW = Math.max(4, sw - 2);
            const innerH = Math.max(4, sh - headerH - 2);
            const stockItems = secData.members.map((m) => ({
                value: Math.max(0.18, Number(m.weight || 0.4)),
                data: m,
            }));
            const tileRects = squarifyLayout(stockItems, 1, headerH + 1, innerW, innerH);

            const tilesHtml = tileRects.map((tr) => {
                const st = tr.data;
                const tx = tr.x;
                const ty = tr.y;
                const tw = Math.max(4, tr.w);
                const th = Math.max(4, tr.h);
                const pct = getStockDisplayPct(st, liveMode);
                const color = heatColorForPct(pct, liveMode);
                const isFocused = state.focusedTicker === st.ticker;

                // Adaptive non-overflowing typography based on tile pixel box
                let contentHtml = '';
                if (tw >= 96 && th >= 64) {
                    const tickerSize = Math.min(18, Math.max(11, Math.floor(Math.min(tw / 5.2, th / 3.4))));
                    const pctSize = Math.min(14, Math.max(10, Math.floor(tickerSize * 0.82)));
                    const waveBadge = (!liveMode && st.wave_order > 0)
                        ? `<span class="domino-tile-wave-tag">W${esc(String(st.wave_order))}</span>`
                        : '';
                    contentHtml = `
                        ${waveBadge}
                        <span class="domino-tile-ticker" style="font-size:${tickerSize}px;">${esc(st.ticker)}</span>
                        <span class="domino-tile-pct" style="font-size:${pctSize}px; color:${color.subFg};">${esc(fmtSignedPct(pct, 1))}</span>
                        ${th >= 82 ? `<span class="domino-tile-meta" style="color:${color.subFg};">${esc(fmtTryPrice(st.price))}</span>` : ''}
                    `;
                } else if (tw >= 52 && th >= 34) {
                    const tickerSize = Math.min(13, Math.max(9.5, Math.floor(Math.min(tw / 5.2, th / 2.8))));
                    const pctSize = Math.max(8.5, Math.floor(tickerSize * 0.86));
                    contentHtml = `
                        <span class="domino-tile-ticker" style="font-size:${tickerSize}px;">${esc(st.ticker)}</span>
                        <span class="domino-tile-pct" style="font-size:${pctSize}px; color:${color.subFg};">${esc(fmtSignedPct(pct, 1))}</span>
                    `;
                } else if (tw >= 32 && th >= 18) {
                    const tickerSize = Math.max(7.5, Math.min(10, Math.floor(Math.min(tw / 5.2, th * 0.56))));
                    const showMiniPct = th >= 26 && tw >= 38;
                    contentHtml = `
                        <span class="domino-tile-ticker" style="font-size:${tickerSize}px;">${esc(st.ticker)}</span>
                        ${showMiniPct ? `<span class="domino-tile-pct" style="font-size:${Math.max(7, tickerSize - 1)}px; color:${color.subFg};">${esc(fmtSignedPct(pct, 0))}</span>` : ''}
                    `;
                }

                const isTopLoser = topLoserSet.has(st.ticker);
                const isTopWinner = topWinnerSet.has(st.ticker);
                const ringClass = isTopLoser
                    ? ' domino-top-loser-ring'
                    : (isTopWinner ? ' domino-top-winner-ring' : '');

                return `<div class="domino-tile${isFocused ? ' is-focused' : ''}${ringClass}"
                    data-ticker="${esc(st.ticker)}"
                    data-wave-order="${esc(String(st.wave_order || 0))}"
                    style="left:${tx.toFixed(1)}px; top:${ty.toFixed(1)}px; width:${tw.toFixed(1)}px; height:${th.toFixed(1)}px; background-color:${color.bg}; color:${color.fg};"
                    role="button"
                    tabindex="0"
                    aria-label="${esc(st.ticker)} ${esc(fmtSignedPct(pct, 1))}">
                    ${contentHtml}
                </div>`;
            }).join('');

            fragments.push(`
                <div class="domino-sector-box"
                     data-sector="${esc(secData.sector)}"
                     style="left:${sx}px; top:${sy}px; width:${sw}px; height:${sh}px;">
                    ${headerHtml}
                    ${tilesHtml}
                </div>
            `);
        });

        canvas.innerHTML = fragments.join('');

        // Delegate hover / mousemove / click interactions efficiently
        canvas.onmousemove = (e) => {
            const tile = e.target.closest('.domino-tile[data-ticker]');
            if (!tile) {
                hideStockTooltip();
                return;
            }
            const t = tile.getAttribute('data-ticker');
            const st = stockMap[t];
            if (st) showStockTooltip(st, e.clientX, e.clientY);
        };
        canvas.onmouseleave = () => hideStockTooltip();
        canvas.onclick = (e) => {
            const tile = e.target.closest('.domino-tile[data-ticker]');
            if (!tile) return;
            const ticker = tile.getAttribute('data-ticker');
            const st = stockMap[ticker];
            if (!st) return;
            focusTicker(ticker, false);
            openDecisionCard(st);
            global.dispatchEvent(new CustomEvent('quantflux:domino-stock-select', { detail: { stock: st, data: state.lastData } }));
        };
        canvas.ondblclick = async (e) => {
            const tile = e.target.closest('.domino-tile[data-ticker]');
            if (!tile) return;
            const ticker = tile.getAttribute('data-ticker');
            if (!ticker) return;
            hideStockTooltip();
            if (typeof global.switchView === 'function') {
                global.switchView('view-overview', { skipRender: true });
            }
            if (typeof global.selectOrFetchBistTicker === 'function') {
                const ok = await global.selectOrFetchBistTicker(ticker);
                if (!ok && typeof global.switchView === 'function') {
                    global.switchView('view-overview');
                }
            } else if (typeof global.switchView === 'function') {
                global.switchView('view-overview');
            }
        };
    }

    // -----------------------------------------------------------------------
    // 9. Render Layer 4: Sektörel Domino Bulaşma Şeridi (#dominoContagionStrip)
    // -----------------------------------------------------------------------
    function renderContagionStrip(data) {
        const container = document.getElementById('dominoContagionStrip');
        const countBadge = document.getElementById('dominoContagionCount');
        if (!container) return;

        const liveMode = isZeroShock();
        const links = (data && Array.isArray(data.contagion_links)) ? data.contagion_links : [];

        if (liveMode || !links.length) {
            if (countBadge) countBadge.textContent = 'Beklemede (0 Aktif Zincir)';
            container.innerHTML = `
                <div class="domino-standby-banner">
                    <span>
                        <strong>Canlı Günlük BIST Modu Aktif:</strong> 2. dalga sektörel domino bulaşma zincirlerini izlemek için yukarıdan bir <strong>Hazır Kriz Senaryosu</strong> seçin veya makro şok sürgülerini kaydırın.
                    </span>
                    <button type="button" class="domino-preset-btn" data-quick-preset="stagflation">
                        ⚡ Stagflasyon Zincirini Test Et
                    </button>
                </div>
            `;
            const quickBtn = container.querySelector('[data-quick-preset]');
            if (quickBtn) {
                quickBtn.addEventListener('click', () => applyPreset('stagflation'));
            }
            return;
        }

        const sectorByName = {};
        (data.sectors || []).forEach((s) => { sectorByName[s.sector] = s; });

        // Build multi-hop chains (A -> B -> C) when B also triggers a downstream link
        const outgoingBySrc = {};
        links.forEach((lk) => {
            if (!outgoingBySrc[lk.source_sector]) outgoingBySrc[lk.source_sector] = [];
            outgoingBySrc[lk.source_sector].push(lk);
        });

        const cards = [];
        const usedPairs = new Set();
        const maxIntensity = Math.max(1, ...links.map((l) => Number(l.intensity || 0)));

        links.forEach((lk) => {
            const pairKey = `${lk.source_sector}>>${lk.target_sector}`;
            if (usedPairs.has(pairKey) || cards.length >= 6) return;
            usedPairs.add(pairKey);

            const srcAvg = sectorByName[lk.source_sector] ? sectorByName[lk.source_sector].avg_impact_pct : 0;
            const hop2List = (outgoingBySrc[lk.target_sector] || []).filter(
                (h) => h.target_sector !== lk.source_sector
            );
            const hop2 = hop2List.length ? hop2List[0] : null;
            if (hop2) {
                usedPairs.add(`${hop2.source_sector}>>${hop2.target_sector}`);
            }

            const isRally = Number(lk.impact_pct || 0) > 0;
            const srcCls = srcAvg > 0.2 ? 'pos' : (srcAvg < -0.2 ? 'neg' : '');
            const tgtCls = Number(lk.impact_pct || 0) >= 0 ? 'pos' : 'neg';
            const meterPct = clamp((Number(lk.intensity || 0) / maxIntensity) * 100, 14, 100);

            const hop2Html = hop2
                ? `<span class="domino-chain-arrow">➔</span>
                   <span class="domino-chain-node ${Number(hop2.impact_pct || 0) >= 0 ? 'pos' : 'neg'}">
                       ${esc(hop2.target_sector)} (${esc(fmtSignedPct(hop2.impact_pct, 1))})
                   </span>`
                : '';

            cards.push(`
                <div class="domino-chain-card${isRally ? ' is-rally' : ''}">
                    <div class="domino-chain-flow">
                        <span class="domino-chain-node ${srcCls}">
                            ${esc(lk.source_sector)} (${esc(fmtSignedPct(srcAvg, 1))})
                        </span>
                        <span class="domino-chain-arrow">➔</span>
                        <span class="domino-chain-node ${tgtCls}">
                            ${esc(lk.target_sector)} (${esc(fmtSignedPct(lk.impact_pct, 1))})
                        </span>
                        ${hop2Html}
                    </div>
                    <div class="domino-chain-label">${esc(lk.label)}</div>
                    <div class="domino-chain-meter">
                        <div class="domino-chain-meter-fill" style="width:${meterPct.toFixed(0)}%;"></div>
                    </div>
                </div>
            `);
        });

        if (countBadge) {
            countBadge.textContent = `${links.length} Aktif Bulaşma Bağlantısı`;
        }
        container.innerHTML = cards.join('');
    }

    // -----------------------------------------------------------------------
    // 10. Wave Replay Animation, Decision Card Drawer & Copilot Prompt Bridge
    // -----------------------------------------------------------------------
    function clearWaveTimers() {
        while (state.waveTimers.length) {
            clearTimeout(state.waveTimers.pop());
        }
    }

    function ensureStageControls() {
        // 1. Mount "▶ Domino Dalgasını Tekrar Oynat" button inside .domino-stage-head
        const stageHead = document.querySelector('#view-domino .domino-stage-head');
        if (stageHead && !document.getElementById('dominoReplayWaveBtn')) {
            const hint = stageHead.querySelector('.domino-stage-hint');
            const rightWrap = document.createElement('div');
            rightWrap.className = 'domino-stage-head-right';
            if (hint) {
                stageHead.insertBefore(rightWrap, hint);
                rightWrap.appendChild(hint);
            } else {
                stageHead.appendChild(rightWrap);
            }
            const replayBtn = document.createElement('button');
            replayBtn.type = 'button';
            replayBtn.id = 'dominoReplayWaveBtn';
            replayBtn.className = 'domino-replay-btn';
            replayBtn.title = '1. Dalga (0-250ms) ve 2. Dalga Domino Bulaşma (260-550ms) şok animasyonunu yeniden oynat';
            replayBtn.textContent = '▶ Domino Dalgasını Tekrar Oynat';
            replayBtn.addEventListener('click', () => {
                if (isZeroShock()) {
                    applyPreset('stagflation');
                    return;
                }
                playDominoWaveAnimation();
            });
            rightWrap.appendChild(replayBtn);
        }

        // 2. Mount Decision Card container below .domino-treemap-shell
        const stageCard = document.querySelector('#view-domino .domino-stage-card');
        if (stageCard && !document.getElementById('dominoDecisionCard')) {
            const card = document.createElement('div');
            card.id = 'dominoDecisionCard';
            card.className = 'domino-decision-card';
            card.setAttribute('role', 'region');
            card.setAttribute('aria-label', 'Seçili Hisse Domino Karar Kartı');
            stageCard.appendChild(card);
        }
    }

    function playDominoWaveAnimation() {
        if (isZeroShock()) return;
        const canvas = document.getElementById('dominoTreemapCanvas');
        if (!canvas) return;

        clearWaveTimers();
        const tiles = Array.from(canvas.querySelectorAll('.domino-tile[data-wave-order]'));
        tiles.forEach((tile) => {
            tile.classList.remove('domino-wave-1', 'domino-wave-2');
        });
        // Force synchronous reflow so CSS keyframes restart cleanly every time
        void canvas.offsetWidth;

        const replayBtn = document.getElementById('dominoReplayWaveBtn');
        if (replayBtn) {
            replayBtn.classList.add('is-playing');
            replayBtn.textContent = '⚡ 1. Dalga (Doğrudan Şok)...';
        }

        tiles.forEach((tile) => {
            const w = Number(tile.getAttribute('data-wave-order') || 0);
            if (w === 1) {
                tile.classList.add('domino-wave-1');
            } else if (w === 2) {
                tile.classList.add('domino-wave-2');
            }
        });

        state.waveTimers.push(setTimeout(() => {
            if (replayBtn) {
                replayBtn.textContent = '🌊 2. Dalga (Domino Bulaşması)...';
            }
        }, 260));

        state.waveTimers.push(setTimeout(() => {
            tiles.forEach((tile) => {
                tile.classList.remove('domino-wave-1', 'domino-wave-2');
            });
            if (replayBtn) {
                replayBtn.classList.remove('is-playing');
                replayBtn.textContent = '▶ Domino Dalgasını Tekrar Oynat';
            }
        }, 620));
    }

    function buildCopilotShockPrompt(stock) {
        const ticker = String(stock.ticker || 'THYAO').toUpperCase();
        const s = state.shocks;
        if (isZeroShock()) {
            return `${ticker} için güncel bilanço dayanıklılığı, Piotroski/Altman skorları ve olası makro kur/faiz şoklarına karşı duyarlılığını analiz et.`;
        }
        const parts = [];
        if (Number(s.fx_shock_pct) !== 0) {
            const v = Number(s.fx_shock_pct);
            parts.push(v > 0 ? `Dolar %${v} artar` : `Dolar %${Math.abs(v)} düşer`);
        }
        if (Number(s.interest_shock_bps) !== 0) {
            const v = Number(s.interest_shock_bps);
            parts.push(v > 0 ? `faiz ${v} bps yükselir` : `faiz ${Math.abs(v)} bps inerse`);
        }
        if (Number(s.energy_shock_pct) !== 0) {
            const v = Number(s.energy_shock_pct);
            parts.push(v > 0 ? `enerji maliyetleri %${v} sıçrar` : `enerji maliyetleri %${Math.abs(v)} düşer`);
        }
        if (Number(s.demand_shock_pct) !== 0) {
            const v = Number(s.demand_shock_pct);
            parts.push(v < 0 ? `iç talep %${Math.abs(v)} daralırsa` : `iç talep %${v} büyürse`);
        }
        const joined = parts.join(', ');
        return `${joined} ${ticker} ne olur? Bilanço etkisi ve sektörel domino riskini özetle.`;
    }

    function askCopilotAboutStockShock(stock) {
        const prompt = buildCopilotShockPrompt(stock);
        const aiLauncher = document.getElementById('ai-launcher');
        const aiChatWindow = document.getElementById('ai-chat-window');
        const aiChatInput = document.getElementById('ai-chat-input');
        const aiChatSend = document.getElementById('ai-chat-send');

        if (aiChatWindow && !aiChatWindow.classList.contains('active') && aiLauncher) {
            aiLauncher.click();
        }
        if (aiChatInput && aiChatSend) {
            aiChatInput.value = prompt;
            setTimeout(() => {
                aiChatSend.click();
            }, 90);
        } else if (typeof global.showToast === 'function') {
            global.showToast(`AI Copilot sorgusu hazır: ${prompt}`, 'info');
        }
    }

    function closeDecisionCard() {
        state.selectedStockTicker = null;
        const card = document.getElementById('dominoDecisionCard');
        if (card) {
            card.classList.remove('open');
        }
    }

    function openDecisionCard(stock) {
        if (!stock) return;
        ensureStageControls();
        const card = document.getElementById('dominoDecisionCard');
        if (!card) return;

        state.selectedStockTicker = stock.ticker;
        const liveMode = isZeroShock();
        const displayPct = getStockDisplayPct(stock, liveMode);
        const totCls = displayPct > 0.05 ? 'pos' : (displayPct < -0.05 ? 'neg' : 'neu');
        const dirCls = Number(stock.direct_impact_pct) > 0.05 ? 'pos' : (Number(stock.direct_impact_pct) < -0.05 ? 'neg' : 'neu');
        const ctgCls = Number(stock.contagion_impact_pct) > 0.05 ? 'pos' : (Number(stock.contagion_impact_pct) < -0.05 ? 'neg' : 'neu');

        const wavePillClass = liveMode
            ? ''
            : (stock.wave_order === 1 ? 'wave1' : (stock.wave_order === 2 ? 'wave2' : 'defensive'));
        const wavePillLabel = liveMode
            ? 'Canlı Günlük Mod'
            : (stock.wave_order === 1
                ? '1. Dalga · Doğrudan Darbe'
                : (stock.wave_order === 2 ? '2. Dalga · Domino Bulaşması' : 'Defansif / Fırsat'));
        const calLabel = stock.has_full_data ? '● Gerçek Bilanço Kalibreli' : '○ Sektör Profili (Canlı Çekilebilir)';

        card.innerHTML = `
            <div class="domino-dc-top">
                <div class="domino-dc-identity">
                    <div class="domino-dc-title-row">
                        <span class="domino-dc-ticker">${esc(stock.ticker)}</span>
                        <span class="domino-dc-pill">${esc(stock.bist30 ? 'BIST 30' : 'BIST 100')}</span>
                        <span class="domino-dc-pill ${wavePillClass}">${esc(wavePillLabel)}</span>
                        <span class="domino-dc-pill">${esc(stock.sector)}</span>
                    </div>
                    <div class="domino-dc-subtitle">
                        ${esc(stock.name)} · Fiyat: <strong>${esc(fmtTryPrice(stock.price))}</strong> · Ağırlık: <strong>%${esc(Number(stock.weight || 0).toFixed(2))}</strong> · ${esc(calLabel)}
                    </div>
                </div>
                <button type="button" class="domino-dc-close" id="dominoDcCloseBtn" title="Karar kartını kapat" aria-label="Kapat">×</button>
            </div>
            <div class="domino-dc-body">
                <div class="domino-dc-metrics">
                    <div class="domino-dc-metric">
                        <span>${liveMode ? 'Günlük Değişim' : 'Toplam Etki'}</span>
                        <strong class="${totCls}">${esc(fmtSignedPct(displayPct, 2))}</strong>
                    </div>
                    <div class="domino-dc-metric">
                        <span>1. Dalga (Doğrudan)</span>
                        <strong class="${dirCls}">${esc(fmtSignedPct(stock.direct_impact_pct, 2))}</strong>
                    </div>
                    <div class="domino-dc-metric">
                        <span>2. Dalga (Domino)</span>
                        <strong class="${ctgCls}">${esc(fmtSignedPct(stock.contagion_impact_pct, 2))}</strong>
                    </div>
                </div>
                <div class="domino-dc-bars">
                    ${renderBreakdownMiniBarsHtml(stock.breakdown)}
                </div>
                <div class="domino-dc-actions">
                    <button type="button" class="domino-dc-btn domino-dc-btn-primary" id="dominoDcTerminalBtn">
                        Terminalde Derin Analiz Et →
                    </button>
                    <button type="button" class="domino-dc-btn domino-dc-btn-copilot" id="dominoDcCopilotBtn">
                        🤖 AI Copilot'a Bu Şoku Sor
                    </button>
                    <button type="button" class="domino-dc-btn domino-dc-btn-boardroom" id="dominoDcBoardroomBtn">
                        ⚖️ Yatırım Kurulunu Topla
                    </button>
                </div>
            </div>
        `;

        card.classList.add('open');

        const closeBtn = card.querySelector('#dominoDcCloseBtn');
        if (closeBtn) closeBtn.addEventListener('click', closeDecisionCard);

        const termBtn = card.querySelector('#dominoDcTerminalBtn');
        if (termBtn) {
            termBtn.addEventListener('click', async () => {
                hideStockTooltip();
                if (typeof global.switchView === 'function') {
                    global.switchView('view-overview', { skipRender: true });
                }
                if (typeof global.selectOrFetchBistTicker === 'function') {
                    const ok = await global.selectOrFetchBistTicker(stock.ticker);
                    if (!ok && typeof global.switchView === 'function') {
                        global.switchView('view-overview');
                    }
                } else if (typeof global.switchView === 'function') {
                    global.switchView('view-overview');
                }
            });
        }

        const copilotBtn = card.querySelector('#dominoDcCopilotBtn');
        if (copilotBtn) {
            copilotBtn.addEventListener('click', () => {
                hideStockTooltip();
                askCopilotAboutStockShock(stock);
            });
        }

        const boardroomBtn = card.querySelector('#dominoDcBoardroomBtn');
        if (boardroomBtn) {
            boardroomBtn.addEventListener('click', () => {
                hideStockTooltip();
                const s = state.shocks || {};
                const hasActiveShock = !isZeroShock();
                const payload = {
                    ticker: stock.ticker,
                    fx_shock_pct: hasActiveShock ? Number(s.fx_shock_pct || 0) : 0,
                    interest_shock_bps: hasActiveShock ? Number(s.interest_shock_bps || 0) : 0,
                    demand_shock_pct: hasActiveShock ? Number(s.demand_shock_pct || 0) : 0,
                    custom_question: hasActiveShock ? buildCopilotShockPrompt(stock) : null,
                };
                if (global.QuantBoardroom && typeof global.QuantBoardroom.launchFromDomino === 'function') {
                    global.QuantBoardroom.launchFromDomino(payload);
                } else {
                    if (typeof global.selectOrFetchBistTicker === 'function') {
                        global.selectOrFetchBistTicker(stock.ticker);
                    }
                    if (typeof global.switchView === 'function') {
                        global.switchView('view-boardroom');
                    }
                }
            });
        }
    }

    function focusTicker(ticker, shouldScroll = true) {
        const clean = String(ticker || '').trim().toUpperCase();
        if (!clean) return;
        state.focusedTicker = clean;

        document.querySelectorAll('#dominoTreemapCanvas .domino-tile.is-focused').forEach((el) => {
            el.classList.remove('is-focused');
        });
        const tile = document.querySelector(`#dominoTreemapCanvas .domino-tile[data-ticker="${CSS.escape(clean)}"]`);
        const st = state.lastData && (state.lastData.stocks || []).find((s) => s.ticker === clean);
        if (tile) {
            tile.classList.add('is-focused');
            if (shouldScroll) {
                tile.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
            }
            if (st) {
                const r = tile.getBoundingClientRect();
                showStockTooltip(st, r.left + r.width / 2, r.top + r.height / 2);
            }
        }
        if (st && shouldScroll) {
            openDecisionCard(st);
        }
    }

    // -----------------------------------------------------------------------
    // 11. Fetch Simulation from Backend (with Instant Offline Fallback)
    // -----------------------------------------------------------------------
    function renderAll(data) {
        ensureStageControls();
        state.lastData = data;
        updateSliderVisuals();
        const filtered = getFilteredStocks(data);
        renderKpiStrip(data, filtered);
        renderTreemap(data, filtered);
        renderContagionStrip(data);

        // Keep open decision card synchronized with latest shock numbers
        if (state.selectedStockTicker) {
            const updatedStock = (data.stocks || []).find((s) => s.ticker === state.selectedStockTicker);
            if (updatedStock) {
                openDecisionCard(updatedStock);
            }
        }

        if (state.pendingWaveAnim && !isZeroShock()) {
            state.pendingWaveAnim = false;
            requestAnimationFrame(() => playDominoWaveAnimation());
        } else {
            state.pendingWaveAnim = false;
        }
    }

    async function fetchAndRenderDomino() {
        const payload = {
            fx_shock_pct: Number(state.shocks.fx_shock_pct || 0),
            interest_shock_bps: Number(state.shocks.interest_shock_bps || 0),
            energy_shock_pct: Number(state.shocks.energy_shock_pct || 0),
            demand_shock_pct: Number(state.shocks.demand_shock_pct || 0),
            scenario_name: state.scenarioName || undefined,
        };

        if (isOfflineFileProtocol()) {
            const localRes = simulateDominoLocally(payload, state.scenarioName);
            renderAll(localRes);
            return;
        }

        if (state.abortController) {
            try { state.abortController.abort(); } catch (_) { /* noop */ }
        }
        const controller = new AbortController();
        state.abortController = controller;

        try {
            const res = await fetch(`${getApiBaseUrl()}/api/terminal/domino-map`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
                signal: controller.signal,
            });
            if (!res.ok) {
                throw new Error(`HTTP ${res.status}`);
            }
            const json = await res.json();
            json._sourceMode = 'backend_live';
            renderAll(json);
        } catch (err) {
            if (err && err.name === 'AbortError') return;
            // Graceful fallback to local engine so UI never breaks
            const localRes = simulateDominoLocally(payload, state.scenarioName);
            renderAll(localRes);
        }
    }

    function scheduleSimulation(delayMs = 110) {
        updateSliderVisuals();
        if (state.debounceTimer) clearTimeout(state.debounceTimer);
        state.debounceTimer = setTimeout(() => {
            fetchAndRenderDomino();
        }, delayMs);
    }

    async function loadPresetsFromBackend() {
        if (isOfflineFileProtocol()) return;
        try {
            const res = await fetch(`${getApiBaseUrl()}/api/terminal/domino-map/presets`);
            if (!res.ok) return;
            const json = await res.json();
            if (json && Array.isArray(json.presets) && json.presets.length) {
                const shortLabels = {
                    fx_surge: 'Dolar +%30',
                    rate_hike: 'Faiz +500 bps',
                    energy_crisis: 'Enerji Krizi',
                    stagflation: 'Stagflasyon',
                    bull_rally: 'Küresel Ralli',
                };
                state.presets = json.presets.map((p) => ({
                    ...p,
                    shortLabel: shortLabels[p.id] || p.name,
                }));
            }
        } catch (_) {
            // Keep DEFAULT_PRESETS silently
        }
    }

    // -----------------------------------------------------------------------
    // 12. Actions: Presets, Custom Shocks, Reset
    // -----------------------------------------------------------------------
    function applyPreset(presetId) {
        const preset = state.presets.find((p) => p.id === presetId) || DEFAULT_PRESETS.find((p) => p.id === presetId);
        if (!preset) return;
        state.activePresetId = preset.id;
        state.scenarioName = preset.name;
        state.pendingWaveAnim = true;
        state.shocks = {
            fx_shock_pct: Number(preset.fx_shock_pct || 0),
            interest_shock_bps: Number(preset.interest_shock_bps || 0),
            energy_shock_pct: Number(preset.energy_shock_pct || 0),
            demand_shock_pct: Number(preset.demand_shock_pct || 0),
        };
        scheduleSimulation(10);
    }

    function applyShocks(shocks, scenarioName = 'Özel Makro Şok') {
        state.activePresetId = null;
        state.scenarioName = scenarioName;
        state.pendingWaveAnim = true;
        state.shocks = {
            fx_shock_pct: clamp(shocks.fx_shock_pct !== undefined ? shocks.fx_shock_pct : state.shocks.fx_shock_pct, -30, 60),
            interest_shock_bps: clamp(shocks.interest_shock_bps !== undefined ? shocks.interest_shock_bps : state.shocks.interest_shock_bps, -1000, 1500),
            energy_shock_pct: clamp(shocks.energy_shock_pct !== undefined ? shocks.energy_shock_pct : state.shocks.energy_shock_pct, -40, 80),
            demand_shock_pct: clamp(shocks.demand_shock_pct !== undefined ? shocks.demand_shock_pct : state.shocks.demand_shock_pct, -40, 30),
        };
        scheduleSimulation(10);
    }

    function resetToLiveMode() {
        state.activePresetId = null;
        state.scenarioName = null;
        state.focusedTicker = null;
        state.shocks = {
            fx_shock_pct: 0,
            interest_shock_bps: 0,
            energy_shock_pct: 0,
            demand_shock_pct: 0,
        };
        hideStockTooltip();
        scheduleSimulation(10);
    }

    // -----------------------------------------------------------------------
    // 13. Event Wiring & Lazy Initialization Hook
    // -----------------------------------------------------------------------
    function bindDomEvents() {
        // Preset buttons
        document.querySelectorAll('.domino-preset-btn[data-preset-id]').forEach((btn) => {
            btn.addEventListener('click', () => {
                applyPreset(btn.getAttribute('data-preset-id'));
            });
        });

        // Reset button
        const resetBtn = document.getElementById('dominoResetBtn');
        if (resetBtn) {
            resetBtn.addEventListener('click', () => resetToLiveMode());
        }

        // 4 Macro sliders
        const sliderDefs = [
            { id: 'dominoSliderFx', key: 'fx_shock_pct' },
            { id: 'dominoSliderRate', key: 'interest_shock_bps' },
            { id: 'dominoSliderEnergy', key: 'energy_shock_pct' },
            { id: 'dominoSliderDemand', key: 'demand_shock_pct' },
        ];
        sliderDefs.forEach((def) => {
            const el = document.getElementById(def.id);
            if (!el) return;
            el.addEventListener('input', (e) => {
                state.shocks[def.key] = Number(e.target.value || 0);
                state.activePresetId = null;
                state.scenarioName = isZeroShock() ? null : 'Özel Makro Şok';
                scheduleSimulation(90);
            });
            el.addEventListener('change', () => {
                if (!isZeroShock()) {
                    state.pendingWaveAnim = true;
                    scheduleSimulation(20);
                }
            });
        });

        // Scope filter (Tümü 100 / BIST 30)
        document.querySelectorAll('.domino-seg-btn[data-domino-scope]').forEach((btn) => {
            btn.addEventListener('click', () => {
                state.filterScope = btn.getAttribute('data-domino-scope') || 'all';
                document.querySelectorAll('.domino-seg-btn[data-domino-scope]').forEach((b) => {
                    b.classList.toggle('active', b === btn);
                });
                if (state.lastData) renderAll(state.lastData);
            });
        });

        // Search filter
        const searchEl = document.getElementById('dominoSearchInput');
        if (searchEl) {
            searchEl.addEventListener('input', (e) => {
                state.searchQuery = e.target.value || '';
                if (state.lastData) renderAll(state.lastData);
            });
        }

        // Delegated click handler on Top Losers / Top Winners chips
        const kpiStrip = document.getElementById('dominoKpiStrip');
        if (kpiStrip) {
            kpiStrip.addEventListener('click', (e) => {
                const chip = e.target.closest('[data-focus-ticker]');
                if (!chip) return;
                focusTicker(chip.getAttribute('data-focus-ticker'), true);
            });
        }

        // ResizeObserver for crisp responsive treemap reflow
        const canvas = document.getElementById('dominoTreemapCanvas');
        if (canvas && typeof ResizeObserver !== 'undefined' && !state.resizeObserver) {
            let rafId = null;
            state.resizeObserver = new ResizeObserver((entries) => {
                if (!state.lastData) return;
                const entry = entries && entries[0];
                if (entry && entry.contentRect && (entry.contentRect.width < 40 || entry.contentRect.height < 40)) {
                    return;
                }
                if (rafId) cancelAnimationFrame(rafId);
                rafId = requestAnimationFrame(() => {
                    const viewEl = document.getElementById('view-domino');
                    if (viewEl && viewEl.classList.contains('active')) {
                        renderTreemap(state.lastData, getFilteredStocks(state.lastData));
                    }
                });
            });
            state.resizeObserver.observe(canvas);
        }

        // Re-render tile colors when Dark/Light/Sepia theme changes
        if (typeof MutationObserver !== 'undefined' && !state.themeObserver) {
            state.themeObserver = new MutationObserver(() => {
                if (state.lastData) {
                    const viewEl = document.getElementById('view-domino');
                    if (viewEl && viewEl.classList.contains('active')) {
                        renderTreemap(state.lastData, getFilteredStocks(state.lastData));
                    }
                }
            });
            state.themeObserver.observe(document.body, {
                attributes: true,
                attributeFilter: ['data-theme'],
            });
        }
    }

    async function initDominoMapView() {
        const viewEl = document.getElementById('view-domino');
        if (!viewEl) return;

        if (!state.initialized) {
            state.initialized = true;
            bindDomEvents();
            updateSliderVisuals();
            state.initPromise = Promise.all([
                loadPresetsFromBackend(),
                fetchAndRenderDomino(),
            ]).finally(() => {
                state.initPromise = null;
            });
            await state.initPromise;
        } else if (state.initPromise) {
            await state.initPromise;
        } else if (state.lastData) {
            // Re-layout cleanly when switching back to the tab after resize/theme changes
            requestAnimationFrame(() => renderAll(state.lastData));
        } else {
            await fetchAndRenderDomino();
        }
    }

    global.initDominoMapView = initDominoMapView;
    global.QuantFluxDomino = {
        init: initDominoMapView,
        applyPreset,
        applyShocks,
        resetToLiveMode,
        focusTicker,
        playWaveAnimation: playDominoWaveAnimation,
        openDecisionCard: (ticker) => {
            const clean = String(ticker || '').trim().toUpperCase();
            const st = state.lastData && (state.lastData.stocks || []).find((s) => s.ticker === clean);
            if (st) openDecisionCard(st);
        },
        closeDecisionCard,
        getState: () => ({
            shocks: { ...state.shocks },
            activePresetId: state.activePresetId,
            scenarioName: state.scenarioName,
            filterScope: state.filterScope,
            focusedTicker: state.focusedTicker,
            selectedStockTicker: state.selectedStockTicker,
            isLiveDailyMode: isZeroShock(),
            lastData: state.lastData,
        }),
        rerender: () => {
            if (state.lastData) renderAll(state.lastData);
        },
    };
})(window);
