/* ==========================================================================
   QuantFlux Watchlist & Head-to-Head Quantitative Compare Module
   (js/watchlist_compare.js)
   - Persistent localStorage Watchlist shared across all portal pages
   - Sidebar Watchlist + Overview Star + Piyasalar Table Row Stars
   - Side-by-Side Quantitative Compare Modal (Promise.all live API + Radar)
   - 100% XSS-safe (escapeHtml) & Null-Safe for Bank / Missing Metrics
   ========================================================================== */

(function () {
    'use strict';

    if (window.__quantfluxWatchlistCompareInit) return;
    window.__quantfluxWatchlistCompareInit = true;

    const STORAGE_KEY = 'quantflux_watchlist_v1';
    const DEFAULT_WATCHLIST = ['THYAO', 'ASELS', 'TUPRS', 'GARAN'];
    const TICKER_RE = /^[A-Z0-9]{3,8}$/;
    const QUICK_MATCHUPS = [
        { a: 'THYAO', b: 'PGSUS', label: 'THYAO vs PGSUS' },
        { a: 'THYAO', b: 'GARAN', label: 'THYAO vs GARAN' },
        { a: 'ASELS', b: 'TUPRS', label: 'ASELS vs TUPRS' },
        { a: 'GARAN', b: 'AKBNK', label: 'GARAN vs AKBNK' },
        { a: 'KCHOL', b: 'SAHOL', label: 'KCHOL vs SAHOL' }
    ];

    // -------------------------------------------------------------------------
    // Safe Helpers (XSS & Null / NaN Guards)
    // -------------------------------------------------------------------------
    function escapeHtml(val) {
        if (typeof window.escapeHtml === 'function') return window.escapeHtml(val);
        if (val === null || val === undefined) return '';
        return String(val)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function cleanTicker(raw) {
        let s = String(raw || '').trim().toUpperCase();
        if (s.endsWith('.IS')) s = s.slice(0, -3);
        if (s.startsWith('^')) s = s.slice(1);
        return TICKER_RE.test(s) ? s : '';
    }

    function safeNum(val) {
        if (val === null || val === undefined || val === '' || typeof val === 'boolean') return null;
        const n = Number(val);
        return Number.isFinite(n) ? n : null;
    }

    function clamp(val, lo, hi) {
        return Math.max(lo, Math.min(hi, val));
    }

    function getApiBase() {
        if (typeof window.getApiBase === 'function') return window.getApiBase();
        if (window.location.protocol === 'http:' || window.location.protocol === 'https:') {
            return '';
        }
        return '';
    }

    function isFileProtocol() {
        return window.location.protocol === 'file:';
    }

    function notify(msg, type) {
        if (typeof window.showToast === 'function') {
            window.showToast(msg, type || 'info');
        }
    }

    function formatTry(val, decimals) {
        const n = safeNum(val);
        if (n === null) return '—';
        const d = typeof decimals === 'number' ? decimals : 2;
        return '₺' + n.toLocaleString('tr-TR', { minimumFractionDigits: d, maximumFractionDigits: d });
    }

    function formatCurrencyShortTR(raw) {
        const n = safeNum(raw);
        if (n === null) return '—';
        const sign = n < 0 ? '-' : '';
        const abs = Math.abs(n);
        if (abs >= 1e12) return `${sign}₺${(abs / 1e12).toFixed(2)} Trn`;
        if (abs >= 1e9) return `${sign}₺${(abs / 1e9).toFixed(1)} Mrd`;
        if (abs >= 1e6) return `${sign}₺${(abs / 1e6).toFixed(1)} Mln`;
        return `${sign}₺${abs.toLocaleString('tr-TR', { maximumFractionDigits: 0 })}`;
    }

    function formatPct(val, opts) {
        const n = safeNum(val);
        if (n === null) return '—';
        const o = opts || {};
        const d = typeof o.decimals === 'number' ? o.decimals : 1;
        const signed = Boolean(o.signed);
        if (signed) {
            if (n > 0) return `+%${n.toFixed(d)}`;
            if (n < 0) return `-%${Math.abs(n).toFixed(d)}`;
            return `%${(0).toFixed(d)}`;
        }
        return `%${n.toFixed(d)}`;
    }

    function formatMultiple(val) {
        const n = safeNum(val);
        if (n === null || n <= 0) return '—';
        return `${n.toFixed(2)}x`;
    }

    function formatNumber(val, decimals) {
        const n = safeNum(val);
        if (n === null) return '—';
        return n.toFixed(typeof decimals === 'number' ? decimals : 2);
    }

    // -------------------------------------------------------------------------
    // State: Watchlist + BIST-100 Live Directory Cache
    // -------------------------------------------------------------------------
    let watchlist = [];
    const universeMap = new Map();
    let universeList = [];
    let universeLoadedFromApi = false;
    let compareRadarChart = null;
    let lastCompareResult = null;
    let activeCompareRequestId = 0;

    function loadWatchlistFromStorage() {
        try {
            const raw = localStorage.getItem(STORAGE_KEY);
            if (raw === null) {
                watchlist = DEFAULT_WATCHLIST.slice();
                saveWatchlistToStorage();
                return watchlist;
            }
            const parsed = JSON.parse(raw);
            if (!Array.isArray(parsed)) {
                watchlist = DEFAULT_WATCHLIST.slice();
                saveWatchlistToStorage();
                return watchlist;
            }
            const seen = new Set();
            const cleaned = [];
            parsed.forEach((item) => {
                const t = cleanTicker(item);
                if (t && !seen.has(t)) {
                    seen.add(t);
                    cleaned.push(t);
                }
            });
            watchlist = cleaned;
            return watchlist;
        } catch (_err) {
            watchlist = DEFAULT_WATCHLIST.slice();
            return watchlist;
        }
    }

    function saveWatchlistToStorage() {
        try {
            localStorage.setItem(STORAGE_KEY, JSON.stringify(watchlist));
        } catch (_err) {
            // Ignore quota/private-mode storage errors
        }
    }

    function isWatched(ticker) {
        const t = cleanTicker(ticker);
        return Boolean(t && watchlist.includes(t));
    }

    function getActiveTicker() {
        if (window.QuantData && window.QuantData.activeTicker && window.QuantData.activeTicker !== 'CUSTOM') {
            return cleanTicker(window.QuantData.activeTicker) || 'THYAO';
        }
        const sel = document.getElementById('companySelector');
        if (sel && sel.value && sel.value !== 'CUSTOM') {
            return cleanTicker(sel.value) || 'THYAO';
        }
        return 'THYAO';
    }

    function addToWatchlist(rawTicker, silent) {
        const t = cleanTicker(rawTicker);
        if (!t) {
            if (!silent) notify('Geçerli bir BIST hisse kodu girin (örn: THYAO, GARAN).', 'warning');
            return false;
        }
        if (watchlist.includes(t)) {
            if (!silent) notify(`${t} zaten takip listenizde.`, 'info');
            return false;
        }
        watchlist.push(t);
        saveWatchlistToStorage();
        syncAllWatchlistViews();
        if (!silent) notify(`${t} takip listesine eklendi.`, 'success');
        return true;
    }

    function removeFromWatchlist(rawTicker, silent) {
        const t = cleanTicker(rawTicker);
        if (!t) return false;
        const idx = watchlist.indexOf(t);
        if (idx === -1) return false;
        watchlist.splice(idx, 1);
        saveWatchlistToStorage();
        syncAllWatchlistViews();
        if (!silent) notify(`${t} takip listesinden çıkarıldı.`, 'info');
        return true;
    }

    function toggleWatchlist(rawTicker, silent) {
        const t = cleanTicker(rawTicker);
        if (!t) return false;
        if (isWatched(t)) {
            removeFromWatchlist(t, silent);
            return false;
        }
        addToWatchlist(t, silent);
        return true;
    }

    function restoreDefaultWatchlist() {
        watchlist = DEFAULT_WATCHLIST.slice();
        saveWatchlistToStorage();
        syncAllWatchlistViews();
        notify('Varsayılan takip listesi (THYAO, ASELS, TUPRS, GARAN) yüklendi.', 'info');
    }

    // -------------------------------------------------------------------------
    // Live BIST-100 Universe Hydration (for Watchlist quotes & Compare dropdown)
    // -------------------------------------------------------------------------
    const FALLBACK_READY_SET = new Set([
        'THYAO', 'PGSUS', 'KCHOL', 'AGHOL', 'BERA',
        'ASELS', 'TUPRS', 'BIMAS', 'EREGL', 'SISE',
        'FROTO', 'GARAN', 'AKBNK', 'ISCTR', 'YKBNK',
        'SAHOL', 'TCELL', 'SASA', 'ENKAI', 'MGROS',
        'TOASO', 'ARCLK', 'DOAS', 'MPARK'
    ]);

    function seedUniverseFromLocal() {
        const localSrc = typeof window.getBist100Universe === 'function'
            ? window.getBist100Universe()
            : (Array.isArray(window.QUANTFLUX_BIST100) ? window.QUANTFLUX_BIST100 : []);
        if (localSrc.length === 0) return;

        universeList = [];
        universeMap.clear();
        localSrc.forEach((raw) => {
            const t = cleanTicker(raw && raw.ticker);
            if (!t) return;
            const rec = {
                ticker: t,
                name: String((raw && raw.name) || t),
                sector: String((raw && raw.sector) || 'BIST'),
                bist30: Boolean(raw && raw.bist30),
                price: safeNum(raw && (raw.price !== undefined ? raw.price : raw.fallback_price)),
                daily_change_pct: safeNum(raw && raw.daily_change_pct),
                has_full_data: FALLBACK_READY_SET.has(t),
                quote_source: (raw && raw.quote_source) || 'REFERANS'
            };
            universeMap.set(t, rec);
            universeList.push(rec);
        });
    }

    async function hydrateUniverseFromApi() {
        if (isFileProtocol()) return universeList;
        try {
            const resp = await fetch(`${getApiBase()}/api/bist100`, {
                headers: { Accept: 'application/json' }
            });
            if (!resp.ok) return universeList;
            const payload = await resp.json();
            if (payload && Array.isArray(payload.companies) && payload.companies.length > 0) {
                universeList = [];
                universeMap.clear();
                payload.companies.forEach((raw) => {
                    const t = cleanTicker(raw && raw.ticker);
                    if (!t) return;
                    const rec = {
                        ticker: t,
                        name: String((raw && raw.name) || t),
                        sector: String((raw && raw.sector) || 'BIST'),
                        bist30: Boolean(raw && raw.bist30),
                        price: safeNum(raw && (raw.price !== undefined ? raw.price : raw.fallback_price)),
                        daily_change_pct: safeNum(raw && raw.daily_change_pct),
                        has_full_data: Boolean(raw && raw.has_full_data),
                        quote_source: String((raw && raw.quote_source) || 'REFERANS')
                    };
                    universeMap.set(t, rec);
                    universeList.push(rec);
                });
                universeLoadedFromApi = true;
                renderSidebarWatchlist();
                populateCompareSelectors();
            }
        } catch (_err) {
            // Silently keep local fallback universe
        }
        return universeList;
    }

    // -------------------------------------------------------------------------
    // Navigation from Watchlist Click -> Active Stock Overview
    // -------------------------------------------------------------------------
    async function openTickerInOverview(rawTicker) {
        const ticker = cleanTicker(rawTicker);
        if (!ticker) return;

        // Close mobile sidebar drawer if open
        document.body.classList.remove('qf-sidebar-mobile-open');

        const isTerminalPage = Boolean(document.getElementById('view-overview') && document.getElementById('companySelector'));
        if (!isTerminalPage) {
            window.location.href = `index.html?ticker=${encodeURIComponent(ticker)}`;
            return;
        }

        if (typeof window.switchView === 'function') {
            window.switchView('view-overview', { skipRender: true });
        }

        if (typeof window.selectOrFetchBistTicker === 'function') {
            const ok = await window.selectOrFetchBistTicker(ticker);
            if (!ok && typeof window.switchView === 'function') {
                window.switchView('view-overview');
            }
        } else if (typeof window.switchActiveCompany === 'function') {
            await window.switchActiveCompany(ticker);
        }

        const ovEl = document.getElementById('view-overview');
        if (ovEl && !ovEl.classList.contains('active') && typeof window.switchView === 'function') {
            window.switchView('view-overview');
        }

        const mainContent = document.querySelector('.main-content');
        if (mainContent) mainContent.scrollTo({ top: 0, behavior: 'smooth' });
        syncAllWatchlistViews();
    }

    // -------------------------------------------------------------------------
    // UI 1: Sidebar Compact Watchlist ("Takip Listem")
    // -------------------------------------------------------------------------
    function renderSidebarWatchlist() {
        const host = document.getElementById('qfSidebarWatchlist');
        if (!host) return;

        const isQuickOpen = Boolean(host.querySelector('.qf-wl-quick-add.is-open'));
        const prevInputVal = (host.querySelector('.qf-wl-quick-input') || {}).value || '';
        const activeT = getActiveTicker();
        const isTerminalPage = Boolean(document.getElementById('view-overview'));

        let rowsHtml = '';
        if (watchlist.length === 0) {
            rowsHtml =
                '<div class="qf-wl-empty">' +
                    '<span>Takip listeniz boş. Yıldız (☆) ile hisse ekleyin.</span>' +
                    '<button type="button" class="qf-wl-restore-btn" id="qfWlRestoreBtn">Varsayılanları Yükle</button>' +
                '</div>';
        } else {
            rowsHtml = watchlist.map((ticker) => {
                const info = universeMap.get(ticker) || null;
                const pxVal = info ? info.price : null;
                const chgVal = info ? info.daily_change_pct : null;
                const pxStr = pxVal !== null ? formatTry(pxVal, 2) : '—';
                let chgStr = '—';
                let chgCls = 'is-flat';
                if (chgVal !== null) {
                    if (chgVal > 0) {
                        chgStr = `+%${chgVal.toFixed(2)}`;
                        chgCls = 'is-up';
                    } else if (chgVal < 0) {
                        chgStr = `-%${Math.abs(chgVal).toFixed(2)}`;
                        chgCls = 'is-down';
                    } else {
                        chgStr = '%0.00';
                    }
                }
                const isAct = isTerminalPage && activeT === ticker;
                const titleTip = info
                    ? `${ticker} — ${info.name} (Genel Bakış'ı aç)`
                    : `${ticker} — Genel Bakış'ı aç`;

                return (
                    `<div class="qf-wl-row${isAct ? ' is-active' : ''}" data-wl-ticker="${escapeHtml(ticker)}">` +
                        `<button type="button" class="qf-wl-item-btn" data-wl-open="${escapeHtml(ticker)}" title="${escapeHtml(titleTip)}">` +
                            `<span class="qf-wl-sym">${escapeHtml(ticker)}</span>` +
                            `<span class="qf-wl-metrics">` +
                                `<span class="qf-wl-price">${escapeHtml(pxStr)}</span>` +
                                `<span class="qf-wl-chg ${chgCls}">${escapeHtml(chgStr)}</span>` +
                            `</span>` +
                        `</button>` +
                        `<button type="button" class="qf-wl-remove-btn" data-wl-remove="${escapeHtml(ticker)}" title="${escapeHtml(ticker)} takipten çıkar" aria-label="${escapeHtml(ticker)} takipten çıkar">&times;</button>` +
                    `</div>`
                );
            }).join('');
        }

        host.innerHTML =
            '<div class="qf-wl-header">' +
                '<span class="qf-wl-title-wrap">' +
                    '<span class="qf-wl-title">TAKİP LİSTEM</span>' +
                    `<span class="qf-wl-count">${escapeHtml(watchlist.length)}</span>` +
                '</span>' +
                `<button type="button" class="qf-wl-add-toggle" id="qfWlAddToggleBtn" title="Takip listesine hisse ekle" aria-label="Takip listesine hisse ekle" aria-expanded="${isQuickOpen ? 'true' : 'false'}">+</button>` +
            '</div>' +
            `<form class="qf-wl-quick-add${isQuickOpen ? ' is-open' : ''}" id="qfWlQuickAddForm" autocomplete="off">` +
                `<input type="text" class="qf-wl-quick-input" id="qfWlQuickInput" placeholder="KOD (örn: EREGL)" maxlength="8" value="${escapeHtml(prevInputVal)}" aria-label="Eklenecek BIST hisse kodu">` +
                '<button type="submit" class="qf-wl-quick-btn">Ekle</button>' +
            '</form>' +
            `<div class="qf-wl-list">${rowsHtml}</div>`;

        // Bind events inside sidebar watchlist
        const addToggle = host.querySelector('#qfWlAddToggleBtn');
        const quickForm = host.querySelector('#qfWlQuickAddForm');
        const quickInput = host.querySelector('#qfWlQuickInput');
        if (addToggle && quickForm) {
            addToggle.addEventListener('click', () => {
                const open = quickForm.classList.toggle('is-open');
                addToggle.setAttribute('aria-expanded', String(open));
                if (open && quickInput) quickInput.focus();
            });
        }
        if (quickForm && quickInput) {
            quickForm.addEventListener('submit', (e) => {
                e.preventDefault();
                const val = quickInput.value;
                if (addToWatchlist(val, false)) {
                    quickInput.value = '';
                }
            });
        }

        const restoreBtn = host.querySelector('#qfWlRestoreBtn');
        if (restoreBtn) {
            restoreBtn.addEventListener('click', restoreDefaultWatchlist);
        }

        host.querySelectorAll('[data-wl-open]').forEach((btn) => {
            btn.addEventListener('click', () => {
                openTickerInOverview(btn.getAttribute('data-wl-open'));
            });
        });

        host.querySelectorAll('[data-wl-remove]').forEach((btn) => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                removeFromWatchlist(btn.getAttribute('data-wl-remove'), false);
            });
        });
    }

    // -------------------------------------------------------------------------
    // UI 2: Overview Title Star Button & Piyasalar Table Row Stars
    // -------------------------------------------------------------------------
    function updateStarButtonVisual(btn, ticker) {
        if (!btn) return;
        const t = cleanTicker(ticker);
        const starred = isWatched(t);
        btn.textContent = starred ? '★' : '☆';
        btn.classList.toggle('is-starred', starred);
        btn.setAttribute('aria-pressed', String(starred));
        btn.title = starred
            ? `${t} takip listesinde — çıkarmak için tıklayın`
            : `${t} takip listesine ekle`;
        btn.dataset.watchTicker = t;
    }

    function syncOverviewStarButton() {
        const btn = document.getElementById('qfOverviewWatchStarBtn');
        if (!btn) return;
        const activeT = getActiveTicker();
        updateStarButtonVisual(btn, activeT);
    }

    function decoratePiyasalarTableStars() {
        const tbody = document.getElementById('bistComparisonBody');
        if (!tbody) return;
        tbody.querySelectorAll('tr').forEach((tr) => {
            const codeEl = tr.querySelector('.bist-ticker-code');
            const wrapEl = tr.querySelector('.bist-ticker-wrap');
            if (!codeEl || !wrapEl) return;
            const ticker = cleanTicker(codeEl.textContent);
            if (!ticker) return;

            let starBtn = wrapEl.querySelector('.qf-star-btn');
            if (!starBtn) {
                starBtn = document.createElement('button');
                starBtn.type = 'button';
                starBtn.className = 'qf-star-btn';
                starBtn.setAttribute('aria-label', `${ticker} favorilere ekle / çıkar`);
                starBtn.addEventListener('click', (e) => {
                    e.stopPropagation();
                    toggleWatchlist(starBtn.dataset.watchTicker || ticker, false);
                });
                wrapEl.insertBefore(starBtn, wrapEl.firstChild);
            }
            updateStarButtonVisual(starBtn, ticker);
        });
    }

    function syncCompareModalStars() {
        const modal = document.getElementById('qfCompareModal');
        if (!modal) return;
        modal.querySelectorAll('.qf-star-btn[data-watch-ticker]').forEach((btn) => {
            updateStarButtonVisual(btn, btn.dataset.watchTicker);
        });
    }

    function syncAllWatchlistViews() {
        renderSidebarWatchlist();
        syncOverviewStarButton();
        decoratePiyasalarTableStars();
        syncCompareModalStars();
    }

    // -------------------------------------------------------------------------
    // UI 3: Head-to-Head Quantitative Compare Modal
    // -------------------------------------------------------------------------
    function ensureCompareModalDom() {
        let modal = document.getElementById('qfCompareModal');
        if (modal) return modal;

        modal = document.createElement('div');
        modal.id = 'qfCompareModal';
        modal.className = 'qf-cmp-backdrop';
        modal.setAttribute('role', 'dialog');
        modal.setAttribute('aria-modal', 'true');
        modal.setAttribute('aria-labelledby', 'qfCmpModalTitle');

        const presetButtonsHtml = QUICK_MATCHUPS.map((m) =>
            `<button type="button" class="qf-cmp-preset-chip" data-cmp-a="${escapeHtml(m.a)}" data-cmp-b="${escapeHtml(m.b)}">${escapeHtml(m.label)}</button>`
        ).join('');

        modal.innerHTML =
            '<div class="qf-cmp-dialog">' +
                '<div class="qf-cmp-header">' +
                    '<div class="qf-cmp-title-group">' +
                        '<div class="qf-cmp-icon-tile" aria-hidden="true">' +
                            '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
                                '<path d="M16 3l4 4-4 4"></path><path d="M20 7H4"></path>' +
                                '<path d="M8 21l-4-4 4-4"></path><path d="M4 17h16"></path>' +
                            '</svg>' +
                        '</div>' +
                        '<div>' +
                            '<h3 id="qfCmpModalTitle">Yan Yana Nicel Hisse Kıyaslama</h3>' +
                            '<p>Canlı bilanço çarpanları, Piotroski/Altman skorları, Student-t VaR ve 5 eksenli profil radarı</p>' +
                        '</div>' +
                    '</div>' +
                    '<button type="button" class="icon-btn" id="qfCmpCloseBtn" aria-label="Kıyaslama penceresini kapat" title="Kapat (ESC)">&times;</button>' +
                '</div>' +
                '<div class="qf-cmp-controls">' +
                    '<div class="qf-cmp-selectors-row">' +
                        '<div class="qf-cmp-select-box is-side-a">' +
                            '<span class="qf-cmp-side-dot" aria-hidden="true"></span>' +
                            '<select id="qfCmpSelectA" class="qf-cmp-select" aria-label="1. Şirketi Seç"></select>' +
                        '</div>' +
                        '<button type="button" class="qf-cmp-swap-btn" id="qfCmpSwapBtn" title="Hisseleri yer değiştir" aria-label="Hisseleri yer değiştir">⇄</button>' +
                        '<div class="qf-cmp-select-box is-side-b">' +
                            '<span class="qf-cmp-side-dot" aria-hidden="true"></span>' +
                            '<select id="qfCmpSelectB" class="qf-cmp-select" aria-label="2. Şirketi Seç"></select>' +
                        '</div>' +
                        '<button type="button" class="qf-cmp-run-btn" id="qfCmpRunBtn">Kıyasla</button>' +
                    '</div>' +
                    '<div class="qf-cmp-presets-row">' +
                        '<span class="qf-cmp-presets-lbl">Hızlı Eşleşmeler:</span>' +
                        presetButtonsHtml +
                    '</div>' +
                '</div>' +
                '<div class="qf-cmp-body" id="qfCmpBody">' +
                    '<div class="qf-cmp-loading"><span class="qf-spinner"></span><span>Kıyaslama hazırlanıyor...</span></div>' +
                '</div>' +
            '</div>';

        document.body.appendChild(modal);

        // Bind modal interactions
        const closeBtn = modal.querySelector('#qfCmpCloseBtn');
        const swapBtn = modal.querySelector('#qfCmpSwapBtn');
        const runBtn = modal.querySelector('#qfCmpRunBtn');
        const selA = modal.querySelector('#qfCmpSelectA');
        const selB = modal.querySelector('#qfCmpSelectB');

        if (closeBtn) closeBtn.addEventListener('click', closeCompareModal);
        modal.addEventListener('click', (e) => {
            if (e.target === modal) closeCompareModal();
        });

        if (swapBtn && selA && selB) {
            swapBtn.addEventListener('click', () => {
                const tmp = selA.value;
                selA.value = selB.value;
                selB.value = tmp;
                runComparison(selA.value, selB.value);
            });
        }

        if (runBtn && selA && selB) {
            runBtn.addEventListener('click', () => runComparison(selA.value, selB.value));
        }
        if (selA && selB) {
            selA.addEventListener('change', () => runComparison(selA.value, selB.value));
            selB.addEventListener('change', () => runComparison(selA.value, selB.value));
        }

        modal.querySelectorAll('.qf-cmp-preset-chip').forEach((chip) => {
            chip.addEventListener('click', () => {
                const a = chip.getAttribute('data-cmp-a');
                const b = chip.getAttribute('data-cmp-b');
                if (selA && a) ensureSelectOption(selA, a);
                if (selB && b) ensureSelectOption(selB, b);
                if (selA && a) selA.value = a;
                if (selB && b) selB.value = b;
                runComparison(a, b);
            });
        });

        populateCompareSelectors();
        return modal;
    }

    function ensureSelectOption(selectEl, ticker) {
        const t = cleanTicker(ticker);
        if (!selectEl || !t) return;
        if (!selectEl.querySelector(`option[value="${t}"]`)) {
            const opt = document.createElement('option');
            opt.value = t;
            const info = universeMap.get(t);
            opt.textContent = info ? `${t} — ${info.name}` : t;
            selectEl.appendChild(opt);
        }
    }

    function populateCompareSelectors() {
        const selA = document.getElementById('qfCmpSelectA');
        const selB = document.getElementById('qfCmpSelectB');
        if (!selA || !selB) return;

        const prevA = selA.value;
        const prevB = selB.value;

        const readyItems = [];
        const otherItems = [];
        const list = universeList.length > 0
            ? universeList
            : Array.from(FALLBACK_READY_SET).map((t) => ({ ticker: t, name: t, sector: 'BIST', has_full_data: true }));

        list.forEach((item) => {
            if (item.has_full_data) readyItems.push(item);
            else otherItems.push(item);
        });

        readyItems.sort((x, y) => x.ticker.localeCompare(y.ticker, 'tr'));
        otherItems.sort((x, y) => x.ticker.localeCompare(y.ticker, 'tr'));

        function fillSelect(sel) {
            sel.innerHTML = '';
            const grpReady = document.createElement('optgroup');
            grpReady.label = `Veritabanında Hazır (${readyItems.length} Hisse)`;
            readyItems.forEach((c) => {
                const opt = document.createElement('option');
                opt.value = c.ticker;
                opt.textContent = `${c.ticker} — ${c.name} (${c.sector})`;
                grpReady.appendChild(opt);
            });
            sel.appendChild(grpReady);

            if (otherItems.length > 0) {
                const grpOther = document.createElement('optgroup');
                grpOther.label = `Diğer BIST-100 Şirketleri (${otherItems.length})`;
                otherItems.forEach((c) => {
                    const opt = document.createElement('option');
                    opt.value = c.ticker;
                    opt.textContent = `${c.ticker} — ${c.name} (${c.sector})`;
                    grpOther.appendChild(opt);
                });
                sel.appendChild(grpOther);
            }
        }

        fillSelect(selA);
        fillSelect(selB);

        if (prevA) {
            ensureSelectOption(selA, prevA);
            selA.value = prevA;
        }
        if (prevB) {
            ensureSelectOption(selB, prevB);
            selB.value = prevB;
        }
    }

    function openCompareModal(optTickerA, optTickerB) {
        const modal = ensureCompareModalDom();
        populateCompareSelectors();

        const selA = modal.querySelector('#qfCmpSelectA');
        const selB = modal.querySelector('#qfCmpSelectB');

        const activeT = getActiveTicker();
        const tickerA = cleanTicker(optTickerA) || activeT || 'THYAO';
        let tickerB = cleanTicker(optTickerB);
        if (!tickerB || tickerB === tickerA) {
            tickerB = tickerA === 'THYAO' ? 'PGSUS' : 'THYAO';
        }

        ensureSelectOption(selA, tickerA);
        ensureSelectOption(selB, tickerB);
        selA.value = tickerA;
        selB.value = tickerB;

        modal.classList.add('is-open');
        runComparison(tickerA, tickerB);
    }

    function closeCompareModal() {
        const modal = document.getElementById('qfCompareModal');
        if (modal) modal.classList.remove('is-open');
    }

    // -------------------------------------------------------------------------
    // Parallel API Fetch & Null-Safe Metric Extraction
    // -------------------------------------------------------------------------
    async function fetchJsonSafe(url) {
        try {
            const res = await fetch(url, { headers: { Accept: 'application/json' } });
            if (!res.ok) return null;
            return await res.json();
        } catch (_err) {
            return null;
        }
    }

    function extractStockSnapshot(ticker, overview, risk, timeseries) {
        const ov = overview || {};
        const rk = risk || {};
        const ts = timeseries || {};
        const kpis = ov.kpis || {};
        const mult = ov.multiples || {};
        const scores = ov.scores || {};
        const pf = scores.piotroski_f || {};
        const az = scores.altman_z || {};
        const ann0 = Array.isArray(ov.annualized_balance_sheet) && ov.annualized_balance_sheet.length > 0
            ? ov.annualized_balance_sheet[0]
            : null;
        const rkM = rk.metrics || {};
        const rkD = rk.risk_decomposition || {};

        const fallbackMeta = universeMap.get(ticker) || {};
        const price = safeNum(ov.price) !== null ? safeNum(ov.price) : safeNum(fallbackMeta.price);

        // 30-day real closing return from timeseries history.prices
        let return30dPct = null;
        const pricesArr = ts.history && Array.isArray(ts.history.prices) ? ts.history.prices : null;
        if (pricesArr && pricesArr.length >= 2) {
            const firstPx = safeNum(pricesArr[0]);
            const lastPx = safeNum(pricesArr[pricesArr.length - 1]);
            if (firstPx !== null && lastPx !== null && firstPx > 0) {
                return30dPct = ((lastPx - firstPx) / firstPx) * 100;
            }
        }

        // Balance sheet & income items (null-safe for banks missing EBITDA / current_ratio / brut_kar)
        const netIncomeRaw = safeNum(kpis.net_income && (kpis.net_income.annualized !== undefined && kpis.net_income.annualized !== null ? kpis.net_income.annualized : kpis.net_income.raw));
        const equityRaw = safeNum(kpis.equity && kpis.equity.raw);
        const totalAssetsRaw = safeNum(kpis.total_assets && kpis.total_assets.raw);
        const revenueAnn = ann0 ? safeNum(ann0.revenue_annualized !== undefined ? ann0.revenue_annualized : ann0.revenue) : null;

        let netMarginPct = null;
        if (netIncomeRaw !== null && revenueAnn !== null && revenueAnn > 0) {
            netMarginPct = (netIncomeRaw / revenueAnn) * 100;
        }

        const roePct = safeNum(mult.roe);
        const peVal = safeNum(mult.pe);
        const pbVal = safeNum(mult.pb);

        // Piotroski dynamic scale (e.g., 4/7 or 2/7)
        const pfScore = safeNum(pf.score);
        const pfMax = safeNum(pf.max_score);
        let pfPct = safeNum(pf.percentage);
        if (pfPct === null && pfScore !== null && pfMax !== null && pfMax > 0) {
            pfPct = Math.round((pfScore / pfMax) * 100);
        }

        const altmanZ = safeNum(az.z_score);
        const altmanZoneTr = az.zone_tr ? String(az.zone_tr) : '';

        // Risk metrics
        const annVolPct = rk.available !== false ? safeNum(rkM.annualized_volatility_pct) : null;
        const betaVal = rk.available !== false ? safeNum(rkD.market_beta) : null;
        const var99Pct = rk.available !== false
            ? (safeNum(rkM.param_var_99_student_t_pct) !== null ? safeNum(rkM.param_var_99_student_t_pct) : safeNum(rkM.active_param_var_pct))
            : null;
        const cvar99Pct = rk.available !== false ? safeNum(rkM.cvar_99_pct) : null;

        // Growth inputs (collect whichever YoY changes are finite, ignoring null bank YoY fields)
        const yoyCandidates = [
            safeNum(kpis.net_income && kpis.net_income.yoy_change),
            safeNum(kpis.ebitda && kpis.ebitda.yoy_change),
            safeNum(kpis.total_assets && kpis.total_assets.yoy_change),
            safeNum(kpis.equity && kpis.equity.yoy_change)
        ].filter((v) => v !== null);
        const avgYoyGrowth = yoyCandidates.length > 0
            ? yoyCandidates.reduce((a, b) => a + b, 0) / yoyCandidates.length
            : null;

        return {
            ticker: ticker,
            name: String(ov.name || fallbackMeta.name || ticker),
            sector: String(ov.sector || fallbackMeta.sector || 'BIST'),
            dataSourceLabel: String(ov.data_source_label || ''),
            latestPeriod: ov.latest_period ? String(ov.latest_period) : '—',
            price: price,
            priceDate: ov.price_date ? String(ov.price_date) : '',
            return30dPct: return30dPct,
            netIncomeRaw: netIncomeRaw,
            netIncomeFormatted: (kpis.net_income && (kpis.net_income.annualized_formatted || kpis.net_income.formatted)) || formatCurrencyShortTR(netIncomeRaw),
            equityRaw: equityRaw,
            equityFormatted: (kpis.equity && kpis.equity.formatted) || formatCurrencyShortTR(equityRaw),
            totalAssetsRaw: totalAssetsRaw,
            totalAssetsFormatted: (kpis.total_assets && kpis.total_assets.formatted) || formatCurrencyShortTR(totalAssetsRaw),
            roePct: roePct,
            netMarginPct: netMarginPct,
            peVal: peVal,
            pbVal: pbVal,
            pfScore: pfScore,
            pfMax: pfMax,
            pfPct: pfPct,
            altmanZ: altmanZ,
            altmanZoneTr: altmanZoneTr,
            annVolPct: annVolPct,
            betaVal: betaVal,
            var99Pct: var99Pct,
            cvar99Pct: cvar99Pct,
            avgYoyGrowth: avgYoyGrowth
        };
    }

    function computeNormalizedProfile(snap) {
        // 1. Kârlılık (ROE 60% + Net Margin 40%)
        const profParts = [];
        if (snap.roePct !== null) profParts.push({ w: 0.6, s: clamp(20 + snap.roePct * 2.1, 5, 100) });
        if (snap.netMarginPct !== null) profParts.push({ w: 0.4, s: clamp(25 + snap.netMarginPct * 2.4, 5, 100) });
        const profitability = weightedAvgOrDefault(profParts, 45);

        // 2. Büyüme (YoY average + 30G return momentum)
        const growthParts = [];
        if (snap.avgYoyGrowth !== null) growthParts.push({ w: 0.7, s: clamp(50 + snap.avgYoyGrowth * 0.8, 5, 100) });
        if (snap.return30dPct !== null) growthParts.push({ w: 0.3, s: clamp(50 + snap.return30dPct * 2.2, 5, 100) });
        const growth = weightedAvgOrDefault(growthParts, 50);

        // 3. Sağlamlık (Piotroski % 55% + Altman Z'' 45%)
        const solParts = [];
        if (snap.pfPct !== null) solParts.push({ w: 0.55, s: clamp(snap.pfPct, 5, 100) });
        if (snap.altmanZ !== null) solParts.push({ w: 0.45, s: clamp((snap.altmanZ / 5.0) * 100, 5, 100) });
        const solidity = weightedAvgOrDefault(solParts, 50);

        // 4. Değerleme (Lower positive F/K & PD/DD -> higher attractiveness)
        const valParts = [];
        if (snap.peVal !== null && snap.peVal > 0) {
            valParts.push({ w: 0.55, s: clamp(105 - snap.peVal * 2.8, 12, 98) });
        } else if (snap.netIncomeRaw !== null && snap.netIncomeRaw <= 0) {
            valParts.push({ w: 0.55, s: 15 });
        }
        if (snap.pbVal !== null && snap.pbVal > 0) {
            valParts.push({ w: 0.45, s: clamp(102 - snap.pbVal * 18, 12, 98) });
        }
        const valuation = weightedAvgOrDefault(valParts, 50);

        // 5. Düşük Risk (Lower Volatility, Beta, VaR99 -> higher score)
        const riskParts = [];
        if (snap.annVolPct !== null) riskParts.push({ w: 0.4, s: clamp(115 - snap.annVolPct * 1.55, 8, 98) });
        if (snap.betaVal !== null) riskParts.push({ w: 0.25, s: clamp(115 - Math.abs(snap.betaVal) * 52, 10, 96) });
        if (snap.var99Pct !== null) riskParts.push({ w: 0.35, s: clamp(115 - snap.var99Pct * 10.5, 8, 98) });
        const lowRisk = weightedAvgOrDefault(riskParts, 50);

        return {
            labels: ['Kârlılık', 'Büyüme', 'Sağlamlık', 'Değerleme', 'Düşük Risk'],
            values: [
                Math.round(profitability),
                Math.round(growth),
                Math.round(solidity),
                Math.round(valuation),
                Math.round(lowRisk)
            ]
        };
    }

    function weightedAvgOrDefault(parts, fallback) {
        if (!parts || parts.length === 0) return fallback;
        let wSum = 0;
        let vSum = 0;
        parts.forEach((p) => {
            wSum += p.w;
            vSum += p.w * p.s;
        });
        return wSum > 0 ? vSum / wSum : fallback;
    }

    function decideWinner(valA, valB, mode) {
        if (mode === 'none') return 'none';
        const a = safeNum(valA);
        const b = safeNum(valB);

        if (mode === 'minPositive') {
            const aOk = a !== null && a > 0;
            const bOk = b !== null && b > 0;
            if (aOk && bOk) {
                if (Math.abs(a - b) < 1e-6) return 'none';
                return a < b ? 'a' : 'b';
            }
            if (aOk && !bOk) return 'a';
            if (!aOk && bOk) return 'b';
            return 'none';
        }

        if (a === null || b === null) return 'none';
        if (Math.abs(a - b) < 1e-6) return 'none';

        if (mode === 'max') return a > b ? 'a' : 'b';
        if (mode === 'min') return a < b ? 'a' : 'b';
        if (mode === 'minAbs') return Math.abs(a) < Math.abs(b) ? 'a' : 'b';
        return 'none';
    }

    function buildComparisonRows(a, b) {
        const groups = [
            {
                title: 'Piyasa & Performans',
                rows: [
                    {
                        label: 'Son Kapanış',
                        hint: 'Güncel BIST fiyatı',
                        textA: formatTry(a.price, 2),
                        subA: a.priceDate || '',
                        textB: formatTry(b.price, 2),
                        subB: b.priceDate || '',
                        nullA: a.price === null,
                        nullB: b.price === null,
                        winner: 'none'
                    },
                    {
                        label: '30G Getiri',
                        hint: 'Son 30 işlem günü',
                        textA: formatPct(a.return30dPct, { decimals: 2, signed: true }),
                        textB: formatPct(b.return30dPct, { decimals: 2, signed: true }),
                        nullA: a.return30dPct === null,
                        nullB: b.return30dPct === null,
                        winner: decideWinner(a.return30dPct, b.return30dPct, 'max')
                    }
                ]
            },
            {
                title: 'Bilanço Ölçeği (Yıllıklandırılmış)',
                rows: [
                    {
                        label: 'Net Kâr (TTM)',
                        hint: 'Yıllıklandırılmış dönem kârı',
                        textA: a.netIncomeRaw !== null ? a.netIncomeFormatted : '—',
                        textB: b.netIncomeRaw !== null ? b.netIncomeFormatted : '—',
                        nullA: a.netIncomeRaw === null,
                        nullB: b.netIncomeRaw === null,
                        winner: decideWinner(a.netIncomeRaw, b.netIncomeRaw, 'max')
                    },
                    {
                        label: 'Özkaynaklar',
                        hint: 'Toplam özsermaye',
                        textA: a.equityRaw !== null ? a.equityFormatted : '—',
                        textB: b.equityRaw !== null ? b.equityFormatted : '—',
                        nullA: a.equityRaw === null,
                        nullB: b.equityRaw === null,
                        winner: decideWinner(a.equityRaw, b.equityRaw, 'max')
                    },
                    {
                        label: 'Aktif Toplamı',
                        hint: 'Toplam bilanço büyüklüğü',
                        textA: a.totalAssetsRaw !== null ? a.totalAssetsFormatted : '—',
                        textB: b.totalAssetsRaw !== null ? b.totalAssetsFormatted : '—',
                        nullA: a.totalAssetsRaw === null,
                        nullB: b.totalAssetsRaw === null,
                        winner: decideWinner(a.totalAssetsRaw, b.totalAssetsRaw, 'max')
                    }
                ]
            },
            {
                title: 'Kârlılık & Değerleme Çarpanları',
                rows: [
                    {
                        label: 'ROE (%)',
                        hint: 'Özkaynak kârlılığı',
                        textA: formatPct(a.roePct, { decimals: 1 }),
                        textB: formatPct(b.roePct, { decimals: 1 }),
                        nullA: a.roePct === null,
                        nullB: b.roePct === null,
                        winner: decideWinner(a.roePct, b.roePct, 'max')
                    },
                    {
                        label: 'Net Kâr Marjı (%)',
                        hint: 'Net Kâr / Hasılat',
                        textA: formatPct(a.netMarginPct, { decimals: 1 }),
                        textB: formatPct(b.netMarginPct, { decimals: 1 }),
                        nullA: a.netMarginPct === null,
                        nullB: b.netMarginPct === null,
                        winner: decideWinner(a.netMarginPct, b.netMarginPct, 'max')
                    },
                    {
                        label: 'F/K (P/E)',
                        hint: 'Düşük pozitif çarpan avantajlı',
                        textA: formatMultiple(a.peVal),
                        textB: formatMultiple(b.peVal),
                        nullA: a.peVal === null || a.peVal <= 0,
                        nullB: b.peVal === null || b.peVal <= 0,
                        winner: decideWinner(a.peVal, b.peVal, 'minPositive')
                    },
                    {
                        label: 'PD/DD (P/B)',
                        hint: 'Düşük pozitif çarpan avantajlı',
                        textA: formatMultiple(a.pbVal),
                        textB: formatMultiple(b.pbVal),
                        nullA: a.pbVal === null || a.pbVal <= 0,
                        nullB: b.pbVal === null || b.pbVal <= 0,
                        winner: decideWinner(a.pbVal, b.pbVal, 'minPositive')
                    }
                ]
            },
            {
                title: 'Kurumsal Bilanço Skorları',
                rows: [
                    {
                        label: 'Piotroski F-Score',
                        hint: 'Normalize bilanço kalitesi',
                        textA: a.pfScore !== null && a.pfMax !== null ? `${a.pfScore} / ${a.pfMax}` : '—',
                        subA: a.pfPct !== null ? `%${a.pfPct}` : '',
                        textB: b.pfScore !== null && b.pfMax !== null ? `${b.pfScore} / ${b.pfMax}` : '—',
                        subB: b.pfPct !== null ? `%${b.pfPct}` : '',
                        nullA: a.pfScore === null,
                        nullB: b.pfScore === null,
                        winner: decideWinner(a.pfPct, b.pfPct, 'max')
                    },
                    {
                        label: "Altman Z''-Score",
                        hint: 'Güvenli bölge ≥ 2.60',
                        textA: formatNumber(a.altmanZ, 2),
                        subA: a.altmanZoneTr || '',
                        textB: formatNumber(b.altmanZ, 2),
                        subB: b.altmanZoneTr || '',
                        nullA: a.altmanZ === null,
                        nullB: b.altmanZ === null,
                        winner: decideWinner(a.altmanZ, b.altmanZ, 'max')
                    }
                ]
            },
            {
                title: 'Piyasa Riski & Kuyruk Kaybı',
                rows: [
                    {
                        label: 'Yıllık Volatilite',
                        hint: 'Düşük oynaklık avantajlı',
                        textA: formatPct(a.annVolPct, { decimals: 1 }),
                        textB: formatPct(b.annVolPct, { decimals: 1 }),
                        nullA: a.annVolPct === null,
                        nullB: b.annVolPct === null,
                        winner: decideWinner(a.annVolPct, b.annVolPct, 'min')
                    },
                    {
                        label: 'Beta (β)',
                        hint: 'XU100 sistematik duyarlılık',
                        textA: formatNumber(a.betaVal, 2),
                        textB: formatNumber(b.betaVal, 2),
                        nullA: a.betaVal === null,
                        nullB: b.betaVal === null,
                        winner: decideWinner(a.betaVal, b.betaVal, 'minAbs')
                    },
                    {
                        label: '%99 VaR / CVaR',
                        hint: 'Günlük Student-t kuyruk riski',
                        textA: a.var99Pct !== null
                            ? `${formatPct(a.var99Pct, { decimals: 2 })} / ${formatPct(a.cvar99Pct, { decimals: 2 })}`
                            : '—',
                        textB: b.var99Pct !== null
                            ? `${formatPct(b.var99Pct, { decimals: 2 })} / ${formatPct(b.cvar99Pct, { decimals: 2 })}`
                            : '—',
                        nullA: a.var99Pct === null,
                        nullB: b.var99Pct === null,
                        winner: decideWinner(a.var99Pct, b.var99Pct, 'min')
                    }
                ]
            }
        ];

        let winsA = 0;
        let winsB = 0;
        groups.forEach((g) => {
            g.rows.forEach((r) => {
                if (r.winner === 'a') winsA += 1;
                else if (r.winner === 'b') winsB += 1;
            });
        });

        return { groups, winsA, winsB };
    }

    function getThemeChartPalette() {
        const theme = (document.body && document.body.getAttribute('data-theme')) || 'dark';
        if (theme === 'light') {
            return {
                grid: 'rgba(15, 23, 42, 0.1)',
                angle: 'rgba(15, 23, 42, 0.12)',
                label: '#334155',
                tick: '#64748b',
                colorA: '#0891b2',
                fillA: 'rgba(8, 145, 178, 0.16)',
                colorB: '#d97706',
                fillB: 'rgba(217, 119, 6, 0.14)'
            };
        }
        if (theme === 'sepia') {
            return {
                grid: 'rgba(76, 58, 33, 0.14)',
                angle: 'rgba(76, 58, 33, 0.16)',
                label: '#4c3a21',
                tick: '#7c6546',
                colorA: '#0f766e',
                fillA: 'rgba(15, 118, 110, 0.17)',
                colorB: '#b45309',
                fillB: 'rgba(180, 83, 9, 0.15)'
            };
        }
        return {
            grid: 'rgba(148, 163, 184, 0.14)',
            angle: 'rgba(148, 163, 184, 0.16)',
            label: '#cbd5e1',
            tick: '#64748b',
            colorA: '#06b6d4',
            fillA: 'rgba(6, 182, 212, 0.2)',
            colorB: '#f59e0b',
            fillB: 'rgba(245, 158, 11, 0.18)'
        };
    }

    function renderRadarChart(snapA, snapB, profA, profB) {
        const canvas = document.getElementById('qfCompareRadarCanvas');
        if (!canvas) return;

        if (compareRadarChart) {
            try { compareRadarChart.destroy(); } catch (_e) {}
            compareRadarChart = null;
        }

        const pal = getThemeChartPalette();

        if (typeof window.Chart !== 'function') {
            // Clean SVG fallback if Chart.js is not loaded on a secondary page / offline
            const wrap = canvas.parentElement;
            if (wrap) {
                wrap.innerHTML = buildFallbackRadarSvg(profA, profB, snapA.ticker, snapB.ticker, pal);
            }
            return;
        }

        compareRadarChart = new window.Chart(canvas.getContext('2d'), {
            type: 'radar',
            data: {
                labels: profA.labels,
                datasets: [
                    {
                        label: snapA.ticker,
                        data: profA.values,
                        borderColor: pal.colorA,
                        backgroundColor: pal.fillA,
                        borderWidth: 2,
                        pointRadius: 3.5,
                        pointHoverRadius: 5,
                        pointBackgroundColor: pal.colorA
                    },
                    {
                        label: snapB.ticker,
                        data: profB.values,
                        borderColor: pal.colorB,
                        backgroundColor: pal.fillB,
                        borderWidth: 2,
                        pointRadius: 3.5,
                        pointHoverRadius: 5,
                        pointBackgroundColor: pal.colorB
                    }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: { duration: 360 },
                plugins: {
                    legend: {
                        position: 'bottom',
                        labels: {
                            color: pal.label,
                            boxWidth: 10,
                            boxHeight: 10,
                            usePointStyle: true,
                            pointStyle: 'circle',
                            padding: 14,
                            font: { family: 'Inter, sans-serif', size: 11, weight: '600' }
                        }
                    },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => `${ctx.dataset.label}: ${ctx.raw} / 100`
                        }
                    }
                },
                scales: {
                    r: {
                        min: 0,
                        max: 100,
                        ticks: {
                            stepSize: 25,
                            color: pal.tick,
                            backdropColor: 'transparent',
                            font: { size: 9 }
                        },
                        grid: { color: pal.grid },
                        angleLines: { color: pal.angle },
                        pointLabels: {
                            color: pal.label,
                            font: { family: 'Inter, sans-serif', size: 11, weight: '600' }
                        }
                    }
                }
            }
        });
    }

    function buildFallbackRadarSvg(profA, profB, labelA, labelB, pal) {
        const cx = 140;
        const cy = 128;
        const rMax = 88;
        const count = 5;

        function pt(idx, pct) {
            const ang = -Math.PI / 2 + (idx * 2 * Math.PI) / count;
            const r = (clamp(pct, 0, 100) / 100) * rMax;
            return [cx + Math.cos(ang) * r, cy + Math.sin(ang) * r];
        }

        const rings = [25, 50, 75, 100].map((lvl) => {
            const pts = Array.from({ length: count }, (_, i) => pt(i, lvl).map((v) => v.toFixed(1)).join(',')).join(' ');
            return `<polygon points="${pts}" fill="none" stroke="${pal.grid}" stroke-width="1"/>`;
        }).join('');

        const polyA = profA.values.map((v, i) => pt(i, v).map((x) => x.toFixed(1)).join(',')).join(' ');
        const polyB = profB.values.map((v, i) => pt(i, v).map((x) => x.toFixed(1)).join(',')).join(' ');
        const labels = profA.labels.map((lbl, i) => {
            const [lx, ly] = pt(i, 118);
            return `<text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="middle" dominant-baseline="middle" fill="${pal.label}" font-size="10" font-weight="600">${escapeHtml(lbl)}</text>`;
        }).join('');

        return (
            `<svg viewBox="0 0 280 264" width="100%" height="260" role="img" aria-label="${escapeHtml(labelA)} vs ${escapeHtml(labelB)} Radar">` +
                rings +
                `<polygon points="${polyA}" fill="${pal.fillA}" stroke="${pal.colorA}" stroke-width="2"/>` +
                `<polygon points="${polyB}" fill="${pal.fillB}" stroke="${pal.colorB}" stroke-width="2"/>` +
                labels +
            `</svg>`
        );
    }

    function renderComparisonBody(snapA, snapB) {
        const body = document.getElementById('qfCmpBody');
        if (!body) return;

        const { groups, winsA, winsB } = buildComparisonRows(snapA, snapB);
        const profA = computeNormalizedProfile(snapA);
        const profB = computeNormalizedProfile(snapB);
        lastCompareResult = { snapA, snapB, profA, profB };

        const starACls = isWatched(snapA.ticker) ? ' is-starred' : '';
        const starBCls = isWatched(snapB.ticker) ? ' is-starred' : '';
        const starAGlyph = isWatched(snapA.ticker) ? '★' : '☆';
        const starBGlyph = isWatched(snapB.ticker) ? '★' : '☆';

        const axisPillsHtml = profA.labels.map((lbl, i) =>
            '<div class="qf-cmp-axis-pill">' +
                `<span class="qf-cmp-axis-lbl">${escapeHtml(lbl)}</span>` +
                '<span class="qf-cmp-axis-vals">' +
                    `<span class="a">${escapeHtml(profA.values[i])}</span>` +
                    '<span class="s">/</span>' +
                    `<span class="b">${escapeHtml(profB.values[i])}</span>` +
                '</span>' +
            '</div>'
        ).join('');

        const tableRowsHtml = groups.map((grp) => {
            const grpRow = `<tr class="qf-cmp-group-row"><td colspan="3">${escapeHtml(grp.title)}</td></tr>`;
            const metricRows = grp.rows.map((r) => {
                const clsA = 'qf-cmp-cell' + (r.winner === 'a' ? ' winner' : '') + (r.nullA ? ' is-null' : '');
                const clsB = 'qf-cmp-cell' + (r.winner === 'b' ? ' winner' : '') + (r.nullB ? ' is-null' : '');
                const markA = r.winner === 'a' ? '<span class="qf-cmp-win-mark" aria-label="Üstün">✓</span>' : '';
                const markB = r.winner === 'b' ? '<span class="qf-cmp-win-mark" aria-label="Üstün">✓</span>' : '';
                const subA = r.subA ? `<span class="qf-cmp-sub">${escapeHtml(r.subA)}</span>` : '';
                const subB = r.subB ? `<span class="qf-cmp-sub">${escapeHtml(r.subB)}</span>` : '';

                return (
                    '<tr>' +
                        `<td><span class="qf-cmp-metric-name">${escapeHtml(r.label)}</span><span class="qf-cmp-metric-hint">${escapeHtml(r.hint)}</span></td>` +
                        `<td class="${clsA}">${escapeHtml(r.textA)}${markA}${subA}</td>` +
                        `<td class="${clsB}">${escapeHtml(r.textB)}${markB}${subB}</td>` +
                    '</tr>'
                );
            }).join('');
            return grpRow + metricRows;
        }).join('');

        body.innerHTML =
            '<div class="qf-cmp-scoreboard">' +
                '<div class="qf-cmp-entity">' +
                    '<div class="qf-cmp-entity-meta">' +
                        '<div class="qf-cmp-entity-top">' +
                            `<span class="qf-cmp-ticker is-a">${escapeHtml(snapA.ticker)}</span>` +
                            `<span class="qf-cmp-sector-tag">${escapeHtml(snapA.sector)}</span>` +
                        '</div>' +
                        `<span class="qf-cmp-company-name" title="${escapeHtml(snapA.name)}">${escapeHtml(snapA.name)}</span>` +
                    '</div>' +
                    `<button type="button" class="qf-star-btn qf-star-btn--lg${starACls}" data-watch-ticker="${escapeHtml(snapA.ticker)}" aria-pressed="${isWatched(snapA.ticker)}" title="${escapeHtml(snapA.ticker)} takip listesine ekle / çıkar">${starAGlyph}</button>` +
                '</div>' +
                '<div class="qf-cmp-win-tally" title="Üstün olunan nicel metrik sayısı">' +
                    `<span class="qf-cmp-tally-a">${escapeHtml(winsA)}</span>` +
                    '<span class="qf-cmp-tally-sep">VS</span>' +
                    `<span class="qf-cmp-tally-b">${escapeHtml(winsB)}</span>` +
                '</div>' +
                '<div class="qf-cmp-entity is-right">' +
                    '<div class="qf-cmp-entity-meta">' +
                        '<div class="qf-cmp-entity-top">' +
                            `<span class="qf-cmp-sector-tag">${escapeHtml(snapB.sector)}</span>` +
                            `<span class="qf-cmp-ticker is-b">${escapeHtml(snapB.ticker)}</span>` +
                        '</div>' +
                        `<span class="qf-cmp-company-name" title="${escapeHtml(snapB.name)}">${escapeHtml(snapB.name)}</span>` +
                    '</div>' +
                    `<button type="button" class="qf-star-btn qf-star-btn--lg${starBCls}" data-watch-ticker="${escapeHtml(snapB.ticker)}" aria-pressed="${isWatched(snapB.ticker)}" title="${escapeHtml(snapB.ticker)} takip listesine ekle / çıkar">${starBGlyph}</button>` +
                '</div>' +
            '</div>' +
            '<div class="qf-cmp-content-grid">' +
                '<div class="qf-cmp-radar-card">' +
                    '<div class="qf-cmp-section-head">' +
                        '<h4>5 Eksenli Normalize Profil</h4>' +
                        '<span>0–100 Skala</span>' +
                    '</div>' +
                    '<div class="qf-cmp-radar-wrap">' +
                        '<canvas id="qfCompareRadarCanvas"></canvas>' +
                    '</div>' +
                    `<div class="qf-cmp-axis-summary">${axisPillsHtml}</div>` +
                '</div>' +
                '<div class="qf-cmp-table-card">' +
                    '<div class="qf-cmp-section-head">' +
                        '<h4>Kurumsal Metrik Karşılaştırması</h4>' +
                        '<span>Yeşil vurgu = matematiksel üstünlük</span>' +
                    '</div>' +
                    '<div class="qf-cmp-table-wrap">' +
                        '<table class="qf-cmp-table">' +
                            '<thead>' +
                                '<tr>' +
                                    '<th>Metrik</th>' +
                                    `<th class="is-col-val is-col-a">${escapeHtml(snapA.ticker)}</th>` +
                                    `<th class="is-col-val is-col-b">${escapeHtml(snapB.ticker)}</th>` +
                                '</tr>' +
                            '</thead>' +
                            `<tbody>${tableRowsHtml}</tbody>` +
                        '</table>' +
                    '</div>' +
                '</div>' +
            '</div>' +
            '<div class="qf-cmp-footer-note">' +
                `<span>Dönemler: <strong>${escapeHtml(snapA.ticker)}</strong> (${escapeHtml(snapA.latestPeriod)}) · <strong>${escapeHtml(snapB.ticker)}</strong> (${escapeHtml(snapB.latestPeriod)})</span>` +
                '<span>Eksik veya sektör dışı kalemler (örn. banka FAVÖK/Cari Oran) güvenli olarak "—" gösterilir.</span>' +
            '</div>';

        // Bind modal star toggles
        body.querySelectorAll('.qf-star-btn[data-watch-ticker]').forEach((btn) => {
            btn.addEventListener('click', () => {
                toggleWatchlist(btn.dataset.watchTicker, false);
            });
        });

        renderRadarChart(snapA, snapB, profA, profB);
    }

    async function runComparison(rawA, rawB) {
        const tickerA = cleanTicker(rawA) || 'THYAO';
        const tickerB = cleanTicker(rawB) || (tickerA === 'THYAO' ? 'PGSUS' : 'THYAO');
        const body = document.getElementById('qfCmpBody');
        const runBtn = document.getElementById('qfCmpRunBtn');
        if (!body) return;

        if (tickerA === tickerB) {
            body.innerHTML = '<div class="qf-cmp-error">Lütfen kıyaslama için iki farklı BIST hissesi seçin.</div>';
            return;
        }

        const reqId = ++activeCompareRequestId;
        if (runBtn) runBtn.disabled = true;
        body.innerHTML =
            '<div class="qf-cmp-loading">' +
                '<span class="qf-spinner"></span>' +
                `<span><strong>${escapeHtml(tickerA)}</strong> ve <strong>${escapeHtml(tickerB)}</strong> canlı bilanço + risk verileri paralel çekiliyor...</span>` +
            '</div>';

        try {
            if (isFileProtocol()) {
                const localA = buildOfflineSnapshot(tickerA);
                const localB = buildOfflineSnapshot(tickerB);
                if (reqId !== activeCompareRequestId) return;
                renderComparisonBody(localA, localB);
                return;
            }

            const base = getApiBase();
            const encA = encodeURIComponent(tickerA);
            const encB = encodeURIComponent(tickerB);

            const [ovA, rkA, tsA, ovB, rkB, tsB] = await Promise.all([
                fetchJsonSafe(`${base}/api/terminal/overview/${encA}`),
                fetchJsonSafe(`${base}/api/terminal/risk/${encA}`),
                fetchJsonSafe(`${base}/api/terminal/timeseries/${encA}?horizon=7&lookback=31`),
                fetchJsonSafe(`${base}/api/terminal/overview/${encB}`),
                fetchJsonSafe(`${base}/api/terminal/risk/${encB}`),
                fetchJsonSafe(`${base}/api/terminal/timeseries/${encB}?horizon=7&lookback=31`)
            ]);

            if (reqId !== activeCompareRequestId) return;

            if (!ovA && !ovB) {
                body.innerHTML =
                    '<div class="qf-cmp-error">Canlı API sunucusuna ulaşılamadı. FastAPI sunucusunun çalıştığından emin olun.</div>';
                return;
            }

            const snapA = extractStockSnapshot(tickerA, ovA, rkA, tsA);
            const snapB = extractStockSnapshot(tickerB, ovB, rkB, tsB);
            renderComparisonBody(snapA, snapB);
        } catch (err) {
            if (reqId !== activeCompareRequestId) return;
            body.innerHTML =
                `<div class="qf-cmp-error">Kıyaslama sırasında hata oluştu: ${escapeHtml((err && err.message) || String(err))}</div>`;
        } finally {
            if (runBtn && reqId === activeCompareRequestId) {
                runBtn.disabled = false;
            }
        }
    }

    function buildOfflineSnapshot(ticker) {
        const comp = window.QuantData && window.QuantData.companies && window.QuantData.companies[ticker];
        const meta = universeMap.get(ticker) || {};
        const st = comp && Array.isArray(comp.statements) && comp.statements[0] ? comp.statements[0] : null;
        const netInc = st ? safeNum(st.net_kar) : null;
        const eq = st ? safeNum(st.ozkaynaklar) : null;
        const assets = st ? safeNum(st.toplam_varliklar) : null;
        const rev = st ? safeNum(st.net_satislar) : null;
        return {
            ticker: ticker,
            name: (comp && comp.name) || meta.name || ticker,
            sector: (comp && comp.sector) || meta.sector || 'BIST',
            latestPeriod: (st && st.period) || '—',
            price: safeNum((comp && comp.price) || meta.price),
            priceDate: '',
            return30dPct: null,
            netIncomeRaw: netInc,
            netIncomeFormatted: formatCurrencyShortTR(netInc),
            equityRaw: eq,
            equityFormatted: formatCurrencyShortTR(eq),
            totalAssetsRaw: assets,
            totalAssetsFormatted: formatCurrencyShortTR(assets),
            roePct: netInc !== null && eq !== null && eq > 0 ? (netInc / eq) * 100 : null,
            netMarginPct: netInc !== null && rev !== null && rev > 0 ? (netInc / rev) * 100 : null,
            peVal: null,
            pbVal: null,
            pfScore: null,
            pfMax: null,
            pfPct: null,
            altmanZ: null,
            altmanZoneTr: '',
            annVolPct: null,
            betaVal: null,
            var99Pct: null,
            cvar99Pct: null,
            avgYoyGrowth: null
        };
    }

    // -------------------------------------------------------------------------
    // Bootstrap & DOM Observers
    // -------------------------------------------------------------------------
    function bindTriggersAndObservers() {
        // Overview favorite star button
        const ovStarBtn = document.getElementById('qfOverviewWatchStarBtn');
        if (ovStarBtn && ovStarBtn.dataset.qfBound !== '1') {
            ovStarBtn.dataset.qfBound = '1';
            ovStarBtn.addEventListener('click', () => {
                toggleWatchlist(getActiveTicker(), false);
            });
        }

        // Compare trigger buttons (Toolbar, Sidebar, Overview quick button)
        ['qfOpenCompareBtn', 'qfOpenCompareSidebarBtn', 'qfOverviewCompareBtn'].forEach((id) => {
            const btn = document.getElementById(id);
            if (btn && btn.dataset.qfBound !== '1') {
                btn.dataset.qfBound = '1';
                btn.addEventListener('click', () => {
                    document.body.classList.remove('qf-sidebar-mobile-open');
                    openCompareModal();
                });
            }
        });

        // Sync active ticker changes on index.html
        const companySel = document.getElementById('companySelector');
        if (companySel) {
            companySel.addEventListener('change', () => {
                window.setTimeout(syncAllWatchlistViews, 20);
            });
        }
        const statusBadge = document.getElementById('uploadStatusBadge');
        if (statusBadge) {
            const obs = new MutationObserver(() => syncAllWatchlistViews());
            obs.observe(statusBadge, { childList: true, characterData: true, subtree: true });
        }
        const ovTitle = document.getElementById('overviewCompanyTitle');
        if (ovTitle) {
            const obs = new MutationObserver(() => syncOverviewStarButton());
            obs.observe(ovTitle, { childList: true, characterData: true, subtree: true });
        }

        // Observe Piyasalar BIST-100 table body for re-renders (search, sort, filter, live sync)
        const marketTbody = document.getElementById('bistComparisonBody');
        if (marketTbody) {
            decoratePiyasalarTableStars();
            const marketObs = new MutationObserver(() => {
                decoratePiyasalarTableStars();
            });
            marketObs.observe(marketTbody, { childList: true });
        }

        // Sync cross-tab localStorage watchlist edits
        window.addEventListener('storage', (e) => {
            if (e.key === STORAGE_KEY) {
                loadWatchlistFromStorage();
                syncAllWatchlistViews();
            }
        });

        // Re-theme Chart.js radar when Dark / Light / Sepia switches
        if (document.body) {
            const themeObs = new MutationObserver(() => {
                const modal = document.getElementById('qfCompareModal');
                if (modal && modal.classList.contains('is-open') && lastCompareResult) {
                    renderRadarChart(
                        lastCompareResult.snapA,
                        lastCompareResult.snapB,
                        lastCompareResult.profA,
                        lastCompareResult.profB
                    );
                }
            });
            themeObs.observe(document.body, { attributes: true, attributeFilter: ['data-theme'] });
        }

        // ESC closes compare modal
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                const modal = document.getElementById('qfCompareModal');
                if (modal && modal.classList.contains('is-open')) {
                    closeCompareModal();
                }
            }
        });

        // Optional URL trigger: ?compare=THYAO,GARAN
        try {
            const params = new URLSearchParams(window.location.search || '');
            const cmpParam = params.get('compare');
            if (cmpParam) {
                const parts = cmpParam.split(',').map(cleanTicker).filter(Boolean);
                if (parts.length >= 2) {
                    window.setTimeout(() => openCompareModal(parts[0], parts[1]), 180);
                } else if (parts.length === 1) {
                    window.setTimeout(() => openCompareModal(parts[0]), 180);
                }
            }
        } catch (_err) {}
    }

    // Public API (for ⌘K Command Palette & external hooks)
    window.QuantWatchlistCompare = {
        STORAGE_KEY: STORAGE_KEY,
        getWatchlist: () => watchlist.slice(),
        isWatched: isWatched,
        addToWatchlist: addToWatchlist,
        removeFromWatchlist: removeFromWatchlist,
        toggleWatchlist: toggleWatchlist,
        openCompareModal: openCompareModal,
        closeCompareModal: closeCompareModal,
        openTickerInOverview: openTickerInOverview,
        extractStockSnapshot: extractStockSnapshot,
        buildComparisonRows: buildComparisonRows,
        computeNormalizedProfile: computeNormalizedProfile
    };

    function boot() {
        loadWatchlistFromStorage();
        seedUniverseFromLocal();
        syncAllWatchlistViews();
        bindTriggersAndObservers();
        hydrateUniverseFromApi();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
})();
