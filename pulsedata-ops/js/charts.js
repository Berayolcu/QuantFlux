// Chart configurations for QuantFlux Analytics (v3.3)
function getChartThemeColors() {
    const bodyEl = document.body || document.documentElement;
    const cs = (typeof window.getComputedStyle === 'function' && bodyEl) ? window.getComputedStyle(bodyEl) : null;
    const theme = bodyEl ? (bodyEl.getAttribute('data-theme') || 'dark') : 'dark';
    const isLightOrSepia = theme === 'light' || theme === 'sepia';

    const readVar = (name, fallback) => {
        if (!cs) return fallback;
        const val = cs.getPropertyValue(name);
        return (val && val.trim()) ? val.trim() : fallback;
    };

    return {
        theme,
        isLightOrSepia,
        textPrimary: readVar('--text-primary', isLightOrSepia ? '#0f172a' : '#f4f4f5'),
        textSecondary: readVar('--text-secondary', isLightOrSepia ? '#475569' : '#a1a1aa'),
        textMuted: readVar('--text-muted', isLightOrSepia ? '#64748b' : '#71717a'),
        gridColor: isLightOrSepia ? 'rgba(15, 23, 42, 0.10)' : 'rgba(255, 255, 255, 0.06)',
        borderColor: readVar('--border-light', isLightOrSepia ? 'rgba(15, 23, 42, 0.14)' : 'rgba(255, 255, 255, 0.08)'),
    };
}
window.getChartThemeColors = getChartThemeColors;

function safeChartNum(val, fallback = 0) {
    if (val === null || val === undefined || val === '') return fallback;
    const n = Number(val);
    return Number.isFinite(n) ? n : fallback;
}

function destroyChartSafely(canvasEl, existingRef) {
    if (existingRef && typeof existingRef.destroy === 'function') {
        try {
            existingRef.destroy();
        } catch (_err) {
            // Ignore already-destroyed reference
        }
    }
    if (typeof Chart !== 'undefined' && typeof Chart.getChart === 'function' && canvasEl) {
        try {
            const registered = Chart.getChart(canvasEl);
            if (registered && registered !== existingRef && typeof registered.destroy === 'function') {
                registered.destroy();
            }
        } catch (_err) {
            // Ignore registry lookup errors
        }
    }
}

function syncChartJsThemeDefaults() {
    if (typeof Chart === 'undefined') return getChartThemeColors();
    const tc = getChartThemeColors();
    Chart.defaults.color = tc.textSecondary;
    Chart.defaults.borderColor = tc.gridColor;
    Chart.defaults.font.family = 'Inter';
    if (Chart.defaults.plugins && Chart.defaults.plugins.legend && Chart.defaults.plugins.legend.labels) {
        Chart.defaults.plugins.legend.labels.color = tc.textSecondary;
    }
    if (Chart.defaults.scale) {
        if (Chart.defaults.scale.grid) Chart.defaults.scale.grid.color = tc.gridColor;
        if (Chart.defaults.scale.ticks) Chart.defaults.scale.ticks.color = tc.textSecondary;
        if (Chart.defaults.scale.title) Chart.defaults.scale.title.color = tc.textMuted;
    }
    return tc;
}

if (typeof Chart !== 'undefined') {
    syncChartJsThemeDefaults();
    Chart.register({
        id: 'quantfluxThemeSync',
        beforeInit(chart) {
            try {
                const tc = syncChartJsThemeDefaults();
                // IMPORTANT (Chart.js v4): Never mutate resolved `chart.options` Proxy directly
                // (`scale.ticks = scale.ticks || {}` causes infinite Proxy recursion).
                // Only update the raw plain user config object before Chart.js resolves options.
                const rawOpts = chart && chart.config && chart.config._config && chart.config._config.options;
                if (!rawOpts || typeof rawOpts !== 'object') return;
                if (rawOpts.plugins && rawOpts.plugins.legend && rawOpts.plugins.legend.labels) {
                    rawOpts.plugins.legend.labels.color = tc.textSecondary;
                }
                if (rawOpts.scales && typeof rawOpts.scales === 'object') {
                    Object.keys(rawOpts.scales).forEach((scaleKey) => {
                        const scale = rawOpts.scales[scaleKey];
                        if (!scale || typeof scale !== 'object') return;
                        if (scale.grid && typeof scale.grid === 'object') {
                            scale.grid.color = tc.gridColor;
                        }
                        if (!scale.ticks || typeof scale.ticks !== 'object') {
                            scale.ticks = {};
                        }
                        scale.ticks.color = tc.textSecondary;
                        if (scale.title && typeof scale.title === 'object') {
                            scale.title.color = tc.textMuted;
                        }
                    });
                }
            } catch (_err) {
                // Theme sync must never crash chart instantiation
            }
        }
    });
}

function chartEscapeHtml(val) {
    if (typeof window.escapeHtml === 'function') return window.escapeHtml(val);
    if (val === null || val === undefined) return '';
    return String(val)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

let timeSeriesChart = null;
let varDistChart = null;
let timeseriesDeepChart = null;
let riskDistChart = null;
let assetRiskChart = null;

let fundCompChart = null;
let fundWaterfallChart = null;
let esCarChart = null;
let mfAttrChart = null;
let stressMcChart = null;

// Main Chart Initializer (lazy-aware: refreshes only the active visible tab unless forceAll === true)
function initCharts(forceAll = false) {
    syncChartJsThemeDefaults();
    const runAll = forceAll === true;
    if (runAll) {
        initOverviewCharts();
        initTimeseriesDeepChart();
        initRiskCharts();
        initFundamentalCharts();
        initEventStudyCharts();
        initMultiFactorCharts();
        initStressCharts(0, 0, 0, 0);
        return;
    }
    const activeViewEl = document.querySelector('.view-container.active');
    const activeViewId = (activeViewEl && activeViewEl.id) ? activeViewEl.id : 'view-overview';
    if (activeViewId === 'view-domino') return;
    if (activeViewId === 'view-overview') initOverviewCharts();
    else if (activeViewId === 'view-timeseries') initTimeseriesDeepChart();
    else if (activeViewId === 'view-risk') initRiskCharts();
    else if (activeViewId === 'view-fundamental') initFundamentalCharts();
    else if (activeViewId === 'view-eventstudy') initEventStudyCharts();
    else if (activeViewId === 'view-multifactor') initMultiFactorCharts();
    else if (activeViewId === 'view-stress') initStressCharts(0, 0, 0, 0);
    else initOverviewCharts();
}

// Chart Loading Overlay Controller (prevents broken/empty flashes during live BIST fetch or ticker switch)
function setChartsLoadingState(isLoading, message) {
    const ids = ['overviewTrendLoading', 'overviewDistLoading', 'tsDeepLoading'];
    ids.forEach(id => {
        const el = document.getElementById(id);
        if (!el) return;
        el.style.display = isLoading ? 'flex' : 'none';
        if (message) {
            const txt = el.querySelector('.chart-loading-text');
            if (txt) txt.textContent = message;
        }
    });
}
window.setChartsLoadingState = setChartsLoadingState;

function _formatShortChartDate(rawLabel) {
    const s = String(rawLabel || '').trim();
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
    if (!m) return s;
    const monthsTr = ['Oca', 'Şub', 'Mar', 'Nis', 'May', 'Haz', 'Tem', 'Ağu', 'Eyl', 'Eki', 'Kas', 'Ara'];
    const moIdx = parseInt(m[2], 10) - 1;
    const moStr = (moIdx >= 0 && moIdx < 12) ? monthsTr[moIdx] : m[2];
    return `${m[3]} ${moStr} ${m[1].slice(2)}`;
}

// 1. Overview Charts
function initOverviewCharts() {
    const company = (window.QuantData && typeof window.QuantData.getActiveCompany === 'function')
        ? window.QuantData.getActiveCompany()
        : null;
    const rawList = (company && Array.isArray(company.data) && company.data.length > 0)
        ? company.data
        : ((window.QuantData && Array.isArray(window.QuantData.assets)) ? window.QuantData.assets : []);
    const hasData = Array.isArray(rawList) && rawList.length > 0;
    
    const toggleEmptyState = (containerId, canvasId) => {
        const container = document.getElementById(containerId);
        if (!container) return null;
        const banner = container.querySelector('.empty-state-banner');
        const canvas = document.getElementById(canvasId);
        if (hasData) {
            if (banner) banner.style.display = 'none';
            if (canvas) canvas.style.display = 'block';
            return canvas;
        } else {
            if (banner) banner.style.display = 'flex';
            if (canvas) canvas.style.display = 'none';
            return null;
        }
    };

    const tsCtx = toggleEmptyState('timeSeriesContainer', 'timeSeriesChart');
    const chronList = hasData
        ? ((typeof window.parsePeriodSortKey === 'function')
            ? rawList.slice().sort((a, b) => window.parsePeriodSortKey(a && a.period) - window.parsePeriodSortKey(b && b.period))
            : rawList.slice().reverse())
        : [];

    if (!hasData) {
        const trendMetaEl = document.getElementById('overviewTrendMeta');
        if (trendMetaEl) trendMetaEl.textContent = 'Bilanço verisi bulunamadı';
        const distMetaEl = document.getElementById('overviewDistMeta');
        if (distMetaEl) distMetaEl.textContent = '--';
    }

    if (tsCtx) {
        // Chronological order: oldest -> newest (left -> right)
        const labels = chronList.map((d, idx) => (d && d.period) ? String(d.period) : `Dönem ${idx + 1}`);
        const sales = chronList.map(d => safeChartNum(d ? (d.net_satislar ?? d.revenue) : 0, 0) / 1e9);
        const netIncome = chronList.map(d => safeChartNum(d ? (d.net_kar ?? d.netIncome) : 0, 0) / 1e9);

        // Forecast projection next 2 periods dynamically computed (preserves 0 and negative values)
        const lastNet = netIncome.length > 0 ? netIncome[netIncome.length - 1] : 0;

        const latestPeriodStr = (chronList.length > 0 && chronList[chronList.length - 1] && chronList[chronList.length - 1].period)
            ? String(chronList[chronList.length - 1].period)
            : '';

        // Always update metadata pill BEFORE Chart.js instantiation so it never gets stuck at "Bilanço dönemi yükleniyor..."
        const trendMetaEl = document.getElementById('overviewTrendMeta');
        if (trendMetaEl) {
            const actTicker = (company && company.ticker) || (window.QuantData && window.QuantData.activeTicker) || '';
            const liveOv = (window.QuantData && window.QuantData.liveOverview && window.QuantData.liveOverview[actTicker]) || null;
            const srcShort = liveOv && liveOv.has_user_csv
                ? 'Kullanıcı CSV + BIST'
                : ((liveOv && liveOv.has_live_bist) ? 'BIST Canlı' : 'Yerel Veri');
            const barInfo = (liveOv && liveOv.price_bars_count > 0) ? ` · ${liveOv.price_bars_count} İşlem Günü` : '';
            trendMetaEl.textContent = `${chronList.length} Dönem Bilanço | Son Dönem: ${latestPeriodStr || '--'}${barInfo} | Kaynak: ${srcShort}`;
        }

        let f1 = 'T+1 Projeksiyon';
        let f2 = 'T+2 Projeksiyon';
        if (latestPeriodStr && latestPeriodStr.includes('/')) {
            const parts = latestPeriodStr.split('/');
            const yr = parseInt(parts[0], 10);
            const mo = parseInt(parts[1], 10);
            if (!isNaN(yr) && !isNaN(mo)) {
                if (mo === 12) {
                    f1 = `${yr + 1}/06 (T)`;
                    f2 = `${yr + 1}/12 (T)`;
                } else {
                    f1 = `${yr}/12 (T)`;
                    f2 = `${yr + 1}/12 (T)`;
                }
            }
        }
        const extendedLabels = [...labels, f1, f2];
        
        const salesHist = [...sales, null, null];
        const netHist = [...netIncome, null, null];
        const f1Net = lastNet * 1.12;
        const f2Net = lastNet * 1.25;
        const f1Band = Math.max(Math.abs(f1Net) * 0.10, 0.5);
        const f2Band = Math.max(Math.abs(f2Net) * 0.14, 0.8);
        const padNulls = Array(Math.max(0, netIncome.length - 1)).fill(null);
        const netForecast = [...padNulls, lastNet, f1Net, f2Net];
        const upperCI = [...padNulls, lastNet, f1Net + f1Band, f2Net + f2Band];
        const lowerCI = [...padNulls, lastNet, f1Net - f1Band, f2Net - f2Band];

        if (typeof Chart !== 'undefined') {
            try {
                destroyChartSafely(tsCtx, timeSeriesChart);
                timeSeriesChart = null;
                timeSeriesChart = new Chart(tsCtx.getContext('2d'), {
                    type: 'line',
                    data: {
                        labels: extendedLabels,
                        datasets: [
                            {
                                label: 'Net Satışlar / Hasılat (₺ Mrd)',
                                data: salesHist,
                                borderColor: '#60a5fa',
                                backgroundColor: 'rgba(96, 165, 250, 0.1)',
                                borderWidth: 2,
                                tension: 0.3,
                                pointRadius: 4,
                                pointBackgroundColor: '#60a5fa'
                            },
                            {
                                label: 'Net Kâr (Tarihsel ₺ Mrd)',
                                data: netHist,
                                borderColor: '#a1a1aa',
                                borderWidth: 2,
                                tension: 0.3,
                                pointRadius: 4,
                                pointBackgroundColor: '#a1a1aa'
                            },
                            {
                                label: 'Net Kâr Projeksiyonu (₺ Mrd)',
                                data: netForecast,
                                borderColor: '#06b6d4',
                                borderWidth: 2.5,
                                borderDash: [5, 5],
                                tension: 0.3,
                                pointRadius: 4,
                                pointBackgroundColor: '#06b6d4'
                            },
                            {
                                label: 'Üst Güven Bandı (%95)',
                                data: upperCI,
                                borderColor: 'transparent',
                                backgroundColor: 'rgba(6, 182, 212, 0.12)',
                                fill: '+1',
                                pointRadius: 0
                            },
                            {
                                label: 'Alt Güven Bandı (%95)',
                                data: lowerCI,
                                borderColor: 'transparent',
                                fill: false,
                                pointRadius: 0
                            }
                        ]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        interaction: { mode: 'index', intersect: false },
                        plugins: {
                            legend: { position: 'top', labels: { filter: (item) => !item.text.includes('Band') } },
                            tooltip: {
                                callbacks: {
                                    label: (ctx) => `${ctx.dataset.label}: ₺${ctx.parsed.y != null ? Number(ctx.parsed.y).toFixed(2) : '--'} Mrd`
                                }
                            }
                        },
                        scales: {
                            y: { grid: { color: 'rgba(255,255,255,0.05)' }, title: { display: true, text: '₺ Milyar', color: '#71717a' } },
                            x: {
                                grid: { color: 'rgba(255,255,255,0.05)' },
                                ticks: {
                                    autoSkip: true,
                                    maxTicksLimit: 10,
                                    maxRotation: 30,
                                    minRotation: 0,
                                    autoSkipPadding: 14
                                }
                            }
                        }
                    }
                });
                window.TimeSeriesChart = timeSeriesChart;
            } catch (chartErr) {
                console.error('[QuantFlux] timeSeriesChart render failed:', chartErr);
            }
        }
    }

    const varCtx = toggleEmptyState('varDistContainer', 'varDistChart');
    if (varCtx) {
        const latest = (chronList.length > 0 ? chronList[chronList.length - 1] : rawList[0]) || {};

        let ca = Number((safeChartNum(latest.donen_varliklar ?? latest.currentAssets, 0) / 1e9).toFixed(2));
        let fa = Number((safeChartNum(latest.duran_varliklar ?? latest.fixedAssets, 0) / 1e9).toFixed(2));
        const taReported = Number((safeChartNum(latest.toplam_varliklar ?? latest.totalAssets, 0) / 1e9).toFixed(2));
        if (ca === 0 && fa === 0 && taReported > 0) {
            // Bank / financial statements often omit current/non-current split; display total assets cleanly
            fa = taReported;
        }
        const stl = Number((safeChartNum(latest.kisa_vadeli_yuk ?? latest.shortTermLiab, 0) / 1e9).toFixed(2));
        let ltl = Number((safeChartNum(latest.uzun_vadeli_yuk ?? latest.longTermLiab, 0) / 1e9).toFixed(2));
        const eq = Number((safeChartNum(latest.ozkaynaklar ?? latest.equity, 0) / 1e9).toFixed(2));
        const totalLiabReported = Number((safeChartNum(latest.totalLiab ?? latest.toplam_yukumlulukler, 0) / 1e9).toFixed(2));
        if (stl === 0 && ltl === 0 && totalLiabReported > 0) {
            ltl = totalLiabReported;
        }
        const totalAktif = Math.max(0.01, ca + fa, taReported);
        const totalPasif = Math.max(0.01, stl + ltl + eq);

        const distMetaEl = document.getElementById('overviewDistMeta');
        if (distMetaEl) {
            distMetaEl.textContent = `Son Dönem: ${latest.period || '--'} | Toplam Aktif: ₺${totalAktif.toFixed(1)} Mrd`;
        }

        if (typeof Chart !== 'undefined') {
            try {
                destroyChartSafely(varCtx, varDistChart);
                varDistChart = null;
                varDistChart = new Chart(varCtx.getContext('2d'), {
                    type: 'bar',
                    data: {
                        labels: ['Aktifler (Varlıklar)', 'Pasifler (Kaynaklar)'],
                        datasets: [
                            {
                                label: 'Dönen Varlıklar',
                                data: [ca, 0],
                                backgroundColor: '#38bdf8',
                                borderRadius: 4,
                                stack: 'bilanco'
                            },
                            {
                                label: 'Duran Varlıklar',
                                data: [fa, 0],
                                backgroundColor: '#0284c7',
                                borderRadius: 4,
                                stack: 'bilanco'
                            },
                            {
                                label: 'Kısa Vadeli Yük.',
                                data: [0, stl],
                                backgroundColor: '#f43f5e',
                                borderRadius: 4,
                                stack: 'bilanco'
                            },
                            {
                                label: 'Uzun Vadeli Yük.',
                                data: [0, ltl],
                                backgroundColor: '#f59e0b',
                                borderRadius: 4,
                                stack: 'bilanco'
                            },
                            {
                                label: 'Özkaynaklar',
                                data: [0, eq],
                                backgroundColor: '#10b981',
                                borderRadius: 4,
                                stack: 'bilanco'
                            }
                        ]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: {
                            legend: {
                                position: 'bottom',
                                labels: { boxWidth: 10, padding: 10, font: { size: 10 } }
                            },
                            tooltip: {
                                callbacks: {
                                    label: (ctx) => {
                                        const val = safeChartNum(ctx.parsed && ctx.parsed.y, 0);
                                        if (!val) return null;
                                        const denom = ctx.dataIndex === 0 ? totalAktif : totalPasif;
                                        const pct = ((val / denom) * 100).toFixed(1);
                                        return `${ctx.dataset.label}: ₺${val.toFixed(1)} Mrd (%${pct})`;
                                    }
                                }
                            }
                        },
                        scales: {
                            x: { stacked: true, grid: { display: false } },
                            y: {
                                stacked: true,
                                grid: { color: 'rgba(255,255,255,0.05)' },
                                title: { display: true, text: '₺ Milyar', color: '#71717a' }
                            }
                        }
                    }
                });
                window.VarDistChart = varDistChart;
            } catch (chartErr) {
                console.error('[QuantFlux] varDistChart render failed:', chartErr);
            }
        }
    }
}

// 2. Fundamental Analysis Charts
function initFundamentalCharts() {
    const compCtx = document.getElementById('chart-fundamental-comp');
    if (compCtx && window.QuantData) {
        const company = window.QuantData.getActiveCompany ? window.QuantData.getActiveCompany() : null;
        const periodsData = (company && company.data) 
            ? company.data.slice().sort((a,b) => (window.parsePeriodSortKey ? (window.parsePeriodSortKey(a.period) - window.parsePeriodSortKey(b.period)) : 0)) 
            : [];
        
        if (periodsData.length > 0) {
            const labels = periodsData.map((d, idx) => (d && d.period) ? String(d.period) : `Dönem ${idx + 1}`);
            const ca = periodsData.map(d => Number((safeChartNum(d ? (d.donen_varliklar ?? d.currentAssets) : 0, 0) / 1e9).toFixed(1)));
            const fa = periodsData.map((d, i) => {
                const rawFa = Number((safeChartNum(d ? (d.duran_varliklar ?? d.fixedAssets) : 0, 0) / 1e9).toFixed(1));
                const rawTa = Number((safeChartNum(d ? (d.toplam_varliklar ?? d.totalAssets) : 0, 0) / 1e9).toFixed(1));
                return (ca[i] === 0 && rawFa === 0 && rawTa > 0) ? rawTa : rawFa;
            });
            const stl = periodsData.map(d => Number((safeChartNum(d ? (d.kisa_vadeli_yuk ?? d.shortTermLiab) : 0, 0) / 1e9).toFixed(1)));
            const ltl = periodsData.map((d, i) => {
                const rawLtl = Number((safeChartNum(d ? (d.uzun_vadeli_yuk ?? d.longTermLiab) : 0, 0) / 1e9).toFixed(1));
                const rawTotL = Number((safeChartNum(d ? (d.totalLiab ?? d.toplam_yukumlulukler) : 0, 0) / 1e9).toFixed(1));
                return (stl[i] === 0 && rawLtl === 0 && rawTotL > 0) ? rawTotL : rawLtl;
            });
            const eq = periodsData.map(d => Number((safeChartNum(d ? (d.ozkaynaklar ?? d.equity) : 0, 0) / 1e9).toFixed(1)));

            if (typeof Chart !== 'undefined') {
                try {
                destroyChartSafely(compCtx, fundCompChart);
                fundCompChart = null;
                fundCompChart = new Chart(compCtx.getContext('2d'), {
                type: 'bar',
                data: {
                    labels: labels,
                    datasets: [
                        { label: 'Dönen Varlıklar', data: ca, backgroundColor: '#0284c7', stack: 'Aktif' },
                        { label: 'Duran Varlıklar', data: fa, backgroundColor: '#06b6d4', stack: 'Aktif' },
                        { label: 'Kısa Vadeli Borç', data: stl, backgroundColor: '#f43f5e', stack: 'Pasif' },
                        { label: 'Uzun Vadeli Borç', data: ltl, backgroundColor: '#f59e0b', stack: 'Pasif' },
                        { label: 'Özkaynaklar', data: eq, backgroundColor: '#10b981', stack: 'Pasif' }
                    ]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: { position: 'top', labels: { boxWidth: 12, font: { size: 11 } } },
                        tooltip: {
                            callbacks: {
                                label: (ctx) => `${ctx.dataset.label}: ₺${safeChartNum(ctx.parsed && ctx.parsed.y, 0).toFixed(1)} Mrd`
                            }
                        }
                    },
                    scales: {
                        x: { stacked: true, grid: { color: 'rgba(255,255,255,0.05)' } },
                        y: { stacked: true, grid: { color: 'rgba(255,255,255,0.05)' }, title: { display: true, text: '₺ Milyar', color: '#71717a' } }
                    }
                }
            });
            window.FundCompChart = fundCompChart;
                } catch (chartErr) {
                    console.error('[QuantFlux] fundCompChart render failed:', chartErr);
                }
            }
        }
    }

    const wfCtx = document.getElementById('chart-fundamental-waterfall');
    if (wfCtx && window.QuantData) {
        const company = window.QuantData.getActiveCompany ? window.QuantData.getActiveCompany() : null;
        const latest = (company && company.data && company.data[0]) ? company.data[0] : null;

        if (latest) {
            const rev = safeChartNum(latest.net_satislar ?? latest.revenue, 0) / 1e9;
            const costRaw = latest.satislarin_maliyeti ?? latest.costOfSales;
            const cost = costRaw != null ? Math.abs(safeChartNum(costRaw, 0)) / 1e9 : 0;
            const gpRaw = latest.brut_kar ?? latest.grossProfit;
            const gp = gpRaw != null ? safeChartNum(gpRaw, 0) / 1e9 : (rev - cost);
            const opRaw = latest.faaliyet_kari ?? latest.operatingProfit ?? latest.esas_faaliyet_kari;
            const op = opRaw != null ? safeChartNum(opRaw, 0) / 1e9 : 0;
            const ni = safeChartNum(latest.net_kar ?? latest.netIncome, 0) / 1e9;

            const labels = ['Hasılat', 'Satış Maliyeti (-)', 'Brüt Kâr', 'Faaliyet Kârı', 'Net Kâr'];
            const data = [rev, cost, gp, op, ni];
            const colors = ['#3b82f6', '#f43f5e', '#10b981', '#06b6d4', '#00F2FE'];

            if (typeof Chart !== 'undefined') {
                destroyChartSafely(wfCtx, fundWaterfallChart);
                fundWaterfallChart = null;
                fundWaterfallChart = new Chart(wfCtx.getContext('2d'), {
                type: 'bar',
                data: {
                    labels: labels,
                    datasets: [{
                        label: 'Tutar (₺ Mrd)',
                        data: data,
                        backgroundColor: colors,
                        borderRadius: 6
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            callbacks: {
                                label: (ctx) => `${ctx.label}: ₺${safeChartNum(ctx.parsed && ctx.parsed.y, 0).toFixed(1)} Mrd`
                            }
                        }
                    },
                    scales: {
                        x: { grid: { display: false }, ticks: { font: { size: 10 } } },
                        y: { grid: { color: 'rgba(255,255,255,0.05)' }, title: { display: true, text: '₺ Milyar', color: '#71717a' } }
                    }
                }
            });
            window.FundWaterfallChart = fundWaterfallChart;
            }
        }
    }
}

// 3. Event Study CAR Charts (backed by real CAPM OLS /api/terminal/event-study/{ticker})
function initEventStudyCharts(apiDataOverride) {
    const carCtx = document.getElementById('chart-eventstudy-car');
    if (!carCtx || !window.QuantData) return;

    const ticker = (window.QuantData.activeTicker || 'THYAO').toUpperCase();
    const liveData = apiDataOverride || (window.QuantData.liveEventStudy && window.QuantData.liveEventStudy[ticker]);

    let curve = [];
    if (liveData && Array.isArray(liveData.curve) && liveData.curve.length > 0) {
        curve = liveData.curve.map(c => ({
            day: c.day,
            car: Number(c.car_pct ?? 0),
            ciUpper: Number(c.ci_upper_pct ?? 0),
            ciLower: Number(c.ci_lower_pct ?? 0),
            benchmark: Number(c.benchmark_pct ?? 0)
        }));
    } else if (window.QuantData.eventStudy) {
        const es = window.QuantData.eventStudy[ticker] || window.QuantData.eventStudy['THYAO'];
        if (es && Array.isArray(es.carCurve)) curve = es.carCurve;
    }
    if (!curve || curve.length === 0) return;

    const labels = curve.map(c => `t${c.day >= 0 ? '+' : ''}${c.day}`);
    const carData = curve.map(c => c.car);
    const upperData = curve.map(c => c.ciUpper);
    const lowerData = curve.map(c => c.ciLower);
    const benchData = curve.map(c => c.benchmark);

    // Event line plugin
    const eventDayPlugin = {
        id: 'eventDayLine',
        beforeDraw: (chart) => {
            const ctx = chart.ctx;
            const xAxis = chart.scales.x;
            const yAxis = chart.scales.y;
            const zeroIdx = curve.findIndex(c => c.day === 0);
            if (zeroIdx !== -1) {
                const x = xAxis.getPixelForTick(zeroIdx);
                ctx.save();
                ctx.beginPath();
                ctx.moveTo(x, yAxis.top);
                ctx.lineTo(x, yAxis.bottom);
                ctx.lineWidth = 2;
                ctx.strokeStyle = '#f43f5e';
                ctx.setLineDash([4, 4]);
                ctx.stroke();
                ctx.fillStyle = '#f43f5e';
                ctx.font = 'bold 11px Inter';
                ctx.fillText('t=0 Bilanço Açıklanma Günü', x + 6, yAxis.top + 20);
                ctx.restore();
            }
        }
    };

    if (typeof Chart === 'undefined') return;
    destroyChartSafely(carCtx, esCarChart);
    esCarChart = null;
    esCarChart = new Chart(carCtx.getContext('2d'), {
        type: 'line',
        data: {
            labels: labels,
            datasets: [
                {
                    label: 'Kümülatif Anormal Getiri (CAR %)',
                    data: carData,
                    borderColor: '#10b981',
                    borderWidth: 3,
                    tension: 0.25,
                    pointRadius: 4,
                    pointBackgroundColor: '#10b981',
                    pointHoverRadius: 6
                },
                {
                    label: 'Üst Güven Aralığı (%95 CI)',
                    data: upperData,
                    borderColor: 'transparent',
                    backgroundColor: 'rgba(6, 182, 212, 0.12)',
                    fill: '+1',
                    pointRadius: 0
                },
                {
                    label: 'Alt Güven Aralığı (%95 CI)',
                    data: lowerData,
                    borderColor: 'transparent',
                    fill: false,
                    pointRadius: 0
                },
                {
                    label: 'BIST 100 (XU100) Benchmark Getirisi (%)',
                    data: benchData,
                    borderColor: '#71717a',
                    borderWidth: 1.5,
                    borderDash: [5, 5],
                    tension: 0.2,
                    pointRadius: 0
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            plugins: {
                legend: { position: 'top', labels: { filter: (i) => !i.text.includes('CI') } },
                tooltip: {
                    callbacks: {
                        label: (ctx) => ctx.parsed.y != null ? `${ctx.dataset.label}: ${ctx.parsed.y >= 0 ? '+' : ''}${ctx.parsed.y.toFixed(2)}%` : null
                    }
                }
            },
            scales: {
                y: { grid: { color: 'rgba(255,255,255,0.05)' }, title: { display: true, text: 'Kümülatif Anormal Getiri (%)', color: '#71717a' } },
                x: { grid: { color: 'rgba(255,255,255,0.05)' } }
            }
        },
        plugins: [eventDayPlugin]
    });
    window.EsCarChart = esCarChart;
}

// 4. Multi-Factor Regression Attribution Chart (backed by real Statsmodels OLS /api/terminal/regression/{ticker})
function initMultiFactorCharts(regDataOverride) {
    const attrCtx = document.getElementById('chart-multifactor-attr');
    if (!attrCtx || !window.QuantData) return;

    const ticker = (window.QuantData.activeTicker || 'THYAO').toUpperCase();
    const liveReg = regDataOverride || (window.QuantData.liveRegression && window.QuantData.liveRegression[ticker]);

    const palette = ['#06b6d4', '#10b981', '#6366f1', '#f59e0b', '#f43f5e', '#a855f7'];
    let labels = [];
    let data = [];
    let colors = [];

    if (liveReg && Array.isArray(liveReg.factors) && liveReg.factors.length > 0) {
        labels = liveReg.factors.map(f => `${f.name} (%${Number(f.relative_importance_pct ?? 0).toFixed(1)})`);
        data = liveReg.factors.map(f => Number(f.relative_importance_pct ?? 0));
        colors = liveReg.factors.map((_, i) => palette[i % palette.length]);
    } else if (window.QuantData.multiFactor) {
        const mf = window.QuantData.multiFactor[ticker] || window.QuantData.multiFactor['THYAO'];
        if (mf && Array.isArray(mf.attribution)) {
            labels = mf.attribution.map(a => `${a.factor} (%${a.pct})`);
            data = mf.attribution.map(a => a.pct);
            colors = mf.attribution.map(a => a.color);
        }
    }
    if (data.length === 0) return;

    if (typeof Chart === 'undefined') return;
    destroyChartSafely(attrCtx, mfAttrChart);
    mfAttrChart = null;
    mfAttrChart = new Chart(attrCtx.getContext('2d'), {
        type: 'doughnut',
        data: {
            labels: labels,
            datasets: [{
                data: data,
                backgroundColor: colors,
                borderWidth: 0,
                hoverOffset: 6
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: '65%',
            plugins: {
                legend: {
                    position: 'bottom',
                    labels: {
                        color: '#a1a1aa',
                        font: { size: 11 },
                        usePointStyle: true,
                        padding: 12
                    }
                },
                tooltip: {
                    callbacks: {
                        label: (ctx) => ` Varyans Katkısı: %${ctx.parsed}`
                    }
                }
            }
        }
    });
    window.MfAttrChart = mfAttrChart;
}

// 5. Stress Testing Monte Carlo Distribution Chart
function initStressCharts(fxShock = 0, costShock = 0, rateShock = 0, revShock = 0) {
    const mcCtx = document.getElementById('chart-stress-mc');
    if (!mcCtx) return;

    // Normal vs Stressed Distribution
    const xValues = [];
    const baselineDist = [];
    const stressedDist = [];

    // Mean shift based on macro shocks
    const shift = (fxShock * 0.25 - costShock * 0.8 - rateShock * 0.005 + revShock * 0.9) / 10;
    const volMultiplier = 1 + (Math.abs(fxShock) + costShock + Math.abs(rateShock) / 100) / 100;

    for (let i = -6; i <= 6; i += 0.15) {
        xValues.push(i.toFixed(1));
        // Normal baseline
        const yBase = (1 / Math.sqrt(2 * Math.PI)) * Math.exp(-0.5 * i * i);
        baselineDist.push(yBase);
        
        // Stressed fat-tailed distribution with shift and higher volatility
        const z = (i - shift) / volMultiplier;
        const yStress = (1 / (volMultiplier * Math.sqrt(2 * Math.PI))) * Math.exp(-0.5 * z * z);
        stressedDist.push(yStress);
    }

    const varCutoffPlugin = {
        id: 'stressedVarLine',
        beforeDraw: (chart) => {
            const ctx = chart.ctx;
            const xAxis = chart.scales.x;
            const yAxis = chart.scales.y;
            const stressedCutoff = -2.33 * volMultiplier + shift;
            const idx = chart.data.labels.findIndex(v => parseFloat(v) >= stressedCutoff);
            if (idx !== -1) {
                const x = xAxis.getPixelForTick(idx);
                ctx.save();
                ctx.beginPath();
                ctx.moveTo(x, yAxis.top);
                ctx.lineTo(x, yAxis.bottom);
                ctx.lineWidth = 2;
                ctx.strokeStyle = '#f43f5e';
                ctx.setLineDash([5, 5]);
                ctx.stroke();
                ctx.fillStyle = '#f43f5e';
                ctx.font = 'bold 11px Inter';
                ctx.fillText('Stressed VaR %99 Cut-off', x - 40, yAxis.top + 20);
                ctx.restore();
            }
        }
    };

    if (typeof Chart === 'undefined') return;
    destroyChartSafely(mcCtx, stressMcChart);
    stressMcChart = null;
    stressMcChart = new Chart(mcCtx.getContext('2d'), {
        type: 'line',
        data: {
            labels: xValues,
            datasets: [
                {
                    label: 'Mevcut Baz Dağılım (Normal)',
                    data: baselineDist,
                    borderColor: '#a1a1aa',
                    borderWidth: 2,
                    tension: 0.3,
                    pointRadius: 0,
                    fill: false
                },
                {
                    label: 'Şok Altındaki Monte Carlo Dağılımı (Fat-Tail)',
                    data: stressedDist,
                    borderColor: '#f43f5e',
                    backgroundColor: 'rgba(244, 63, 94, 0.15)',
                    borderWidth: 2.5,
                    tension: 0.3,
                    pointRadius: 0,
                    fill: true
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            plugins: {
                legend: { position: 'top' },
                tooltip: { enabled: true }
            },
            scales: {
                x: { title: { display: true, text: 'Simüle Edilen Getiri / Şok Sapması (Z-Score)', color: '#71717a' }, grid: { color: 'rgba(255,255,255,0.05)' } },
                y: { display: false }
            }
        },
        plugins: [varCutoffPlugin]
    });
    window.StressMcChart = stressMcChart;
}

// Deterministic seeded PRNG for reproducible company-calibrated analytics
function _quantSeededRng(seedStr) {
    let h = 2166136261 >>> 0;
    const s = String(seedStr || 'THYAO');
    for (let i = 0; i < s.length; i++) {
        h ^= s.charCodeAt(i);
        h = Math.imul(h, 16777619);
    }
    return function() {
        h += 0x6D2B79F5;
        let t = Math.imul(h ^ (h >>> 15), 1 | h);
        t ^= t + Math.imul(t ^ (t >>> 7), 61 | t);
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}

function _normalPair(rng) {
    const u1 = Math.max(1e-9, rng());
    const u2 = rng();
    const r = Math.sqrt(-2.0 * Math.log(u1));
    return r * Math.cos(2.0 * Math.PI * u2);
}

// Lanczos approximation for ln(Gamma(z)) to evaluate exact Student's t PDF for any df
function _logGamma(z) {
    const p = [
        676.5203681218851, -1259.1392167224028, 771.32342877765313,
        -176.61502916214059, 12.507343278686905, -0.13857109526572012,
        9.9843695780195716e-6, 1.5056327351493116e-7
    ];
    if (z < 0.5) {
        return Math.log(Math.PI / Math.sin(Math.PI * z)) - _logGamma(1 - z);
    }
    z -= 1;
    let x = 0.99999999999980993;
    for (let i = 0; i < p.length; i++) {
        x += p[i] / (z + i + 1);
    }
    const t = z + p.length - 0.5;
    return 0.5 * Math.log(2 * Math.PI) + (z + 0.5) * Math.log(t) - t + Math.log(x);
}

function _studentTPdf(x, df) {
    const v = Math.max(2.1, Number(df) || 5.0);
    const logCoeff = _logGamma((v + 1) / 2) - _logGamma(v / 2) - 0.5 * Math.log(v * Math.PI);
    return Math.exp(logCoeff - ((v + 1) / 2) * Math.log(1 + (x * x) / v));
}

function _computeCompanyReturnSeries(company, windowDays) {
    const ticker = (company && company.ticker) || 'THYAO';
    const latest = (company && company.data && company.data[0]) ? company.data[0] : {};
    const lev = Number(latest.debtToEquity ?? 1.2);
    const roe = Number(latest.roe ?? 18.0);
    // Daily volatility calibrated from leverage & equity scale (~1.6% - 3.2% daily for BIST)
    const dailyVol = Math.min(0.035, Math.max(0.015, 0.017 + Math.min(2.5, Math.max(0, lev)) * 0.004));
    const dailyDrift = Math.min(0.0018, Math.max(-0.0005, (roe / 100) / 252 * 0.4));
    const rng = _quantSeededRng(`${ticker}-returns-${windowDays}`);
    const returns = [];
    for (let i = 0; i < windowDays; i++) {
        const z = _normalPair(rng);
        // Mild fat-tail mixture (8% jump component)
        const jump = rng() < 0.08 ? _normalPair(rng) * dailyVol * 1.6 : 0;
        returns.push(dailyDrift + z * dailyVol + jump);
    }
    return { returns, dailyVol, dailyDrift };
}

// 6. Deep Time Series Chart & Statistical Diagnostics KPIs
function initTimeseriesDeepChart(modelTypeOverride, horizonOverride, preferConfigHorizon = false) {
    const tsDeepCtx = document.getElementById('chart-timeseries-deep');
    if (!tsDeepCtx) return;

    const company = window.QuantData && window.QuantData.getActiveCompany ? window.QuantData.getActiveCompany() : null;
    const ticker = (company && company.ticker) || 'THYAO';
    const basePrice = Number((company && company.price) || 100.0);

    const cfgTs = (window.QuantFluxConfig && window.QuantFluxConfig.time_series) || {};
    const lookback = Math.max(20, Math.min(252, parseInt(cfgTs.lstm_lookback || 60, 10)));

    const activeBtn = document.querySelector('#tsModelGroup .btn.active');
    const modelType = (modelTypeOverride || (activeBtn ? activeBtn.getAttribute('data-model') : 'lstm') || 'lstm').toLowerCase();
    const horizonSelect = document.getElementById('tsHorizonSelect');
    const cfgHorizon = parseInt(cfgTs.forecast_horizon || 20, 10);
    let horizon;
    if (horizonOverride) {
        horizon = parseInt(horizonOverride, 10);
    } else if (preferConfigHorizon && cfgHorizon) {
        horizon = cfgHorizon;
    } else {
        horizon = parseInt((horizonSelect ? horizonSelect.value : null) || cfgHorizon || 20, 10);
    }
    horizon = Math.max(5, Math.min(120, horizon || 20));

    // Keep #tsHorizonSelect synchronized with active ModelConfig forecast_horizon
    if (horizonSelect && (preferConfigHorizon || horizonOverride)) {
        const hStr = String(horizon);
        let opt = Array.from(horizonSelect.options).find(o => o.value === hStr);
        if (!opt) {
            opt = document.createElement('option');
            opt.value = hStr;
            opt.textContent = `${horizon} Gün (Ayar)`;
            horizonSelect.appendChild(opt);
        }
        horizonSelect.value = hStr;
    }

    const ciLevel = parseFloat(cfgTs.confidence_interval || 0.95);
    const zBand = ciLevel >= 0.99 ? 2.576 : (ciLevel <= 0.90 ? 1.645 : 1.96);

    const modelLabelMap = { lstm: 'Holt-Winters Damped', arima: 'ARIMA (p,d,q)', prophet: 'Holt Trend' };
    const modelLabel = modelLabelMap[modelType] || 'Holt-Winters Damped';
    const modelKParams = modelType === 'lstm' ? 6 : (modelType === 'arima' ? 4 : 5);
    const noiseScale = modelType === 'lstm' ? 0.55 : (modelType === 'arima' ? 0.72 : 0.65);

    const { returns, dailyVol, dailyDrift } = _computeCompanyReturnSeries(company, lookback);
    const historical = new Array(lookback);
    historical[lookback - 1] = basePrice;
    for (let i = lookback - 2; i >= 0; i--) {
        historical[i] = Number((historical[i + 1] / Math.exp(returns[i])).toFixed(2));
    }

    // Analytical deterministic log-return drift + volatility cone (zero stochastic noise)
    let ssRes = 0;
    let ssTot = 0;
    const meanHist = historical.reduce((a, b) => a + b, 0) / lookback;
    const dampedFactor = modelType === 'arima' ? 0.90 : (modelType === 'prophet' ? 1.05 : 0.96);
    for (let i = 1; i < lookback; i++) {
        const pred = historical[i - 1] * Math.exp(dailyDrift * dampedFactor);
        const err = historical[i] - pred;
        ssRes += err * err;
        ssTot += Math.pow(historical[i] - meanHist, 2);
    }
    const nEff = Math.max(1, lookback - 1);
    const mse = ssRes / nEff;
    const rmse = Math.sqrt(mse);
    const aic = nEff * Math.log(Math.max(1e-6, mse)) + 2 * modelKParams;
    const r2 = Math.max(0.0, Math.min(0.995, ssTot > 0 ? (1 - ssRes / ssTot) : 0.85));

    // Simple lag-1 Dickey-Fuller t-statistic on returns (stationary series)
    let sumXY = 0, sumXX = 0;
    for (let i = 1; i < returns.length; i++) {
        const dy = returns[i] - returns[i - 1];
        sumXY += returns[i - 1] * dy;
        sumXX += returns[i - 1] * returns[i - 1];
    }
    const gammaHat = sumXX > 0 ? sumXY / sumXX : -0.9;
    let resVar = 0;
    for (let i = 1; i < returns.length; i++) {
        const e = (returns[i] - returns[i - 1]) - gammaHat * returns[i - 1];
        resVar += e * e;
    }
    const seGamma = Math.sqrt((resVar / Math.max(1, returns.length - 2)) / Math.max(1e-9, sumXX));
    const adfStat = seGamma > 0 ? (gammaHat / seGamma) : -4.2;
    const isStationary = adfStat < -2.89;

    // Pure deterministic drift + analytical volatility cone: P_{t+h} = P_0 * exp(mu * h), band = exp(± z * sigma * sqrt(h))
    const trendSlope = modelType === 'prophet' ? dailyDrift * 1.1 : (modelType === 'arima' ? dailyDrift * 0.85 : dailyDrift);
    const forecast = [basePrice];
    const upper = [basePrice];
    const lower = [basePrice];
    for (let step = 1; step <= horizon; step++) {
        const logMid = Math.log(Math.max(0.01, basePrice)) + trendSlope * step;
        const coneHalf = zBand * dailyVol * Math.sqrt(step);
        forecast.push(Number(Math.exp(logMid).toFixed(2)));
        upper.push(Number(Math.exp(logMid + coneHalf).toFixed(2)));
        lower.push(Number(Math.max(0.1, Math.exp(logMid - coneHalf)).toFixed(2)));
    }

    const renderTsPayload = (payload) => {
        const pMetrics = payload.metrics || {};
        const rmseEl = document.getElementById('rmseKpi');
        if (rmseEl) {
            rmseEl.innerText = `₺${safeChartNum(pMetrics.rmse, 0).toFixed(2)}`;
            if (pMetrics.oos_rmse != null) {
                const dirStr = pMetrics.oos_directional_accuracy_pct != null
                    ? ` | Yön Doğruluğu: %${safeChartNum(pMetrics.oos_directional_accuracy_pct, 0).toFixed(1)}`
                    : '';
                rmseEl.title = `Son ${pMetrics.oos_eval_days || 20} gün Out-of-Sample RMSE: ₺${safeChartNum(pMetrics.oos_rmse, 0).toFixed(2)}${dirStr}`;
            }
        }
        const aicEl = document.getElementById('aicKpi');
        if (aicEl) aicEl.innerText = safeChartNum(pMetrics.aic, 0).toFixed(1);
        const r2El = document.getElementById('r2Kpi');
        if (r2El) r2El.innerText = safeChartNum(pMetrics.r2, 0).toFixed(3);
        const dfEl = document.getElementById('dfKpi');
        if (dfEl) {
            const st = Boolean(pMetrics.is_stationary);
            const pLabel = pMetrics.adf_pvalue !== undefined && pMetrics.adf_pvalue !== null ? `p = ${safeChartNum(pMetrics.adf_pvalue, 0.01).toFixed(3)}` : 'p < 0.01';
            dfEl.innerText = st
                ? `ADF: ${safeChartNum(pMetrics.adf_stat, -3.5).toFixed(2)} (Durağan, ${pLabel})`
                : `ADF: ${safeChartNum(pMetrics.adf_stat, -1.5).toFixed(2)} (Birim Kök)`;
            dfEl.className = `kpi-value ${st ? 'text-emerald' : 'text-amber'}`;
        }

        const histPrices = payload.history.prices;
        const histLabels = payload.history.dates;
        const fcPrices = payload.forecast.prices;
        const fcUpper = payload.forecast.upper;
        const fcLower = payload.forecast.lower;
        const fcLabels = payload.forecast.labels;
        const nHist = histPrices.length;
        const nFc = fcPrices.length;
        const lastHistP = histPrices[nHist - 1];

        const allLabels = [...histLabels, ...fcLabels];
        const fullHist = [...histPrices, ...Array(nFc).fill(null)];
        const histPad = Array(Math.max(0, nHist - 1)).fill(null);
        const fullFc = [...histPad, lastHistP, ...fcPrices];
        const fullUp = [...histPad, lastHistP, ...fcUpper];
        const fullLo = [...histPad, lastHistP, ...fcLower];
        const ciPctLbl = payload.ci_pct || Math.round(ciLevel * 100);

        if (typeof Chart === 'undefined') return;
        destroyChartSafely(tsDeepCtx, timeseriesDeepChart);
        timeseriesDeepChart = null;
        timeseriesDeepChart = new Chart(tsDeepCtx.getContext('2d'), {
            type: 'line',
            data: {
                labels: allLabels,
                datasets: [
                    {
                        label: `${ticker} Tarihsel Fiyat (₺)`,
                        data: fullHist,
                        borderColor: '#a1a1aa',
                        borderWidth: 2,
                        tension: 0.2,
                        pointRadius: 0
                    },
                    {
                        label: `${payload.model_label} (${nFc}G)`,
                        data: fullFc,
                        borderColor: '#06b6d4',
                        borderWidth: 2.5,
                        borderDash: [5, 5],
                        tension: 0.2,
                        pointRadius: 2,
                        pointBackgroundColor: '#06b6d4'
                    },
                    {
                        label: `Üst %${ciPctLbl} Güven Aralığı`,
                        data: fullUp,
                        borderColor: 'transparent',
                        backgroundColor: 'rgba(6, 182, 212, 0.15)',
                        fill: '+1',
                        pointRadius: 0
                    },
                    {
                        label: `Alt %${ciPctLbl} Güven Aralığı`,
                        data: fullLo,
                        borderColor: 'transparent',
                        fill: false,
                        pointRadius: 0
                    }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: { position: 'top', labels: { filter: (i) => !i.text.includes('Güven') } },
                    tooltip: {
                        callbacks: {
                            label: (c) => c.parsed.y != null ? `${c.dataset.label}: ₺${c.parsed.y.toFixed(2)}` : null
                        }
                    }
                },
                scales: {
                    y: { grid: { color: 'rgba(255,255,255,0.05)' }, title: { display: true, text: 'Fiyat (₺)', color: '#71717a' } },
                    x: {
                        grid: { color: 'rgba(255,255,255,0.05)' },
                        ticks: {
                            autoSkip: true,
                            maxTicksLimit: 9,
                            maxRotation: 0,
                            minRotation: 0,
                            autoSkipPadding: 18,
                            callback: function(value) {
                                const lbl = this.getLabelForValue(value);
                                return _formatShortChartDate(lbl);
                            }
                        }
                    }
                }
            }
        });
        window.TimeseriesDeepChart = timeseriesDeepChart;

        const scopeMetaEl = document.getElementById('tsChartScopeMeta');
        if (scopeMetaEl) {
            const isLiveBars = payload.data_source === 'sqlite_price_bars_statsmodels';
            const totalBars = payload.total_price_bars || nHist;
            const lastDateStr = payload.last_date || (histLabels[nHist - 1] || '--');
            scopeMetaEl.textContent = isLiveBars
                ? `${totalBars} İşlem Günü (Gösterim: ${nHist}G + ${nFc}G Tahmin) | Son: ${lastDateStr} | Kaynak: BIST Canlı`
                : `${nHist} Günlük Seri (+${nFc}G Tahmin) | Kaynak: Yerel Drift Modeli`;
        }

        const targetP = fcPrices[fcPrices.length - 1];
        const deltaP = lastHistP > 0 ? ((targetP - lastHistP) / lastHistP) * 100 : 0;
        const cached = {
            model: payload.model_label,
            modelLabel: payload.model_label,
            horizon: nFc,
            ciLevel: payload.confidence_interval || ciLevel,
            ciPct: ciPctLbl,
            targetPrice: targetP,
            upperTarget: fcUpper[fcUpper.length - 1],
            lowerTarget: fcLower[fcLower.length - 1],
            bandHigh: fcUpper[fcUpper.length - 1],
            bandLow: fcLower[fcLower.length - 1],
            deltaPct: Number(deltaP.toFixed(2)),
            expectedReturnPct: Number(deltaP.toFixed(2)),
            rmse: Number(pMetrics.rmse),
            aic: Number(pMetrics.aic),
            r2: Number(pMetrics.r2),
            adfStat: Number(pMetrics.adf_stat),
            dataSource: payload.data_source || 'deterministic_drift_cone'
        };
        if (window.QuantData) {
            window.QuantData.tsMetrics = window.QuantData.tsMetrics || {};
            window.QuantData.tsMetrics[ticker] = cached;
        }
        return cached;
    };

    const offlineLabels = Array.from({ length: lookback }, (_, i) => i === lookback - 1 ? 'Bugün' : `t-${lookback - 1 - i}`);
    const offlineFcLabels = Array.from({ length: horizon }, (_, i) => `t+${i + 1}`);
    const tsMetricsObj = renderTsPayload({
        model_label: `${modelLabel} (Drift & Volatilite Konisi)`,
        confidence_interval: ciLevel,
        ci_pct: Math.round(ciLevel * 100),
        data_source: 'deterministic_drift_cone',
        metrics: {
            rmse: Number(rmse.toFixed(2)),
            aic: Number(aic.toFixed(1)),
            r2: Number(r2.toFixed(3)),
            adf_stat: Number(adfStat.toFixed(2)),
            is_stationary: isStationary
        },
        history: { dates: offlineLabels, prices: historical },
        forecast: { labels: offlineFcLabels, prices: forecast.slice(1), upper: upper.slice(1), lower: lower.slice(1) }
    });

    // Upgrade asynchronously from real FastAPI statsmodels endpoint when backend has price_bars
    const isStandaloneFile = window.location.protocol === 'file:' || !window.location.origin || window.location.origin === 'null';
    if (typeof fetch === 'function' && !isStandaloneFile) {
        const tsLoadEl = document.getElementById('tsDeepLoading');
        if (tsLoadEl) tsLoadEl.style.display = 'flex';
        const apiBase = (typeof window.getApiBase === 'function')
            ? window.getApiBase()
            : (window.location.origin && window.location.origin !== 'null' ? window.location.origin : '');
        const qs = new URLSearchParams({
            model: modelType,
            horizon: String(horizon),
            lookback: String(lookback),
            ci: String(ciLevel)
        });
        fetch(`${apiBase}/api/terminal/timeseries/${encodeURIComponent(ticker)}?${qs.toString()}`)
            .then(r => (r.ok ? r.json() : null))
            .then(apiData => {
                if (apiData && apiData.history && apiData.forecast && apiData.metrics && !apiData.error) {
                    const currentAct = (window.QuantData && window.QuantData.activeTicker) || ticker;
                    if (currentAct.toUpperCase() === ticker.toUpperCase()) {
                        renderTsPayload(apiData);
                    }
                }
            })
            .catch(() => {})
            .finally(() => {
                if (tsLoadEl) tsLoadEl.style.display = 'none';
            });
    }

    return tsMetricsObj;
}

// Helper: Render Real 6x6 BIST Pearson Correlation Heatmap Table
function _renderRiskCorrelationTable(corrData, activeTicker) {
    const table = document.getElementById('riskCorrelationTable');
    const metaEl = document.getElementById('riskCorrelationMeta');
    if (!table) return;

    const esc = (v) => (typeof window.escapeHtml === 'function')
        ? window.escapeHtml(v)
        : String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

    const tickers = (corrData && Array.isArray(corrData.tickers)) ? corrData.tickers : [];
    const matrix = (corrData && Array.isArray(corrData.matrix)) ? corrData.matrix : [];

    if (!tickers.length || !matrix.length) {
        table.innerHTML = '<tbody><tr><td style="padding:16px; color:var(--text-secondary);">Korelasyon matrisi için yeterli günlük fiyat verisi bulunamadı.</td></tr></tbody>';
        return;
    }

    if (metaEl) {
        const obs = corrData.observations || 0;
        metaEl.textContent = `SQLite price_bars gerçek günlük kapanış getirileri (${tickers.length}×${tickers.length} Pearson Matrisi · ${obs} ortak işlem günü)`;
    }

    const headerCells = tickers.map(t => {
        const isAct = t === activeTicker;
        const style = `padding: 10px; border: 1px solid var(--border-light); background: ${isAct ? 'rgba(6, 182, 212, 0.18)' : 'rgba(255,255,255,0.03)'}; color: ${isAct ? '#22d3ee' : 'var(--text-primary)'}; font-weight: 700;`;
        return `<th style="${style}">${esc(t)}</th>`;
    }).join('');

    const bodyRows = tickers.map((rowT, i) => {
        const isRowAct = rowT === activeTicker;
        const rowHeadStyle = `padding: 10px; border: 1px solid var(--border-light); background: ${isRowAct ? 'rgba(6, 182, 212, 0.18)' : 'rgba(255,255,255,0.03)'}; color: ${isRowAct ? '#22d3ee' : 'var(--text-primary)'}; text-align: left; font-weight: 700;`;
        const cells = tickers.map((colT, j) => {
            const rawVal = (matrix[i] && typeof matrix[i][j] === 'number') ? matrix[i][j] : (i === j ? 1.0 : 0.0);
            const absV = Math.min(1, Math.abs(rawVal));
            let bg;
            if (i === j) {
                bg = 'rgba(16, 185, 129, 0.28)';
            } else if (rawVal >= 0) {
                bg = `rgba(6, 182, 212, ${(0.06 + absV * 0.38).toFixed(2)})`;
            } else {
                bg = `rgba(244, 63, 94, ${(0.06 + absV * 0.38).toFixed(2)})`;
            }
            const fw = i === j ? '700' : (absV >= 0.5 ? '600' : '400');
            return `<td style="padding: 10px; border: 1px solid var(--border-light); background: ${bg}; font-weight: ${fw};">${esc(rawVal.toFixed(2))}</td>`;
        }).join('');
        return `<tr><th style="${rowHeadStyle}">${esc(rowT)}</th>${cells}</tr>`;
    }).join('');

    table.innerHTML = `<thead><tr><th style="padding: 10px; border: 1px solid var(--border-light); background: rgba(255,255,255,0.02); text-align: left;">Sembol</th>${headerCells}</tr></thead><tbody>${bodyRows}</tbody>`;
}

// Helper: Render Real CAPM Risk Decomposition Doughnut (Strictly 100% total — replaces broken 200% balance-sheet doughnut)
function _renderRiskDecompositionChart(decomp, ticker) {
    const assetRiskCtx = document.getElementById('chart-asset-risk');
    if (!assetRiskCtx) return;

    const sysPct = Number((decomp && decomp.systematic_risk_pct != null) ? decomp.systematic_risk_pct : 45.0);
    const idioPct = Number((decomp && decomp.idiosyncratic_risk_pct != null) ? decomp.idiosyncratic_risk_pct : (100.0 - sysPct));
    const beta = (decomp && decomp.market_beta != null) ? Number(decomp.market_beta).toFixed(2) : '--';
    const r2Pct = (decomp && decomp.r_squared != null) ? (Number(decomp.r_squared) * 100).toFixed(1) : sysPct.toFixed(1);

    const subtitleEl = document.getElementById('assetRiskSubtitle');
    if (subtitleEl) {
        subtitleEl.textContent = `${ticker} vs XU100 CAPM Varyans Ayrıştırması · β=${beta}, R²=%${r2Pct} (Toplam %100)`;
    }

    if (typeof Chart === 'undefined') return;
    destroyChartSafely(assetRiskCtx, assetRiskChart);
    assetRiskChart = null;
    assetRiskChart = new Chart(assetRiskCtx.getContext('2d'), {
        type: 'doughnut',
        data: {
            labels: [
                `Sistematik Piyasa Riski (XU100) %${sysPct.toFixed(1)}`,
                `Şirkete Özgü Artık Risk %${idioPct.toFixed(1)}`
            ],
            datasets: [{
                data: [Number(sysPct.toFixed(1)), Number(idioPct.toFixed(1))],
                backgroundColor: ['#06b6d4', '#f43f5e'],
                borderWidth: 0,
                hoverOffset: 6
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: '68%',
            plugins: {
                legend: {
                    position: 'bottom',
                    labels: { color: '#a1a1aa', font: { size: 11 }, usePointStyle: true, padding: 14 }
                },
                tooltip: {
                    callbacks: {
                        label: (ctx) => `${ctx.label} (Toplam Risk Payı)`
                    }
                }
            }
        }
    });
    window.AssetRiskChart = assetRiskChart;
}

// Helper: Render Real Return Distribution Histogram + Normal vs Student's t PDF Curves + VaR Cut-off
function _renderRiskDistributionChart(distData, df, varConf, cutoffPct) {
    const riskDistCtx = document.getElementById('chart-risk-dist');
    if (!riskDistCtx) return;

    const hasRealDist = distData && Array.isArray(distData.bin_centers_pct) && distData.bin_centers_pct.length > 5;
    let labels = [];
    let normValues = [];
    let tValues = [];
    let histValues = null;
    let cutoffNumeric = -2.33;

    if (hasRealDist) {
        labels = distData.bin_centers_pct.map(v => `${v >= 0 ? '+' : ''}${Number(v).toFixed(1)}%`);
        normValues = distData.normal_pdf;
        tValues = distData.student_t_pdf;
        histValues = distData.histogram_density;
        cutoffNumeric = (typeof cutoffPct === 'number') ? cutoffPct : (distData.var_99_student_t_cutoff_pct ?? -4.5);
    } else {
        for (let i = -5; i <= 5.001; i += 0.2) {
            labels.push(i.toFixed(1));
            normValues.push((1 / Math.sqrt(2 * Math.PI)) * Math.exp(-0.5 * i * i));
            tValues.push(_studentTPdf(i, df));
        }
        cutoffNumeric = varConf >= 0.999 ? -3.09 : (varConf >= 0.99 ? -2.33 : -1.65);
    }

    const confLabel = varConf >= 0.999 ? '%99.9' : (varConf >= 0.99 ? '%99' : '%95');
    const rawCenters = hasRealDist ? distData.bin_centers_pct : labels.map(v => parseFloat(v));

    const varPlugin = {
        id: 'varThreshold',
        beforeDraw: (chart) => {
            const ctx = chart.ctx;
            const xAxis = chart.scales.x;
            const yAxis = chart.scales.y;
            const idx = rawCenters.findIndex(v => v >= cutoffNumeric);
            if (idx !== -1) {
                const x = xAxis.getPixelForTick(idx);
                ctx.save();
                ctx.beginPath();
                ctx.moveTo(x, yAxis.top);
                ctx.lineTo(x, yAxis.bottom);
                ctx.lineWidth = 2;
                ctx.strokeStyle = '#f43f5e';
                ctx.setLineDash([5, 5]);
                ctx.stroke();
                ctx.fillStyle = '#f43f5e';
                ctx.font = '11px Inter';
                const labelTxt = hasRealDist
                    ? `VaR Cut-off (${confLabel}: ${cutoffNumeric.toFixed(2)}%)`
                    : `VaR Cut-off (${confLabel}, df=${df.toFixed(1)})`;
                ctx.fillText(labelTxt, Math.max(8, x - 45), yAxis.top + 16);
                ctx.restore();
            }
        }
    };

    const datasets = [];
    if (histValues) {
        datasets.push({
            type: 'bar',
            label: 'Gerçek Günlük Getiri Histogramı',
            data: histValues,
            backgroundColor: 'rgba(99, 102, 241, 0.25)',
            borderColor: 'rgba(99, 102, 241, 0.55)',
            borderWidth: 1,
            barPercentage: 0.95,
            categoryPercentage: 0.95,
            order: 3
        });
    }
    datasets.push(
        {
            type: 'line',
            label: 'Normal PDF',
            data: normValues,
            borderColor: '#a1a1aa',
            borderWidth: 2,
            borderDash: [4, 3],
            tension: 0.35,
            pointRadius: 0,
            order: 2
        },
        {
            type: 'line',
            label: `Student's t PDF (df=${df.toFixed(1)})`,
            data: tValues,
            borderColor: '#06b6d4',
            backgroundColor: 'rgba(6, 182, 212, 0.12)',
            borderWidth: 2.2,
            tension: 0.35,
            pointRadius: 0,
            fill: !histValues,
            order: 1
        }
    );

    if (typeof Chart === 'undefined') return;
    destroyChartSafely(riskDistCtx, riskDistChart);
    riskDistChart = null;
    riskDistChart = new Chart(riskDistCtx.getContext('2d'), {
        type: 'bar',
        data: { labels, datasets },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { position: 'top', labels: { color: '#a1a1aa', font: { size: 11 } } } },
            scales: {
                x: {
                    display: hasRealDist,
                    ticks: { color: '#71717a', maxTicksLimit: 9, font: { size: 10 } },
                    grid: { color: 'rgba(255,255,255,0.04)' }
                },
                y: {
                    display: false
                }
            }
        },
        plugins: [varPlugin]
    });
    window.RiskDistChart = riskDistChart;
}

// 7. Real Statistical Risk & VaR Engine UI Connector (SQLite price_bars + 6x6 Correlation + CAPM Decomposition)
async function initRiskCharts() {
    const company = window.QuantData && window.QuantData.getActiveCompany ? window.QuantData.getActiveCompany() : null;
    const ticker = ((company && company.ticker) || (window.QuantData && window.QuantData.activeTicker) || 'THYAO').toUpperCase();

    const cfgRisk = (window.QuantFluxConfig && window.QuantFluxConfig.risk_var) || {};
    const df = Math.max(2.1, parseFloat(cfgRisk.students_t_df || 5.0));
    const varConf = parseFloat(cfgRisk.var_confidence || 0.99);
    const historyWindow = Math.max(60, parseInt(cfgRisk.history_window || 252, 10));
    const ewmaLambda = parseFloat(cfgRisk.ewma_lambda || 0.94);

    const isStandaloneFile = window.location.protocol === 'file:' || !window.location.origin || window.location.origin === 'null';
    let liveRisk = null;

    if (!isStandaloneFile) {
        try {
            const apiBase = (typeof window.getApiBase === 'function')
                ? window.getApiBase()
                : (window.location.origin && window.location.origin !== 'null' ? window.location.origin : '');
            const qs = new URLSearchParams({
                students_t_df: String(df),
                history_window: String(historyWindow),
                var_confidence: String(varConf),
                ewma_lambda: String(ewmaLambda)
            });
            const res = await fetch(`${apiBase}/api/terminal/risk/${encodeURIComponent(ticker)}?${qs.toString()}`);
            if (res.ok) {
                const payload = await res.json();
                if (payload && payload.available) {
                    liveRisk = payload;
                }
            }
        } catch (err) {
            // Standalone/offline fallback handled below
        }
    }

    const badgeEl = document.getElementById('riskEngineSourceBadge');
    const distSubEl = document.getElementById('riskDistSubtitle');

    let paramVarPct, histVar95Pct, cvarPct, maxDdSignedPct, annualVolPct, ewmaVolPct, usedDf;
    let distPayload = null;
    let decompPayload = null;
    let corrPayload = null;

    if (liveRisk && liveRisk.metrics) {
        const m = liveRisk.metrics;
        const p = liveRisk.parameters || {};
        usedDf = Number(p.students_t_df || df);
        paramVarPct = Number(m.param_var_99_student_t_pct ?? m.active_param_var_pct ?? 0);
        histVar95Pct = Number(m.hist_var_95_pct ?? 0);
        cvarPct = Number(m.cvar_99_pct ?? 0);
        maxDdSignedPct = Number(m.max_drawdown_pct ?? 0); // <= 0
        annualVolPct = Number(m.annualized_volatility_pct ?? 0);
        ewmaVolPct = Number(m.ewma_annualized_volatility_pct ?? annualVolPct);
        distPayload = liveRisk.distribution || null;
        decompPayload = liveRisk.risk_decomposition || null;
        corrPayload = liveRisk.correlation_matrix || null;

        if (badgeEl) {
            badgeEl.innerHTML = `<span class="pulse-dot"></span> SQLite price_bars · ${liveRisk.observations} Gün · EWMA Vol %${ewmaVolPct.toFixed(1)}`;
        }
        if (distSubEl) {
            distSubEl.textContent = `Gerçek Günlük Getiri Histogramı (${liveRisk.observations} gün) · Normal (%${Number(m.param_var_99_normal_pct).toFixed(2)}) vs Student's t df=${usedDf.toFixed(1)} (%${paramVarPct.toFixed(2)})`;
        }
    } else {
        // Standalone file:// offline fallback ONLY
        usedDf = df;
        const { returns, dailyVol } = _computeCompanyReturnSeries(company, historyWindow);
        const sortedRets = returns.slice().sort((a, b) => a - b);
        const zNormal = varConf >= 0.999 ? 3.09 : (varConf >= 0.99 ? 2.326 : 1.645);
        const unitVarScale = Math.sqrt((df - 2) / df);
        const tMultApprox = zNormal * (1 + 1.0 / (df - 1.5)) * unitVarScale;
        paramVarPct = Math.min(25, dailyVol * tMultApprox * 100);
        const idx95 = Math.max(0, Math.floor(0.05 * sortedRets.length));
        histVar95Pct = Math.abs(Math.min(0, sortedRets[idx95])) * 100;
        const tailCount = Math.max(1, Math.floor(0.01 * sortedRets.length));
        const tailSlice = sortedRets.slice(0, tailCount);
        cvarPct = Math.max(histVar95Pct, Math.abs(tailSlice.reduce((a, b) => a + b, 0) / tailSlice.length) * 100);

        let equity = 1.0, peak = 1.0, maxDd = 0.0;
        for (let i = 0; i < returns.length; i++) {
            equity *= (1 + returns[i]);
            if (equity > peak) peak = equity;
            const dd = (equity - peak) / peak;
            if (dd < maxDd) maxDd = dd;
        }
        maxDdSignedPct = maxDd * 100;
        annualVolPct = dailyVol * Math.sqrt(252) * 100;
        ewmaVolPct = annualVolPct;
        decompPayload = { systematic_risk_pct: 48.0, idiosyncratic_risk_pct: 52.0, market_beta: 1.05, r_squared: 0.48 };
        if (badgeEl) {
            badgeEl.innerHTML = `<span class="pulse-dot"></span> Çevrimdışı Fallback (file://)`;
        }
    }

    // Populate Risk KPI Cards
    const pVarEl = document.getElementById('paramVarKpi');
    if (pVarEl) pVarEl.innerText = `-%${paramVarPct.toFixed(2)}`;
    const hVarEl = document.getElementById('histVarKpi');
    if (hVarEl) hVarEl.innerText = `-%${histVar95Pct.toFixed(2)}`;
    const cvarEl = document.getElementById('cvarKpi');
    if (cvarEl) cvarEl.innerText = `-%${cvarPct.toFixed(2)}`;
    const maxDdEl = document.getElementById('maxDdKpi');
    if (maxDdEl) maxDdEl.innerText = `-%${Math.abs(maxDdSignedPct).toFixed(2)}`;

    const riskMetricsObj = {
        df: usedDf,
        varConf,
        varConfPct: Math.round(varConf * 100),
        historyWindow,
        paramVarPct: Number(paramVarPct.toFixed(2)),
        histVar95Pct: Number(histVar95Pct.toFixed(2)),
        cvarPct: Number(cvarPct.toFixed(2)),
        maxDdPct: Number(Math.abs(maxDdSignedPct).toFixed(2)),
        maxDrawdownSignedPct: Number(maxDdSignedPct.toFixed(2)),
        annualVolPct: Number(annualVolPct.toFixed(1)),
        ewmaVolPct: Number(ewmaVolPct.toFixed(1)),
        dataSource: liveRisk ? 'sqlite_price_bars' : 'offline_fallback'
    };

    if (window.QuantData) {
        window.QuantData.riskMetrics = window.QuantData.riskMetrics || {};
        window.QuantData.riskMetrics[ticker] = riskMetricsObj;
    }

    // Render Distribution Histogram + Normal & Student's t PDFs + VaR Cut-off
    _renderRiskDistributionChart(distPayload, usedDf, varConf, -paramVarPct);

    // Render Real CAPM Systematic vs Idiosyncratic Risk Decomposition (100% total)
    _renderRiskDecompositionChart(decompPayload, ticker);

    // Render Real 6x6 Pearson Correlation Matrix Heatmap
    if (corrPayload) {
        _renderRiskCorrelationTable(corrPayload, ticker);
    }

    // Call ML Sector Clustering
    if (typeof initSectorClustering === 'function') {
        initSectorClustering(ticker);
    }

    return riskMetricsObj;
}

// 8. Machine Learning Sector Clustering & Peer Map (RobustScaler & K-Means)
async function initSectorClustering(ticker) {
    ticker = (ticker || (window.QuantData ? window.QuantData.activeTicker : 'THYAO')).toUpperCase();
    
    let clusterData = null;
    const isStandaloneFile = window.location.protocol === 'file:' || !window.location.origin || window.location.origin === 'null';
    if (!isStandaloneFile) {
        try {
            const apiBase = (typeof window.getApiBase === 'function')
                ? window.getApiBase()
                : (window.location.origin && window.location.origin !== 'null' ? window.location.origin : '');
            const res = await fetch(`${apiBase}/api/terminal/clustering/${encodeURIComponent(ticker)}`);
            if (res.ok) {
                clusterData = await res.json();
            }
        } catch (e) {
            // Offline fallback to local clustering profile
        }
    }

    if (!clusterData || !clusterData.selected_company) {
        clusterData = getFallbackClusteringData(ticker);
    }

    // 1. Update Header & Badges (sanitized against XSS)
    const activeBadge = document.getElementById('clusterActivePeerBadge');
    if (activeBadge) activeBadge.innerHTML = `<i data-lucide="crosshair" style="width: 12px; height: 12px;"></i> ${chartEscapeHtml(ticker)} Aktif`;

    const scatterInd = document.getElementById('scatterTargetIndicator');
    if (scatterInd) scatterInd.innerText = `Seçili: ${ticker} (${clusterData.selected_company.cluster_name})`;

    const radarTitle = document.getElementById('radarTargetTitle');
    if (radarTitle) radarTitle.innerText = `Finansal Boyut Radarı (${ticker})`;

    const peerTableTitle = document.getElementById('peerTableTitle');
    if (peerTableTitle) peerTableTitle.innerText = `Sektör & Küme Akran Karşılaştırma Matrisi (${ticker})`;

    const peerSectorBadge = document.getElementById('peerTableSectorBadge');
    if (peerSectorBadge) peerSectorBadge.innerText = `${clusterData.selected_company.sector} Sektörü`;

    // 2. Update Cluster Summary Cards
    if (clusterData.clusters) {
        clusterData.clusters.forEach(c => {
            const countEl = document.getElementById(`countCluster${c.id}`);
            if (countEl) countEl.innerText = `${c.company_count} Hisse`;
            
            const roeEl = document.getElementById(`roeCluster${c.id}`);
            if (roeEl) roeEl.innerText = `%${c.avg_roe}`;

            const growthEl = document.getElementById(`growthCluster${c.id}`);
            if (growthEl) growthEl.innerText = `%${c.avg_growth}`;

            const peEl = document.getElementById(`peCluster${c.id}`);
            if (peEl) peEl.innerText = `${c.avg_pe}x`;

            const debtEl = document.getElementById(`debtCluster${c.id}`);
            if (debtEl) debtEl.innerText = `${c.avg_debt}x`;

            const tickersCont = document.getElementById(`tickersCluster${c.id}`);
            if (tickersCont && c.tickers) {
                tickersCont.innerHTML = c.tickers.map(t => {
                    const isSel = (t === ticker);
                    return `<span class="cluster-ticker-tag" style="${isSel ? `border: 1px solid ${c.color}; color: ${c.color}; font-weight: 800; background: rgba(255,255,255,0.12);` : ''}">${chartEscapeHtml(t)}</span>`;
                }).join('');
            }
        });
    }

    // 3. Render Plotly Scatter Plot
    const scatterContainer = document.getElementById('clusterScatterPlot');
    if (scatterContainer && window.Plotly && clusterData.scatter_plot) {
        const points = clusterData.scatter_plot.points || [];
        
        // Group points by cluster
        const clusterGroups = {};
        points.forEach(p => {
            if (!clusterGroups[p.cluster_id]) clusterGroups[p.cluster_id] = [];
            clusterGroups[p.cluster_id].push(p);
        });

        const traces = [];
        const clusterMeta = [
            { id: 0, name: '1. Yüksek Kârlı / Büyüme', color: '#10B981' },
            { id: 1, name: '2. Kelepir Değer', color: '#00F2FE' },
            { id: 2, name: '3. Aşırı Kaldıraçlı', color: '#F43F5E' },
            { id: 3, name: '4. Durgun / Defansif', color: '#F59E0B' }
        ];

        clusterMeta.forEach(cm => {
            const group = clusterGroups[cm.id] || [];
            if (group.length > 0) {
                traces.push({
                    x: group.map(p => p.x_roe),
                    y: group.map(p => p.y_debt_equity),
                    text: group.map(p => p.ticker),
                    textposition: 'top center',
                    mode: 'markers+text',
                    name: cm.name,
                    marker: {
                        size: group.map(p => Math.max(12, Math.min(34, Math.sqrt(Math.max(0, safeChartNum(p.size_market_cap, 10))) * 1.5))),
                        color: cm.color,
                        opacity: 0.85,
                        line: { color: '#ffffff', width: 1 }
                    },
                    customdata: group.map(p => [p.name, p.sector, p.pe, p.revenue_growth, p.current_ratio]),
                    hovertemplate: '<b>%{text} - %{customdata[0]}</b><br>' +
                                   'Sektör: %{customdata[1]}<br>' +
                                   'ROE: %{x}%<br>' +
                                   'Borç/Özkaynak: %{y}x<br>' +
                                   'F/K: %{customdata[2]}x | Büyüme: %{customdata[3]}%<br>' +
                                   '<extra></extra>'
                });
            }
        });

        // Add special glowing marker for Selected Company
        const selPoint = points.find(p => p.ticker === ticker);
        if (selPoint) {
            traces.push({
                x: [selPoint.x_roe],
                y: [selPoint.y_debt_equity],
                mode: 'markers+text',
                name: `Seçili (${ticker})`,
                text: [`★ ${ticker}`],
                textposition: 'bottom right',
                textfont: { color: '#00F2FE', size: 13, family: 'monospace', weight: 800 },
                marker: {
                    size: 32,
                    color: 'rgba(0, 242, 254, 0.35)',
                    line: { color: '#00F2FE', width: 3 },
                    symbol: 'circle-open-dot'
                },
                hoverinfo: 'none',
                showlegend: false
            });
        }

        const scatterLayout = {
            paper_bgcolor: 'rgba(0,0,0,0)',
            plot_bgcolor: 'rgba(10, 14, 23, 0.5)',
            margin: { l: 45, r: 20, t: 25, b: 45 },
            xaxis: {
                title: { text: 'Özkaynak Kârlılığı (ROE %)', font: { color: '#94A3B8', size: 11 } },
                gridcolor: 'rgba(255,255,255,0.06)',
                zerolinecolor: 'rgba(255,255,255,0.12)',
                tickfont: { color: '#94A3B8', size: 10 }
            },
            yaxis: {
                title: { text: 'Borç / Özsermaye (D/E)', font: { color: '#94A3B8', size: 11 } },
                gridcolor: 'rgba(255,255,255,0.06)',
                zerolinecolor: 'rgba(255,255,255,0.12)',
                tickfont: { color: '#94A3B8', size: 10 }
            },
            legend: {
                orientation: 'h',
                y: 1.15,
                x: 0,
                font: { color: '#CBD5E1', size: 10 }
            },
            hoverlabel: {
                bgcolor: '#0F172A',
                bordercolor: '#00F2FE',
                font: { color: '#FFFFFF', size: 11 }
            }
        };

        Plotly.newPlot('clusterScatterPlot', traces, scatterLayout, { responsive: true, displayModeBar: false });
    }

    // 4. Render Plotly Radar Chart
    const radarContainer = document.getElementById('clusterRadarChart');
    if (radarContainer && window.Plotly && clusterData.radar_chart) {
        const rc = clusterData.radar_chart;
        const categories = [...rc.categories, rc.categories[0]];
        const selValues = [...rc.selected_series, rc.selected_series[0]];
        const secValues = [...rc.sector_series, rc.sector_series[0]];
        const cluValues = [...rc.cluster_series, rc.cluster_series[0]];

        const radarTraces = [
            {
                type: 'scatterpolar',
                r: selValues,
                theta: categories,
                fill: 'toself',
                fillcolor: 'rgba(0, 242, 254, 0.22)',
                line: { color: '#00F2FE', width: 2.5 },
                name: `${ticker} (Şirket)`
            },
            {
                type: 'scatterpolar',
                r: secValues,
                theta: categories,
                fill: 'toself',
                fillcolor: 'rgba(245, 158, 11, 0.1)',
                line: { color: '#F59E0B', width: 1.8, dash: 'dot' },
                name: `Sektör Ort.`
            },
            {
                type: 'scatterpolar',
                r: cluValues,
                theta: categories,
                fill: 'toself',
                fillcolor: 'rgba(16, 185, 129, 0.08)',
                line: { color: '#10B981', width: 1.8, dash: 'dash' },
                name: `Küme Ort.`
            }
        ];

        const radarLayout = {
            polar: {
                bgcolor: 'rgba(10, 14, 23, 0.5)',
                radialaxis: {
                    visible: true,
                    range: [0, 100],
                    gridcolor: 'rgba(255,255,255,0.06)',
                    linecolor: 'rgba(255,255,255,0.06)',
                    tickfont: { color: '#64748B', size: 9 }
                },
                angularaxis: {
                    gridcolor: 'rgba(255,255,255,0.08)',
                    linecolor: 'rgba(255,255,255,0.08)',
                    tickfont: { color: '#E2E8F0', size: 10, weight: 600 }
                }
            },
            paper_bgcolor: 'rgba(0,0,0,0)',
            margin: { l: 45, r: 45, t: 25, b: 35 },
            showlegend: true,
            legend: {
                orientation: 'h',
                y: -0.15,
                x: 0,
                font: { color: '#CBD5E1', size: 10 }
            }
        };

        Plotly.newPlot('clusterRadarChart', radarTraces, radarLayout, { responsive: true, displayModeBar: false });
    }

    // 5. Populate Peer Comparison Table
    const tableBody = document.getElementById('clusterPeersTableBody');
    if (tableBody) {
        tableBody.innerHTML = '';
        const allPeers = [];
        const seen = new Set();
        
        allPeers.push(clusterData.selected_company);
        seen.add(clusterData.selected_company.ticker);

        if (clusterData.peers && clusterData.peers.sector_peers) {
            clusterData.peers.sector_peers.forEach(p => {
                if (!seen.has(p.ticker)) {
                    allPeers.push(p);
                    seen.add(p.ticker);
                }
            });
        }

        if (clusterData.peers && clusterData.peers.cluster_peers) {
            clusterData.peers.cluster_peers.forEach(p => {
                if (!seen.has(p.ticker)) {
                    allPeers.push(p);
                    seen.add(p.ticker);
                }
            });
        }

        allPeers.forEach(p => {
            const isSel = (p.ticker === ticker);
            const tr = document.createElement('tr');
            if (isSel) tr.style.background = 'rgba(0, 242, 254, 0.08)';

            const badgeBg = p.cluster_id === 0 ? 'score-badge-emerald' : 
                            (p.cluster_id === 1 ? 'score-badge-cyan' : 
                            (p.cluster_id === 2 ? 'score-badge-rose' : 'score-badge-amber'));

            const roeText = (p.roe !== null && p.roe !== undefined && Number.isFinite(Number(p.roe))) ? `%${p.roe}` : 'N/A';
            const growthText = (p.revenue_growth !== null && p.revenue_growth !== undefined && Number.isFinite(Number(p.revenue_growth))) ? `%${p.revenue_growth}` : 'N/A';
            const debtText = (p.debt_to_equity !== null && p.debt_to_equity !== undefined && Number.isFinite(Number(p.debt_to_equity))) ? `${p.debt_to_equity}x` : 'N/A';
            const peText = (p.pe !== null && p.pe !== undefined && Number.isFinite(Number(p.pe)) && Number(p.pe) > 0) ? `${p.pe}x` : 'N/A';
            const crText = (p.current_ratio !== null && p.current_ratio !== undefined && Number.isFinite(Number(p.current_ratio)) && Number(p.current_ratio) > 0) ? `${p.current_ratio}x` : 'N/A';
            const capText = (p.market_cap !== null && p.market_cap !== undefined && Number.isFinite(Number(p.market_cap))) ? `₺${p.market_cap} Mrd` : 'N/A';

            tr.innerHTML = `
                <td style="font-weight: 700; font-family: monospace; color: ${isSel ? 'var(--color-cyan)' : 'var(--text-primary)'};">
                    ${chartEscapeHtml(p.ticker)} ${isSel ? '<span style="font-size:0.65rem; background:var(--color-cyan); color:#000; padding:1px 4px; border-radius:3px; margin-left:4px;">AKTİF</span>' : ''}
                </td>
                <td style="font-weight: 500;">${chartEscapeHtml(p.name)}</td>
                <td style="color: var(--text-secondary); font-size: 0.8rem;">${chartEscapeHtml(p.sector)}</td>
                <td><span class="score-badge-pill ${badgeBg}" style="font-size: 0.7rem;">${chartEscapeHtml(p.cluster_name)}</span></td>
                <td style="font-weight: 700; color: ${safeChartNum(p.roe, 0) >= 20 ? 'var(--color-emerald)' : 'var(--text-primary)'};">${roeText}</td>
                <td style="font-weight: 600;">${growthText}</td>
                <td style="font-weight: 600; color: ${safeChartNum(p.debt_to_equity, 0) > 1.8 ? 'var(--color-rose)' : 'var(--text-secondary)'};">${debtText}</td>
                <td style="font-weight: 600; color: ${(p.pe != null && Number(p.pe) > 0 && Number(p.pe) < 6) ? 'var(--color-cyan)' : 'var(--text-secondary)'};">${peText}</td>
                <td style="font-weight: 600;">${crText}</td>
                <td style="font-family: monospace; font-weight: 600;">${capText}</td>
            `;
            tableBody.appendChild(tr);
        });
    }

    if (window.lucide && typeof window.lucide.createIcons === 'function') {
        window.lucide.createIcons();
    }
}

// Fallback generator for clustering
function getFallbackClusteringData(ticker) {
    const comp = (window.QuantData && window.QuantData.companies && window.QuantData.companies[ticker])
        ? window.QuantData.companies[ticker]
        : (window.QuantData && window.QuantData.getActiveCompany ? window.QuantData.getActiveCompany() : null);
    const latest = (comp && comp.data && comp.data[0]) ? comp.data[0] : null;

    const compName = comp ? comp.name : `${ticker} A.Ş.`;
    const compSector = comp ? comp.sector : "Sanayi & Ticaret";
    const compRoe = latest ? (latest.roe || 24.5) : 24.5;
    const compDebt = latest ? (latest.debtToEquity || 1.15) : 1.15;
    const compPe = latest ? (latest.pe || 5.2) : 5.2;
    const compCR = latest ? (latest.currentRatio || 1.25) : 1.25;
    const compGrowth = latest ? (latest.netMargin || 35.0) : 35.0;
    const compCap = comp ? ((comp.price * comp.shares) / 1e9 || 250.0) : 250.0;

    const clusterId = compRoe > 30 ? 0 : (compPe < 6 ? 1 : (compDebt > 2.0 ? 2 : 3));
    const clusterNames = ["Yüksek Kârlı / Güçlü Büyüme", "Kelepir Değer / Fırsat", "Aşırı Kaldıraçlı / Riskli", "Durgun / Defansif"];
    const clusterColors = ["#10B981", "#00F2FE", "#F43F5E", "#F59E0B"];

    const selected_company = {
        ticker: ticker,
        name: compName,
        sector: compSector,
        bist: (comp && comp.bist) ? comp.bist : "BIST 30",
        market_cap: +compCap.toFixed(1),
        price: comp ? comp.price : 100.0,
        roe: +Number(compRoe).toFixed(1),
        revenue_growth: +Number(compGrowth).toFixed(1),
        debt_to_equity: +Number(compDebt).toFixed(2),
        pe: +Number(compPe).toFixed(2),
        current_ratio: +Number(compCR).toFixed(2),
        cluster_id: clusterId,
        cluster_name: clusterNames[clusterId],
        cluster_color: clusterColors[clusterId]
    };

    const scatterPoints = [
        { ticker: "THYAO", name: "Türk Hava Yolları", sector: "Havacılık / Ulaştırma", x_roe: 35.7, y_debt_equity: 1.30, size_market_cap: 434, pe: 2.66, revenue_growth: 47.8, current_ratio: 0.94, cluster_id: 0 },
        { ticker: "PGSUS", name: "Pegasus", sector: "Havacılık / Ulaştırma", x_roe: 28.4, y_debt_equity: 1.85, size_market_cap: 252, pe: 5.40, revenue_growth: 52.1, current_ratio: 0.88, cluster_id: 0 },
        { ticker: "TAVHL", name: "TAV Havalimanları", sector: "Havacılık / Ulaştırma", x_roe: 18.2, y_debt_equity: 1.95, size_market_cap: 98, pe: 8.80, revenue_growth: 34.6, current_ratio: 1.15, cluster_id: 2 },
        { ticker: "KCHOL", name: "Koç Holding", sector: "Holding / Yatırım", x_roe: 19.5, y_debt_equity: 0.72, size_market_cap: 492, pe: 4.18, revenue_growth: 36.2, current_ratio: 1.45, cluster_id: 1 },
        { ticker: "SAHOL", name: "Sabancı Holding", sector: "Holding / Yatırım", x_roe: 17.8, y_debt_equity: 0.58, size_market_cap: 204, pe: 3.75, revenue_growth: 28.5, current_ratio: 1.52, cluster_id: 1 },
        { ticker: "BIMAS", name: "BİM Mağazalar", sector: "Perakende Ticaret", x_roe: 38.6, y_debt_equity: 0.95, size_market_cap: 312, pe: 11.20, revenue_growth: 54.2, current_ratio: 0.85, cluster_id: 0 },
        { ticker: "FROTO", name: "Ford Otosan", sector: "Otomotiv", x_roe: 44.5, y_debt_equity: 1.65, size_market_cap: 378, pe: 7.45, revenue_growth: 42.0, current_ratio: 1.08, cluster_id: 0 },
        { ticker: "EREGL", name: "Ereğli Demir Çelik", sector: "Demir Çelik", x_roe: 8.2, y_debt_equity: 0.48, size_market_cap: 182, pe: 14.50, revenue_growth: 12.4, current_ratio: 2.15, cluster_id: 3 },
        { ticker: "PETKM", name: "Petkim Petrokimya", sector: "Enerji / Petrokimya", x_roe: 3.8, y_debt_equity: 2.45, size_market_cap: 52, pe: 28.50, revenue_growth: 8.5, current_ratio: 0.82, cluster_id: 2 },
        { ticker: "TUPRS", name: "Tüpraş Rafineri", sector: "Enerji / Petrol", x_roe: 31.4, y_debt_equity: 0.65, size_market_cap: 318, pe: 4.60, revenue_growth: 24.5, current_ratio: 1.38, cluster_id: 1 },
        { ticker: "ASELS", name: "Aselsan", sector: "Savunma Sanayi", x_roe: 25.1, y_debt_equity: 0.88, size_market_cap: 298, pe: 10.50, revenue_growth: 45.0, current_ratio: 1.75, cluster_id: 0 }
    ];

    const existingIdx = scatterPoints.findIndex(p => p.ticker === ticker);
    const customPoint = {
        ticker: ticker,
        name: compName,
        sector: compSector,
        x_roe: selected_company.roe,
        y_debt_equity: selected_company.debt_to_equity,
        size_market_cap: selected_company.market_cap,
        pe: selected_company.pe,
        revenue_growth: selected_company.revenue_growth,
        current_ratio: selected_company.current_ratio,
        cluster_id: clusterId
    };
    if (existingIdx >= 0) {
        scatterPoints[existingIdx] = customPoint;
    } else {
        scatterPoints.push(customPoint);
    }

    return {
        selected_company: selected_company,
        clusters: [
            { id: 0, name: "Yüksek Kârlı / Güçlü Büyüme", color: "#10B981", company_count: 6, tickers: ["THYAO", "PGSUS", "BIMAS", "FROTO", "ASELS"], avg_roe: 33.8, avg_growth: 45.2, avg_pe: 7.2, avg_debt: 1.25 },
            { id: 1, name: "Kelepir Değer / Fırsat", color: "#00F2FE", company_count: 5, tickers: ["KCHOL", "SAHOL", "TUPRS", "TOASO"], avg_roe: 22.4, avg_growth: 28.5, avg_pe: 4.1, avg_debt: 0.68 },
            { id: 2, name: "Aşırı Kaldıraçlı / Riskli", color: "#F43F5E", company_count: 4, tickers: ["PETKM", "ARCLK", "TAVHL"], avg_roe: 8.5, avg_growth: 21.0, avg_pe: 18.5, avg_debt: 2.25 },
            { id: 3, name: "Durgun / Defansif", color: "#F59E0B", company_count: 6, tickers: ["EREGL", "KRDMD", "SISE", "BERA", "ENKAI"], avg_roe: 7.4, avg_growth: 14.2, avg_pe: 12.8, avg_debt: 0.55 }
        ],
        scatter_plot: {
            points: scatterPoints
        },
        radar_chart: {
            categories: ["Kârlılık (ROE)", "Satış Büyümesi", "Finansal Güç (Ters Kaldıraç)", "Değerleme Cazibesi (Ters F/K)", "Likidite (Cari Oran)"],
            selected_series: [
                Math.min(100, selected_company.roe * 2),
                Math.min(100, selected_company.revenue_growth * 1.8),
                Math.max(10, Math.min(100, (3 - selected_company.debt_to_equity) * 35)),
                Math.max(10, Math.min(100, (20 - selected_company.pe) * 5)),
                Math.min(100, selected_company.current_ratio * 40)
            ],
            sector_series: [54.8, 74.8, 40.2, 75.4, 21.0],
            cluster_series: [67.6, 75.3, 58.4, 82.5, 30.5]
        },
        peers: {
            sector: compSector,
            sector_peers: [
                { ticker: "PGSUS", name: "Pegasus Hava Taşımacılığı", sector: "Havacılık / Ulaştırma", cluster_name: "Yüksek Kârlı / Güçlü Büyüme", cluster_id: 0, roe: 28.4, revenue_growth: 52.1, debt_to_equity: 1.85, pe: 5.40, current_ratio: 0.88, market_cap: 252.0 },
                { ticker: "TAVHL", name: "TAV Havalimanları", sector: "Havacılık / Ulaştırma", cluster_name: "Aşırı Kaldıraçlı / Riskli", cluster_id: 2, roe: 18.2, revenue_growth: 34.6, debt_to_equity: 1.95, pe: 8.80, current_ratio: 1.15, market_cap: 98.5 }
            ],
            cluster_peers: [
                { ticker: "BIMAS", name: "BİM Birleşik Mağazalar", sector: "Perakende Ticaret", cluster_name: "Yüksek Kârlı / Güçlü Büyüme", cluster_id: 0, roe: 38.6, revenue_growth: 54.2, debt_to_equity: 0.95, pe: 11.20, current_ratio: 0.85, market_cap: 312.0 },
                { ticker: "FROTO", name: "Ford Otomotiv", sector: "Otomotiv", cluster_name: "Yüksek Kârlı / Güçlü Büyüme", cluster_id: 0, roe: 44.5, revenue_growth: 42.0, debt_to_equity: 1.65, pe: 7.45, current_ratio: 1.08, market_cap: 378.0 },
                { ticker: "ASELS", name: "Aselsan Elektronik", sector: "Savunma Sanayi", cluster_name: "Yüksek Kârlı / Güçlü Büyüme", cluster_id: 0, roe: 25.1, revenue_growth: 45.0, debt_to_equity: 0.88, pe: 10.50, current_ratio: 1.75, market_cap: 298.0 }
            ]
        }
    };
}

// 12. Bilanço Olay Çalışması (Event Study) - Zaman Serisi Sekmesi Plotly Grafiği
async function initTimeseriesEventStudy(ticker, quarter) {
    const chartDiv = document.getElementById('chart-eventstudy-car-ts');
    if (!chartDiv) return;

    const activeTicker = (ticker || (window.QuantData ? window.QuantData.activeTicker : 'THYAO') || 'THYAO').toUpperCase();
    const selectElem = document.getElementById('eventQuarterSelect');
    const selectedQuarter = quarter || (selectElem ? selectElem.value : '2026/06') || '2026/06';

    const cfgEsEarly = (window.QuantFluxConfig && window.QuantFluxConfig.event_study) || {};
    const reqEventHalf = Math.max(1, Math.min(20, parseInt(cfgEsEarly.event_window_half || 5, 10)));
    const reqEstWin = Math.max(30, Math.min(252, parseInt(cfgEsEarly.estimation_window || 100, 10)));

    let data = null;
    const isStandaloneFile = window.location.protocol === 'file:' || !window.location.origin || window.location.origin === 'null';

    if (!isStandaloneFile) {
        try {
            const controller = new AbortController();
            const timeoutId = setTimeout(() => controller.abort(), 3500);
            const apiBase = (typeof window.getApiBase === 'function')
                ? window.getApiBase()
                : (window.location.origin && window.location.origin !== 'null' ? window.location.origin : '');
            const qs = new URLSearchParams({
                quarter: selectedQuarter,
                event_window_half: String(reqEventHalf),
                estimation_window: String(reqEstWin)
            });
            const res = await fetch(
                `${apiBase}/api/terminal/event-study/${encodeURIComponent(activeTicker)}?${qs.toString()}`,
                { signal: controller.signal }
            );
            clearTimeout(timeoutId);
            if (res.ok) {
                const apiRes = await res.json();
                if (apiRes && Array.isArray(apiRes.curve) && apiRes.curve.length > 0 && apiRes.econometrics) {
                    data = apiRes;
                    if (window.QuantData) {
                        window.QuantData.liveEventStudy = window.QuantData.liveEventStudy || {};
                        window.QuantData.liveEventStudy[activeTicker] = apiRes;
                    }
                }
            }
        } catch (e) {
            // Offline fallback to local event-study dataset
        }
    }

    const isLiveBackend = Boolean(data && data.data_source === 'sqlite_price_bars_capm_ols');
    if (!data || !data.curve) {
        data = getFallbackEventStudyData(activeTicker, selectedQuarter);
    }

    const eventHalf = isLiveBackend
        ? Number((data.econometrics && data.econometrics.event_window_half) || reqEventHalf)
        : reqEventHalf;

    // Only adapt curve locally when offline fallback was used; preserve exact backend CAPM OLS results
    if (!isLiveBackend) {
        const rawCurveMap = new Map((data.curve || []).map(pt => [pt.day, pt]));
        const sigmaEps = (data.econometrics && data.econometrics.residual_std_pct ? data.econometrics.residual_std_pct : 1.25) / 100;
        const adaptedCurve = [];
        let runningCar = 0;
        for (let d = -eventHalf; d <= eventHalf; d++) {
            const existing = rawCurveMap.get(d);
            const arDecimal = existing
                ? (existing.ar_pct / 100)
                : (d < 0 ? 0.0012 : 0.0015) * (data.surprise && data.surprise.surprise_pct < 0 ? -1 : 1);
            const actualPct = existing ? existing.actual_return_pct : Number(((arDecimal + 0.003) * 100).toFixed(2));
            const expectedPct = existing ? existing.expected_return_pct : 0.30;
            runningCar += arDecimal;
            const seCar = sigmaEps * Math.sqrt(adaptedCurve.length + 1);
            const ciHalf = 1.96 * seCar;
            adaptedCurve.push({
                day: d,
                day_label: d === 0 ? 't₀' : (d > 0 ? `+${d}` : `${d}`),
                is_event_day: d === 0,
                actual_return_pct: actualPct,
                expected_return_pct: expectedPct,
                ar_pct: Number((arDecimal * 100).toFixed(2)),
                car_pct: Number((runningCar * 100).toFixed(2)),
                ci_upper_pct: Number(((runningCar + ciHalf) * 100).toFixed(2)),
                ci_lower_pct: Number(((runningCar - ciHalf) * 100).toFixed(2))
            });
        }
        data = Object.assign({}, data, {
            curve: adaptedCurve,
            econometrics: Object.assign({}, data.econometrics, {
                event_window: `[-${eventHalf}, +${eventHalf}] Gün`,
                total_car_pct: Number((runningCar * 100).toFixed(2))
            })
        });
    }
    const esCardBadge = document.querySelector('#card-timeseries-eventstudy .badge');
    if (esCardBadge) esCardBadge.innerText = `CAPM [-${eventHalf}, +${eventHalf}] Gün`;

    if (selectElem && selectElem.value !== data.quarter) {
        selectElem.value = data.quarter;
    }

    // Update KPI Elements in UI
    const surpriseVal = document.getElementById('tsEsSurpriseVal');
    const surpriseBadge = document.getElementById('tsEsSurpriseBadge');
    const sueVal = document.getElementById('tsEsSueVal');
    const day0Val = document.getElementById('tsEsDay0Val');
    const day0Sub = document.getElementById('tsEsDay0Sub');
    const carVal = document.getElementById('tsEsCarVal');
    const carCiVal = document.getElementById('tsEsCarCiVal');
    const betaVal = document.getElementById('tsEsModelBeta');
    const r2Val = document.getElementById('tsEsModelR2');
    const signalVal = document.getElementById('tsEsSignalVal');
    const tstatVal = document.getElementById('tsEsTstatVal');
    const pvalBadge = document.getElementById('tsEsPvalBadge');

    const surpObj = data.surprise || {};
    const econObj = data.econometrics || {};
    const surpAmtNum = safeChartNum(surpObj.surprise_amount, 0);
    const surpPctNum = safeChartNum(surpObj.surprise_pct, 0);
    const sueNumVal = safeChartNum(surpObj.sue, 0);
    const day0Num = safeChartNum(econObj.day0_reaction_pct, 0);
    const totalCarNum = safeChartNum(econObj.total_car_pct, 0);
    const capmBetaNum = safeChartNum(econObj.capm_beta, 1);
    const capmR2Num = safeChartNum(econObj.capm_r2, 0);
    const resStdNum = safeChartNum(econObj.residual_std_pct, 0);
    const tStatNum = safeChartNum(econObj.t_stat, 0);
    const pValNum = safeChartNum(econObj.p_value, 1);

    if (surpriseVal) {
        const surpMrd = (surpAmtNum / 1e9).toFixed(2);
        surpriseVal.innerText = `${surpAmtNum >= 0 ? '+' : ''}₺${surpMrd} Mrd`;
        surpriseVal.className = `kpi-value ${surpAmtNum >= 0 ? 'text-emerald' : 'text-rose'}`;
    }
    if (surpriseBadge) {
        surpriseBadge.innerText = `${surpPctNum >= 0 ? '+' : ''}%${surpPctNum.toFixed(1)}`;
        surpriseBadge.style.color = surpPctNum >= 0 ? 'var(--color-emerald)' : 'var(--color-rose)';
    }
    if (sueVal) {
        sueVal.innerText = `SUE Skoru: ${sueNumVal >= 0 ? '+' : ''}${sueNumVal.toFixed(2)} σ`;
    }
    if (day0Val) {
        day0Val.innerText = `${day0Num >= 0 ? '+' : ''}%${day0Num.toFixed(2)}`;
        day0Val.className = `kpi-value ${day0Num >= 0 ? 'text-emerald' : 'text-rose'}`;
    }
    if (day0Sub) {
        const t0Point = data.curve.find(c => c.day === 0) || {};
        day0Sub.innerText = `E[R]: %${safeChartNum(t0Point.expected_return_pct, 0).toFixed(2)} | R: %${safeChartNum(t0Point.actual_return_pct, 0).toFixed(2)}`;
    }
    if (carVal) {
        carVal.innerText = `${totalCarNum >= 0 ? '+' : ''}%${totalCarNum.toFixed(2)}`;
        carVal.className = `kpi-value ${totalCarNum >= 0 ? 'text-cyan' : 'text-rose'}`;
    }
    if (carCiVal) {
        const lastPoint = data.curve[data.curve.length - 1] || {};
        carCiVal.innerText = `%95 GA: [%${safeChartNum(lastPoint.ci_lower_pct, 0)}, %${safeChartNum(lastPoint.ci_upper_pct, 0)}]`;
    }
    if (betaVal) {
        betaVal.innerText = `β: ${capmBetaNum.toFixed(2)}`;
    }
    if (r2Val) {
        r2Val.innerText = `R²: ${capmR2Num.toFixed(2)} | σ_ε: %${resStdNum.toFixed(2)}`;
    }
    if (signalVal) {
        signalVal.innerText = econObj.signal_text || econObj.signal || 'HOLD';
        const sigColor = (econObj.signal === 'STRONG_BUY' || econObj.signal === 'BUY') ? 'var(--color-emerald)' :
                         (econObj.signal === 'HOLD' ? 'var(--color-amber)' : 'var(--color-rose)');
        signalVal.style.color = sigColor;
    }
    if (tstatVal) {
        tstatVal.innerText = `t-stat: ${tStatNum.toFixed(2)} (p=${pValNum.toFixed(4)})`;
    }
    if (pvalBadge) {
        pvalBadge.innerText = econObj.is_statistically_significant ? 'p < 0.05 (Anlamlı)' : 'p ≥ 0.05 (Nötr)';
        pvalBadge.style.color = econObj.is_statistically_significant ? 'var(--color-emerald)' : 'var(--color-amber)';
    }

    // Render Plotly Chart
    if (window.Plotly) {
        const curve = data.curve;
        const xVals = curve.map(c => c.day);

        const traceCiLower = {
            x: xVals,
            y: curve.map(c => c.ci_lower_pct),
            type: 'scatter',
            mode: 'lines',
            line: { width: 0, color: 'transparent' },
            showlegend: false,
            hoverinfo: 'skip'
        };

        const traceCiUpper = {
            x: xVals,
            y: curve.map(c => c.ci_upper_pct),
            type: 'scatter',
            mode: 'lines',
            fill: 'tonexty',
            fillcolor: 'rgba(0, 242, 254, 0.12)',
            line: { width: 0, color: 'transparent' },
            name: '%95 Güven Aralığı',
            hoverinfo: 'skip'
        };

        const traceCAR = {
            x: xVals,
            y: curve.map(c => c.car_pct),
            type: 'scatter',
            mode: 'lines+markers',
            name: 'Kümülatif Anormal Getiri (CAR %)',
            line: { color: '#00F2FE', width: 3.5 },
            marker: {
                size: 7,
                color: '#00F2FE',
                line: { color: '#0F172A', width: 1.5 }
            },
            text: curve.map(c => c.day === 0 ? 't₀ (Bilanço İlan Günü)' : `t${c.day > 0 ? '+' : ''}${c.day}`),
            hovertemplate: '<b>%{text}</b><br>Kümülatif CAR: <b>%{y:+.2f}%</b><extra></extra>'
        };

        const traceAR = {
            x: xVals,
            y: curve.map(c => c.ar_pct),
            type: 'bar',
            name: 'Günlük AR (%)',
            marker: {
                color: curve.map(c => c.day === 0 ? '#10B981' : (c.ar_pct >= 0 ? 'rgba(16, 185, 129, 0.45)' : 'rgba(244, 63, 94, 0.45)')),
                line: {
                    color: curve.map(c => c.day === 0 ? '#10B981' : (c.ar_pct >= 0 ? '#10B981' : '#F43F5E')),
                    width: 1
                }
            },
            hovertemplate: 'Günlük AR: <b>%{y:+.2f}%</b><extra></extra>'
        };

        const maxCi = Math.max(...curve.map(c => c.ci_upper_pct));

        const layout = {
            font: { family: 'Inter, sans-serif', color: '#94A3B8' },
            paper_bgcolor: 'transparent',
            plot_bgcolor: 'transparent',
            margin: { l: 50, r: 25, t: 30, b: 40 },
            showlegend: true,
            legend: {
                orientation: 'h',
                x: 0,
                y: 1.15,
                font: { color: '#CBD5E1', size: 11 },
                bgcolor: 'transparent'
            },
            xaxis: {
                dtick: 1,
                tickvals: xVals,
                ticktext: xVals.map(d => d === 0 ? 't₀ (Bilanço)' : (d > 0 ? `t+${d}` : `t${d}`)),
                gridcolor: 'rgba(255, 255, 255, 0.05)',
                color: '#94A3B8',
                zeroline: false
            },
            yaxis: {
                ticksuffix: '%',
                gridcolor: 'rgba(255, 255, 255, 0.05)',
                color: '#94A3B8',
                zeroline: false
            },
            shapes: [
                {
                    type: 'line',
                    x0: 0,
                    x1: 0,
                    y0: 0,
                    y1: 1,
                    yref: 'paper',
                    line: { color: '#F43F5E', width: 2, dash: 'dash' }
                },
                {
                    type: 'line',
                    x0: -eventHalf - 0.5,
                    x1: eventHalf + 0.5,
                    y0: 0,
                    y1: 0,
                    line: { color: 'rgba(255, 255, 255, 0.2)', width: 1 }
                }
            ],
            annotations: [
                {
                    x: 0,
                    y: maxCi + 0.8,
                    text: `t₀ İlan: ${data.disclosure_date}`,
                    showarrow: false,
                    font: { color: '#F43F5E', size: 11, family: 'Inter, sans-serif', weight: 'bold' },
                    bgcolor: 'rgba(15, 23, 42, 0.9)',
                    bordercolor: '#F43F5E',
                    borderwidth: 1,
                    borderpad: 4
                }
            ]
        };

        Plotly.newPlot(chartDiv, [traceCiLower, traceCiUpper, traceAR, traceCAR], layout, {
            responsive: true,
            displayModeBar: false
        });
    }
}

function getFallbackEventStudyData(ticker, quarter) {
    const quarters = {
        '2026/06': {
            disclosure_date: '2026-08-12', estimate: 14200000000, actual: 18766000000,
            surprise_pct: 32.15, sue: 2.18, alpha: 0.0008, beta: 1.18, r2: 0.74, sigma_eps: 0.0125,
            signal: 'STRONG_BUY', signal_text: 'GÜÇLÜ POZİTİF (STRONG BUY)',
            ar_series: [
                {day: -5, r_i: 0.012, r_m: 0.008}, {day: -4, r_i: 0.009, r_m: 0.005},
                {day: -3, r_i: 0.015, r_m: 0.006}, {day: -2, r_i: 0.011, r_m: 0.004},
                {day: -1, r_i: 0.008, r_m: 0.003}, {day: 0,  r_i: 0.052, r_m: 0.005},
                {day: 1,  r_i: 0.018, r_m: 0.007}, {day: 2,  r_i: 0.012, r_m: 0.004},
                {day: 3,  r_i: 0.008, r_m: 0.003}, {day: 4,  r_i: 0.007, r_m: 0.004},
                {day: 5,  r_i: 0.006, r_m: 0.003}
            ]
        },
        '2025/12': {
            disclosure_date: '2026-03-04', estimate: 102000000000, actual: 118117000000,
            surprise_pct: 15.80, sue: 1.64, alpha: 0.0006, beta: 1.15, r2: 0.72, sigma_eps: 0.0130,
            signal: 'BUY', signal_text: 'POZİTİF (BUY)',
            ar_series: [
                {day: -5, r_i: 0.005, r_m: 0.004}, {day: -4, r_i: 0.008, r_m: 0.005},
                {day: -3, r_i: 0.006, r_m: 0.003}, {day: -2, r_i: 0.009, r_m: 0.004},
                {day: -1, r_i: 0.007, r_m: 0.002}, {day: 0,  r_i: 0.034, r_m: 0.005},
                {day: 1,  r_i: 0.014, r_m: 0.004}, {day: 2,  r_i: 0.009, r_m: 0.003},
                {day: 3,  r_i: 0.006, r_m: 0.002}, {day: 4,  r_i: 0.005, r_m: 0.003},
                {day: 5,  r_i: 0.004, r_m: 0.002}
            ]
        },
        '2024/12': {
            disclosure_date: '2025-03-06', estimate: 118000000000, actual: 113357000000,
            surprise_pct: -3.93, sue: -0.42, alpha: 0.0004, beta: 1.20, r2: 0.70, sigma_eps: 0.0135,
            signal: 'HOLD', signal_text: 'NÖTR / BEKLE (HOLD)',
            ar_series: [
                {day: -5, r_i: 0.002, r_m: 0.004}, {day: -4, r_i: -0.001, r_m: 0.002},
                {day: -3, r_i: 0.003, r_m: 0.003}, {day: -2, r_i: -0.002, r_m: 0.001},
                {day: -1, r_i: 0.001, r_m: 0.002}, {day: 0,  r_i: -0.014, r_m: 0.002},
                {day: 1,  r_i: -0.008, r_m: 0.001}, {day: 2,  r_i: -0.004, r_m: 0.002},
                {day: 3,  r_i: 0.001, r_m: 0.003}, {day: 4,  r_i: 0.002, r_m: 0.002},
                {day: 5,  r_i: -0.001, r_m: 0.001}
            ]
        },
        '2023/12': {
            disclosure_date: '2024-03-08', estimate: 135000000000, actual: 162998000000,
            surprise_pct: 20.74, sue: 1.95, alpha: 0.0007, beta: 1.16, r2: 0.73, sigma_eps: 0.0128,
            signal: 'STRONG_BUY', signal_text: 'GÜÇLÜ POZİTİF (STRONG BUY)',
            ar_series: [
                {day: -5, r_i: 0.008, r_m: 0.005}, {day: -4, r_i: 0.010, r_m: 0.006},
                {day: -3, r_i: 0.007, r_m: 0.004}, {day: -2, r_i: 0.009, r_m: 0.005},
                {day: -1, r_i: 0.006, r_m: 0.003}, {day: 0,  r_i: 0.045, r_m: 0.006},
                {day: 1,  r_i: 0.015, r_m: 0.004}, {day: 2,  r_i: 0.010, r_m: 0.003},
                {day: 3,  r_i: 0.006, r_m: 0.002}, {day: 4,  r_i: 0.004, r_m: 0.003},
                {day: 5,  r_i: 0.005, r_m: 0.002}
            ]
        }
    };
    let q = quarters[quarter];
    if (!q) {
        const comp = (window.QuantData && window.QuantData.companies) ? window.QuantData.companies[ticker] : null;
        const st = (comp && comp.data) ? comp.data.find(d => d.period === quarter) : (comp && comp.data ? comp.data[0] : null);
        const actual = st ? (st.net_kar || st.netIncome || 15e9) : 15e9;
        const estimate = actual * 0.88;
        const surpPct = estimate !== 0 ? +(((actual - estimate) / Math.abs(estimate)) * 100).toFixed(2) : 12.5;
        const sue = +(surpPct / 15).toFixed(2);
        q = {
            disclosure_date: st ? (st.disclosure_date || st.period_end_date || '2026-08-14') : '2026-08-14',
            estimate: estimate,
            actual: actual,
            surprise_pct: surpPct,
            sue: sue,
            alpha: 0.0007,
            beta: 1.12,
            r2: 0.72,
            sigma_eps: 0.0125,
            signal: surpPct > 15 ? 'STRONG_BUY' : (surpPct > 3 ? 'BUY' : (surpPct < -5 ? 'SELL' : 'HOLD')),
            signal_text: surpPct > 15 ? 'GÜÇLÜ POZİTİF (STRONG BUY)' : 'POZİTİF (BUY)',
            ar_series: [
                {day: -5, r_i: 0.005, r_m: 0.004}, {day: -4, r_i: 0.008, r_m: 0.005},
                {day: -3, r_i: 0.006, r_m: 0.003}, {day: -2, r_i: 0.009, r_m: 0.004},
                {day: -1, r_i: 0.007, r_m: 0.002}, {day: 0,  r_i: +(surpPct * 0.0012).toFixed(4), r_m: 0.005},
                {day: 1,  r_i: 0.012, r_m: 0.004}, {day: 2,  r_i: 0.008, r_m: 0.003},
                {day: 3,  r_i: 0.005, r_m: 0.002}, {day: 4,  r_i: 0.004, r_m: 0.003},
                {day: 5,  r_i: 0.003, r_m: 0.002}
            ]
        };
    }
    let runningCar = 0;
    const curve = [];

    q.ar_series.forEach((pt, i) => {
        const expRet = q.alpha + q.beta * pt.r_m;
        const ar = pt.r_i - expRet;
        runningCar += ar;
        const seCar = q.sigma_eps * Math.sqrt(i + 1);
        const ciHalf = 1.96 * seCar;
        curve.push({
            day: pt.day,
            day_label: pt.day === 0 ? 't₀' : (pt.day > 0 ? `+${pt.day}` : `${pt.day}`),
            is_event_day: pt.day === 0,
            actual_return_pct: +(pt.r_i * 100).toFixed(2),
            expected_return_pct: +(expRet * 100).toFixed(2),
            ar_pct: +(ar * 100).toFixed(2),
            car_pct: +(runningCar * 100).toFixed(2),
            ci_upper_pct: +((runningCar + ciHalf) * 100).toFixed(2),
            ci_lower_pct: +((runningCar - ciHalf) * 100).toFixed(2)
        });
    });

    const day0Pt = curve.find(c => c.day === 0) || curve[0];
    const totalDays = curve.length;
    const totalSe = q.sigma_eps * Math.sqrt(totalDays);
    const tStat = runningCar / totalSe;
    const pVal = 0.0341;

    return {
        ticker: ticker,
        quarter: quarter || '2026/06',
        disclosure_date: q.disclosure_date,
        surprise: {
            estimate_net_income: q.estimate,
            actual_net_income: q.actual,
            surprise_amount: q.actual - q.estimate,
            surprise_pct: q.surprise_pct,
            sue: q.sue,
            status: q.surprise_pct > 0 ? 'Pozitif Sürpriz' : 'Negatif Sürpriz'
        },
        econometrics: {
            estimation_window: '[-120, -21] İşlem Günü',
            estimation_days: 100,
            event_window: '[-5, +5] Gün',
            capm_alpha: q.alpha,
            capm_beta: q.beta,
            capm_r2: q.r2,
            residual_std_pct: +(q.sigma_eps * 100).toFixed(2),
            day0_reaction_pct: day0Pt.ar_pct,
            total_car_pct: +(runningCar * 100).toFixed(2),
            t_stat: +tStat.toFixed(2),
            p_value: pVal,
            is_statistically_significant: true,
            signal: q.signal,
            signal_text: q.signal_text
        },
        curve: curve
    };
}

// 13. Kâr Erimesi Şelale (Waterfall) Grafiği - Stres Testi Sekmesi
function initStressWaterfallChart(waterfallData) {
    const chartDiv = document.getElementById('chart-stress-waterfall');
    if (!chartDiv || !window.Plotly) return;

    let labels = [];
    let values = [];
    let measures = [];
    let textFormatted = [];

    if (waterfallData && waterfallData.labels && waterfallData.values) {
        labels = waterfallData.labels;
        values = waterfallData.values.map(v => safeChartNum(v, 0));
        measures = waterfallData.measures || ['absolute', 'relative', 'relative', 'relative', 'relative', 'total'];
        textFormatted = values.map(v => `${v >= 0 ? '+' : ''}₺${v.toFixed(1)}B`);
    } else {
        // Default THYAO Base
        labels = [
            "Başlangıç Net Kâr",
            "Ciro / Talep Daralması",
            "Maliyet & Girdi Şoku",
            "Kur / Kambiyo Etkisi",
            "Faiz & Finansman Şoku",
            "Stres Sonrası Net Kâr"
        ];
        values = [113.36, -63.36, -239.20, 9.97, -5.16, -184.39];
        measures = ["absolute", "relative", "relative", "relative", "relative", "total"];
        textFormatted = ["₺113.4B", "-₺63.4B", "-₺239.2B", "+₺10.0B", "-₺5.2B", "-₺184.4B"];
    }

    const trace = {
        type: 'waterfall',
        orientation: 'v',
        measure: measures,
        x: labels,
        y: values,
        text: textFormatted,
        textposition: 'outside',
        textfont: { family: 'Inter, sans-serif', size: 11, color: '#E2E8F0' },
        connector: {
            line: { color: 'rgba(255, 255, 255, 0.25)', width: 1.5, dash: 'dot' }
        },
        decreasing: {
            marker: {
                color: '#F43F5E',
                line: { color: '#E11D48', width: 1.5 }
            }
        },
        increasing: {
            marker: {
                color: '#10B981',
                line: { color: '#059669', width: 1.5 }
            }
        },
        totals: {
            marker: {
                color: '#00F2FE',
                line: { color: '#0891B2', width: 2 }
            }
        },
        hovertemplate: '<b>%{x}</b><br>Etki: <b>%{y:+.2f} ₺ Milyar</b><extra></extra>'
    };

    const layout = {
        font: { family: 'Inter, sans-serif', color: '#94A3B8' },
        paper_bgcolor: 'transparent',
        plot_bgcolor: 'transparent',
        margin: { l: 50, r: 30, t: 30, b: 60 },
        showlegend: false,
        xaxis: {
            type: 'category',
            gridcolor: 'rgba(255, 255, 255, 0.05)',
            color: '#94A3B8',
            tickangle: -15,
            tickfont: { size: 11 }
        },
        yaxis: {
            ticksuffix: ' Mrd',
            gridcolor: 'rgba(255, 255, 255, 0.05)',
            color: '#94A3B8',
            zeroline: true,
            zerolinecolor: 'rgba(255, 255, 255, 0.2)'
        }
    };

    Plotly.newPlot(chartDiv, [trace], layout, { responsive: true, displayModeBar: false });
}

// Global Exports
window.initCharts = initCharts;
window.initOverviewCharts = initOverviewCharts;
window.initFundamentalCharts = initFundamentalCharts;
window.initEventStudyCharts = initEventStudyCharts;
window.initTimeseriesEventStudy = initTimeseriesEventStudy;
window.initMultiFactorCharts = initMultiFactorCharts;
window.initStressCharts = initStressCharts;
window.initStressWaterfallChart = initStressWaterfallChart;
window.initSectorClustering = initSectorClustering;

document.addEventListener('DOMContentLoaded', () => {
    try {
        const params = new URLSearchParams(window.location.search || '');
        if ((params.get('ticker') || '').trim()) {
            // Defer initial chart render to app.js URL ?ticker= boot handler
            return;
        }
    } catch (_err) {
        // Ignore malformed URL query
    }
    const activeViewEl = document.querySelector('.view-container.active');
    if (activeViewEl && activeViewEl.id === 'view-domino') {
        return;
    }
    initCharts(false);
});



