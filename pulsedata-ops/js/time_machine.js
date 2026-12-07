/**
 * QuantFlux BIST Zaman Makinesi (Time Machine) — Canlı Portföy Yarışı Modülü
 * ---------------------------------------------------------------------------
 * - `GET /api/terminal/time-machine/presets` ve `POST /api/terminal/time-machine`
 *   uç noktalarını kullanır.
 * - 1-5 BIST hissesi portföy oluşturucu, 4 hazır sepet, requestAnimationFrame
 *   kontrollü Chart.js canlı yarış sahnesi, oynatma kontrol çubuğu, hisse katkı
 *   çubukları ve senkronize alt drawdown şeridini yönetir.
 * - `file://` çevrimdışı modda (veya ağ bağlantısı yokken) yerel deterministik
 *   portföy yarışı simülasyonuyla kesintisiz çalışır.
 * - Tüm dinamik HTML çıktılarında `escapeHtml` kullanır.
 */
(function (global) {
    'use strict';

    // -----------------------------------------------------------------------
    // 1. Safe Escaping & Formatting Helpers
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

    function fmtTry(val, showSign = false) {
        const n = Number(val);
        if (!Number.isFinite(n)) return '₺0';
        const absStr = Math.abs(n).toLocaleString('tr-TR', {
            minimumFractionDigits: 0,
            maximumFractionDigits: 0,
        });
        if (n < 0) return `-₺${absStr}`;
        if (showSign && n > 0) return `+₺${absStr}`;
        return `₺${absStr}`;
    }

    function fmtTryExact(val, showSign = false) {
        const n = Number(val);
        if (!Number.isFinite(n)) return '₺0,00';
        const absStr = Math.abs(n).toLocaleString('tr-TR', {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        });
        if (n < 0) return `-₺${absStr}`;
        if (showSign && n > 0) return `+₺${absStr}`;
        return `₺${absStr}`;
    }

    function fmtPct(val, showSign = true, decimals = 2) {
        const n = Number(val);
        if (!Number.isFinite(n)) return '%0.00';
        const fixed = Math.abs(n).toFixed(decimals);
        if (n < 0) return `-%${fixed}`;
        if (showSign && n > 0) return `+%${fixed}`;
        return `%${fixed}`;
    }

    function getApiBaseUrl() {
        if (typeof global.getApiBase === 'function') {
            return global.getApiBase();
        }
        if (global.location && global.location.origin && global.location.origin !== 'null') {
            return global.location.origin;
        }
        return 'http://localhost:8000';
    }

    function isOfflineFileMode() {
        if (typeof global.isStandaloneFileMode === 'function') {
            return Boolean(global.isStandaloneFileMode());
        }
        return Boolean(global.location && global.location.protocol === 'file:');
    }

    function getCurrentTheme() {
        if (typeof document !== 'undefined' && document.body) {
            return document.body.getAttribute('data-theme') || 'dark';
        }
        return 'dark';
    }

    // -----------------------------------------------------------------------
    // 2. Presets, Universe & Module State
    // -----------------------------------------------------------------------
    const CORE_DB_TICKERS = ['THYAO', 'PGSUS', 'KCHOL', 'AGHOL', 'BERA', 'TUPRS'];

    const CORE_EXTRA_META = {
        BERA: {
            ticker: 'BERA',
            name: 'Bera Holding A.Ş.',
            sector: 'İmalat / Holding',
            bist30: false,
            fallback_price: 21.8,
        },
    };

    const DEFAULT_PRESETS = [
        {
            id: 'aviation_duo',
            shortLabel: 'Havacılık İkilisi',
            name: 'Havacılık İkilisi',
            allocations: [
                { ticker: 'THYAO', weight_pct: 50 },
                { ticker: 'PGSUS', weight_pct: 50 },
            ],
            default_lookback_days: 252,
            default_rebalance: 'none',
            default_initial_capital: 100000,
        },
        {
            id: 'bluechip_mix',
            shortLabel: 'Holding & Sanayi',
            name: 'BIST Holding & Sanayi',
            allocations: [
                { ticker: 'KCHOL', weight_pct: 40 },
                { ticker: 'THYAO', weight_pct: 35 },
                { ticker: 'AGHOL', weight_pct: 25 },
            ],
            default_lookback_days: 252,
            default_rebalance: 'none',
            default_initial_capital: 100000,
        },
        {
            id: 'balanced_five',
            shortLabel: "5'li Çekirdek Sepet",
            name: "5'li Çekirdek Sepet",
            allocations: [
                { ticker: 'THYAO', weight_pct: 25 },
                { ticker: 'KCHOL', weight_pct: 25 },
                { ticker: 'PGSUS', weight_pct: 20 },
                { ticker: 'AGHOL', weight_pct: 15 },
                { ticker: 'BERA', weight_pct: 15 },
            ],
            default_lookback_days: 252,
            default_rebalance: 'monthly',
            default_initial_capital: 100000,
        },
        {
            id: 'single_leader',
            shortLabel: 'THYAO %100',
            name: 'Tek Hisse Odak (THYAO %100)',
            allocations: [
                { ticker: 'THYAO', weight_pct: 100 },
            ],
            default_lookback_days: 252,
            default_rebalance: 'none',
            default_initial_capital: 100000,
        },
    ];

    const SPEED_DAYS_PER_SEC = {
        '1x': 14,
        '5x': 60,
        '20x': 220,
        instant: Infinity,
    };

    const state = {
        initialized: false,
        hasRunOnce: false,
        isLoading: false,
        presets: DEFAULT_PRESETS.map((p) => ({
            ...p,
            allocations: p.allocations.map((a) => ({ ...a })),
        })),
        activePresetId: 'aviation_duo',
        allocations: [
            { ticker: 'THYAO', weight_pct: 50 },
            { ticker: 'PGSUS', weight_pct: 50 },
        ],
        initialCapital: 100000,
        lookbackDays: 252,
        rebalance: 'none',
        speed: '5x',
        isPlaying: false,
        currentFrame: 0,
        frameFloat: 0,
        rafId: null,
        lastRafTs: 0,
        result: null,
        isOfflineFallback: false,
        enhancedInjected: false,
        indexedEvents: [],
        lastEventCheckFrame: -1,
        lastEventLogCount: -1,
        eventToastTimer: null,
        raceChart: null,
        drawdownChart: null,
        themeObserver: null,
    };

    function getUniverseMap() {
        const map = Object.create(null);
        const list = Array.isArray(global.QUANTFLUX_BIST100) ? global.QUANTFLUX_BIST100 : [];
        for (let i = 0; i < list.length; i += 1) {
            const item = list[i];
            if (item && item.ticker) {
                map[item.ticker] = item;
            }
        }
        Object.keys(CORE_EXTRA_META).forEach((k) => {
            if (!map[k]) map[k] = CORE_EXTRA_META[k];
        });
        return map;
    }

    function getTickerMeta(ticker) {
        const clean = String(ticker || '').trim().toUpperCase().replace(/\.IS$/, '');
        const uMap = getUniverseMap();
        if (uMap[clean]) return uMap[clean];
        return {
            ticker: clean,
            name: `${clean} BIST Hisse`,
            sector: 'BIST',
            bist30: false,
            fallback_price: 100.0,
        };
    }

    // -----------------------------------------------------------------------
    // 3. Offline Deterministic Fallback Simulation (`file://` / Network Down)
    // -----------------------------------------------------------------------
    function hashTickerSeed(ticker) {
        let h = 2166136261;
        const s = String(ticker || 'THYAO');
        for (let i = 0; i < s.length; i += 1) {
            h ^= s.charCodeAt(i);
            h = Math.imul(h, 16777619);
        }
        return (h >>> 0) % 1000;
    }

    function buildOfflineBacktest(allocs, capital, lookbackDays, rebalanceMode) {
        const rawSum = allocs.reduce((acc, a) => acc + Math.max(0.01, Number(a.weight_pct) || 0), 0);
        const wasNorm = Math.abs(rawSum - 100) > 1e-4;
        const normAllocs = [];
        let accRounded = 0;

        allocs.forEach((a, idx) => {
            const w = Math.max(0.01, Number(a.weight_pct) || 0);
            let pct;
            if (idx < allocs.length - 1) {
                pct = Math.round((w / rawSum) * 10000) / 100;
                accRounded += pct;
            } else {
                pct = Math.max(0.01, Math.round((100 - accRounded) * 100) / 100);
            }
            const meta = getTickerMeta(a.ticker);
            normAllocs.push({
                ticker: meta.ticker,
                name: meta.name,
                sector: meta.sector,
                weight_pct: pct,
                raw_weight_pct: Math.round(w * 100) / 100,
                weight_fraction: pct / 100,
                fallback_price: Number(meta.fallback_price) || 100,
            });
        });

        const nDays = Math.max(60, Math.min(504, Number(lookbackDays) || 252));
        // Generate deterministic weekday dates ending 2026-11-26
        const dates = [];
        const endDate = new Date(Date.UTC(2026, 10, 26));
        const cur = new Date(endDate.getTime());
        while (dates.length < nDays) {
            const dow = cur.getUTCDay();
            if (dow !== 0 && dow !== 6) {
                dates.push(cur.toISOString().slice(0, 10));
            }
            cur.setUTCDate(cur.getUTCDate() - 1);
        }
        dates.reverse();

        // Deterministic benchmark + stock price paths (zero randomness)
        const benchPrices = new Array(nDays);
        let bPx = 9650.0;
        for (let t = 0; t < nDays; t += 1) {
            const mktRet = 0.00042 + 0.0095 * Math.sin(t * 0.21) + 0.0052 * Math.cos(t * 0.53);
            if (t > 0) bPx = Math.max(100, bPx * Math.exp(mktRet));
            benchPrices[t] = bPx;
        }

        const assetPrices = normAllocs.map((alloc) => {
            const seed = hashTickerSeed(alloc.ticker);
            const f1 = 0.31 + (seed % 17) * 0.018;
            const f2 = 0.67 + (seed % 13) * 0.021;
            const drift = 0.00055 + ((seed % 9) - 3) * 0.00014;
            const beta = 0.85 + (seed % 7) * 0.06;
            const arr = new Array(nDays);
            let px = Math.max(5, alloc.fallback_price * 0.88);
            for (let t = 0; t < nDays; t += 1) {
                const mktRet = 0.00042 + 0.0095 * Math.sin(t * 0.21) + 0.0052 * Math.cos(t * 0.53);
                const idio = 0.0075 * Math.sin((t + seed) * f1) + 0.0045 * Math.cos((t + seed * 2) * f2);
                if (t > 0) px = Math.max(1, px * Math.exp(drift + beta * mktRet + idio));
                arr[t] = px;
            }
            return arr;
        });

        const nAssets = normAllocs.length;
        let shares = normAllocs.map((a, i) => (capital * a.weight_fraction) / assetPrices[i][0]);
        const cumPnl = new Array(nAssets).fill(0);
        const portVals = new Array(nDays);
        const benchVals = new Array(nDays);
        const rebalanceDates = [];

        portVals[0] = capital;
        benchVals[0] = capital;
        let finalAssetVals = shares.map((sh, i) => sh * assetPrices[i][0]);

        for (let t = 1; t < nDays; t += 1) {
            let pSum = 0;
            const pos = new Array(nAssets);
            for (let i = 0; i < nAssets; i += 1) {
                cumPnl[i] += shares[i] * (assetPrices[i][t] - assetPrices[i][t - 1]);
                pos[i] = shares[i] * assetPrices[i][t];
                pSum += pos[i];
            }
            portVals[t] = pSum;
            benchVals[t] = capital * (benchPrices[t] / benchPrices[0]);
            finalAssetVals = pos;

            if (rebalanceMode === 'monthly' && dates[t].slice(0, 7) !== dates[t - 1].slice(0, 7)) {
                shares = normAllocs.map((a, i) => (pSum * a.weight_fraction) / assetPrices[i][t]);
                rebalanceDates.push(dates[t]);
            }
        }

        const timeline = [];
        let runPeak = portVals[0];
        let maxDd = 0;
        let maxDdDate = dates[0];
        let peakVal = portVals[0];
        let peakDate = dates[0];
        let bestDay = { date: dates[0], return_pct: 0 };
        let worstDay = { date: dates[0], return_pct: 0 };
        const dailyRets = [];
        const benchRets = [];

        for (let t = 0; t < nDays; t += 1) {
            if (portVals[t] > runPeak) runPeak = portVals[t];
            if (portVals[t] > peakVal) {
                peakVal = portVals[t];
                peakDate = dates[t];
            }
            const ddPct = runPeak > 0 ? Math.min(0, ((portVals[t] - runPeak) / runPeak) * 100) : 0;
            if (ddPct < maxDd) {
                maxDd = ddPct;
                maxDdDate = dates[t];
            }
            const dRet = t === 0 ? 0 : (portVals[t] / portVals[t - 1] - 1);
            const bRet = t === 0 ? 0 : (benchVals[t] / benchVals[t - 1] - 1);
            if (t > 0) {
                dailyRets.push(dRet);
                benchRets.push(bRet);
                const dRetPct = Math.round(dRet * 10000) / 100;
                if (t === 1 || dRetPct > bestDay.return_pct) {
                    bestDay = { date: dates[t], return_pct: dRetPct };
                }
                if (t === 1 || dRetPct < worstDay.return_pct) {
                    worstDay = { date: dates[t], return_pct: dRetPct };
                }
            }

            const pRetPct = ((portVals[t] / capital) - 1) * 100;
            const bRetPct = ((benchVals[t] / capital) - 1) * 100;
            timeline.push({
                date: dates[t],
                portfolio_value: Math.round(portVals[t] * 100) / 100,
                benchmark_value: Math.round(benchVals[t] * 100) / 100,
                portfolio_return_pct: Math.round(pRetPct * 100) / 100,
                benchmark_return_pct: Math.round(bRetPct * 100) / 100,
                alpha_pct: Math.round((pRetPct - bRetPct) * 100) / 100,
                drawdown_pct: Math.round(ddPct * 100) / 100,
                daily_return_pct: Math.round(dRet * 10000) / 100,
            });
        }

        const finalVal = portVals[nDays - 1];
        const benchFinal = benchVals[nDays - 1];
        const netProfit = finalVal - capital;
        const totRet = ((finalVal / capital) - 1) * 100;
        const benchTotRet = ((benchFinal / capital) - 1) * 100;
        const years = Math.max((nDays - 1) / 252, 1 / 252);
        const cagr = (Math.pow(Math.max(0.01, finalVal / capital), 1 / years) - 1) * 100;

        const meanR = dailyRets.reduce((s, r) => s + r, 0) / Math.max(1, dailyRets.length);
        const varR = dailyRets.reduce((s, r) => s + Math.pow(r - meanR, 2), 0) / Math.max(1, dailyRets.length - 1);
        const stdR = Math.sqrt(Math.max(0, varR));
        const annVol = stdR * Math.sqrt(252) * 100;
        const sharpe = stdR > 1e-9 ? (meanR / stdR) * Math.sqrt(252) : 0;

        const dsSq = dailyRets.reduce((s, r) => s + Math.pow(Math.min(0, r), 2), 0) / Math.max(1, dailyRets.length);
        const dsDev = Math.sqrt(dsSq);
        const sortino = dsDev > 1e-9 ? (meanR / dsDev) * Math.sqrt(252) : 0;

        const meanB = benchRets.reduce((s, r) => s + r, 0) / Math.max(1, benchRets.length);
        let cov = 0;
        let varB = 0;
        for (let k = 0; k < dailyRets.length; k += 1) {
            cov += (dailyRets[k] - meanR) * (benchRets[k] - meanB);
            varB += Math.pow(benchRets[k] - meanB, 2);
        }
        const beta = varB > 1e-12 ? cov / varB : 1.0;
        const winDays = dailyRets.filter((r) => r > 0).length;
        const winRate = (winDays / Math.max(1, dailyRets.length)) * 100;

        const totalFinalPos = finalAssetVals.reduce((s, v) => s + v, 0) || 1;
        const assetContributions = normAllocs.map((a, i) => {
            const startPx = assetPrices[i][0];
            const endPx = assetPrices[i][nDays - 1];
            const periodRet = ((endPx / startPx) - 1) * 100;
            return {
                ticker: a.ticker,
                name: a.name,
                sector: a.sector,
                initial_weight_pct: a.weight_pct,
                final_weight_pct: Math.round((finalAssetVals[i] / totalFinalPos) * 10000) / 100,
                start_price: Math.round(startPx * 100) / 100,
                end_price: Math.round(endPx * 100) / 100,
                period_return_pct: Math.round(periodRet * 100) / 100,
                initial_value_tl: Math.round(capital * a.weight_fraction * 100) / 100,
                final_value_tl: Math.round(finalAssetVals[i] * 100) / 100,
                profit_contribution_tl: Math.round(cumPnl[i] * 100) / 100,
                return_contribution_pct: Math.round((cumPnl[i] / capital) * 10000) / 100,
            };
        });

        return {
            benchmark: 'XU100',
            initial_capital: capital,
            lookback_days: lookbackDays,
            actual_trading_days: nDays,
            start_date: dates[0],
            end_date: dates[nDays - 1],
            rebalance: rebalanceMode,
            rebalance_count: rebalanceDates.length,
            rebalance_dates: rebalanceDates,
            weights_normalized: wasNorm,
            live_synced_tickers: [],
            data_source: 'offline_deterministic_simulation',
            allocations: normAllocs,
            metrics: {
                final_value: Math.round(finalVal * 100) / 100,
                benchmark_final_value: Math.round(benchFinal * 100) / 100,
                net_profit_tl: Math.round(netProfit * 100) / 100,
                total_return_pct: Math.round(totRet * 100) / 100,
                benchmark_return_pct: Math.round(benchTotRet * 100) / 100,
                alpha_pct: Math.round((totRet - benchTotRet) * 100) / 100,
                beat_benchmark: finalVal > benchFinal,
                annualized_return_pct: Math.round(cagr * 100) / 100,
                annualized_volatility_pct: Math.round(annVol * 100) / 100,
                sharpe_ratio: Math.round(sharpe * 100) / 100,
                sortino_ratio: Math.round(sortino * 100) / 100,
                max_drawdown_pct: Math.round(maxDd * 100) / 100,
                max_drawdown_date: maxDdDate,
                peak_value: Math.round(peakVal * 100) / 100,
                peak_date: peakDate,
                win_rate_pct: Math.round(winRate * 100) / 100,
                best_day: bestDay,
                worst_day: worstDay,
                beta_vs_xu100: Math.round(beta * 1000) / 1000,
            },
            asset_contributions: assetContributions,
            events: [
                {
                    date: bestDay.date,
                    type: 'rally',
                    ticker: null,
                    label: 'En Güçlü Ralli Günü',
                    description: `Portföy tek günde ${fmtPct(bestDay.return_pct)} ile dönem içi en güçlü yükselişini kaydetti.`,
                    portfolio_value: Math.round(finalVal * 100) / 100,
                    return_pct: bestDay.return_pct,
                },
                {
                    date: worstDay.date,
                    type: 'shock',
                    ticker: null,
                    label: 'En Sert Günlük Düşüş',
                    description: `Portföy tek günde ${fmtPct(worstDay.return_pct)} ile dönem içi en sert düşüşünü yaşadı.`,
                    portfolio_value: Math.round(finalVal * 100) / 100,
                    return_pct: worstDay.return_pct,
                },
                {
                    date: peakDate,
                    type: 'peak',
                    ticker: null,
                    label: 'Portföy Zirvesi',
                    description: `Portföy ${fmtTryExact(peakVal)} zirvesine ulaştı.`,
                    portfolio_value: Math.round(peakVal * 100) / 100,
                    return_pct: Math.round(((peakVal / capital) - 1) * 10000) / 100,
                },
                {
                    date: maxDdDate,
                    type: 'max_dd',
                    ticker: null,
                    label: 'Maksimum Düşüş Dibi',
                    description: `Zirveden ${fmtPct(maxDd, false)} gerileme kaydedildi.`,
                    portfolio_value: Math.round(finalVal * 100) / 100,
                    return_pct: Math.round(maxDd * 100) / 100,
                },
            ].sort((a, b) => String(a.date).localeCompare(String(b.date))),
            timeline,
        };
    }

    // -----------------------------------------------------------------------
    // 4. Portfolio Builder UI Rendering
    // -----------------------------------------------------------------------
    function populateTickerDropdown() {
        const sel = document.getElementById('tmTickerSelect');
        if (!sel) return;

        const uMap = getUniverseMap();
        const usedSet = new Set(state.allocations.map((a) => a.ticker));

        const coreOptions = [];
        const restOptions = [];

        CORE_DB_TICKERS.forEach((ticker) => {
            const meta = uMap[ticker] || getTickerMeta(ticker);
            if (!usedSet.has(ticker)) {
                coreOptions.push(meta);
            }
        });

        const allTickers = Object.keys(uMap).sort();
        allTickers.forEach((ticker) => {
            if (CORE_DB_TICKERS.includes(ticker) || usedSet.has(ticker)) return;
            restOptions.push(uMap[ticker]);
        });

        let html = '';
        if (coreOptions.length > 0) {
            html += '<optgroup label="★ Hazır Veritabanı (Anında Yarış)">';
            coreOptions.forEach((m) => {
                html += `<option value="${esc(m.ticker)}">${esc(m.ticker)} — ${esc(m.name)}</option>`;
            });
            html += '</optgroup>';
        }
        if (restOptions.length > 0) {
            html += '<optgroup label="BIST-100 Evreni (Canlı Veri)">';
            restOptions.forEach((m) => {
                html += `<option value="${esc(m.ticker)}">${esc(m.ticker)} — ${esc(m.name)} (${esc(m.sector)})</option>`;
            });
            html += '</optgroup>';
        }
        if (!html) {
            html = '<option value="">Tüm hisseler eklendi</option>';
        }
        sel.innerHTML = html;

        const addBtn = document.getElementById('tmAddTickerBtn');
        if (addBtn) {
            addBtn.disabled = state.allocations.length >= 5 || !sel.value;
        }
    }

    function renderPresetChips() {
        const container = document.getElementById('tmPresetBar');
        if (!container) return;

        const chipsHtml = state.presets
            .map((p) => {
                const isActive = state.activePresetId === p.id;
                const label = p.shortLabel || p.name;
                return `<button type="button" class="tm-preset-chip${isActive ? ' active' : ''}" data-preset-id="${esc(p.id)}" title="${esc(p.name)}">${esc(label)}</button>`;
            })
            .join('');

        container.innerHTML = `<span class="tm-preset-label">Hazır Sepetler:</span>${chipsHtml}`;
    }

    function updateWeightSummary() {
        const total = state.allocations.reduce((s, a) => s + (Number(a.weight_pct) || 0), 0);
        const pill = document.getElementById('tmWeightTotalPill');
        const note = document.getElementById('tmWeightNote');
        const countEl = document.getElementById('tmStockCountLabel');

        if (countEl) {
            countEl.textContent = `Seçili Hisseler (${state.allocations.length}/5)`;
        }
        if (pill) {
            const isExact = Math.abs(total - 100) < 0.05;
            pill.textContent = `Toplam: %${total.toFixed(1)}`;
            pill.classList.toggle('is-unbalanced', !isExact);
        }
        if (note) {
            if (Math.abs(total - 100) < 0.05) {
                note.textContent = 'Ağırlıklar tam %100 dengede';
            } else {
                note.textContent = "Yarış başlarken otomatik %100'e normalize edilir";
            }
        }
    }

    function renderAllocationRows() {
        const listEl = document.getElementById('tmAllocationList');
        if (!listEl) return;

        const canRemove = state.allocations.length > 1;
        const rowsHtml = state.allocations
            .map((alloc, idx) => {
                const meta = getTickerMeta(alloc.ticker);
                const wVal = clamp(alloc.weight_pct, 1, 100);
                return `
                    <div class="tm-alloc-row" data-idx="${idx}">
                        <div class="tm-alloc-ident">
                            <div class="tm-alloc-ticker-line">
                                <span class="tm-alloc-code">${esc(meta.ticker)}</span>
                            </div>
                            <span class="tm-alloc-name" title="${esc(meta.name)}">${esc(meta.name)}</span>
                        </div>
                        <input type="range" class="tm-weight-slider" data-idx="${idx}" min="1" max="100" step="1" value="${esc(Math.round(wVal))}" aria-label="${esc(meta.ticker)} ağırlık sürgüsü">
                        <div class="tm-weight-input-wrap">
                            <input type="number" class="tm-weight-num" data-idx="${idx}" min="1" max="100" step="1" value="${esc(Number(wVal.toFixed(1)))}" aria-label="${esc(meta.ticker)} ağırlık yüzdesi">
                            <span class="tm-weight-pct-sign">%</span>
                        </div>
                        <button type="button" class="tm-remove-btn" data-remove-idx="${idx}" title="Hisseyi çıkar" ${canRemove ? '' : 'disabled'}>×</button>
                    </div>
                `;
            })
            .join('');

        listEl.innerHTML = rowsHtml;
        updateWeightSummary();
        populateTickerDropdown();
    }

    function syncSegmentedControls() {
        document.querySelectorAll('#view-timemachine [data-capital]').forEach((btn) => {
            btn.classList.toggle('active', Number(btn.getAttribute('data-capital')) === state.initialCapital);
        });
        document.querySelectorAll('#view-timemachine [data-lookback]').forEach((btn) => {
            btn.classList.toggle('active', Number(btn.getAttribute('data-lookback')) === state.lookbackDays);
        });
        document.querySelectorAll('#view-timemachine [data-rebalance]').forEach((btn) => {
            btn.classList.toggle('active', btn.getAttribute('data-rebalance') === state.rebalance);
        });
        document.querySelectorAll('#view-timemachine [data-speed]').forEach((btn) => {
            btn.classList.toggle('active', btn.getAttribute('data-speed') === state.speed);
        });
    }

    function showErrorBanner(msg) {
        const banner = document.getElementById('tmErrorBanner');
        if (!banner) return;
        if (!msg) {
            banner.classList.remove('is-visible');
            banner.innerHTML = '';
            return;
        }
        banner.innerHTML = `<span>⚠ ${esc(msg)}</span>`;
        banner.classList.add('is-visible');
    }

    function updateSourceBadge(isOffline, syncedTickers) {
        const pill = document.getElementById('tmSourcePill');
        if (!pill) return;
        pill.classList.toggle('is-offline', Boolean(isOffline));
        if (isOffline) {
            pill.innerHTML = '<span class="tm-source-dot"></span><span>ÇEVRİMDIŞI YEREL SİMÜLASYON</span>';
        } else if (Array.isArray(syncedTickers) && syncedTickers.length > 0) {
            pill.innerHTML = `<span class="tm-source-dot"></span><span>CANLI BIST (${esc(syncedTickers.join(', '))} Güncellendi)</span>`;
        } else {
            pill.innerHTML = '<span class="tm-source-dot"></span><span>GERÇEK BIST FİYAT · SQLite</span>';
        }
    }

    // -----------------------------------------------------------------------
    // 5. Chart.js Theme Palette & Canvas Management
    // -----------------------------------------------------------------------
    function getChartPalette() {
        const theme = getCurrentTheme();
        if (theme === 'light') {
            return {
                grid: 'rgba(15, 23, 42, 0.08)',
                tick: '#475569',
                portLine: '#0891b2',
                portTop: 'rgba(8, 145, 178, 0.28)',
                portBot: 'rgba(8, 145, 178, 0.01)',
                benchLine: '#d97706',
                ddLine: '#e11d48',
                ddFill: 'rgba(225, 29, 72, 0.16)',
                tooltipBg: 'rgba(15, 23, 42, 0.94)',
                tooltipText: '#f8fafc',
            };
        }
        if (theme === 'sepia') {
            return {
                grid: 'rgba(74, 58, 40, 0.12)',
                tick: '#5c4b37',
                portLine: '#0f766e',
                portTop: 'rgba(15, 118, 110, 0.28)',
                portBot: 'rgba(15, 118, 110, 0.02)',
                benchLine: '#b45309',
                ddLine: '#be123c',
                ddFill: 'rgba(190, 18, 60, 0.16)',
                tooltipBg: 'rgba(59, 45, 29, 0.95)',
                tooltipText: '#fdf6e3',
            };
        }
        return {
            grid: 'rgba(148, 163, 184, 0.1)',
            tick: '#94a3b8',
            portLine: '#22d3ee',
            portTop: 'rgba(34, 211, 238, 0.34)',
            portBot: 'rgba(34, 211, 238, 0.0)',
            benchLine: '#f59e0b',
            ddLine: '#fb7185',
            ddFill: 'rgba(244, 63, 94, 0.22)',
            tooltipBg: 'rgba(9, 13, 22, 0.95)',
            tooltipText: '#f8fafc',
        };
    }

    function buildRaceCharts(result) {
        if (typeof global.Chart === 'undefined') return;
        const timeline = result && Array.isArray(result.timeline) ? result.timeline : [];
        if (timeline.length === 0) return;

        const pal = getChartPalette();
        const labels = timeline.map((p) => p.date);

        let minVal = Infinity;
        let maxVal = -Infinity;
        let minDd = 0;
        for (let i = 0; i < timeline.length; i += 1) {
            const pv = timeline[i].portfolio_value;
            const bv = timeline[i].benchmark_value;
            const dd = timeline[i].drawdown_pct;
            if (pv < minVal) minVal = pv;
            if (bv < minVal) minVal = bv;
            if (pv > maxVal) maxVal = pv;
            if (bv > maxVal) maxVal = bv;
            if (dd < minDd) minDd = dd;
        }
        const span = Math.max(1000, maxVal - minVal);
        const yMin = Math.max(0, Math.floor((minVal - span * 0.07) / 100) * 100);
        const yMax = Math.ceil((maxVal + span * 0.07) / 100) * 100;
        const ddFloor = Math.min(-5, Math.floor(minDd * 1.15));

        // 1. Main Race Canvas (#tmRaceCanvas)
        const raceCanvas = document.getElementById('tmRaceCanvas');
        if (raceCanvas) {
            if (state.raceChart) {
                state.raceChart.destroy();
                state.raceChart = null;
            }
            const ctx = raceCanvas.getContext('2d');
            const grad = ctx.createLinearGradient(0, 0, 0, raceCanvas.clientHeight || 340);
            grad.addColorStop(0, pal.portTop);
            grad.addColorStop(1, pal.portBot);

            const emptySeries = new Array(timeline.length).fill(null);
            const emptyBench = new Array(timeline.length).fill(null);

            state.raceChart = new global.Chart(ctx, {
                type: 'line',
                data: {
                    labels,
                    datasets: [
                        {
                            label: 'Portföyüm (TL)',
                            data: emptySeries,
                            borderColor: pal.portLine,
                            backgroundColor: grad,
                            borderWidth: 2.8,
                            fill: true,
                            tension: 0.14,
                            spanGaps: false,
                            pointRadius: (c) => (c.dataIndex === state.currentFrame ? 5.5 : 0),
                            pointHoverRadius: 5,
                            pointBackgroundColor: pal.portLine,
                            pointBorderColor: '#ffffff',
                            pointBorderWidth: 2,
                        },
                        {
                            label: 'BIST-100 (XU100)',
                            data: emptyBench,
                            borderColor: pal.benchLine,
                            backgroundColor: 'transparent',
                            borderWidth: 2.1,
                            borderDash: [6, 4],
                            fill: false,
                            tension: 0.14,
                            spanGaps: false,
                            pointRadius: (c) => (c.dataIndex === state.currentFrame ? 4.5 : 0),
                            pointHoverRadius: 5,
                            pointBackgroundColor: pal.benchLine,
                            pointBorderColor: '#ffffff',
                            pointBorderWidth: 1.5,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: false,
                    interaction: {
                        mode: 'index',
                        intersect: false,
                    },
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            backgroundColor: pal.tooltipBg,
                            titleColor: pal.tooltipText,
                            bodyColor: pal.tooltipText,
                            borderColor: pal.portLine,
                            borderWidth: 1,
                            padding: 10,
                            callbacks: {
                                label: (ctxItem) => {
                                    if (ctxItem.parsed.y === null || ctxItem.parsed.y === undefined) return '';
                                    return `${ctxItem.dataset.label}: ${fmtTryExact(ctxItem.parsed.y)}`;
                                },
                            },
                        },
                    },
                    scales: {
                        x: {
                            grid: { color: pal.grid, drawBorder: false },
                            ticks: {
                                color: pal.tick,
                                maxTicksLimit: 8,
                                font: { size: 11 },
                            },
                        },
                        y: {
                            min: yMin,
                            max: yMax,
                            grid: { color: pal.grid, drawBorder: false },
                            ticks: {
                                color: pal.tick,
                                font: { size: 11 },
                                callback: (v) => fmtTry(v),
                            },
                        },
                    },
                },
            });
        }

        // 2. Underwater Drawdown Canvas (#tmDrawdownCanvas)
        const ddCanvas = document.getElementById('tmDrawdownCanvas');
        if (ddCanvas) {
            if (state.drawdownChart) {
                state.drawdownChart.destroy();
                state.drawdownChart = null;
            }
            const ddCtx = ddCanvas.getContext('2d');
            state.drawdownChart = new global.Chart(ddCtx, {
                type: 'line',
                data: {
                    labels,
                    datasets: [
                        {
                            label: 'Drawdown (%)',
                            data: new Array(timeline.length).fill(null),
                            borderColor: pal.ddLine,
                            backgroundColor: pal.ddFill,
                            borderWidth: 1.8,
                            fill: 'origin',
                            tension: 0.15,
                            pointRadius: (c) => (c.dataIndex === state.currentFrame ? 4 : 0),
                            pointBackgroundColor: pal.ddLine,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: false,
                    interaction: { mode: 'index', intersect: false },
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            backgroundColor: pal.tooltipBg,
                            titleColor: pal.tooltipText,
                            bodyColor: pal.tooltipText,
                            callbacks: {
                                label: (c) => {
                                    if (c.parsed.y === null || c.parsed.y === undefined) return '';
                                    return `Drawdown: ${c.parsed.y.toFixed(2)}%`;
                                },
                            },
                        },
                    },
                    scales: {
                        x: {
                            grid: { display: false },
                            ticks: { color: pal.tick, maxTicksLimit: 5, font: { size: 10 } },
                        },
                        y: {
                            min: ddFloor,
                            max: 0,
                            grid: { color: pal.grid },
                            ticks: {
                                color: pal.tick,
                                maxTicksLimit: 4,
                                font: { size: 10 },
                                callback: (v) => `${v}%`,
                            },
                        },
                    },
                },
            });
        }
    }

    // -----------------------------------------------------------------------
    // 6. Frame Rendering, Live Telemetry & Bottom Panels
    // -----------------------------------------------------------------------
    function renderFrame(frameIdx) {
        const res = state.result;
        if (!res || !Array.isArray(res.timeline) || res.timeline.length === 0) return;

        const timeline = res.timeline;
        const maxIdx = timeline.length - 1;
        const idx = clamp(Math.floor(frameIdx), 0, maxIdx);
        state.currentFrame = idx;

        const pt = timeline[idx];
        const capital = Number(res.initial_capital) || 100000;

        // 1. Update Live Telemetry Counters (Layer 2)
        const portValEl = document.getElementById('tmTelPortfolioVal');
        const portRetEl = document.getElementById('tmTelPortfolioRet');
        const portSubEl = document.getElementById('tmTelPortfolioSub');
        if (portValEl) portValEl.textContent = fmtTry(pt.portfolio_value);
        if (portRetEl) {
            portRetEl.textContent = fmtPct(pt.portfolio_return_pct);
            portRetEl.classList.toggle('is-pos', pt.portfolio_return_pct >= 0);
            portRetEl.classList.toggle('is-neg', pt.portfolio_return_pct < 0);
        }
        if (portSubEl) {
            const diffTl = pt.portfolio_value - capital;
            portSubEl.textContent = `${fmtTry(capital)} ➔ ${fmtTry(diffTl, true)}`;
        }

        const benchValEl = document.getElementById('tmTelBenchVal');
        const benchRetEl = document.getElementById('tmTelBenchRet');
        const benchSubEl = document.getElementById('tmTelBenchSub');
        if (benchValEl) benchValEl.textContent = fmtTry(pt.benchmark_value);
        if (benchRetEl) {
            benchRetEl.textContent = fmtPct(pt.benchmark_return_pct);
            benchRetEl.classList.toggle('is-pos', pt.benchmark_return_pct >= 0);
            benchRetEl.classList.toggle('is-neg', pt.benchmark_return_pct < 0);
        }
        if (benchSubEl) {
            const bDiff = pt.benchmark_value - capital;
            benchSubEl.textContent = `XU100 Net: ${fmtTry(bDiff, true)}`;
        }

        const alphaTl = pt.portfolio_value - pt.benchmark_value;
        const alphaPct = pt.alpha_pct;
        const alphaCard = document.getElementById('tmTelAlphaCard');
        const alphaValEl = document.getElementById('tmTelAlphaVal');
        const alphaPctEl = document.getElementById('tmTelAlphaPct');
        const alphaBarEl = document.getElementById('tmTelAlphaBar');
        const isAlphaPos = alphaTl >= 0;

        if (alphaCard) alphaCard.classList.toggle('is-neg', !isAlphaPos);
        if (alphaValEl) {
            alphaValEl.textContent = fmtTry(alphaTl, true);
            alphaValEl.classList.toggle('is-pos', isAlphaPos);
            alphaValEl.classList.toggle('is-neg', !isAlphaPos);
        }
        if (alphaPctEl) {
            alphaPctEl.textContent = fmtPct(alphaPct);
            alphaPctEl.classList.toggle('is-pos', isAlphaPos);
            alphaPctEl.classList.toggle('is-neg', !isAlphaPos);
        }
        if (alphaBarEl) {
            const mag = clamp(Math.abs(alphaPct) / 40, 0, 1) * 50; // max 50% width from center
            alphaBarEl.classList.toggle('is-neg', !isAlphaPos);
            if (isAlphaPos) {
                alphaBarEl.style.left = '50%';
                alphaBarEl.style.width = `${mag.toFixed(1)}%`;
            } else {
                alphaBarEl.style.left = `${(50 - mag).toFixed(1)}%`;
                alphaBarEl.style.width = `${mag.toFixed(1)}%`;
            }
        }

        const dateEl = document.getElementById('tmTelDate');
        const dayEl = document.getElementById('tmTelDayCounter');
        const ddEl = document.getElementById('tmTelDrawdown');
        if (dateEl) dateEl.textContent = pt.date;
        if (dayEl) dayEl.textContent = `Gün ${idx + 1} / ${timeline.length}`;
        if (ddEl) {
            const isSevereDd = pt.drawdown_pct <= -15.0;
            ddEl.textContent = isSevereDd
                ? `⚠ DD: ${pt.drawdown_pct.toFixed(2)}%`
                : `DD: ${pt.drawdown_pct.toFixed(2)}%`;
            ddEl.classList.toggle('is-neg', pt.drawdown_pct < -5);
            ddEl.classList.toggle('is-pos', pt.drawdown_pct >= -5);
            ddEl.classList.toggle('is-severe', isSevereDd);
        }

        // 1b. MaxDD -15% Risk Pulse & Live Event Stream
        updateDrawdownAlert(pt.drawdown_pct);
        syncEventsAtFrame(idx, state.isPlaying);

        // 2. Update Scrubber
        const scrubber = document.getElementById('tmScrubber');
        const scrubCur = document.getElementById('tmScrubCurrent');
        if (scrubber) {
            scrubber.max = String(maxIdx);
            scrubber.value = String(idx);
        }
        if (scrubCur) {
            scrubCur.textContent = `${pt.date} (${idx + 1}/${timeline.length})`;
        }

        // 3. Update Race Chart & Drawdown Chart without animation lag
        if (state.raceChart) {
            const pArr = state.raceChart.data.datasets[0].data;
            const bArr = state.raceChart.data.datasets[1].data;
            for (let i = 0; i < timeline.length; i += 1) {
                if (i <= idx) {
                    pArr[i] = timeline[i].portfolio_value;
                    bArr[i] = timeline[i].benchmark_value;
                } else {
                    pArr[i] = null;
                    bArr[i] = null;
                }
            }
            state.raceChart.update('none');
        }

        if (state.drawdownChart) {
            const ddArr = state.drawdownChart.data.datasets[0].data;
            for (let i = 0; i < timeline.length; i += 1) {
                ddArr[i] = i <= idx ? timeline[i].drawdown_pct : null;
            }
            state.drawdownChart.update('none');
        }
    }

    function updatePlaybackControlsUI() {
        const playBtn = document.getElementById('tmPlayPauseBtn');
        const stateBadge = document.getElementById('tmRaceStateBadge');
        const res = state.result;
        const maxIdx = res && res.timeline ? res.timeline.length - 1 : 0;
        const isDone = Boolean(res && state.currentFrame >= maxIdx && !state.isPlaying);

        if (playBtn) {
            playBtn.textContent = state.isPlaying ? '⏸ Duraklat' : (isDone ? '▶ Tekrar Oynat' : '▶ Oynat');
        }
        if (stateBadge) {
            stateBadge.classList.remove('is-done', 'is-paused');
            if (state.isPlaying) {
                stateBadge.textContent = '● YARIŞIYOR';
            } else if (isDone) {
                stateBadge.textContent = '✓ YARIŞ TAMAMLANDI';
                stateBadge.classList.add('is-done');
            } else {
                stateBadge.textContent = '❚❚ DURAKLATILDI';
                stateBadge.classList.add('is-paused');
            }
        }

        // Show Final Race Scorecard when finished (100% or Instant)
        setScorecardVisibility(isDone);
    }

    // -----------------------------------------------------------------------
    // 6b. Live Event Cards, MaxDD -15% Pulse, Final Scorecard, Copilot & MD
    // -----------------------------------------------------------------------
    const EVENT_META_BY_TYPE = {
        earnings: { icon: '📊', tag: 'BİLANÇO', cls: 'is-earnings' },
        shock: { icon: '⚡', tag: 'ŞOK DÜŞÜŞ', cls: 'is-shock' },
        rally: { icon: '🚀', tag: 'RALLİ', cls: 'is-rally' },
        peak: { icon: '👑', tag: 'ZİRVE', cls: 'is-peak' },
        max_dd: { icon: '📉', tag: 'MAX DD DİBİ', cls: 'is-maxdd' },
    };

    function ensureEnhancedDom() {
        if (state.enhancedInjected) return;
        const root = document.getElementById('view-timemachine');
        if (!root) return;

        // 1. Risk alert pill in stage header
        const stageTitle = root.querySelector('.tm-stage-title');
        if (stageTitle && !document.getElementById('tmRiskAlertPill')) {
            const pill = document.createElement('span');
            pill.id = 'tmRiskAlertPill';
            pill.className = 'tm-risk-alert-pill';
            pill.setAttribute('aria-live', 'polite');
            pill.textContent = '⚠ RİSK UYARISI: DD ≤ -%15';
            stageTitle.appendChild(pill);
        }

        // 2. Floating live event toast inside chart top-right
        const chartWrap = root.querySelector('.tm-chart-wrap');
        if (chartWrap && !document.getElementById('tmLiveEventToast')) {
            const toast = document.createElement('div');
            toast.id = 'tmLiveEventToast';
            toast.className = 'tm-live-event-toast';
            toast.setAttribute('role', 'status');
            toast.setAttribute('aria-live', 'polite');
            chartWrap.appendChild(toast);
        }

        // 3. Historical Event Log strip below playback bar inside stage card
        const stageCard = root.querySelector('.tm-stage-card');
        if (stageCard && !document.getElementById('tmEventLogStrip')) {
            const strip = document.createElement('div');
            strip.id = 'tmEventLogStrip';
            strip.className = 'tm-event-log-strip';
            strip.innerHTML = `
                <div class="tm-event-log-head">
                    <span class="tm-event-log-title">Tarihsel Olay Günlüğü</span>
                    <span id="tmEventLogCount" class="tm-event-log-count">0 / 0 Olay</span>
                </div>
                <div id="tmEventLogList" class="tm-event-log-list">
                    <span class="tm-event-log-empty">Yarış ilerledikçe bilanço açıklama günleri, ralli, zirve ve şok anları burada işlenir...</span>
                </div>
            `;
            stageCard.appendChild(strip);
        }

        // 4. Final Race Scorecard Panel directly below stage card
        if (stageCard && !document.getElementById('tmScorecardPanel')) {
            const scPanel = document.createElement('section');
            scPanel.id = 'tmScorecardPanel';
            scPanel.className = 'tm-scorecard-panel glass is-hidden';
            scPanel.setAttribute('aria-label', 'Final Yarış Karnesi');
            stageCard.insertAdjacentElement('afterend', scPanel);
        }

        state.enhancedInjected = true;
    }

    function indexResultEvents(result) {
        const timeline = result && Array.isArray(result.timeline) ? result.timeline : [];
        const events = result && Array.isArray(result.events) ? result.events : [];
        const dateToIdx = new Map();
        for (let i = 0; i < timeline.length; i += 1) {
            dateToIdx.set(timeline[i].date, i);
        }
        const indexed = [];
        for (let i = 0; i < events.length; i += 1) {
            const ev = events[i];
            if (!ev || !ev.date) continue;
            const frameIdx = dateToIdx.has(ev.date) ? dateToIdx.get(ev.date) : -1;
            if (frameIdx >= 0) {
                indexed.push({ ...ev, frameIdx });
            }
        }
        indexed.sort((a, b) => a.frameIdx - b.frameIdx);
        state.indexedEvents = indexed;
        state.lastEventCheckFrame = -1;
        state.lastEventLogCount = -1;
        clearLiveEventToast();
    }

    function clearLiveEventToast() {
        if (state.eventToastTimer) {
            global.clearTimeout(state.eventToastTimer);
            state.eventToastTimer = null;
        }
        const toast = document.getElementById('tmLiveEventToast');
        if (toast) {
            toast.classList.remove('is-visible', 'is-earnings', 'is-shock', 'is-rally', 'is-peak', 'is-maxdd');
        }
    }

    function showLiveEventToast(ev) {
        const toast = document.getElementById('tmLiveEventToast');
        if (!toast || !ev) return;
        const meta = EVENT_META_BY_TYPE[ev.type] || { icon: '✦', tag: 'OLAY', cls: 'is-earnings' };
        const retVal = Number(ev.return_pct);
        const retStr = Number.isFinite(retVal) ? fmtPct(retVal) : '';

        toast.className = `tm-live-event-toast ${meta.cls} is-visible`;
        toast.innerHTML = `
            <div class="tm-let-top">
                <span class="tm-let-tag">${esc(meta.icon)} ${esc(meta.tag)}</span>
                <span class="tm-let-date">${esc(ev.date)}</span>
            </div>
            <div class="tm-let-label">${esc(ev.label)}</div>
            <div class="tm-let-sub">${esc(ev.description || retStr)}</div>
        `;

        if (state.eventToastTimer) {
            global.clearTimeout(state.eventToastTimer);
        }
        state.eventToastTimer = global.setTimeout(() => {
            toast.classList.remove('is-visible');
            state.eventToastTimer = null;
        }, 2800);
    }

    function syncEventsAtFrame(idx, isPlaying) {
        const indexed = state.indexedEvents || [];
        const prevFrame = state.lastEventCheckFrame;
        state.lastEventCheckFrame = idx;

        // Trigger floating live toast when crossing an event during active playback
        if (isPlaying && indexed.length > 0) {
            let latestTriggered = null;
            for (let i = 0; i < indexed.length; i += 1) {
                const ev = indexed[i];
                if ((prevFrame < 0 && ev.frameIdx === 0 && idx === 0) || (ev.frameIdx > prevFrame && ev.frameIdx <= idx)) {
                    latestTriggered = ev;
                }
            }
            if (latestTriggered) {
                showLiveEventToast(latestTriggered);
            }
        }

        // Update Historical Event Log strip only when count of reached events changes
        const reached = indexed.filter((ev) => ev.frameIdx <= idx);
        if (reached.length === state.lastEventLogCount) return;
        state.lastEventLogCount = reached.length;

        const countEl = document.getElementById('tmEventLogCount');
        const listEl = document.getElementById('tmEventLogList');
        if (countEl) {
            countEl.textContent = `${reached.length} / ${indexed.length} Olay`;
        }
        if (!listEl) return;

        if (reached.length === 0) {
            listEl.innerHTML = '<span class="tm-event-log-empty">Yarış ilerledikçe bilanço açıklama günleri, ralli, zirve ve şok anları burada işlenir...</span>';
            return;
        }

        listEl.innerHTML = reached
            .map((ev, rIdx) => {
                const meta = EVENT_META_BY_TYPE[ev.type] || { icon: '✦', tag: 'OLAY', cls: 'is-earnings' };
                const isLatest = rIdx === reached.length - 1;
                const retNum = Number(ev.return_pct);
                const retBadge = Number.isFinite(retNum) ? fmtPct(retNum) : '';
                return `
                    <button type="button" class="tm-event-chip ${meta.cls}${isLatest ? ' is-latest' : ''}" data-jump-frame="${ev.frameIdx}" title="${esc(ev.description || ev.label)}">
                        <span class="tm-event-chip-icon">${esc(meta.icon)}</span>
                        <span class="tm-event-chip-date">${esc(ev.date)}</span>
                        <span class="tm-event-chip-label">${esc(ev.label)}</span>
                        ${retBadge ? `<span class="tm-event-chip-ret">${esc(retBadge)}</span>` : ''}
                    </button>
                `;
            })
            .join('');
    }

    function updateDrawdownAlert(drawdownPct) {
        const isAlert = Number(drawdownPct) <= -15.0;
        const stageCard = document.querySelector('#view-timemachine .tm-stage-card');
        const riskPill = document.getElementById('tmRiskAlertPill');
        if (stageCard) {
            stageCard.classList.toggle('tm-dd-alert-pulse', isAlert);
        }
        if (riskPill) {
            riskPill.classList.toggle('is-active', isAlert);
            if (isAlert) {
                riskPill.textContent = `⚠ DRAWDOWN RİSKİ: ${Number(drawdownPct).toFixed(2)}%`;
            }
        }
    }

    function setScorecardVisibility(visible) {
        const panel = document.getElementById('tmScorecardPanel');
        if (!panel) return;
        panel.classList.toggle('is-hidden', !visible);
    }

    function renderScorecardPanel(result) {
        const panel = document.getElementById('tmScorecardPanel');
        if (!panel || !result || !result.metrics) return;

        const m = result.metrics;
        const beat = Boolean(m.beat_benchmark);
        const alphaPct = Number(m.alpha_pct) || 0;
        const alphaTl = (Number(m.final_value) || 0) - (Number(m.benchmark_final_value) || 0);
        const verdictText = beat
            ? `🏆 BIST-100 ENDEKSİNİ YENDİNİZ (${fmtPct(alphaPct)} Alpha)`
            : `📉 BIST-100 GERİSİNDE KALDI (${fmtPct(alphaPct)} Alpha)`;

        const rebalLabel = result.rebalance === 'monthly'
            ? `Aylık Dengeleme (${result.rebalance_count || 0} kez)`
            : 'Al & Tut';
        const bestDay = m.best_day || { date: '--', return_pct: 0 };
        const worstDay = m.worst_day || { date: '--', return_pct: 0 };

        // Map dates for click-to-jump on best/worst day cards
        const timeline = Array.isArray(result.timeline) ? result.timeline : [];
        const bestIdx = timeline.findIndex((p) => p.date === bestDay.date);
        const worstIdx = timeline.findIndex((p) => p.date === worstDay.date);

        panel.innerHTML = `
            <div id="tmVerdictBanner" class="tm-verdict-banner ${beat ? 'is-win' : 'is-loss'}">
                <div class="tm-verdict-main">
                    <div class="tm-verdict-title">${esc(verdictText)}</div>
                    <div class="tm-verdict-sub">
                        Portföy: <strong>${esc(fmtTryExact(m.final_value))}</strong> (${esc(fmtPct(m.total_return_pct))}) ·
                        XU100: <strong>${esc(fmtTryExact(m.benchmark_final_value))}</strong> (${esc(fmtPct(m.benchmark_return_pct))}) ·
                        Fark: <strong>${esc(fmtTryExact(alphaTl, true))}</strong>
                    </div>
                </div>
                <div class="tm-verdict-meta">
                    <span>${esc(result.start_date)} ➔ ${esc(result.end_date)} (${esc(result.actual_trading_days)} İşlem Günü)</span>
                    <span>Strateji: ${esc(rebalLabel)}</span>
                </div>
            </div>

            <div class="tm-sc-metrics-grid">
                <div class="tm-sc-metric-box">
                    <span class="tm-sc-label">Yıllık Bileşik Getiri (CAGR)</span>
                    <span class="tm-sc-val ${Number(m.annualized_return_pct) >= 0 ? 'is-pos' : 'is-neg'}">${esc(fmtPct(m.annualized_return_pct))}</span>
                    <span class="tm-sc-hint">Yıllık Volatilite: %${Number(m.annualized_volatility_pct || 0).toFixed(2)}</span>
                </div>
                <div class="tm-sc-metric-box" title="${esc(m.sharpe_note || 'Risk-ayarlı getiri oranı')}">
                    <span class="tm-sc-label">Sharpe Oranı</span>
                    <span class="tm-sc-val ${Number(m.sharpe_ratio) >= 0 ? 'is-cyan' : 'is-neg'}">${Number(m.sharpe_ratio || 0).toFixed(2)}</span>
                    <span class="tm-sc-hint">Risksiz Baz: %${Number(m.risk_free_rate_pct || 0).toFixed(0)}</span>
                </div>
                <div class="tm-sc-metric-box">
                    <span class="tm-sc-label">Sortino Oranı</span>
                    <span class="tm-sc-val ${Number(m.sortino_ratio) >= 0 ? 'is-cyan' : 'is-neg'}">${Number(m.sortino_ratio || 0).toFixed(2)}</span>
                    <span class="tm-sc-hint">Aşağı Yönlü Risk Ayarlı</span>
                </div>
                <div class="tm-sc-metric-box">
                    <span class="tm-sc-label">Maksimum Düşüş (MaxDD)</span>
                    <span class="tm-sc-val is-neg">${Number(m.max_drawdown_pct || 0).toFixed(2)}%</span>
                    <span class="tm-sc-hint">Dip: ${esc(m.max_drawdown_date || '--')}</span>
                </div>
                <div class="tm-sc-metric-box">
                    <span class="tm-sc-label">Kazanma Günü (Win Rate)</span>
                    <span class="tm-sc-val">${Number(m.win_rate_pct || 0).toFixed(1)}%</span>
                    <span class="tm-sc-hint">Zirve: ${esc(fmtTry(m.peak_value))}</span>
                </div>
                <div class="tm-sc-metric-box">
                    <span class="tm-sc-label">Portföy Beta (β vs XU100)</span>
                    <span class="tm-sc-val is-amber">${Number(m.beta_vs_xu100 || 0).toFixed(3)}</span>
                    <span class="tm-sc-hint">Piyasa Duyarlılığı</span>
                </div>
            </div>

            <div class="tm-sc-extremes-grid">
                <button type="button" class="tm-sc-extreme-card is-best" ${bestIdx >= 0 ? `data-jump-frame="${bestIdx}"` : ''}>
                    <div class="tm-sc-ext-left">
                        <span class="tm-sc-ext-badge">🚀 EN İYİ GÜN</span>
                        <span class="tm-sc-ext-date">${esc(bestDay.date || '--')}</span>
                    </div>
                    <span class="tm-sc-ext-ret is-pos">${esc(fmtPct(bestDay.return_pct))}</span>
                </button>
                <button type="button" class="tm-sc-extreme-card is-worst" ${worstIdx >= 0 ? `data-jump-frame="${worstIdx}"` : ''}>
                    <div class="tm-sc-ext-left">
                        <span class="tm-sc-ext-badge">⚡ EN KÖTÜ GÜN</span>
                        <span class="tm-sc-ext-date">${esc(worstDay.date || '--')}</span>
                    </div>
                    <span class="tm-sc-ext-ret is-neg">${esc(fmtPct(worstDay.return_pct))}</span>
                </button>
            </div>

            <div class="tm-sc-actions">
                <button type="button" id="tmAskCopilotBtn" class="tm-sc-btn is-copilot">🤖 AI Copilot'a Bu Portföyü Yorumlat</button>
                <button type="button" id="tmExportMdBtn" class="tm-sc-btn is-export">📄 Yarış Karnesini İndir (.md)</button>
            </div>
        `;
    }

    function askCopilotAboutRace() {
        const res = state.result;
        if (!res || !res.metrics) return;
        const m = res.metrics;
        const allocStr = (res.allocations || [])
            .map((a) => `${a.ticker} (%${Number(a.weight_pct).toFixed(1)})`)
            .join(', ');
        const rebalText = res.rebalance === 'monthly' ? 'Aylık Yeniden Dengeleme' : 'Al & Tut';
        const prompt =
            `BIST Zaman Makinesi portföy yarışımı kurumsal analist gözüyle yorumla: ` +
            `Portföy [${allocStr}], Dönem ${res.start_date} - ${res.end_date} (${res.actual_trading_days} işlem günü), ` +
            `Strateji: ${rebalText}, Başlangıç: ${fmtTry(res.initial_capital)}, Final: ${fmtTryExact(m.final_value)} ` +
            `(Toplam Getiri: ${fmtPct(m.total_return_pct)}, XU100: ${fmtPct(m.benchmark_return_pct)}, Alpha: ${fmtPct(m.alpha_pct)}), ` +
            `CAGR: ${fmtPct(m.annualized_return_pct)}, Sharpe: ${Number(m.sharpe_ratio).toFixed(2)}, ` +
            `Sortino: ${Number(m.sortino_ratio).toFixed(2)}, MaxDD: ${Number(m.max_drawdown_pct).toFixed(2)}%, ` +
            `Beta: ${Number(m.beta_vs_xu100).toFixed(2)}. Risk-getiri dengesi, yoğunlaşma riski ve olası iyileştirmeleri değerlendir.`;

        const aiLauncher = document.getElementById('ai-launcher');
        const aiChatWindow = document.getElementById('ai-chat-window');
        const aiChatInput = document.getElementById('ai-chat-input');
        const aiChatSend = document.getElementById('ai-chat-send');

        if (aiChatWindow && !aiChatWindow.classList.contains('active') && aiLauncher) {
            aiLauncher.click();
        }
        if (aiChatInput && aiChatSend) {
            aiChatInput.value = prompt;
            global.setTimeout(() => {
                aiChatSend.click();
            }, 90);
        } else if (typeof global.showToast === 'function') {
            global.showToast('AI Copilot penceresi açılamadı.', 'warning');
        }
    }

    function exportRaceScorecardMarkdown() {
        const res = state.result;
        if (!res || !res.metrics) return;
        const m = res.metrics;
        const allocs = Array.isArray(res.allocations) ? res.allocations : [];
        const contribs = Array.isArray(res.asset_contributions) ? res.asset_contributions : [];
        const events = Array.isArray(res.events) ? res.events : [];
        const rebalText = res.rebalance === 'monthly'
            ? `Aylık Yeniden Dengeleme (${res.rebalance_count || 0} kez)`
            : 'Al & Tut';
        const verdict = m.beat_benchmark
            ? `BIST-100 ENDEKSİNİ YENDİ (${fmtPct(m.alpha_pct)} Alpha)`
            : `BIST-100 GERİSİNDE KALDI (${fmtPct(m.alpha_pct)} Alpha)`;

        const lines = [
            '# QuantFlux BIST Zaman Makinesi — Yarış Karnesi',
            '',
            `- **Sonuç:** ${verdict}`,
            `- **Dönem:** ${res.start_date} ➔ ${res.end_date} (${res.actual_trading_days} işlem günü)`,
            `- **Başlangıç Sermayesi:** ${fmtTryExact(res.initial_capital)}`,
            `- **Final Portföy Bakiyesi:** ${fmtTryExact(m.final_value)} (Net K/Z: ${fmtTryExact(m.net_profit_tl, true)})`,
            `- **BIST-100 (XU100) Rakip Bakiyesi:** ${fmtTryExact(m.benchmark_final_value)} (${fmtPct(m.benchmark_return_pct)})`,
            `- **Strateji:** ${rebalText}`,
            `- **Veri Kaynağı:** ${res.data_source || 'sqlite_price_bars'}`,
            '',
            '## 1. Portföy Kompozisyonu',
            '',
            '| Hisse | Şirket | Sektör | Normalize Ağırlık (%) |',
            '|---|---|---|---:|',
        ];

        allocs.forEach((a) => {
            lines.push(`| ${a.ticker} | ${a.name || a.ticker} | ${a.sector || 'BIST'} | %${Number(a.weight_pct).toFixed(2)} |`);
        });

        lines.push(
            '',
            '## 2. Kurumsal Performans Karnesi',
            '',
            '| Metrik | Değer |',
            '|---|---:|',
            `| Toplam Getiri | ${fmtPct(m.total_return_pct)} |`,
            `| XU100 Benchmark Getirisi | ${fmtPct(m.benchmark_return_pct)} |`,
            `| Endekse Karşı Alpha | ${fmtPct(m.alpha_pct)} |`,
            `| Yıllık Bileşik Getiri (CAGR) | ${fmtPct(m.annualized_return_pct)} |`,
            `| Yıllık Volatilite | %${Number(m.annualized_volatility_pct || 0).toFixed(2)} |`,
            `| Sharpe Oranı | ${Number(m.sharpe_ratio || 0).toFixed(2)} |`,
            `| Sortino Oranı | ${Number(m.sortino_ratio || 0).toFixed(2)} |`,
            `| Maksimum Düşüş (MaxDD) | ${Number(m.max_drawdown_pct || 0).toFixed(2)}% (${m.max_drawdown_date || '--'}) |`,
            `| Dönem Zirvesi | ${fmtTryExact(m.peak_value)} (${m.peak_date || '--'}) |`,
            `| Kazanma Günü Oranı (Win Rate) | %${Number(m.win_rate_pct || 0).toFixed(2)} |`,
            `| Portföy Beta (β vs XU100) | ${Number(m.beta_vs_xu100 || 0).toFixed(3)} |`,
            `| En İyi Gün | ${m.best_day ? `${m.best_day.date} (${fmtPct(m.best_day.return_pct)})` : '--'} |`,
            `| En Kötü Gün | ${m.worst_day ? `${m.worst_day.date} (${fmtPct(m.worst_day.return_pct)})` : '--'} |`,
            '',
            '## 3. Hisse Bazlı Kâr Katkı Dağılımı',
            '',
            '| Hisse | Başlangıç Ağırlığı | Dönem Getirisi | TL Kâr Katkısı | Portföy Getiri Katkısı |',
            '|---|---:|---:|---:|---:|'
        );

        contribs.forEach((c) => {
            lines.push(
                `| ${c.ticker} | %${Number(c.initial_weight_pct).toFixed(2)} | ${fmtPct(c.period_return_pct)} | ${fmtTryExact(c.profit_contribution_tl, true)} | ${fmtPct(c.return_contribution_pct)} |`
            );
        });

        if (events.length > 0) {
            lines.push('', '## 4. Tarihsel Olay İşaretçileri', '');
            events.forEach((ev) => {
                lines.push(`- **${ev.date}** — *${ev.label}*: ${ev.description || ''}`);
            });
        }

        lines.push(
            '',
            '---',
            '*Not: Bu rapor geçmiş gerçek BIST kapanış verilerine dayalı kantitatif backtest çıktısıdır; yatırım tavsiyesi değildir.*'
        );

        const mdContent = lines.join('\n');
        const tickerSlug = allocs.map((a) => a.ticker).join('-') || 'BIST';
        const fileName = `QuantFlux_ZamanMakinesi_${tickerSlug}_${res.end_date || 'rapor'}.md`;

        const blob = new Blob([mdContent], { type: 'text/markdown;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = fileName;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        global.setTimeout(() => URL.revokeObjectURL(url), 1000);

        if (typeof global.showToast === 'function') {
            global.showToast(`Yarış karnesi indirildi: ${fileName}`, 'success');
        }
    }

    function renderBottomPanels(result) {
        // 1. Asset Contribution Bars
        const contribEl = document.getElementById('tmContributionsList');
        const contribSub = document.getElementById('tmContribSummary');
        const contribs = Array.isArray(result.asset_contributions) ? result.asset_contributions : [];

        if (contribSub && result.metrics) {
            contribSub.textContent = `Toplam Net Kâr/Zarar: ${fmtTryExact(result.metrics.net_profit_tl, true)} (${fmtPct(result.metrics.total_return_pct)})`;
        }

        if (contribEl) {
            const maxAbsTl = contribs.reduce((m, c) => Math.max(m, Math.abs(Number(c.profit_contribution_tl) || 0)), 1);
            contribEl.innerHTML = contribs
                .map((c) => {
                    const pnl = Number(c.profit_contribution_tl) || 0;
                    const pRet = Number(c.period_return_pct) || 0;
                    const rContrib = Number(c.return_contribution_pct) || 0;
                    const isPos = pnl >= 0;
                    const barPct = clamp((Math.abs(pnl) / maxAbsTl) * 100, 4, 100);
                    return `
                        <div class="tm-contrib-item">
                            <div class="tm-contrib-top">
                                <div class="tm-contrib-left">
                                    <span class="tm-contrib-ticker">${esc(c.ticker)}</span>
                                    <span class="tm-contrib-meta" title="${esc(c.name)}">${esc(c.name)} · Ağırlık %${Number(c.initial_weight_pct).toFixed(1)}</span>
                                </div>
                                <div class="tm-contrib-right">
                                    <span class="tm-contrib-ret ${pRet >= 0 ? 'is-pos' : 'is-neg'}">Dönem: ${esc(fmtPct(pRet))}</span>
                                    <span class="tm-contrib-tl ${isPos ? 'is-pos' : 'is-neg'}">${esc(fmtTryExact(pnl, true))}</span>
                                </div>
                            </div>
                            <div class="tm-contrib-bar-track">
                                <div class="tm-contrib-bar-fill ${isPos ? '' : 'is-neg'}" style="width:${barPct.toFixed(1)}%"></div>
                            </div>
                            <div class="tm-contrib-foot">
                                <span>Portföy Getiri Katkısı: ${esc(fmtPct(rContrib))}</span>
                                <span>Başlangıç ➔ Bitiş: ${esc(fmtTry(c.initial_value_tl))} ➔ ${esc(fmtTry(c.final_value_tl))}</span>
                            </div>
                        </div>
                    `;
                })
                .join('');
        }

        // 2. Drawdown Strip Summary Metrics
        const m = result.metrics || {};
        const maxDdEl = document.getElementById('tmStatMaxDd');
        const peakEl = document.getElementById('tmStatPeak');
        const winEl = document.getElementById('tmStatWinRate');
        const sharpeEl = document.getElementById('tmStatSharpeBeta');

        if (maxDdEl) maxDdEl.textContent = `${Number(m.max_drawdown_pct || 0).toFixed(2)}% (${m.max_drawdown_date || '--'})`;
        if (peakEl) peakEl.textContent = `${fmtTry(m.peak_value || 0)} (${m.peak_date || '--'})`;
        if (winEl) winEl.textContent = `%${Number(m.win_rate_pct || 0).toFixed(1)} Pozitif Gün`;
        if (sharpeEl) {
            const sh = Number(m.sharpe_ratio || 0).toFixed(2);
            const bt = Number(m.beta_vs_xu100 || 0).toFixed(2);
            sharpeEl.textContent = `Sharpe ${sh} · Beta ${bt}`;
        }

        // Scrubber start/end labels
        const sStart = document.getElementById('tmScrubStart');
        const sEnd = document.getElementById('tmScrubEnd');
        if (sStart) sStart.textContent = result.start_date || '--';
        if (sEnd) sEnd.textContent = result.end_date || '--';
    }

    // -----------------------------------------------------------------------
    // 7. requestAnimationFrame Playback Loop
    // -----------------------------------------------------------------------
    function stopPlayback() {
        state.isPlaying = false;
        if (state.rafId !== null) {
            global.cancelAnimationFrame(state.rafId);
            state.rafId = null;
        }
        updatePlaybackControlsUI();
    }

    function stepAnimation(ts) {
        if (!state.isPlaying || !state.result || !state.result.timeline) {
            state.rafId = null;
            return;
        }
        const maxIdx = state.result.timeline.length - 1;
        if (!state.lastRafTs) state.lastRafTs = ts;
        const dtSec = Math.min(0.1, Math.max(0, (ts - state.lastRafTs) / 1000));
        state.lastRafTs = ts;

        const rate = SPEED_DAYS_PER_SEC[state.speed] || 60;
        if (!Number.isFinite(rate)) {
            state.frameFloat = maxIdx;
            renderFrame(maxIdx);
            stopPlayback();
            return;
        }

        state.frameFloat = Math.min(maxIdx, state.frameFloat + dtSec * rate);
        const nextIdx = Math.floor(state.frameFloat);
        if (nextIdx !== state.currentFrame) {
            renderFrame(nextIdx);
        }

        if (state.currentFrame >= maxIdx) {
            renderFrame(maxIdx);
            stopPlayback();
            return;
        }

        state.rafId = global.requestAnimationFrame(stepAnimation);
    }

    function startPlayback(fromStart = false) {
        if (!state.result || !state.result.timeline || state.result.timeline.length === 0) return;
        const maxIdx = state.result.timeline.length - 1;

        if (state.speed === 'instant') {
            stopPlayback();
            state.frameFloat = maxIdx;
            renderFrame(maxIdx);
            updatePlaybackControlsUI();
            return;
        }

        if (fromStart || state.currentFrame >= maxIdx) {
            state.currentFrame = 0;
            state.frameFloat = 0;
            state.lastEventCheckFrame = -1;
            state.lastEventLogCount = -1;
            clearLiveEventToast();
            setScorecardVisibility(false);
            renderFrame(0);
        } else {
            state.frameFloat = state.currentFrame;
            setScorecardVisibility(false);
        }

        if (state.rafId !== null) {
            global.cancelAnimationFrame(state.rafId);
            state.rafId = null;
        }

        state.isPlaying = true;
        state.lastRafTs = 0;
        updatePlaybackControlsUI();
        state.rafId = global.requestAnimationFrame(stepAnimation);
    }

    // -----------------------------------------------------------------------
    // 8. API Integration (Presets + Backtest)
    // -----------------------------------------------------------------------
    async function loadPresetsFromApi() {
        if (isOfflineFileMode()) return;
        try {
            const resp = await fetch(`${getApiBaseUrl()}/api/terminal/time-machine/presets`);
            if (!resp.ok) return;
            const data = await resp.json();
            if (data && Array.isArray(data.presets) && data.presets.length > 0) {
                const shortMap = {
                    aviation_duo: 'Havacılık İkilisi',
                    bluechip_mix: 'Holding & Sanayi',
                    balanced_five: "5'li Çekirdek Sepet",
                    single_leader: 'THYAO %100',
                };
                state.presets = data.presets.map((p) => ({
                    ...p,
                    shortLabel: shortMap[p.id] || p.name,
                }));
                renderPresetChips();
            }
        } catch (_err) {
            // Keep canonical local presets silently
        }
    }

    async function runBacktest() {
        if (state.isLoading) return;
        stopPlayback();
        showErrorBanner('');

        const startBtn = document.getElementById('tmStartBtn');
        state.isLoading = true;
        if (startBtn) {
            startBtn.disabled = true;
            startBtn.textContent = '⏳ GERÇEK FİYATLAR HİZALANIYOR...';
        }

        const reqPayload = {
            allocations: state.allocations.map((a) => ({
                ticker: a.ticker,
                weight_pct: Math.max(0.1, Number(a.weight_pct) || 1),
            })),
            initial_capital: state.initialCapital,
            lookback_days: state.lookbackDays,
            rebalance: state.rebalance,
        };

        let resultData = null;
        let usedOffline = false;

        try {
            if (isOfflineFileMode()) {
                resultData = buildOfflineBacktest(
                    reqPayload.allocations,
                    reqPayload.initial_capital,
                    reqPayload.lookback_days,
                    reqPayload.rebalance
                );
                usedOffline = true;
            } else {
                const resp = await fetch(`${getApiBaseUrl()}/api/terminal/time-machine`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(reqPayload),
                });

                if (!resp.ok) {
                    let detail = `Sunucu hatası (HTTP ${resp.status})`;
                    try {
                        const errJson = await resp.json();
                        if (errJson && errJson.detail) {
                            detail = typeof errJson.detail === 'string'
                                ? errJson.detail
                                : JSON.stringify(errJson.detail);
                        }
                    } catch (_e) {
                        // ignore parse failure
                    }
                    showErrorBanner(detail);
                    return;
                }
                resultData = await resp.json();
                usedOffline = false;
            }
        } catch (_networkErr) {
            // Genuine network/offline failure -> deterministic local fallback
            resultData = buildOfflineBacktest(
                reqPayload.allocations,
                reqPayload.initial_capital,
                reqPayload.lookback_days,
                reqPayload.rebalance
            );
            usedOffline = true;
        } finally {
            state.isLoading = false;
            if (startBtn) {
                startBtn.disabled = false;
                startBtn.textContent = '▶ ZAMAN MAKİNESİNİ BAŞLAT';
            }
        }

        if (!resultData || !Array.isArray(resultData.timeline) || resultData.timeline.length === 0) {
            showErrorBanner('Yarış verisi oluşturulamadı.');
            return;
        }

        // Reflect normalized weights cleanly in builder UI
        if (Array.isArray(resultData.allocations) && resultData.allocations.length > 0) {
            state.allocations = resultData.allocations.map((a) => ({
                ticker: a.ticker,
                weight_pct: Number(a.weight_pct),
            }));
            renderAllocationRows();
        }

        state.result = resultData;
        state.isOfflineFallback = usedOffline;
        state.hasRunOnce = true;

        updateSourceBadge(usedOffline, resultData.live_synced_tickers);
        ensureEnhancedDom();
        indexResultEvents(resultData);
        renderScorecardPanel(resultData);
        setScorecardVisibility(false);
        renderBottomPanels(resultData);
        buildRaceCharts(resultData);
        startPlayback(true);
    }

    // -----------------------------------------------------------------------
    // 9. Event Binding & Initialization
    // -----------------------------------------------------------------------
    function applyPreset(presetId) {
        const preset = state.presets.find((p) => p.id === presetId);
        if (!preset) return;
        state.activePresetId = preset.id;
        state.allocations = preset.allocations.map((a) => ({
            ticker: a.ticker,
            weight_pct: Number(a.weight_pct),
        }));
        if (preset.default_rebalance) state.rebalance = preset.default_rebalance;
        if (preset.default_lookback_days) state.lookbackDays = Number(preset.default_lookback_days);
        renderPresetChips();
        renderAllocationRows();
        syncSegmentedControls();
    }

    function equalizeWeights() {
        const n = state.allocations.length;
        if (n === 0) return;
        const base = Math.floor((1000 / n)) / 10;
        let sum = 0;
        state.allocations.forEach((a, idx) => {
            if (idx < n - 1) {
                a.weight_pct = base;
                sum += base;
            } else {
                a.weight_pct = Math.round((100 - sum) * 10) / 10;
            }
        });
        state.activePresetId = null;
        renderPresetChips();
        renderAllocationRows();
    }

    function bindEvents() {
        const root = document.getElementById('view-timemachine');
        if (!root) return;

        // Preset clicks
        const presetBar = document.getElementById('tmPresetBar');
        if (presetBar) {
            presetBar.addEventListener('click', (e) => {
                const btn = e.target.closest('[data-preset-id]');
                if (!btn) return;
                applyPreset(btn.getAttribute('data-preset-id'));
                runBacktest();
            });
        }

        // Add ticker
        const addBtn = document.getElementById('tmAddTickerBtn');
        if (addBtn) {
            addBtn.addEventListener('click', () => {
                if (state.allocations.length >= 5) return;
                const sel = document.getElementById('tmTickerSelect');
                const ticker = sel ? sel.value : '';
                if (!ticker || state.allocations.some((a) => a.ticker === ticker)) return;
                state.allocations.push({ ticker, weight_pct: 20 });
                state.activePresetId = null;
                renderPresetChips();
                renderAllocationRows();
            });
        }

        // Equalize button
        const eqBtn = document.getElementById('tmEqualizeBtn');
        if (eqBtn) {
            eqBtn.addEventListener('click', equalizeWeights);
        }

        // Allocation list delegation (sliders, number inputs, remove)
        const allocList = document.getElementById('tmAllocationList');
        if (allocList) {
            allocList.addEventListener('input', (e) => {
                const target = e.target;
                const idx = Number(target.getAttribute('data-idx'));
                if (!Number.isInteger(idx) || !state.allocations[idx]) return;

                if (target.classList.contains('tm-weight-slider')) {
                    const val = clamp(target.value, 1, 100);
                    state.allocations[idx].weight_pct = val;
                    const row = target.closest('.tm-alloc-row');
                    const numInput = row ? row.querySelector('.tm-weight-num') : null;
                    if (numInput) numInput.value = String(val);
                    state.activePresetId = null;
                    renderPresetChips();
                    updateWeightSummary();
                } else if (target.classList.contains('tm-weight-num')) {
                    const val = clamp(target.value, 1, 100);
                    state.allocations[idx].weight_pct = val;
                    const row = target.closest('.tm-alloc-row');
                    const slider = row ? row.querySelector('.tm-weight-slider') : null;
                    if (slider) slider.value = String(Math.round(val));
                    state.activePresetId = null;
                    renderPresetChips();
                    updateWeightSummary();
                }
            });

            allocList.addEventListener('click', (e) => {
                const btn = e.target.closest('[data-remove-idx]');
                if (!btn || state.allocations.length <= 1) return;
                const idx = Number(btn.getAttribute('data-remove-idx'));
                if (!Number.isInteger(idx)) return;
                state.allocations.splice(idx, 1);
                state.activePresetId = null;
                renderPresetChips();
                renderAllocationRows();
            });
        }

        // Capital / Lookback / Rebalance / Speed segmented controls
        root.addEventListener('click', (e) => {
            const capBtn = e.target.closest('[data-capital]');
            if (capBtn) {
                state.initialCapital = Number(capBtn.getAttribute('data-capital')) || 100000;
                syncSegmentedControls();
                return;
            }
            const lbBtn = e.target.closest('[data-lookback]');
            if (lbBtn) {
                state.lookbackDays = Number(lbBtn.getAttribute('data-lookback')) || 252;
                syncSegmentedControls();
                return;
            }
            const rebBtn = e.target.closest('[data-rebalance]');
            if (rebBtn) {
                state.rebalance = rebBtn.getAttribute('data-rebalance') || 'none';
                syncSegmentedControls();
                return;
            }
            const spdBtn = e.target.closest('[data-speed]');
            if (spdBtn) {
                state.speed = spdBtn.getAttribute('data-speed') || '5x';
                syncSegmentedControls();
                if (state.speed === 'instant' && state.result && state.result.timeline) {
                    stopPlayback();
                    const lastIdx = state.result.timeline.length - 1;
                    state.frameFloat = lastIdx;
                    renderFrame(lastIdx);
                    updatePlaybackControlsUI();
                }
                return;
            }
            const jumpBtn = e.target.closest('[data-jump-frame]');
            if (jumpBtn && state.result && state.result.timeline) {
                const targetIdx = clamp(Number(jumpBtn.getAttribute('data-jump-frame')), 0, state.result.timeline.length - 1);
                stopPlayback();
                state.frameFloat = targetIdx;
                renderFrame(targetIdx);
                updatePlaybackControlsUI();
                return;
            }
            if (e.target.closest('#tmAskCopilotBtn')) {
                askCopilotAboutRace();
                return;
            }
            if (e.target.closest('#tmExportMdBtn')) {
                exportRaceScorecardMarkdown();
            }
        });

        // Start CTA
        const startBtn = document.getElementById('tmStartBtn');
        if (startBtn) {
            startBtn.addEventListener('click', () => {
                runBacktest();
            });
        }

        // Play / Pause
        const playBtn = document.getElementById('tmPlayPauseBtn');
        if (playBtn) {
            playBtn.addEventListener('click', () => {
                if (!state.result) {
                    runBacktest();
                    return;
                }
                if (state.isPlaying) {
                    stopPlayback();
                } else {
                    if (state.speed === 'instant') {
                        state.speed = '5x';
                        syncSegmentedControls();
                    }
                    startPlayback(false);
                }
            });
        }

        // Restart
        const restartBtn = document.getElementById('tmRestartBtn');
        if (restartBtn) {
            restartBtn.addEventListener('click', () => {
                if (!state.result) {
                    runBacktest();
                    return;
                }
                if (state.speed === 'instant') {
                    state.speed = '5x';
                    syncSegmentedControls();
                }
                startPlayback(true);
            });
        }

        // Interactive Timeline Scrubber
        const scrubber = document.getElementById('tmScrubber');
        if (scrubber) {
            scrubber.addEventListener('input', (e) => {
                if (!state.result || !state.result.timeline) return;
                stopPlayback();
                const idx = clamp(e.target.value, 0, state.result.timeline.length - 1);
                state.frameFloat = idx;
                renderFrame(idx);
                updatePlaybackControlsUI();
            });
        }

        // Observe theme changes on body[data-theme] to refresh Chart.js palette
        if (typeof MutationObserver !== 'undefined' && document.body && !state.themeObserver) {
            state.themeObserver = new MutationObserver(() => {
                if (state.result) {
                    const keepFrame = state.currentFrame;
                    buildRaceCharts(state.result);
                    renderFrame(keepFrame);
                }
            });
            state.themeObserver.observe(document.body, {
                attributes: true,
                attributeFilter: ['data-theme'],
            });
        }
    }

    function initTimeMachineView() {
        const root = document.getElementById('view-timemachine');
        if (!root) return;

        if (!state.initialized) {
            state.initialized = true;
            ensureEnhancedDom();
            renderPresetChips();
            renderAllocationRows();
            syncSegmentedControls();
            bindEvents();
            loadPresetsFromApi();
        }

        if (!state.hasRunOnce) {
            runBacktest();
        } else if (state.raceChart) {
            state.raceChart.resize();
            if (state.drawdownChart) state.drawdownChart.resize();
        }
    }

    global.initTimeMachineView = initTimeMachineView;
    global.QuantTimeMachine = {
        init: initTimeMachineView,
        runBacktest,
        getState: () => state,
        renderFrame,
        stopPlayback,
        startPlayback,
    };
})(typeof window !== 'undefined' ? window : globalThis);
