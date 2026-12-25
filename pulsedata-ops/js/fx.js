/* ==========================================================================
   QuantFlux Visual Experience Engine (js/fx.js)
   1. 60 FPS Interactive HTML5 Canvas Constellation & Click Data Ripple
   2. Global Cursor Spotlight & Per-Card Dynamic Edge/Surface Glow
   3. Top Sticky Interactive Live BIST Ticker Tape
   Standalone file:// safe | Dark / Light / Sepia aware | Zero dependencies
   ========================================================================== */

(function () {
    'use strict';

    if (window.__quantfluxFxInitialized) return;
    window.__quantfluxFxInitialized = true;

    const REDUCED_MOTION_MQ = window.matchMedia
        ? window.matchMedia('(prefers-reduced-motion: reduce)')
        : { matches: false };

    const FX_STORAGE_KEY = 'quantflux_fx_enabled';
    let fxEnabled = true;
    try {
        const storedFx = localStorage.getItem(FX_STORAGE_KEY);
        if (storedFx === '0') fxEnabled = false;
    } catch (e) {}

    function isReducedMotion() {
        return Boolean(REDUCED_MOTION_MQ && REDUCED_MOTION_MQ.matches);
    }

    function isFxEnabled() {
        return fxEnabled;
    }

    function setFxEnabled(nextState, silent) {
        fxEnabled = Boolean(nextState);
        if (document.body) {
            document.body.classList.toggle('qf-fx-off', !fxEnabled);
        }
        try {
            localStorage.setItem(FX_STORAGE_KEY, fxEnabled ? '1' : '0');
        } catch (e) {}
        window.dispatchEvent(new CustomEvent('qf:fx-toggle', { detail: { enabled: fxEnabled } }));
        if (!silent && typeof window.showToast === 'function') {
            window.showToast(
                fxEnabled ? 'Görsel efekt katmanı (FX) aktifleştirildi.' : 'Görsel efektler (FX) performans moduna alındı.',
                'info'
            );
        }
    }
    window.setQuantFluxFxEnabled = setFxEnabled;

    function getCurrentTheme() {
        const attr = document.body && document.body.getAttribute('data-theme');
        if (attr === 'light' || attr === 'sepia' || attr === 'dark') return attr;
        return 'dark';
    }

    // Theme-tuned canvas palettes (calibrated for quiet institutional FinTech texture)
    const THEME_PALETTES = {
        dark: {
            nodes: ['6, 182, 212', '148, 163, 184', '56, 189, 248'],
            nodeAlpha: 0.2,
            nodeGlowAlpha: 0,
            linkColor: '6, 182, 212',
            linkAlpha: 0.05,
            cursorLinkColor: '34, 211, 238',
            cursorLinkAlpha: 0.14,
            cursorNodeColor: '34, 211, 238',
            ripplePrimary: '34, 211, 238',
            rippleSecondary: '148, 163, 184',
            rippleAlpha: 0.16
        },
        light: {
            nodes: ['8, 145, 178', '100, 116, 139', '14, 116, 144'],
            nodeAlpha: 0.16,
            nodeGlowAlpha: 0,
            linkColor: '14, 116, 144',
            linkAlpha: 0.045,
            cursorLinkColor: '8, 145, 178',
            cursorLinkAlpha: 0.12,
            cursorNodeColor: '8, 145, 178',
            ripplePrimary: '8, 145, 178',
            rippleSecondary: '100, 116, 139',
            rippleAlpha: 0.14
        },
        sepia: {
            nodes: ['15, 118, 110', '146, 114, 72', '15, 95, 115'],
            nodeAlpha: 0.18,
            nodeGlowAlpha: 0,
            linkColor: '120, 88, 48',
            linkAlpha: 0.05,
            cursorLinkColor: '15, 118, 110',
            cursorLinkAlpha: 0.12,
            cursorNodeColor: '15, 118, 110',
            ripplePrimary: '15, 118, 110',
            rippleSecondary: '146, 114, 72',
            rippleAlpha: 0.14
        }
    };

    // Shared pointer state
    const pointer = {
        x: -9999,
        y: -9999,
        smoothX: -9999,
        smoothY: -9999,
        active: false,
        dirty: false
    };

    // =========================================================================
    // 1. INTERACTIVE HTML5 CANVAS DATA NETWORK + GLOBAL CURSOR SPOTLIGHT
    // =========================================================================
    function initCanvasAndSpotlight() {
        let canvas = document.getElementById('quantflux-fx-canvas');
        if (!canvas) {
            canvas = document.createElement('canvas');
            canvas.id = 'quantflux-fx-canvas';
            canvas.setAttribute('aria-hidden', 'true');
            document.body.insertBefore(canvas, document.body.firstChild);
        }

        let spotlight = document.getElementById('quantflux-cursor-spotlight');
        if (!spotlight) {
            spotlight = document.createElement('div');
            spotlight.id = 'quantflux-cursor-spotlight';
            spotlight.setAttribute('aria-hidden', 'true');
            canvas.insertAdjacentElement('afterend', spotlight);
        }

        const ctx = canvas.getContext('2d');
        if (!ctx) return;

        let width = 0;
        let height = 0;
        let dpr = 1;
        let particles = [];
        const ripples = [];
        let palette = THEME_PALETTES[getCurrentTheme()] || THEME_PALETTES.dark;
        let rafId = null;
        let lastTime = performance.now();

        const NODE_LINK_DIST = 128;
        const NODE_LINK_DIST_SQ = NODE_LINK_DIST * NODE_LINK_DIST;
        const MOUSE_LINK_RADIUS = 145;
        const MOUSE_LINK_RADIUS_SQ = MOUSE_LINK_RADIUS * MOUSE_LINK_RADIUS;

        function computeParticleCount(w, h) {
            const areaCount = Math.floor((w * h) / 34000);
            return Math.max(18, Math.min(42, areaCount));
        }

        function createParticle(w, h) {
            const speed = 0.16 + Math.random() * 0.26;
            const angle = Math.random() * Math.PI * 2;
            const colorIdx = Math.random() < 0.62 ? 0 : (Math.random() < 0.55 ? 1 : 2);
            return {
                x: Math.random() * w,
                y: Math.random() * h,
                vx: Math.cos(angle) * speed,
                vy: Math.sin(angle) * speed,
                radius: 1.15 + Math.random() * 1.25,
                phase: Math.random() * Math.PI * 2,
                pulseSpeed: 0.008 + Math.random() * 0.014,
                colorIdx: colorIdx,
                energy: 0
            };
        }

        function resizeCanvas() {
            width = window.innerWidth || document.documentElement.clientWidth || 1280;
            height = window.innerHeight || document.documentElement.clientHeight || 800;
            dpr = Math.min(window.devicePixelRatio || 1, 2);

            canvas.width = Math.floor(width * dpr);
            canvas.height = Math.floor(height * dpr);
            canvas.style.width = width + 'px';
            canvas.style.height = height + 'px';
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

            const targetCount = computeParticleCount(width, height);
            if (particles.length === 0) {
                for (let i = 0; i < targetCount; i++) {
                    particles.push(createParticle(width, height));
                }
            } else if (particles.length < targetCount) {
                const diff = targetCount - particles.length;
                for (let i = 0; i < diff; i++) {
                    particles.push(createParticle(width, height));
                }
            } else if (particles.length > targetCount) {
                particles.length = targetCount;
            }

            // Clamp out-of-bounds particles smoothly
            for (let i = 0; i < particles.length; i++) {
                if (particles[i].x > width + 20) particles[i].x = Math.random() * width;
                if (particles[i].y > height + 20) particles[i].y = Math.random() * height;
            }

            if (isReducedMotion()) {
                drawFrame(0, true);
            }
        }

        function spawnRipple(x, y) {
            if (isReducedMotion()) return;
            ripples.push({
                x: x,
                y: y,
                radius: 6,
                maxRadius: 195,
                alpha: 1,
                speed: 3.1
            });
            if (ripples.length > 6) {
                ripples.shift();
            }
        }

        function updateSpotlight() {
            if (!pointer.active) return;
            if (pointer.smoothX < -500) {
                pointer.smoothX = pointer.x;
                pointer.smoothY = pointer.y;
            } else {
                pointer.smoothX += (pointer.x - pointer.smoothX) * 0.18;
                pointer.smoothY += (pointer.y - pointer.smoothY) * 0.18;
            }
            document.documentElement.style.setProperty('--qf-cursor-x', pointer.smoothX.toFixed(1) + 'px');
            document.documentElement.style.setProperty('--qf-cursor-y', pointer.smoothY.toFixed(1) + 'px');
        }

        function drawFrame(dtScale, staticOnly) {
            ctx.clearRect(0, 0, width, height);

            const pCount = particles.length;
            const mx = pointer.active ? pointer.x : -9999;
            const my = pointer.active ? pointer.y : -9999;

            // 1. Update particles
            if (!staticOnly) {
                for (let i = 0; i < pCount; i++) {
                    const p = particles[i];
                    p.phase += p.pulseSpeed * dtScale;
                    p.x += (p.vx + Math.sin(p.phase) * 0.04) * dtScale;
                    p.y += (p.vy + Math.cos(p.phase * 0.85) * 0.04) * dtScale;

                    // Soft edge wrap
                    if (p.x < -22) p.x = width + 20;
                    else if (p.x > width + 22) p.x = -20;
                    if (p.y < -22) p.y = height + 20;
                    else if (p.y > height + 22) p.y = -20;

                    if (p.energy > 0) {
                        p.energy = Math.max(0, p.energy - 0.025 * dtScale);
                    }

                    // Gentle cursor proximity attraction
                    if (pointer.active) {
                        const dx = mx - p.x;
                        const dy = my - p.y;
                        const distSq = dx * dx + dy * dy;
                        if (distSq > 900 && distSq < MOUSE_LINK_RADIUS_SQ) {
                            const pull = 0.0012 * dtScale;
                            p.x += dx * pull;
                            p.y += dy * pull;
                        }
                    }
                }
            }

            // 2. Update & draw click ripples (and energize particles along wavefront)
            for (let r = ripples.length - 1; r >= 0; r--) {
                const rip = ripples[r];
                rip.radius += rip.speed * dtScale;
                const progress = rip.radius / rip.maxRadius;
                rip.alpha = Math.max(0, 1 - progress);

                if (progress >= 1) {
                    ripples.splice(r, 1);
                    continue;
                }

                // Energize particles near the expanding ring
                const band = 18;
                for (let i = 0; i < pCount; i++) {
                    const p = particles[i];
                    const d = Math.hypot(p.x - rip.x, p.y - rip.y);
                    if (Math.abs(d - rip.radius) < band) {
                        p.energy = Math.min(1, p.energy + 0.32 * rip.alpha);
                    }
                }

                // Primary data wave ring
                const easedAlpha = rip.alpha * rip.alpha * palette.rippleAlpha;
                ctx.beginPath();
                ctx.arc(rip.x, rip.y, rip.radius, 0, Math.PI * 2);
                ctx.strokeStyle = `rgba(${palette.ripplePrimary}, ${easedAlpha.toFixed(3)})`;
                ctx.lineWidth = 1.2;
                ctx.stroke();

                // Secondary trailing echo ring
                if (rip.radius > 22) {
                    ctx.beginPath();
                    ctx.arc(rip.x, rip.y, rip.radius * 0.72, 0, Math.PI * 2);
                    ctx.strokeStyle = `rgba(${palette.rippleSecondary}, ${(easedAlpha * 0.45).toFixed(3)})`;
                    ctx.lineWidth = 0.75;
                    ctx.stroke();
                }
            }

            // 3. Draw node-to-node constellation links
            ctx.lineWidth = 0.75;
            for (let i = 0; i < pCount; i++) {
                const a = particles[i];
                for (let j = i + 1; j < pCount; j++) {
                    const b = particles[j];
                    const dx = a.x - b.x;
                    const dy = a.y - b.y;
                    const distSq = dx * dx + dy * dy;
                    if (distSq < NODE_LINK_DIST_SQ) {
                        const factor = 1 - Math.sqrt(distSq) / NODE_LINK_DIST;
                        const energyBoost = (a.energy + b.energy) * 0.1;
                        const alpha = factor * factor * palette.linkAlpha + energyBoost * factor;
                        ctx.beginPath();
                        ctx.moveTo(a.x, a.y);
                        ctx.lineTo(b.x, b.y);
                        ctx.strokeStyle = `rgba(${palette.linkColor}, ${Math.min(0.45, alpha).toFixed(3)})`;
                        ctx.stroke();
                    }
                }
            }

            // 4. Draw mouse-to-node luminous connections (~145px radius)
            if (pointer.active && !staticOnly) {
                for (let i = 0; i < pCount; i++) {
                    const p = particles[i];
                    const dx = p.x - mx;
                    const dy = p.y - my;
                    const distSq = dx * dx + dy * dy;
                    if (distSq < MOUSE_LINK_RADIUS_SQ) {
                        const dist = Math.sqrt(distSq);
                        const ratio = 1 - dist / MOUSE_LINK_RADIUS;
                        const alpha = Math.pow(ratio, 1.45) * palette.cursorLinkAlpha;

                        ctx.beginPath();
                        ctx.moveTo(p.x, p.y);
                        ctx.lineTo(mx, my);
                        ctx.strokeStyle = `rgba(${palette.cursorLinkColor}, ${alpha.toFixed(3)})`;
                        ctx.lineWidth = 0.7 + ratio * 0.65;
                        ctx.stroke();

                        // Subtle accent halo on connected node
                        ctx.beginPath();
                        ctx.arc(p.x, p.y, p.radius + 2.4 * ratio, 0, Math.PI * 2);
                        ctx.fillStyle = `rgba(${palette.cursorNodeColor}, ${(alpha * 0.45).toFixed(3)})`;
                        ctx.fill();
                    }
                }
            }

            // 5. Draw particle nodes
            for (let i = 0; i < pCount; i++) {
                const p = particles[i];
                const pulse = 0.76 + 0.24 * Math.sin(p.phase);
                const rgb = palette.nodes[p.colorIdx] || palette.nodes[0];
                const alpha = Math.min(0.92, palette.nodeAlpha * pulse + p.energy * 0.35);
                const r = p.radius + p.energy * 1.1;

                if (palette.nodeGlowAlpha > 0) {
                    ctx.beginPath();
                    ctx.arc(p.x, p.y, r * 2.5, 0, Math.PI * 2);
                    ctx.fillStyle = `rgba(${rgb}, ${(palette.nodeGlowAlpha * pulse + p.energy * 0.12).toFixed(3)})`;
                    ctx.fill();
                }

                ctx.beginPath();
                ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
                ctx.fillStyle = `rgba(${rgb}, ${alpha.toFixed(3)})`;
                ctx.fill();
            }
        }

        function tick(now) {
            const elapsed = Math.min(40, Math.max(4, now - lastTime));
            lastTime = now;
            const dtScale = elapsed / 16.6667;

            updateSpotlight();
            drawFrame(dtScale, false);

            if (!document.hidden && !isReducedMotion()) {
                rafId = window.requestAnimationFrame(tick);
            } else {
                rafId = null;
            }
        }

        function startLoop() {
            if (rafId !== null || document.hidden || !isFxEnabled()) return;
            if (isReducedMotion()) {
                drawFrame(0, true);
                return;
            }
            lastTime = performance.now();
            rafId = window.requestAnimationFrame(tick);
        }

        function stopLoop() {
            if (rafId !== null) {
                window.cancelAnimationFrame(rafId);
                rafId = null;
            }
        }

        window.addEventListener('qf:fx-toggle', (e) => {
            if (e.detail && e.detail.enabled) {
                startLoop();
            } else {
                stopLoop();
            }
        });

        // Theme observer so Dark / Light / Sepia switches update canvas instantly
        const themeObserver = new MutationObserver(() => {
            palette = THEME_PALETTES[getCurrentTheme()] || THEME_PALETTES.dark;
            if (isReducedMotion()) {
                drawFrame(0, true);
            }
        });
        themeObserver.observe(document.body, {
            attributes: true,
            attributeFilter: ['data-theme']
        });

        // Pointer listeners
        window.addEventListener('pointermove', (e) => {
            pointer.x = e.clientX;
            pointer.y = e.clientY;
            if (!pointer.active) {
                pointer.active = true;
                spotlight.classList.add('is-visible');
            }
            pointer.dirty = true;
        }, { passive: true });

        document.addEventListener('mouseleave', () => {
            pointer.active = false;
            spotlight.classList.remove('is-visible');
        });

        window.addEventListener('blur', () => {
            pointer.active = false;
            spotlight.classList.remove('is-visible');
        });

        window.addEventListener('pointerdown', (e) => {
            if (e.button !== 0 && e.pointerType === 'mouse') return;
            spawnRipple(e.clientX, e.clientY);
        }, { passive: true });

        let resizeTimer = null;
        window.addEventListener('resize', () => {
            clearTimeout(resizeTimer);
            resizeTimer = setTimeout(resizeCanvas, 120);
        }, { passive: true });

        document.addEventListener('visibilitychange', () => {
            if (document.hidden) stopLoop();
            else startLoop();
        });

        if (REDUCED_MOTION_MQ && typeof REDUCED_MOTION_MQ.addEventListener === 'function') {
            REDUCED_MOTION_MQ.addEventListener('change', () => {
                if (isReducedMotion()) {
                    stopLoop();
                    drawFrame(0, true);
                } else {
                    startLoop();
                }
            });
        }

        resizeCanvas();
        startLoop();
    }

    // =========================================================================
    // 2. CARD EDGE & SURFACE SPOTLIGHT TRACKER (--mouse-x, --mouse-y)
    // =========================================================================
    function initCardSpotlights() {
        const CARD_SELECTOR = [
            '.kpi-card',
            '.chart-card',
            '.table-card',
            '.simulation-strip',
            '.portal-hero',
            '.audio-card',
            '.gallery-figure',
            '.iframe-wrapper',
            '.score-panel',
            '.scorecard-item',
            '.cluster-card',
            '.qf-flip-face',
            '#sec-gallery',
            '#sec-form'
        ].join(', ');

        // Exclude widgets that already own ::before / ::after pseudo-elements or flip wrappers
        const EXCLUDE_SELECTOR = '.scenario-card, .source-card, .scorecard-widget, .clustering-card, .qf-flip-card';

        function tagCards(root) {
            const list = (root || document).querySelectorAll(CARD_SELECTOR);
            for (let i = 0; i < list.length; i++) {
                const el = list[i];
                if (!el.matches(EXCLUDE_SELECTOR) && !el.classList.contains('qf-spotlight-card')) {
                    el.classList.add('qf-spotlight-card');
                }
            }
        }

        tagCards(document);

        // Observe dynamic DOM additions (e.g., modals, cluster cards)
        const domObserver = new MutationObserver((mutations) => {
            let needsTag = false;
            for (let i = 0; i < mutations.length; i++) {
                if (mutations[i].addedNodes && mutations[i].addedNodes.length > 0) {
                    needsTag = true;
                    break;
                }
            }
            if (needsTag) tagCards(document);
        });
        domObserver.observe(document.body, { childList: true, subtree: true });

        let cardRafPending = false;
        let lastClientX = -9999;
        let lastClientY = -9999;
        const PROXIMITY_PAD = 110;

        function updateCardGlows() {
            cardRafPending = false;
            const cards = document.getElementsByClassName('qf-spotlight-card');
            for (let i = 0; i < cards.length; i++) {
                const card = cards[i];
                // Skip cards inside inactive views (display: none)
                if (card.offsetParent === null) continue;

                const rect = card.getBoundingClientRect();
                const near =
                    lastClientX >= rect.left - PROXIMITY_PAD &&
                    lastClientX <= rect.right + PROXIMITY_PAD &&
                    lastClientY >= rect.top - PROXIMITY_PAD &&
                    lastClientY <= rect.bottom + PROXIMITY_PAD;

                if (near) {
                    const relX = lastClientX - rect.left;
                    const relY = lastClientY - rect.top;
                    card.style.setProperty('--mouse-x', relX.toFixed(1) + 'px');
                    card.style.setProperty('--mouse-y', relY.toFixed(1) + 'px');
                    if (!card.classList.contains('qf-near-cursor')) {
                        card.classList.add('qf-near-cursor');
                    }
                } else if (card.classList.contains('qf-near-cursor')) {
                    card.classList.remove('qf-near-cursor');
                }
            }
        }

        window.addEventListener('pointermove', (e) => {
            lastClientX = e.clientX;
            lastClientY = e.clientY;
            if (!cardRafPending) {
                cardRafPending = true;
                window.requestAnimationFrame(updateCardGlows);
            }
        }, { passive: true });

        document.addEventListener('mouseleave', () => {
            const nearCards = document.querySelectorAll('.qf-spotlight-card.qf-near-cursor');
            nearCards.forEach((c) => c.classList.remove('qf-near-cursor'));
        });
    }

    // =========================================================================
    // 2B. SHARED BIST-100 FEED CACHE (GET /api/bist100 + Offline Fallback)
    // =========================================================================
    function fxEscapeHtml(val) {
        if (val === null || val === undefined) return '';
        return String(val)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function normalizeTr(str) {
        return String(str || '')
            .replace(/İ/g, 'i')
            .replace(/I/g, 'i')
            .toLowerCase()
            .replace(/\u0307/g, '')
            .replace(/ı/g, 'i')
            .replace(/ğ/g, 'g')
            .replace(/ü/g, 'u')
            .replace(/ş/g, 's')
            .replace(/ö/g, 'o')
            .replace(/ç/g, 'c');
    }

    function formatTryPrice(priceVal, decimals) {
        const num = Number(priceVal);
        if (!Number.isFinite(num) || num <= 0) return '--';
        const d = typeof decimals === 'number' ? decimals : 2;
        return '₺' + num.toLocaleString('tr-TR', {
            minimumFractionDigits: d,
            maximumFractionDigits: d
        });
    }

    const FX_CORE_READY_SET = new Set(['THYAO', 'PGSUS', 'KCHOL', 'AGHOL', 'BERA']);
    let sharedBist100List = [];
    let sharedBist100FromApi = false;
    let sharedBist100Promise = null;
    const sharedBist100Listeners = [];

    function normalizeBist100Record(raw, isFallback) {
        const ticker = String(raw && raw.ticker || '').trim().toUpperCase();
        const px = raw && raw.price !== undefined && raw.price !== null
            ? Number(raw.price)
            : Number(raw && raw.fallback_price);
        const chg = raw && raw.daily_change_pct !== undefined && raw.daily_change_pct !== null
            ? Number(raw.daily_change_pct)
            : null;
        return {
            ticker: ticker,
            name: String((raw && raw.name) || ticker),
            sector: String((raw && raw.sector) || 'BIST'),
            bist30: Boolean(raw && raw.bist30),
            price: Number.isFinite(px) && px > 0 ? px : 0,
            daily_change_pct: chg !== null && Number.isFinite(chg) ? chg : null,
            has_full_data: isFallback ? FX_CORE_READY_SET.has(ticker) : Boolean(raw && raw.has_full_data),
            quote_source: (raw && raw.quote_source) || 'REFERANS'
        };
    }

    function seedSharedBist100FromLocal() {
        if (sharedBist100List.length > 0) return sharedBist100List;
        const localSrc = typeof window.getBist100Universe === 'function'
            ? window.getBist100Universe()
            : (Array.isArray(window.QUANTFLUX_BIST100) ? window.QUANTFLUX_BIST100 : []);
        if (localSrc.length > 0) {
            sharedBist100List = localSrc.map((item) => normalizeBist100Record(item, true));
        }
        return sharedBist100List;
    }

    function loadSharedBist100Feed() {
        seedSharedBist100FromLocal();
        if (sharedBist100Promise) return sharedBist100Promise;

        if (window.location.protocol === 'file:') {
            sharedBist100Promise = Promise.resolve(sharedBist100List);
            return sharedBist100Promise;
        }

        const apiBase = typeof window.getApiBase === 'function' ? window.getApiBase() : '';
        sharedBist100Promise = fetch(`${apiBase}/api/bist100`, { headers: { Accept: 'application/json' } })
            .then((res) => (res.ok ? res.json() : null))
            .then((payload) => {
                if (payload && Array.isArray(payload.companies) && payload.companies.length > 0) {
                    sharedBist100List = payload.companies.map((item) => normalizeBist100Record(item, false));
                    sharedBist100FromApi = true;
                    sharedBist100Listeners.forEach((cb) => {
                        try { cb(sharedBist100List, true); } catch (_e) {}
                    });
                }
                return sharedBist100List;
            })
            .catch(() => sharedBist100List);

        return sharedBist100Promise;
    }

    function onSharedBist100Ready(callback) {
        if (typeof callback !== 'function') return;
        sharedBist100Listeners.push(callback);
        if (sharedBist100FromApi && sharedBist100List.length > 0) {
            try { callback(sharedBist100List, true); } catch (_e) {}
        }
    }

    // =========================================================================
    // 3. TOP INTERACTIVE LIVE BIST-30 TICKER TAPE (#quantflux-ticker-tape)
    // =========================================================================
    function initBistTickerTape() {
        const mainContent = document.querySelector('.main-content');
        if (!mainContent || document.getElementById('quantflux-ticker-tape')) return;

        const MACRO_INDICES = [
            { sym: 'XU100', name: 'BIST 100 Endeksi', price: 10482.40, change: 1.42, isIndex: true, decimals: 2, prefix: '', hasFullData: false, spark: [10310, 10345, 10390, 10410, 10442, 10465, 10482] },
            { sym: 'XU030', name: 'BIST 30 Endeksi', price: 11615.85, change: 1.68, isIndex: true, decimals: 2, prefix: '', hasFullData: false, spark: [11420, 11460, 11505, 11530, 11560, 11590, 11616] },
            { sym: 'USD/TRY', name: 'Dolar / Türk Lirası', price: 34.8520, change: 0.18, isIndex: true, decimals: 4, prefix: '', hasFullData: false, spark: [34.78, 34.79, 34.81, 34.82, 34.83, 34.84, 34.85] }
        ];

        const FALLBACK_FLAGSHIPS = [
            { ticker: 'THYAO', name: 'Türk Hava Yolları A.O.', sector: 'Havacılık', bist30: true, price: 309.75, daily_change_pct: 1.45, has_full_data: true },
            { ticker: 'PGSUS', name: 'Pegasus Hava Taşımacılığı A.Ş.', sector: 'Havacılık', bist30: true, price: 248.50, daily_change_pct: 1.12, has_full_data: true },
            { ticker: 'KCHOL', name: 'Koç Holding A.Ş.', sector: 'Holding', bist30: true, price: 228.00, daily_change_pct: 0.88, has_full_data: true },
            { ticker: 'AGHOL', name: 'AG Anadolu Grubu Holding A.Ş.', sector: 'Holding', bist30: true, price: 342.25, daily_change_pct: -0.42, has_full_data: true },
            { ticker: 'ASELS', name: 'Aselsan Elektronik Sanayi ve Ticaret A.Ş.', sector: 'Savunma / Teknoloji', bist30: true, price: 74.50, daily_change_pct: 2.10, has_full_data: false },
            { ticker: 'TUPRS', name: 'Tüpraş - Türkiye Petrol Rafinerileri A.Ş.', sector: 'Petrol / Kimya', bist30: true, price: 172.50, daily_change_pct: 0.95, has_full_data: false },
            { ticker: 'BIMAS', name: 'BİM Birleşik Mağazalar A.Ş.', sector: 'Perakende', bist30: true, price: 485.00, daily_change_pct: 0.64, has_full_data: false },
            { ticker: 'EREGL', name: 'Ereğli Demir ve Çelik Fabrikaları T.A.Ş.', sector: 'Demir Çelik', bist30: true, price: 52.80, daily_change_pct: -0.35, has_full_data: false },
            { ticker: 'GARAN', name: 'Türkiye Garanti Bankası A.Ş.', sector: 'Bankacılık', bist30: true, price: 124.80, daily_change_pct: 1.75, has_full_data: false },
            { ticker: 'AKBNK', name: 'Akbank T.A.Ş.', sector: 'Bankacılık', bist30: true, price: 62.40, daily_change_pct: -0.28, has_full_data: false }
        ];

        function buildSparkFromPriceAndChange(price, change) {
            const px = Number(price) > 0 ? Number(price) : 100;
            const chg = Number.isFinite(change) ? change : 0;
            const start = px / (1 + chg / 100);
            const pts = [];
            for (let i = 0; i < 7; i += 1) {
                const t = i / 6;
                const wobble = Math.sin((i + 1) * 1.3) * 0.0018 * px;
                pts.push(i === 6 ? px : Math.max(0.01, start + (px - start) * t + wobble));
            }
            return pts;
        }

        function buildTickerItems(bist100Source) {
            const list = Array.isArray(bist100Source) && bist100Source.length > 0
                ? bist100Source
                : FALLBACK_FLAGSHIPS;
            const bist30Only = list.filter((u) => u && u.bist30);
            const equitySource = bist30Only.length > 0 ? bist30Only : list.slice(0, 30);

            const items = MACRO_INDICES.map((m) => Object.assign({}, m, { spark: m.spark.slice() }));
            equitySource.forEach((u) => {
                let px = Number(u.price || u.fallback_price || 0);
                if (window.QuantData && window.QuantData.companies && window.QuantData.companies[u.ticker]) {
                    const qc = window.QuantData.companies[u.ticker];
                    if (qc && typeof qc.price === 'number' && qc.price > 0 && u.quote_source !== 'CANLI BIST') {
                        px = qc.price;
                    }
                }
                const chg = (u.daily_change_pct !== undefined && u.daily_change_pct !== null && Number.isFinite(Number(u.daily_change_pct)))
                    ? Number(u.daily_change_pct)
                    : null;
                items.push({
                    sym: u.ticker,
                    name: u.name,
                    sector: u.sector || 'BIST 30',
                    price: px > 0 ? px : 1.0,
                    change: chg,
                    isIndex: false,
                    decimals: 2,
                    prefix: '₺',
                    hasFullData: Boolean(u.has_full_data),
                    spark: buildSparkFromPriceAndChange(px, chg !== null ? chg : 0)
                });
            });
            return items;
        }

        let tickers = buildTickerItems(seedSharedBist100FromLocal());

        function formatPrice(item) {
            const formatted = item.price.toLocaleString('tr-TR', {
                minimumFractionDigits: item.decimals,
                maximumFractionDigits: item.decimals
            });
            return item.prefix + formatted;
        }

        function formatChange(chg) {
            if (chg === null || chg === undefined || !Number.isFinite(Number(chg))) {
                return '• 0.00%';
            }
            const num = Number(chg);
            if (num > 0) return `▲ +${num.toFixed(2)}%`;
            if (num < 0) return `▼ -${Math.abs(num).toFixed(2)}%`;
            return '• 0.00%';
        }

        function changeClass(chg) {
            if (chg === null || chg === undefined || !Number.isFinite(Number(chg)) || Number(chg) === 0) {
                return 'is-flat';
            }
            return Number(chg) > 0 ? 'is-up' : 'is-down';
        }

        function buildSparklineSvg(points, chg) {
            const min = Math.min.apply(null, points);
            const max = Math.max.apply(null, points);
            const span = max - min || 1;
            const w = 28;
            const h = 12;
            const step = w / Math.max(1, points.length - 1);
            const coords = points.map((val, idx) => {
                const x = (idx * step).toFixed(1);
                const y = (h - 1.5 - ((val - min) / span) * (h - 3)).toFixed(1);
                return `${x},${y}`;
            }).join(' ');
            const isDown = chg !== null && chg !== undefined && Number(chg) < 0;
            const stroke = isDown ? 'var(--qf-ticker-down)' : 'var(--qf-ticker-up)';
            return `<svg class="qf-ticker-spark" viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline fill="none" stroke="${stroke}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" points="${coords}"/></svg>`;
        }

        function createGroupElement(groupIndex) {
            const group = document.createElement('div');
            group.className = 'qf-ticker-group';
            if (groupIndex === 1) {
                group.setAttribute('aria-hidden', 'true');
            }

            tickers.forEach((item) => {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'qf-ticker-item' + (item.isIndex ? ' is-index' : '');
                btn.dataset.symbol = item.sym;
                if (groupIndex === 1) btn.tabIndex = -1;
                btn.title = item.isIndex
                    ? `${item.name} — Güncel makro gösterge`
                    : `${item.sym} (${item.name}) — Tıklayarak terminalde analiz edin`;

                btn.innerHTML =
                    `<span class="qf-ticker-sym">${fxEscapeHtml(item.sym)}</span>` +
                    `<span class="qf-ticker-price">${fxEscapeHtml(formatPrice(item))}</span>` +
                    `<span class="qf-ticker-chg ${changeClass(item.change)}">${fxEscapeHtml(formatChange(item.change))}</span>`;

                btn.addEventListener('click', () => handleTickerClick(item));
                group.appendChild(btn);
            });

            return group;
        }

        function notify(msg, type) {
            if (typeof window.showToast === 'function') {
                window.showToast(msg, type || 'info');
            }
        }

        function handleTickerClick(item) {
            const sym = item.sym;
            const summary = `${sym} (${item.name}): ${formatPrice(item)} (${formatChange(item.change)})`;

            if (item.isIndex) {
                notify(`${summary} · BIST Makro Gösterge`, 'info');
                return;
            }

            // Page 1: index.html — If ready in DB switchActiveCompany, else trigger fetchLiveBistTicker
            const companySelector = document.getElementById('companySelector');
            if (companySelector) {
                triggerBistTickerAction(sym, item.name, { has_full_data: item.hasFullData });
                syncActiveTickerHighlight(sym);
                return;
            }

            // Page 2: piyasalar.html — Filter comparison table immediately
            const marketSearch = document.getElementById('marketSearchInput');
            if (marketSearch) {
                const sectorFilter = document.getElementById('marketSectorFilter');
                if (sectorFilter && sectorFilter.value !== 'ALL') {
                    sectorFilter.value = 'ALL';
                    sectorFilter.dispatchEvent(new Event('change', { bubbles: true }));
                }
                marketSearch.value = sym;
                marketSearch.dispatchEvent(new Event('input', { bubbles: true }));
                const tableSec = document.getElementById('sec-comparison');
                if (tableSec) {
                    tableSec.scrollIntoView({ behavior: 'smooth', block: 'start' });
                }
                notify(`Piyasalar tablosu "${sym}" için filtrelendi.`, 'info');
                return;
            }

            // Page 4: iletisim.html — Pre-select company in analysis request form if listed
            const reqCompany = document.getElementById('reqCompany');
            if (reqCompany) {
                const matchOpt = Array.from(reqCompany.options).find((o) =>
                    o.value.toUpperCase().startsWith(sym)
                );
                if (matchOpt) {
                    reqCompany.value = matchOpt.value;
                    const formSec = document.getElementById('sec-form');
                    if (formSec) formSec.scrollIntoView({ behavior: 'smooth', block: 'start' });
                    notify(`Talep formunda ${sym} (${item.name}) seçildi.`, 'success');
                    return;
                }
            }

            // Other portal pages (akademi.html / unlisted on iletisim.html) -> jump directly to terminal
            window.location.href = `index.html?ticker=${encodeURIComponent(sym)}`;
        }

        const TICKER_VISIBLE_KEY = 'quantflux_ticker_visible';
        const TICKER_PAUSED_KEY = 'quantflux_ticker_paused';
        let isTickerVisible = true;
        let isManuallyPaused = false;
        try {
            if (localStorage.getItem(TICKER_VISIBLE_KEY) === '0') isTickerVisible = false;
            if (localStorage.getItem(TICKER_PAUSED_KEY) === '1') isManuallyPaused = true;
        } catch (e) {}

        // Assemble Ticker Tape DOM (Thin, Low-Contrast, Optionally Hideable)
        const tape = document.createElement('div');
        tape.id = 'quantflux-ticker-tape';
        tape.setAttribute('role', 'region');
        tape.setAttribute('aria-label', 'Canlı BIST-30 Piyasa Şeridi');

        const brand = document.createElement('div');
        brand.className = 'qf-ticker-brand';
        brand.innerHTML = '<span class="qf-ticker-live-dot" aria-hidden="true"></span><span>BIST 30</span>';

        const viewport = document.createElement('div');
        viewport.className = 'qf-ticker-viewport';

        const track = document.createElement('div');
        track.className = 'qf-ticker-track';

        function renderTickerTrack() {
            track.innerHTML = '';
            track.appendChild(createGroupElement(0));
            track.appendChild(createGroupElement(1));
            // Keep smooth readable scroll velocity proportional to total ticker count (~3.6s per item)
            const durationSec = Math.max(64, Math.round(tickers.length * 3.6));
            track.style.animationDuration = `${durationSec}s`;
            const sel = document.getElementById('companySelector');
            if (sel) {
                syncActiveTickerHighlight((window.QuantData && window.QuantData.activeTicker) || sel.value);
            }
        }

        viewport.appendChild(track);

        const controls = document.createElement('div');
        controls.className = 'qf-ticker-controls';

        const hideBtn = document.createElement('button');
        hideBtn.type = 'button';
        hideBtn.className = 'qf-ticker-btn qf-ticker-hide-btn';
        hideBtn.title = 'BIST-30 şeridini gizle (Görünüm ayarlarından tekrar açabilirsiniz)';
        hideBtn.setAttribute('aria-label', 'BIST-30 şeridini gizle');
        hideBtn.innerHTML = '&times;';

        function applyTickerVisible(visible, silent) {
            isTickerVisible = Boolean(visible);
            tape.classList.toggle('is-hidden', !isTickerVisible);
            document.body.classList.toggle('qf-ticker-hidden', !isTickerVisible);
            document.body.classList.toggle('qf-has-ticker', isTickerVisible);
            try {
                localStorage.setItem(TICKER_VISIBLE_KEY, isTickerVisible ? '1' : '0');
            } catch (e) {}
            const toggleEl = document.getElementById('qfTickerVisibleToggle');
            if (toggleEl && toggleEl.checked !== isTickerVisible) {
                toggleEl.checked = isTickerVisible;
            }
            if (!silent && typeof window.showToast === 'function') {
                window.showToast(
                    isTickerVisible ? 'BIST-30 piyasa şeridi açıldı.' : 'BIST-30 şeridi gizlendi. Üst ayar menüsünden tekrar açabilirsiniz.',
                    'info'
                );
            }
        }

        function applyTickerPaused(paused) {
            isManuallyPaused = Boolean(paused);
            tape.classList.toggle('is-paused', isManuallyPaused);
            try {
                localStorage.setItem(TICKER_PAUSED_KEY, isManuallyPaused ? '1' : '0');
            } catch (e) {}
            const pauseEl = document.getElementById('qfTickerPauseToggle');
            if (pauseEl && pauseEl.checked !== isManuallyPaused) {
                pauseEl.checked = isManuallyPaused;
            }
        }

        window.setQuantFluxTickerVisible = applyTickerVisible;
        window.setQuantFluxTickerPaused = applyTickerPaused;

        hideBtn.addEventListener('click', () => {
            applyTickerVisible(false, false);
        });

        controls.appendChild(hideBtn);

        tape.appendChild(brand);
        tape.appendChild(viewport);
        tape.appendChild(controls);

        // Insert right above .top-header inside .main-content
        mainContent.insertBefore(tape, mainContent.firstChild);
        applyTickerVisible(isTickerVisible, true);
        applyTickerPaused(isManuallyPaused);

        // Highlight active ticker on index.html
        function syncActiveTickerHighlight(activeSym) {
            const sym = String(activeSym || '').toUpperCase();
            tape.querySelectorAll('.qf-ticker-item').forEach((el) => {
                el.classList.toggle('is-active', Boolean(sym) && el.dataset.symbol === sym);
            });
        }

        renderTickerTrack();

        // Hydrate live BIST-30 prices & daily % changes from GET /api/bist100
        onSharedBist100Ready((liveList) => {
            tickers = buildTickerItems(liveList);
            renderTickerTrack();
        });
        loadSharedBist100Feed();

        const companySelector = document.getElementById('companySelector');
        if (companySelector) {
            syncActiveTickerHighlight(companySelector.value);
            companySelector.addEventListener('change', (e) => {
                syncActiveTickerHighlight(e.target.value);
            });
            const statusBadge = document.getElementById('uploadStatusBadge');
            if (statusBadge) {
                const activeObserver = new MutationObserver(() => {
                    syncActiveTickerHighlight(
                        (window.QuantData && window.QuantData.activeTicker) || companySelector.value
                    );
                });
                activeObserver.observe(statusBadge, { childList: true, characterData: true, subtree: true });
            }
        }

        // Subtle visual micro-tick ONLY in offline/demo mode so live /api/bist100 quotes stay strictly accurate
        const tickInterval = window.setInterval(() => {
            if (document.hidden || isManuallyPaused || isReducedMotion() || sharedBist100FromApi) return;

            const updatesCount = 2;
            for (let k = 0; k < updatesCount; k++) {
                const idx = Math.floor(Math.random() * tickers.length);
                const item = tickers[idx];
                if (!item || !item.price) continue;
                const pctDelta = (Math.random() - 0.485) * (item.isIndex ? 0.08 : 0.22);
                const newPrice = Math.max(0.01, item.price * (1 + pctDelta / 100));
                const wentUp = newPrice >= item.price;

                item.price = newPrice;
                const baseChg = item.change !== null && item.change !== undefined ? item.change : 0;
                item.change = Math.max(-9.95, Math.min(9.95, baseChg + pctDelta));
                item.spark.push(newPrice);
                if (item.spark.length > 7) item.spark.shift();

                const cls = changeClass(item.change);
                const nodes = tape.querySelectorAll(`.qf-ticker-item[data-symbol="${item.sym}"]`);
                nodes.forEach((btn) => {
                    const priceEl = btn.querySelector('.qf-ticker-price');
                    const chgEl = btn.querySelector('.qf-ticker-chg');
                    const sparkEl = btn.querySelector('.qf-ticker-spark');

                    if (priceEl) priceEl.textContent = formatPrice(item);
                    if (chgEl) {
                        chgEl.textContent = formatChange(item.change);
                        chgEl.classList.remove('is-up', 'is-down', 'is-flat');
                        chgEl.classList.add(cls);
                    }
                    if (sparkEl) {
                        sparkEl.outerHTML = buildSparklineSvg(item.spark, item.change);
                    }

                    btn.classList.remove('qf-flash-up', 'qf-flash-down');
                    void btn.offsetWidth;
                    btn.classList.add(wentUp ? 'qf-flash-up' : 'qf-flash-down');
                    window.setTimeout(() => {
                        btn.classList.remove('qf-flash-up', 'qf-flash-down');
                    }, 650);
                });
            }
        }, 4200);

        window.addEventListener('beforeunload', () => {
            window.clearInterval(tickInterval);
        });
    }

    // =========================================================================
    // 4. CLICK-TO-FLIP INTERACTIVE FORMULA & ANALYTICAL MEANING CARDS
    // =========================================================================
    const KPI_FORMULA_MAP = {
        // Overview (Genel Bakış)
        kpiPortfoyValue: {
            formula: 'Net Kâr = Gelirler − (SMM + Faaliyet + Finansman + Vergi)',
            desc: 'Şirketin tüm maliyet, finansman ve vergi giderleri sonrasında hissedarlara bıraktığı net dönem kârlılığını gösterir.'
        },
        varKpiVal: {
            formula: 'Özkaynak = Toplam Aktifler − Toplam Yükümlülükler',
            desc: 'Şirketin tüm borçları düşüldükten sonra ortaklara ait kalan net defter değerini ve sermaye tamponunu ölçer.'
        },
        sharpeKpiVal: {
            formula: 'FAVÖK (EBITDA) = Faaliyet Kârı + Amortisman & İtfa',
            desc: 'Finansman, vergi ve amortisman etkisinden arındırılmış saf operasyonel nakit üretim gücünü ortaya koyar.'
        },
        kpiRowCount: {
            formula: 'Aktif Toplamı = Dönen Varlıklar + Duran Varlıklar',
            desc: 'Şirketin bilanço büyüklüğünü ve ticari faaliyetlerini yürüttüğü toplam ekonomik kaynak hacmini gösterir.'
        },

        // Fundamental (Bilanço & Temel Analiz)
        fundPeVal: {
            formula: 'F/K = Piyasa Değeri / Yıllıklandırılmış Net Kâr',
            desc: 'Yatırımcının şirketin 1 TL yıllık kârı için kaç TL ödediğini ve hissenin kârlılığa göre görece ucuzluğunu ölçer.'
        },
        fundPbVal: {
            formula: 'PD/DD = Piyasa Değeri / Özkaynaklar (Defter Değeri)',
            desc: 'Hissenin piyasa fiyatının net bilanço özkaynağına oranını göstererek primli veya iskontolu fiyatlamayı belirler.'
        },
        fundEvEbitdaVal: {
            formula: 'FD/FAVÖK = (Piyasa Değeri + Net Borç) / Yıllık FAVÖK',
            desc: 'Net borç yapısını da kapsayarak şirketin operasyonel nakit akışına göre toplam değerleme çarpanını verir.'
        },
        fundEpsVal: {
            formula: 'EPS = Yıllıklandırılmış Net Kâr / Toplam Hisse Adedi',
            desc: 'Tek bir pay senedine düşen yıllık net kâr tutarını göstererek hissedar kârlılık performansını standardize eder.'
        },

        // Risk & Portfolio (VaR)
        paramVarKpi: {
            formula: "VaR₉₉ = μ − t₀.₉₉,ν · σ · √Δt  (Student's t)",
            desc: 'Kalın kuyruklu getiri dağılımında 1 işlem gününde %99 güvenle aşılmaması beklenen maksimum kayıp sınırını verir.'
        },
        histVarKpi: {
            formula: 'VaR₉₅ = Quantile₀.₀₅(Tarihsel Günlük Getiriler)',
            desc: 'Parametrik varsayım yapmadan geçmiş gerçekleşen fiyat getirilerinin en kötü %5 kayıp eşiğini ölçer.'
        },
        cvarKpi: {
            formula: 'CVaR₉₉ = E[R | R ≤ VaR₉₉]  (Expected Shortfall)',
            desc: 'VaR sınırının aşıldığı ekstrem kriz günlerinde gerçekleşmesi beklenen ortalama kuyruk kaybını hesaplar.'
        },
        maxDdKpi: {
            formula: 'MDD = min((Fiyat_t − Zirve_t) / Zirve_t)',
            desc: 'İncelenen dönemde görülen bir zirveden sonraki dip noktasına kadar yaşanan en derin kümülatif düşüşü ölçer.'
        },

        // Event Study
        esSurpriseVal: {
            formula: 'Bilanço Sürprizi = Gerçekleşen Net Kâr − Konsensüs Beklenti',
            desc: 'Açıklanan dönem kârının piyasa beklentisinden TL bazında ne ölçüde pozitif veya negatif saptığını gösterir.'
        },
        esSueVal: {
            formula: 'SUE = (Gerçekleşen Kâr − Beklenti) / σ(Tahmin Hataları)',
            desc: 'Kâr sürprizini standart sapma cinsinden normalize ederek sürprizin istatistiksel anlamlılığını ölçer.'
        },
        esDayReactionVal: {
            formula: 'AR₁ = R_hisse,t+1 − (α + β · R_BIST,t+1)',
            desc: 'Bilanço açıklamasını takip eden ilk işlem gününde piyasa hareketinden arındırılmış saf hisse tepkisini gösterir.'
        },
        esCar10Val: {
            formula: 'CAR = Σ AR_t   (t ∈ [-5, +5] Olay Penceresi)',
            desc: 'Olay penceresi boyunca biriken toplam anormal getiriyi ve bilanço sonrası sürüklenme (PEAD) etkisini ölçer.'
        },

        // Multi-Factor Regression
        mfAlphaVal: {
            formula: 'α = R_p − [R_f + Σ (β_i · Faktör_i)]',
            desc: 'Piyasa ve makro risk faktörleri kontrol edildikten sonra hissenin ürettiği yıllık riskten arındırılmış fazla getiridir.'
        },
        mfR2Val: {
            formula: 'R² = 1 − (SS_artık / SS_toplam)',
            desc: 'Çok faktörlü regresyon modelinin hisse getiri varyansının yüzde kaçını açıklayabildiğini gösterir.'
        },
        mfMarketBetaVal: {
            formula: 'β_M = Cov(R_i, R_BIST30) / Var(R_BIST30)',
            desc: 'Hissenin BIST 30 piyasa hareketlerine karşı sistematik risk duyarlılığını ve döngüsellik derecesini ölçer.'
        },
        mfDwVal: {
            formula: 'DW = Σ(e_t − e_{t-1})² / Σ e_t²',
            desc: 'Regresyon artıklarında ardışık otokorelasyon varlığını sınar; 2.0 civarı değerler temiz model artığına işaret eder.'
        },

        // Time Series
        rmseKpi: {
            formula: 'RMSE = √( (1/n) · Σ (y_t − ŷ_t)² )',
            desc: 'Tahmin hatalarının karekök ortalama karesini ölçer; değer küçüldükçe zaman serisi tahmin isabeti artar.'
        },
        aicKpi: {
            formula: 'AIC = 2k − 2·ln(L̂)',
            desc: 'Model karmaşıklığı (parametre sayısı) ile uyum başarısını dengeleyerek en optimal zaman serisi modelini seçer.'
        },
        r2Kpi: {
            formula: 'R² = 1 − Σ(y_t − ŷ_t)² / Σ(y_t − ȳ)²',
            desc: 'Zaman serisi modelinin gözlenen fiyat hareketlerinin ne kadarını açıklayabildiğini gösterir.'
        },
        dfKpi: {
            formula: 'ADF: Δy_t = α + γ·y_{t-1} + Σ δ_i·Δy_{t-i} + ε_t',
            desc: 'Seride birim kök olup olmadığını test ederek durağanlık koşulunun (p < 0.05) sağlanıp sağlanmadığını doğrular.'
        }
    };

    const KPI_LABEL_FALLBACKS = [
        {
            match: 'piotroski',
            formula: 'Piotroski F-Score = 9 İkili Bilanço Kriteri (0–9)',
            desc: 'Kârlılık, kaldıraç/likidite ve operasyonel verimlilikten oluşan 9 finansal sağlık kriterini puanlar; 7–9 güçlü kabul edilir.'
        },
        {
            match: 'f/k',
            formula: 'F/K = Piyasa Değeri / Yıllıklandırılmış Net Kâr',
            desc: 'Yatırımcının şirketin 1 TL yıllık kârı için kaç TL ödemeye razı olduğunu göstererek değerleme seviyesini ölçer.'
        },
        {
            match: 'özkaynak kârlılığı',
            formula: 'ROE = (Net Kâr / Özkaynaklar) × 100',
            desc: 'Şirketin hissedar sermayesini ne kadar verimli kullanarak net kâr ürettiğini yüzde cinsinden gösterir.'
        },
        {
            match: 'takip edilen bist',
            formula: 'Kapsam = BIST 30 / 100 Point-in-Time İzleme Havuzu',
            desc: 'KAP bilanço ve piyasa çarpanları sürekli karşılaştırılan öncü Borsa İstanbul şirketlerinin toplam sayısını belirtir.'
        }
    ];

    function resolveFormulaInfo(card) {
        const valEl = card.querySelector('.kpi-value');
        if (valEl && valEl.id && KPI_FORMULA_MAP[valEl.id]) {
            return KPI_FORMULA_MAP[valEl.id];
        }
        const labelEl = card.querySelector('.kpi-label');
        if (labelEl) {
            const labelTxt = (labelEl.textContent || '').toLowerCase();
            for (let i = 0; i < KPI_LABEL_FALLBACKS.length; i++) {
                if (labelTxt.includes(KPI_LABEL_FALLBACKS[i].match)) {
                    return KPI_LABEL_FALLBACKS[i];
                }
            }
        }
        return null;
    }

    function initFlipFormulaCards() {
        const kpiCards = document.querySelectorAll('.kpi-card');
        kpiCards.forEach((card) => {
            if (card.classList.contains('qf-flip-card')) return;
            // Skip compact inline sub-cards that have custom inline padding/borders inside charts
            if (card.closest('.chart-card')) return;

            const info = resolveFormulaInfo(card);
            if (!info) return;

            const existingChildren = Array.from(card.childNodes);
            const inner = document.createElement('div');
            inner.className = 'qf-flip-inner';

            // Front face preserves all original live DOM nodes and IDs
            const front = document.createElement('div');
            front.className = 'qf-flip-face qf-flip-front glass qf-spotlight-card';

            const frontBadge = document.createElement('button');
            frontBadge.type = 'button';
            frontBadge.className = 'qf-flip-badge';
            frontBadge.setAttribute('aria-label', 'Formül ve analitik anlamı göster');
            frontBadge.title = 'Formül ve açıklamayı görmek için tıklayın';
            frontBadge.textContent = '↻';
            front.appendChild(frontBadge);

            existingChildren.forEach((node) => front.appendChild(node));

            // Back face shows concise financial formula + 1-sentence analytical meaning
            const back = document.createElement('div');
            back.className = 'qf-flip-face qf-flip-back glass qf-spotlight-card';

            const backBadge = document.createElement('button');
            backBadge.type = 'button';
            backBadge.className = 'qf-flip-badge';
            backBadge.setAttribute('aria-label', 'Ön yüze dön');
            backBadge.title = 'Ön yüze dön';
            backBadge.textContent = '↻';
            back.appendChild(backBadge);

            const backTop = document.createElement('div');
            backTop.className = 'qf-flip-back-top';
            const kicker = document.createElement('span');
            kicker.className = 'qf-flip-back-kicker';
            kicker.textContent = 'Formül & Analitik Anlam';
            backTop.appendChild(kicker);
            back.appendChild(backTop);

            const formulaBox = document.createElement('div');
            formulaBox.className = 'qf-flip-formula';
            formulaBox.textContent = info.formula;
            back.appendChild(formulaBox);

            const descEl = document.createElement('p');
            descEl.className = 'qf-flip-desc';
            descEl.textContent = info.desc;
            back.appendChild(descEl);

            const hintEl = document.createElement('span');
            hintEl.className = 'qf-flip-hint';
            hintEl.textContent = '↻ Ön yüze dönmek için tıklayın';
            back.appendChild(hintEl);

            inner.appendChild(front);
            inner.appendChild(back);
            card.appendChild(inner);

            card.classList.remove('qf-spotlight-card');
            card.classList.add('qf-flip-card');
            card.setAttribute('tabindex', '0');
            card.setAttribute('role', 'button');
            card.setAttribute('aria-pressed', 'false');

            function toggleFlip(e) {
                if (e && e.target && e.target.closest('a, input, select, textarea')) return;
                const flipped = card.classList.toggle('is-flipped');
                card.setAttribute('aria-pressed', String(flipped));
            }

            card.addEventListener('click', toggleFlip);
            card.addEventListener('keydown', (e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    toggleFlip(e);
                }
            });
        });
    }

    // =========================================================================
    // 5. MAGNETIC 3D TILT (KPI & INFO CARDS ONLY — NEVER ON CHART CONTAINERS)
    // =========================================================================
    function initMagneticTilt() {
        const TILT_SELECTOR = '.kpi-card, .gallery-figure, .score-panel, .cluster-card';
        const FORBIDDEN_ANCESTOR_OR_SELF = '.chart-card, .table-card, .iframe-wrapper, .simulation-strip';

        function isChartBearing(el) {
            if (!el) return true;
            if (el.matches(FORBIDDEN_ANCESTOR_OR_SELF)) return true;
            if (el.querySelector('canvas, .js-plotly-plot, iframe')) return true;
            return false;
        }

        function attachTilt(el) {
            if (!el || el.dataset.qfTiltBound === '1' || isChartBearing(el)) return;
            el.dataset.qfTiltBound = '1';
            el.classList.add('qf-tilt-card');

            const maxDeg = el.classList.contains('kpi-card') ? 1.8 : 1.4;

            el.addEventListener('pointermove', (e) => {
                if (!isFxEnabled() || isReducedMotion() || e.pointerType === 'touch') return;
                const rect = el.getBoundingClientRect();
                if (!rect.width || !rect.height) return;

                const nx = Math.max(-1, Math.min(1, ((e.clientX - rect.left) / rect.width) * 2 - 1));
                const ny = Math.max(-1, Math.min(1, ((e.clientY - rect.top) / rect.height) * 2 - 1));

                const rx = (-ny * maxDeg).toFixed(2) + 'deg';
                const ry = (nx * maxDeg).toFixed(2) + 'deg';

                el.style.setProperty('--qf-rx', rx);
                el.style.setProperty('--qf-ry', ry);
                el.style.setProperty('--qf-tz', '4px');
                if (!el.classList.contains('is-tilting')) {
                    el.classList.add('is-tilting');
                }
            }, { passive: true });

            function resetTilt() {
                el.style.setProperty('--qf-rx', '0deg');
                el.style.setProperty('--qf-ry', '0deg');
                el.style.setProperty('--qf-tz', '0px');
                el.classList.remove('is-tilting');
            }

            el.addEventListener('pointerleave', resetTilt, { passive: true });
            el.addEventListener('pointercancel', resetTilt, { passive: true });
        }

        function scanTiltTargets(root) {
            const list = (root || document).querySelectorAll(TILT_SELECTOR);
            for (let i = 0; i < list.length; i++) {
                attachTilt(list[i]);
            }
        }

        scanTiltTargets(document);

        const tiltObserver = new MutationObserver((mutations) => {
            for (let i = 0; i < mutations.length; i++) {
                if (mutations[i].addedNodes && mutations[i].addedNodes.length > 0) {
                    scanTiltTargets(document);
                    break;
                }
            }
        });
        tiltObserver.observe(document.body, { childList: true, subtree: true });
    }

    // =========================================================================
    // 6. ANIMATED DIGITAL COUNTERS (450ms Eased Count-Up, Unit-Preserving)
    // =========================================================================
    function parseMetricText(rawText) {
        const text = String(rawText || '').trim();
        if (!text || text.includes('--') || /p\s*[<>=]/i.test(text) || /^N\/A$/i.test(text)) {
            return null;
        }
        // Skip purely textual signals (e.g., "GÜÇLÜ AL", "Durağan")
        if (/^[A-Za-zÇĞİÖŞÜçğıöşü\s]{3,}$/.test(text)) {
            return null;
        }

        // Capture prefix (currency/sign/percent/label), first number, and trailing suffix (Mrd/Trn/x/%/etc.)
        const match = text.match(/^([^\d]*?)(\d[\d,.]*)(.*)$/);
        if (!match) return null;

        const prefix = match[1];
        const numStr = match[2];
        const suffix = match[3];

        // Distinguish thousands/decimal conventions (e.g., 14,820 | 1.240,50 | 18.8 | 3,70)
        const hasCommaThousands = /^\d{1,3}(,\d{3})+(\.\d+)?$/.test(numStr);
        const hasTurkishThousands = !hasCommaThousands && /^\d{1,3}(\.\d{3})+(,\d+)?$/.test(numStr);
        const hasTurkishCommaDecimal = !hasCommaThousands && !hasTurkishThousands && /^\d+,\d+$/.test(numStr);

        let normalized = numStr;
        if (hasCommaThousands) {
            normalized = numStr.replace(/,/g, '');
        } else if (hasTurkishThousands) {
            normalized = numStr.replace(/\./g, '').replace(',', '.');
        } else if (hasTurkishCommaDecimal) {
            normalized = numStr.replace(',', '.');
        }

        const targetVal = parseFloat(normalized);
        if (!Number.isFinite(targetVal)) return null;

        let decimals = 0;
        const decMatch = normalized.match(/\.(\d+)/);
        if (decMatch) decimals = decMatch[1].length;

        return {
            raw: text,
            prefix: prefix,
            suffix: suffix,
            target: targetVal,
            decimals: decimals,
            hasCommaThousands: hasCommaThousands,
            hasTurkishThousands: hasTurkishThousands,
            hasTurkishCommaDecimal: hasTurkishCommaDecimal
        };
    }

    function formatAnimatedNumber(val, spec) {
        if (spec.hasCommaThousands) {
            return val.toLocaleString('en-US', {
                minimumFractionDigits: spec.decimals,
                maximumFractionDigits: spec.decimals
            });
        }
        if (spec.hasTurkishThousands) {
            return val.toLocaleString('tr-TR', {
                minimumFractionDigits: spec.decimals,
                maximumFractionDigits: spec.decimals
            });
        }
        let str = val.toFixed(spec.decimals);
        if (spec.hasTurkishCommaDecimal) {
            str = str.replace('.', ',');
        }
        return str;
    }

    function animateMetricValue(el, rawTargetText, durationMs) {
        if (!el) return;
        const raw = rawTargetText !== undefined ? String(rawTargetText) : (el.textContent || '');
        const spec = parseMetricText(raw);
        if (!spec || isReducedMotion() || el.offsetParent === null) {
            return;
        }

        if (el._qfCountRaf) {
            window.cancelAnimationFrame(el._qfCountRaf);
            el._qfCountRaf = null;
        }

        const dur = typeof durationMs === 'number' && durationMs > 0 ? durationMs : 450;
        const startVal = 0;
        const startTime = performance.now();

        el.dataset.qfAnimating = '1';
        el.classList.add('qf-counting');

        function step(now) {
            const elapsed = now - startTime;
            const t = Math.min(1, elapsed / dur);
            // Smooth cubic ease-out
            const eased = 1 - Math.pow(1 - t, 3);
            const current = startVal + (spec.target - startVal) * eased;

            const nextText = t >= 1
                ? spec.raw
                : (spec.prefix + formatAnimatedNumber(current, spec) + spec.suffix);

            el._qfLastWritten = nextText;
            el.textContent = nextText;

            if (t < 1) {
                el._qfCountRaf = window.requestAnimationFrame(step);
            } else {
                el._qfCountRaf = null;
                el.dataset.qfAnimating = '0';
                el.classList.remove('qf-counting');
            }
        }

        el._qfCountRaf = window.requestAnimationFrame(step);
    }

    window.animateMetricValue = animateMetricValue;

    function initMetricCounters() {
        const kpiValues = document.querySelectorAll('.kpi-value');
        kpiValues.forEach((el) => {
            if (el.dataset.qfCounterBound === '1') return;
            el.dataset.qfCounterBound = '1';

            const observer = new MutationObserver(() => {
                const currentText = (el.textContent || '').trim();
                // Ignore mutations written by our own animation frame
                if (el.dataset.qfAnimating === '1' && currentText === (el._qfLastWritten || '').trim()) {
                    return;
                }
                if (!currentText || currentText === el._qfLastTarget) return;
                el._qfLastTarget = currentText;
                animateMetricValue(el, currentText, 450);
            });

            observer.observe(el, {
                childList: true,
                characterData: true,
                subtree: true
            });

            // Animate already-populated visible values on initial page load (e.g., piyasalar.html)
            const initialText = (el.textContent || '').trim();
            if (el.offsetParent !== null && parseMetricText(initialText)) {
                el._qfLastTarget = initialText;
                window.requestAnimationFrame(() => animateMetricValue(el, initialText, 450));
            }
        });
    }

    // =========================================================================
    // 7. STAGGERED ENTRANCE, VIEW TRANSITIONS & SCROLL REVEAL
    // =========================================================================
    function triggerViewStagger(viewEl) {
        if (!viewEl || isReducedMotion()) return;
        const STAGGER_SELECTOR = [
            '.page-title',
            '.kpi-card',
            '.simulation-strip',
            '.chart-card',
            '.table-card',
            '.scorecard-widget',
            '.clustering-card',
            '.pipeline-flow',
            '.scenario-grid'
        ].join(', ');

        const targets = viewEl.querySelectorAll(STAGGER_SELECTOR);
        let idx = 0;
        targets.forEach((item) => {
            // Avoid double-staggering nested cards inside another staggered parent
            if (item.parentElement && item.parentElement.closest(STAGGER_SELECTOR)) return;
            const delay = Math.min(idx, 12) * 40;
            idx++;
            item.style.setProperty('--qf-stagger-delay', delay + 'ms');
            item.classList.remove('qf-stagger-in');
            void item.offsetWidth;
            item.classList.add('qf-stagger-in');

            if (item._qfStaggerTimer) window.clearTimeout(item._qfStaggerTimer);
            item._qfStaggerTimer = window.setTimeout(() => {
                item.classList.remove('qf-stagger-in');
                item.style.removeProperty('--qf-stagger-delay');
            }, delay + 520);
        });

        // Re-run digital count-up for already-populated KPIs inside the newly opened tab
        viewEl.querySelectorAll('.kpi-value').forEach((valEl) => {
            const txt = (valEl.textContent || '').trim();
            if (parseMetricText(txt) && valEl.dataset.qfAnimating !== '1') {
                animateMetricValue(valEl, txt, 450);
            }
        });
    }

    function initViewTransitionsAndScrollReveal() {
        const views = document.querySelectorAll('.view-container');

        if (views.length > 0) {
            // SPA Terminal (index.html): watch .active class transitions across tabs
            views.forEach((view) => {
                let wasActive = view.classList.contains('active');
                if (wasActive) {
                    triggerViewStagger(view);
                }

                const viewObserver = new MutationObserver(() => {
                    const isActive = view.classList.contains('active');
                    if (isActive && !wasActive) {
                        triggerViewStagger(view);
                    }
                    wasActive = isActive;
                });
                viewObserver.observe(view, {
                    attributes: true,
                    attributeFilter: ['class']
                });
            });
            return;
        }

        // Multi-page Portal (piyasalar.html, akademi.html, iletisim.html): IntersectionObserver scroll reveal
        const REVEAL_SELECTOR = [
            '.portal-hero',
            '.kpi-card',
            '.table-card',
            '.chart-card',
            '.audio-card',
            '.gallery-figure',
            '.iframe-wrapper',
            '#sec-gallery',
            '#sec-form',
            '.portal-footer'
        ].join(', ');

        const candidates = Array.from(document.querySelectorAll(REVEAL_SELECTOR)).filter((el) => {
            // Don't nest a reveal item inside another reveal item (except gallery figures inside #sec-gallery)
            const parentMatch = el.parentElement && el.parentElement.closest(REVEAL_SELECTOR);
            if (!parentMatch) return true;
            return el.classList.contains('gallery-figure');
        });

        if (candidates.length === 0 || isReducedMotion() || typeof IntersectionObserver === 'undefined') {
            return;
        }

        let initialWaveIdx = 0;
        const vh = window.innerHeight || document.documentElement.clientHeight || 800;

        const revealObserver = new IntersectionObserver((entries, obs) => {
            let batchIdx = 0;
            entries.forEach((entry) => {
                if (!entry.isIntersecting) return;
                const el = entry.target;
                const delay = Math.min(batchIdx, 8) * 40;
                batchIdx++;

                el.style.setProperty('--qf-reveal-delay', delay + 'ms');
                el.classList.add('is-revealed');
                obs.unobserve(el);

                // Clean up reveal class after transition so 3D tilt hover transform stays free
                window.setTimeout(() => {
                    el.classList.remove('qf-reveal-pending', 'is-revealed');
                    el.style.removeProperty('--qf-reveal-delay');
                }, delay + 620);
            });
        }, {
            root: null,
            threshold: 0.08,
            rootMargin: '0px 0px -24px 0px'
        });

        candidates.forEach((el) => {
            const rect = el.getBoundingClientRect();
            if (rect.top < vh * 0.94) {
                // Already visible above fold: crisp 40ms staggered wave entrance
                const delay = Math.min(initialWaveIdx, 10) * 40;
                initialWaveIdx++;
                el.style.setProperty('--qf-stagger-delay', delay + 'ms');
                el.classList.add('qf-stagger-in');
                window.setTimeout(() => {
                    el.classList.remove('qf-stagger-in');
                    el.style.removeProperty('--qf-stagger-delay');
                }, delay + 520);
            } else {
                // Below the fold: smooth scroll-triggered reveal
                el.classList.add('qf-reveal-pending');
                revealObserver.observe(el);
            }
        });
    }

    // =========================================================================
    // 8. CINEMATIC TERMINAL BOOT SPLASH (1.3s — sessionStorage + Replayable)
    // =========================================================================
    const BOOT_SESSION_KEY = 'quantflux_boot_seen';

    function playQuantFluxBootSplash(forceReplay) {
        if (document.getElementById('quantflux-boot-splash')) return;
        if (!forceReplay) {
            if (!isFxEnabled() || isReducedMotion()) return;
            try {
                if (sessionStorage.getItem(BOOT_SESSION_KEY) === '1') return;
                sessionStorage.setItem(BOOT_SESSION_KEY, '1');
            } catch (e) {}
        }

        const splash = document.createElement('div');
        splash.id = 'quantflux-boot-splash';
        splash.setAttribute('role', 'dialog');
        splash.setAttribute('aria-label', 'QuantFlux Başlatma Ekranı');

        splash.innerHTML =
            '<div class="qf-boot-card">' +
                '<div class="qf-boot-logo-ring" aria-hidden="true">' +
                    '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">' +
                        '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"></polyline>' +
                    '</svg>' +
                '</div>' +
                '<div class="qf-boot-title">QUANTFLUX</div>' +
                '<div class="qf-boot-sub">Algorithmic Risk Engine &amp; Big Data v3.2</div>' +
                '<div class="qf-boot-lines">' +
                    '<div class="qf-boot-line" data-step="0"><span class="qf-boot-check">✓</span><span>Ekonometri &amp; Risk Motorları Hazırlanıyor</span></div>' +
                    '<div class="qf-boot-line" data-step="1"><span class="qf-boot-check">✓</span><span>BIST-100 Veri Hattı Doğrulandı</span></div>' +
                    '<div class="qf-boot-line" data-step="2"><span class="qf-boot-check">✓</span><span>EvalOps Copilot Aktif</span></div>' +
                '</div>' +
                '<div class="qf-boot-progress-track"><div class="qf-boot-progress-fill"></div></div>' +
                '<div class="qf-boot-skip">Geçmek için herhangi bir yere tıklayın</div>' +
            '</div>';

        document.body.appendChild(splash);

        const lines = splash.querySelectorAll('.qf-boot-line');
        const fill = splash.querySelector('.qf-boot-progress-fill');
        const timers = [];
        let dismissed = false;

        function dismiss() {
            if (dismissed) return;
            dismissed = true;
            timers.forEach((id) => window.clearTimeout(id));
            document.removeEventListener('keydown', onKey);
            splash.classList.add('is-dismissing');
            window.setTimeout(() => {
                if (splash.parentNode) splash.parentNode.removeChild(splash);
            }, 520);
        }

        function onKey(e) {
            if (e.key === 'Escape' || e.key === ' ' || e.key === 'Enter') {
                dismiss();
            }
        }

        splash.addEventListener('click', dismiss);
        document.addEventListener('keydown', onKey);

        // Kick off neon progress bar on next frame
        window.requestAnimationFrame(() => {
            window.requestAnimationFrame(() => {
                if (fill) fill.style.width = '100%';
            });
        });

        timers.push(window.setTimeout(() => lines[0] && lines[0].classList.add('is-shown'), 110));
        timers.push(window.setTimeout(() => lines[1] && lines[1].classList.add('is-shown'), 420));
        timers.push(window.setTimeout(() => lines[2] && lines[2].classList.add('is-shown'), 760));
        timers.push(window.setTimeout(dismiss, 1300));
    }

    window.playQuantFluxBootSplash = playQuantFluxBootSplash;

    // =========================================================================
    // 9. AURORA BACKDROP, HOLOGRAPHIC SHEEN, MAGNETIC BUTTONS & SCROLL LASER
    // =========================================================================
    function initAuroraAndScrollLaser() {
        // Aurora ambient light layer behind the constellation canvas
        if (!document.getElementById('quantflux-aurora-layer')) {
            const aurora = document.createElement('div');
            aurora.id = 'quantflux-aurora-layer';
            aurora.setAttribute('aria-hidden', 'true');
            aurora.innerHTML =
                '<div class="qf-aurora-blob qf-aurora-blob-1"></div>' +
                '<div class="qf-aurora-blob qf-aurora-blob-2"></div>' +
                '<div class="qf-aurora-blob qf-aurora-blob-3"></div>';
            document.body.insertBefore(aurora, document.body.firstChild);
        }

        // 2px Neon Gradient Scroll Progress Laser at top of viewport
        let progressWrap = document.getElementById('quantflux-scroll-progress');
        if (!progressWrap) {
            progressWrap = document.createElement('div');
            progressWrap.id = 'quantflux-scroll-progress';
            progressWrap.setAttribute('aria-hidden', 'true');
            progressWrap.innerHTML = '<div class="qf-scroll-laser"></div>';
            document.body.appendChild(progressWrap);
        }
        const laser = progressWrap.querySelector('.qf-scroll-laser');
        const mainContent = document.querySelector('.main-content');

        let scrollRaf = false;
        function updateScrollLaser() {
            scrollRaf = false;
            if (!laser) return;
            let ratio = 0;
            if (mainContent && mainContent.scrollHeight > mainContent.clientHeight + 8) {
                const maxScroll = mainContent.scrollHeight - mainContent.clientHeight;
                ratio = Math.max(0, Math.min(1, mainContent.scrollTop / maxScroll));
            } else {
                const docEl = document.documentElement;
                const maxWin = (docEl.scrollHeight || 0) - window.innerHeight;
                ratio = maxWin > 8 ? Math.max(0, Math.min(1, window.scrollY / maxWin)) : 0;
            }
            laser.style.transform = `scaleX(${ratio.toFixed(4)})`;
        }

        function scheduleScrollLaser() {
            if (!scrollRaf) {
                scrollRaf = true;
                window.requestAnimationFrame(updateScrollLaser);
            }
        }

        if (mainContent) {
            mainContent.addEventListener('scroll', scheduleScrollLaser, { passive: true });
        }
        window.addEventListener('scroll', scheduleScrollLaser, { passive: true });
        window.addEventListener('resize', scheduleScrollLaser, { passive: true });

        // Reset/recompute laser when SPA tab switches
        document.querySelectorAll('.view-container').forEach((view) => {
            const obs = new MutationObserver(scheduleScrollLaser);
            obs.observe(view, { attributes: true, attributeFilter: ['class'] });
        });

        updateScrollLaser();
    }

    function initHoloSheen() {
        const targets = document.querySelectorAll('.qf-flip-front, .kpi-card:not(.qf-flip-card)');
        targets.forEach((surface) => {
            if (surface.dataset.qfHoloBound === '1') return;
            surface.dataset.qfHoloBound = '1';

            const sheen = document.createElement('span');
            sheen.className = 'qf-holo-sheen';
            sheen.setAttribute('aria-hidden', 'true');
            surface.appendChild(sheen);

            surface.addEventListener('pointermove', (e) => {
                if (!isFxEnabled() || isReducedMotion() || e.pointerType === 'touch') return;
                const rect = surface.getBoundingClientRect();
                if (!rect.width) return;
                const pct = Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100));
                surface.style.setProperty('--qf-holo-x', pct.toFixed(1) + '%');
                if (!surface.classList.contains('qf-holo-active')) {
                    surface.classList.add('qf-holo-active');
                }
            }, { passive: true });

            surface.addEventListener('pointerleave', () => {
                surface.classList.remove('qf-holo-active');
            }, { passive: true });
        });
    }

    function initMagneticButtons() {
        const MAGNET_IDS = ['aiReportBtn', 'ai-launcher'];
        const MAX_PULL_PX = 2;

        MAGNET_IDS.forEach((id) => {
            const btn = document.getElementById(id);
            if (!btn || btn.dataset.qfMagBound === '1') return;
            btn.dataset.qfMagBound = '1';
            btn.classList.add('qf-magnetic-btn');

            btn.addEventListener('pointermove', (e) => {
                if (!isFxEnabled() || isReducedMotion() || e.pointerType === 'touch' || btn.disabled) return;
                const rect = btn.getBoundingClientRect();
                if (!rect.width || !rect.height) return;

                const nx = Math.max(-1, Math.min(1, ((e.clientX - rect.left) / rect.width) * 2 - 1));
                const ny = Math.max(-1, Math.min(1, ((e.clientY - rect.top) / rect.height) * 2 - 1));
                const tx = (nx * MAX_PULL_PX).toFixed(2) + 'px';
                const ty = (ny * MAX_PULL_PX).toFixed(2) + 'px';

                btn.style.setProperty('--qf-mag-x', tx);
                btn.style.setProperty('--qf-mag-y', ty);
                if (!btn.classList.contains('is-magnetized')) {
                    btn.classList.add('is-magnetized');
                }
            }, { passive: true });

            function release() {
                btn.style.setProperty('--qf-mag-x', '0px');
                btn.style.setProperty('--qf-mag-y', '0px');
                btn.classList.remove('is-magnetized');
            }

            btn.addEventListener('pointerleave', release, { passive: true });
            btn.addEventListener('pointercancel', release, { passive: true });
        });
    }

    // =========================================================================
    // 11. SPOTLIGHT COMMAND PALETTE (⌘K / Ctrl+K) — 100 BIST Companies Search
    // =========================================================================
    function applyThemeFromFx(themeVal) {
        document.body.setAttribute('data-theme', themeVal);
        try {
            localStorage.setItem('quantflux_theme', themeVal);
        } catch (e) {}
        const sel = document.getElementById('themeSelector');
        if (sel && sel.value !== themeVal) {
            sel.value = themeVal;
            sel.dispatchEvent(new Event('change', { bubbles: true }));
        }
        if (typeof window.showToast === 'function') {
            const labels = { dark: 'Dark Mode', light: 'Light Mode', sepia: 'Sepia Mode' };
            window.showToast(`Tema "${labels[themeVal] || themeVal}" olarak güncellendi.`, 'info');
        }
    }

    function triggerBistTickerAction(sym, companyName, meta) {
        const clean = String(sym || '').trim().toUpperCase();
        if (!clean) return;

        const selector = document.getElementById('companySelector');
        if (selector) {
            const dominoView = document.getElementById('view-domino');
            const wasOnDomino = Boolean(dominoView && dominoView.classList.contains('active'));

            if (typeof window.selectOrFetchBistTicker === 'function') {
                if (wasOnDomino && typeof window.switchView === 'function') {
                    window.switchView('view-overview', { skipRender: true });
                }
                Promise.resolve(window.selectOrFetchBistTicker(clean)).then((ok) => {
                    if (!ok && wasOnDomino && typeof window.switchView === 'function') {
                        window.switchView('view-overview');
                    }
                });
                return;
            }

            const opt = selector.querySelector(`option[value="${clean}"]`);
            const hasLocalStatements = Boolean(
                window.QuantData &&
                window.QuantData.companies &&
                window.QuantData.companies[clean] &&
                Array.isArray(window.QuantData.companies[clean].statements) &&
                window.QuantData.companies[clean].statements.length > 0
            );
            const isReadyInSystem = Boolean(
                (opt && opt.dataset.ready === 'true') ||
                (meta && meta.has_full_data === true) ||
                hasLocalStatements
            );

            if (isReadyInSystem) {
                if (opt && selector.value !== clean) {
                    selector.value = clean;
                    selector.dispatchEvent(new Event('change', { bubbles: true }));
                } else if (typeof window.switchActiveCompany === 'function') {
                    window.switchActiveCompany(clean);
                    if (wasOnDomino && typeof window.switchView === 'function') {
                        window.switchView('view-overview');
                    }
                } else if (opt) {
                    selector.value = clean;
                    selector.dispatchEvent(new Event('change', { bubbles: true }));
                }
                return;
            }

            // Not yet in DB: automatically trigger live BIST fetch if backend is active
            if (window.location.protocol !== 'file:' && typeof window.fetchLiveBistTicker === 'function') {
                const searchInput = document.getElementById('searchInput');
                if (searchInput) searchInput.value = clean;
                if (wasOnDomino && typeof window.switchView === 'function') {
                    window.switchView('view-overview', { skipRender: true });
                }
                window.fetchLiveBistTicker(clean);
                return;
            }

            if (typeof window.showToast === 'function') {
                window.showToast(`${clean} (${companyName || clean}) canlı çekimi için FastAPI sunucusunu başlatın veya yerel hisselerden birini seçin.`, 'warning');
            }
            return;
        }

        // On piyasalar.html / akademi.html / iletisim.html: open directly in main terminal with ?ticker=
        window.location.href = `index.html?ticker=${encodeURIComponent(clean)}`;
    }

    function switchTerminalTab(viewId) {
        if (typeof window.switchView === 'function') {
            window.switchView(viewId);
            const mainContent = document.querySelector('.main-content');
            if (mainContent) mainContent.scrollTo({ top: 0, behavior: 'smooth' });
            return;
        }
        const navLink = document.querySelector(`.nav-item[data-view="${viewId}"]`);
        if (navLink) {
            navLink.click();
            return;
        }
        window.location.href = 'index.html';
    }

    function initCommandPalette() {
        if (document.getElementById('quantflux-cmd-palette')) return;

        const overlay = document.createElement('div');
        overlay.id = 'quantflux-cmd-palette';
        overlay.setAttribute('role', 'dialog');
        overlay.setAttribute('aria-modal', 'true');
        overlay.setAttribute('aria-label', 'QuantFlux Spotlight Komut Paleti');

        overlay.innerHTML =
            '<div class="qf-cmd-dialog">' +
                '<div class="qf-cmd-search-row">' +
                    '<span class="qf-cmd-search-icon" aria-hidden="true">⌘</span>' +
                    '<input type="text" id="qfCmdInput" placeholder="100 BIST hissesi (kod, ad, sektör), sekme veya komut ara..." autocomplete="off" spellcheck="false">' +
                    '<button type="button" class="qf-cmd-esc-hint" id="qfCmdEscBtn">ESC</button>' +
                '</div>' +
                '<div class="qf-cmd-list" id="qfCmdList"></div>' +
                '<div class="qf-cmd-footer">' +
                    '<span>↑↓ Gezin · ↵ Çalıştır · ESC Kapat</span>' +
                    '<span>QuantFlux BIST-100 Spotlight</span>' +
                '</div>' +
            '</div>';

        document.body.appendChild(overlay);

        const input = overlay.querySelector('#qfCmdInput');
        const listEl = overlay.querySelector('#qfCmdList');
        const escBtn = overlay.querySelector('#qfCmdEscBtn');

        const STATIC_COMMANDS = [
            // Terminal Views
            { group: 'Sekmeler', icon: '◈', title: 'Genel Bakış', sub: 'KPI kartları, What-If simülasyonu, Piotroski & Altman skorları', tag: 'Sekme', keywords: 'genel bakis overview terminal dashboard', run: () => switchTerminalTab('view-overview') },
            { group: 'Sekmeler', icon: '🔥', title: 'Kriz Domino Haritası (BIST-100)', sub: '100 şirketlik canlı Squarified Treemap, 2 dalgalı makro şok & domino bulaşma motoru', tag: 'BIST-100', keywords: 'kriz domino haritasi bist100 treemap contagion bulasma makro sok stagflasyon enerji', run: () => switchTerminalTab('view-domino') },
            { group: 'Sekmeler', icon: '⚖', title: 'Yatırım Kurulu (AI)', sub: 'Boğa, Ayı ve Baş Stratejist 5 turluk canlı tartışma, karar ibresi ve EvalOps mührü', tag: 'AI Kurul', keywords: 'yatirim kurulu boardroom 3 ajan tartisma boga ayi stratejist evalops karar ibresi', run: () => switchTerminalTab('view-boardroom') },
            { group: 'Sekmeler', icon: '⏱', title: 'BIST Zaman Makinesi (₺100.000 Portföy)', sub: '1–5 BIST hissesiyle gerçek günlük fiyatlı XU100 yarışı, canlı olaylar ve kurumsal karne', tag: 'Backtest', keywords: 'zaman makinesi time machine portfoy yarisi backtest xu100 alpha sharpe cagr rebalance 100000', run: () => switchTerminalTab('view-timemachine') },
            { group: 'Sekmeler', icon: '▤', title: 'Bilanço & Temel Analiz', sub: 'F/K, PD/DD, FD/FAVÖK, EPS ve DuPont kârlılık ayrışımı', tag: 'Sekme', keywords: 'temel analiz bilanco fundamental fk pddd', run: () => switchTerminalTab('view-fundamental') },
            { group: 'Sekmeler', icon: '🛡', title: 'Risk & Portföy (VaR)', sub: 'Student-t VaR, CVaR, Max Drawdown ve 6x6 korelasyon matrisi', tag: 'Sekme', keywords: 'risk var cvar drawdown portfoy', run: () => switchTerminalTab('view-risk') },
            { group: 'Sekmeler', icon: '⚡', title: 'Stres Testi (What-If)', sub: 'Kur şoku, maliyet artışı ve makro senaryo laboratuvarı', tag: 'Sekme', keywords: 'stres testi stress what-if kur soku', run: () => switchTerminalTab('view-stress') },
            { group: 'Sekmeler', icon: '✦', title: 'Event Study (Bilanço Sürprizi)', sub: 'CAR anormal getiri yolu, SUE Z-skoru ve PEAD drift', tag: 'Sekme', keywords: 'event study car sue bilanco surprizi', run: () => switchTerminalTab('view-eventstudy') },
            { group: 'Sekmeler', icon: 'λ', title: 'Çok Faktörlü Regresyon', sub: 'Fama-French OLS/HAC betaları, Jensen Alpha ve R²', tag: 'Sekme', keywords: 'cok faktorlu regresyon multifactor ols beta alpha', run: () => switchTerminalTab('view-multifactor') },
            { group: 'Sekmeler', icon: '∿', title: 'Zaman Serisi & Tahmin', sub: 'ARIMA / ETS / GARCH 30 günlük tahmin ve doğruluk metrikleri', tag: 'Sekme', keywords: 'zaman serisi tahmin timeseries arima forecast', run: () => switchTerminalTab('view-timeseries') },

            // Quick Actions & Appearance
            { group: 'Hızlı Eylemler & Tema', icon: '⇄', title: 'Hisse Kıyasla (Yan Yana Nicel Karşılaştırma)', sub: 'İki BIST hissesini kârlılık, çarpan, Piotroski/Altman, VaR ve 5 eksenli radar ile kıyasla', tag: 'Kıyasla', keywords: 'hisse kiyasla karsilastir compare vs head to head radar watchlist takip', run: () => {
                if (window.QuantWatchlistCompare && typeof window.QuantWatchlistCompare.openCompareModal === 'function') {
                    window.QuantWatchlistCompare.openCompareModal();
                } else {
                    window.location.href = 'index.html?compare=THYAO,PGSUS';
                }
            } },
            { group: 'Hızlı Eylemler & Tema', icon: '🤖', title: 'AI Copilot’u Aç / Kapat', sub: 'EvalOps doğrulamalı kantitatif finans asistanı', tag: 'Copilot', keywords: 'ai copilot sohbet chat asistan', run: () => {
                const launcher = document.getElementById('ai-launcher');
                if (launcher) launcher.click();
                else if (typeof window.showToast === 'function') window.showToast('AI Copilot ana terminal sayfasında (Anasayfa) aktiftir.', 'info');
            } },
            { group: 'Hızlı Eylemler & Tema', icon: '⚡', title: 'QuantFlux Sinyal Raporu Oluştur', sub: 'Aktif hisse için kurumsal skor ve risk raporu modalını aç', tag: 'Rapor', keywords: 'sinyal raporu pdf scorecard rapor', run: () => {
                const btn = document.getElementById('aiReportBtn');
                if (btn) btn.click();
                else if (typeof window.showToast === 'function') window.showToast('Sinyal Raporu ana terminal sayfasında (Anasayfa) oluşturulabilir.', 'info');
            } },
            { group: 'Hızlı Eylemler & Tema', icon: '🧭', title: 'Vitrin Turunu Başlat (4 Adım)', sub: 'QuantFlux’ın temel özelliklerini etkileşimli turla keşfet', tag: 'Tur', keywords: 'vitrin turu rehber tour tanitim', run: () => startQuantFluxTour() },
            { group: 'Hızlı Eylemler & Tema', icon: '▶', title: 'Açılış Animasyonunu Oynat', sub: 'Sinematik 1.3 sn terminal başlatma sekansını tekrar izle', tag: 'Splash', keywords: 'acilis animasyonu boot splash intro', run: () => playQuantFluxBootSplash(true) },
            { group: 'Hızlı Eylemler & Tema', icon: '✦', title: 'Görsel Efektleri (FX) Aç / Kapat', sub: 'Canvas ağı, aurora ve 3D eğimi tek tıkla yönet', tag: 'FX', keywords: 'fx efekt performans kapat ac', run: () => setFxEnabled(!isFxEnabled()) },
            { group: 'Hızlı Eylemler & Tema', icon: '☾', title: 'Tema: Dark Mode', sub: 'Derin finansal karanlık tema', tag: 'Tema', keywords: 'tema dark karanlik koyu mode', run: () => applyThemeFromFx('dark') },
            { group: 'Hızlı Eylemler & Tema', icon: '☀', title: 'Tema: Light Mode', sub: 'Yüksek kontrastlı aydınlık tema', tag: 'Tema', keywords: 'tema light aydinlik acik mode', run: () => applyThemeFromFx('light') },
            { group: 'Hızlı Eylemler & Tema', icon: '◐', title: 'Tema: Sepia Mode', sub: 'Göz yormayan sıcak okuma teması', tag: 'Tema', keywords: 'tema sepia sicak okuma mode', run: () => applyThemeFromFx('sepia') }
        ];

        function buildStockCommand(stock) {
            const statusText = stock.has_full_data ? 'Analizi Hazır' : 'Canlı Çekilebilir';
            const indexLabel = stock.bist30 ? 'BIST 30' : 'BIST 100';
            return {
                group: 'BIST-100 Şirketleri',
                icon: '₺',
                title: `${stock.ticker} — ${stock.name}`,
                sub: `${indexLabel} · ${statusText}`,
                sectorTag: stock.sector,
                priceTag: formatTryPrice(stock.price, 2),
                changeVal: stock.daily_change_pct,
                isStock: true,
                run: () => triggerBistTickerAction(stock.ticker, stock.name, stock)
            };
        }

        function searchBist100Stocks(queryNorm, limit) {
            const universe = sharedBist100List.length > 0 ? sharedBist100List : seedSharedBist100FromLocal();
            if (!universe || universe.length === 0) return [];
            if (!queryNorm) {
                return universe.slice(0, Math.min(6, limit)).map(buildStockCommand);
            }

            const scored = [];
            for (let i = 0; i < universe.length; i += 1) {
                const s = universe[i];
                const tNorm = normalizeTr(s.ticker);
                const nNorm = normalizeTr(s.name);
                const secNorm = normalizeTr(s.sector);

                let rank = -1;
                if (tNorm === queryNorm) rank = 0;
                else if (tNorm.startsWith(queryNorm)) rank = 1;
                else if (nNorm.startsWith(queryNorm)) rank = 2;
                else if (tNorm.includes(queryNorm)) rank = 3;
                else if (nNorm.includes(queryNorm)) rank = 4;
                else if (secNorm.includes(queryNorm)) rank = 5;

                if (rank !== -1) {
                    scored.push({ rank: rank, bist30: s.bist30 ? 0 : 1, stock: s });
                }
            }

            scored.sort((a, b) => (
                a.rank - b.rank ||
                a.bist30 - b.bist30 ||
                a.stock.ticker.localeCompare(b.stock.ticker, 'tr')
            ));

            return scored.slice(0, limit).map((item) => buildStockCommand(item.stock));
        }

        let filtered = [];
        let selectedIdx = 0;

        function renderList() {
            const qRaw = input.value.trim();
            const q = normalizeTr(qRaw);

            if (q) {
                const matchedStocks = searchBist100Stocks(q, 10);
                const matchedStatic = STATIC_COMMANDS.filter((c) =>
                    normalizeTr(`${c.title} ${c.sub} ${c.group} ${c.keywords}`).includes(q)
                );
                filtered = matchedStocks.concat(matchedStatic);
            } else {
                const featuredStocks = searchBist100Stocks('', 6);
                const tabs = STATIC_COMMANDS.filter((c) => c.group === 'Sekmeler');
                const actions = STATIC_COMMANDS.filter((c) => c.group !== 'Sekmeler');
                filtered = tabs.concat(featuredStocks, actions);
            }

            if (selectedIdx >= filtered.length) selectedIdx = 0;
            listEl.innerHTML = '';

            if (filtered.length === 0) {
                const empty = document.createElement('div');
                empty.className = 'qf-cmd-empty';
                empty.textContent = `"${qRaw}" ile eşleşen BIST-100 hissesi veya komut bulunamadı.`;
                listEl.appendChild(empty);
                return;
            }

            let lastGroup = '';
            filtered.forEach((cmd, idx) => {
                if (cmd.group !== lastGroup) {
                    lastGroup = cmd.group;
                    const grp = document.createElement('div');
                    grp.className = 'qf-cmd-group-label';
                    grp.textContent = cmd.group;
                    listEl.appendChild(grp);
                }

                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'qf-cmd-item' + (idx === selectedIdx ? ' is-selected' : '');
                btn.dataset.idx = String(idx);

                let rightBadgesHtml = '';
                if (cmd.isStock) {
                    rightBadgesHtml =
                        '<span class="qf-cmd-badges">' +
                            `<span class="qf-cmd-sector-tag">${fxEscapeHtml(cmd.sectorTag)}</span>` +
                            `<span class="qf-cmd-price-tag">${fxEscapeHtml(cmd.priceTag)}</span>` +
                        '</span>';
                } else {
                    rightBadgesHtml = `<span class="qf-cmd-item-tag">${fxEscapeHtml(cmd.tag)}</span>`;
                }

                btn.innerHTML =
                    '<span class="qf-cmd-item-main">' +
                        `<span class="qf-cmd-item-icon" aria-hidden="true">${fxEscapeHtml(cmd.icon)}</span>` +
                        '<span class="qf-cmd-item-text">' +
                            `<span class="qf-cmd-item-title">${fxEscapeHtml(cmd.title)}</span>` +
                            `<span class="qf-cmd-item-sub">${fxEscapeHtml(cmd.sub)}</span>` +
                        '</span>' +
                    '</span>' +
                    rightBadgesHtml;

                btn.addEventListener('mouseenter', () => {
                    selectedIdx = idx;
                    updateSelectionClass();
                });
                btn.addEventListener('click', () => executeIndex(idx));
                listEl.appendChild(btn);
            });
        }

        function updateSelectionClass() {
            const items = listEl.querySelectorAll('.qf-cmd-item');
            items.forEach((el) => {
                const isSel = Number(el.dataset.idx) === selectedIdx;
                el.classList.toggle('is-selected', isSel);
                if (isSel) el.scrollIntoView({ block: 'nearest' });
            });
        }

        function openPalette() {
            overlay.classList.add('is-open');
            input.value = '';
            selectedIdx = 0;
            loadSharedBist100Feed();
            renderList();
            window.setTimeout(() => input.focus(), 20);
        }

        function closePalette() {
            overlay.classList.remove('is-open');
        }

        function executeIndex(idx) {
            const cmd = filtered[idx];
            if (!cmd) return;
            closePalette();
            window.setTimeout(() => cmd.run(), 40);
        }

        onSharedBist100Ready(() => {
            if (overlay.classList.contains('is-open')) {
                renderList();
            }
        });

        window.openQuantFluxCommandPalette = openPalette;

        input.addEventListener('input', () => {
            selectedIdx = 0;
            renderList();
        });

        input.addEventListener('keydown', (e) => {
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                if (filtered.length) {
                    selectedIdx = (selectedIdx + 1) % filtered.length;
                    updateSelectionClass();
                }
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                if (filtered.length) {
                    selectedIdx = (selectedIdx - 1 + filtered.length) % filtered.length;
                    updateSelectionClass();
                }
            } else if (e.key === 'Enter') {
                e.preventDefault();
                executeIndex(selectedIdx);
            } else if (e.key === 'Escape') {
                e.preventDefault();
                closePalette();
            }
        });

        escBtn.addEventListener('click', closePalette);
        overlay.addEventListener('click', (e) => {
            if (e.target === overlay) closePalette();
        });

        // Global ⌘K / Ctrl+K shortcut across all 4 pages
        document.addEventListener('keydown', (e) => {
            if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
                e.preventDefault();
                if (overlay.classList.contains('is-open')) closePalette();
                else openPalette();
            } else if (e.key === 'Escape' && overlay.classList.contains('is-open')) {
                closePalette();
            }
        });

        const triggerBtn = document.getElementById('qfCmdPaletteBtn');
        if (triggerBtn) {
            triggerBtn.addEventListener('click', openPalette);
        }
    }

    // =========================================================================
    // 12. 4-STEP INTERACTIVE SPOTLIGHT GUIDED TOUR
    // =========================================================================
    let activeTourCleanup = null;

    function startQuantFluxTour() {
        if (typeof activeTourCleanup === 'function') {
            activeTourCleanup();
        }

        const STEPS = [
            {
                title: 'Canlı BIST Arama & Borsa Şeridi',
                desc: 'Üstteki BIST şeridinden veya ⌘K komut paletinden tek tıkla hisse seçebilir, arama çubuğuna herhangi bir BIST kodu (ASELS, TUPRS, EREGL) yazıp canlı fiyat ve bilanço çekebilirsiniz.',
                prepare: () => {
                    const topHeader = document.getElementById('qfTopHeader');
                    if (topHeader && topHeader.classList.contains('is-market-wide')) {
                        topHeader.classList.add('is-toolbar-expanded');
                    }
                },
                getTarget: () => document.getElementById('globalSearch') || document.getElementById('qfCmdPaletteBtn') || document.getElementById('quantflux-ticker-tape')
            },
            {
                title: 'Tıklayınca Dönen 3D Analiz Kartları',
                desc: 'KPI kartlarının üzerine gelince 3D manyetik eğim ve holografik parlama aktif olur. Herhangi bir karta tıklayarak arka yüzündeki finansal formülü ve analitik yorumunu inceleyebilirsiniz.',
                prepare: () => {
                    const ov = document.getElementById('view-overview');
                    if (ov && !ov.classList.contains('active') && typeof window.switchView === 'function') {
                        window.switchView('view-overview');
                    }
                },
                getTarget: () => document.querySelector('#view-overview .kpi-grid') || document.querySelector('.kpi-grid')
            },
            {
                title: 'Etkileşimli Ekonometri & Risk Grafikleri',
                desc: 'Chart.js ve Plotly.js tabanlı dinamik grafikler üzerinde gezerek bilanço projeksiyonlarını, Fama-French faktör betalarını, Event Study CAR eğrisini ve Student-t VaR risk dağılımını keşfedin.',
                prepare: () => {
                    const ov = document.getElementById('view-overview');
                    if (ov && !ov.classList.contains('active') && typeof window.switchView === 'function') {
                        window.switchView('view-overview');
                    }
                },
                getTarget: () => document.querySelector('#view-overview .charts-grid .chart-card') || document.querySelector('.chart-card') || document.querySelector('.table-card')
            },
            {
                title: 'BIST-100 Kriz Domino Haritası',
                desc: '100 BIST-100 şirketini canlı Squarified Treemap üzerinde izleyin; kur, faiz, enerji ve talep şoklarıyla 2 dalgalı sektörel domino bulaşmasını anlık simüle edin.',
                prepare: () => {},
                getTarget: () => document.querySelector('.nav-item[data-view="view-domino"]') || document.getElementById('view-domino')
            },
            {
                title: 'BIST Zaman Makinesi (Portföy Yarışı)',
                desc: '1–5 BIST hissesinden kendi portföyünüzü oluşturup gerçek günlük kapanış fiyatlarıyla XU100 endeksine karşı canlı yarıştırın; bilanço olaylarını ve kurumsal performans karnesini inceleyin.',
                prepare: () => {},
                getTarget: () => document.querySelector('.nav-item[data-view="view-timemachine"]') || document.getElementById('view-timemachine')
            },
            {
                title: 'EvalOps Doğrulamalı QuantFlux AI Copilot',
                desc: 'Sağ alttaki kantitatif copilot butonuna tıklayarak aktif hissenin canlı bilançosu, Piotroski/Altman skorları ve kur şoku senaryoları hakkında çok turlu doğal dil analizi yapabilirsiniz.',
                prepare: () => {},
                getTarget: () => document.getElementById('ai-launcher') || document.getElementById('aiReportBtn') || document.querySelector('.portal-topnav')
            }
        ];

        const overlay = document.createElement('div');
        overlay.id = 'quantflux-tour-overlay';

        const highlight = document.createElement('div');
        highlight.id = 'quantflux-tour-highlight';

        const popover = document.createElement('div');
        popover.id = 'quantflux-tour-popover';
        popover.setAttribute('role', 'dialog');
        popover.setAttribute('aria-modal', 'true');
        popover.setAttribute('aria-label', 'QuantFlux Vitrin Turu');

        popover.innerHTML =
            '<div class="qf-tour-top">' +
                '<span class="qf-tour-step-pill" id="qfTourPill">Adım 1 / 4</span>' +
                '<button type="button" class="qf-tour-close" id="qfTourCloseBtn" aria-label="Turu kapat">×</button>' +
            '</div>' +
            '<div class="qf-tour-title" id="qfTourTitle"></div>' +
            '<div class="qf-tour-desc" id="qfTourDesc"></div>' +
            '<div class="qf-tour-footer">' +
                '<div class="qf-tour-dots" id="qfTourDots"></div>' +
                '<div class="qf-tour-actions">' +
                    '<button type="button" class="qf-tour-btn" id="qfTourPrevBtn">Geri</button>' +
                    '<button type="button" class="qf-tour-btn qf-tour-btn-primary" id="qfTourNextBtn">İleri</button>' +
                '</div>' +
            '</div>';

        document.body.appendChild(overlay);
        document.body.appendChild(highlight);
        document.body.appendChild(popover);

        const pillEl = popover.querySelector('#qfTourPill');
        const titleEl = popover.querySelector('#qfTourTitle');
        const descEl = popover.querySelector('#qfTourDesc');
        const dotsEl = popover.querySelector('#qfTourDots');
        const prevBtn = popover.querySelector('#qfTourPrevBtn');
        const nextBtn = popover.querySelector('#qfTourNextBtn');
        const closeBtn = popover.querySelector('#qfTourCloseBtn');

        let stepIdx = 0;

        function positionForTarget(target) {
            const vw = window.innerWidth || 1280;
            const vh = window.innerHeight || 800;
            const pad = 8;

            let rect = target ? target.getBoundingClientRect() : null;
            if (!rect || rect.width === 0 || rect.height === 0) {
                rect = { left: vw / 2 - 140, top: vh / 2 - 50, right: vw / 2 + 140, bottom: vh / 2 + 50, width: 280, height: 100 };
            }

            const hlLeft = Math.max(8, rect.left - pad);
            const hlTop = Math.max(8, rect.top - pad);
            const hlWidth = Math.min(vw - 16, rect.width + pad * 2);
            const hlHeight = Math.min(vh - 16, rect.height + pad * 2);

            highlight.style.left = hlLeft + 'px';
            highlight.style.top = hlTop + 'px';
            highlight.style.width = hlWidth + 'px';
            highlight.style.height = hlHeight + 'px';

            // Smart viewport-safe popover placement
            const popRect = popover.getBoundingClientRect();
            const pw = popRect.width || 340;
            const ph = popRect.height || 210;
            const gap = 14;

            let popTop;
            let popLeft;

            if (hlTop + hlHeight + gap + ph <= vh - 12) {
                // Place below target
                popTop = hlTop + hlHeight + gap;
                popLeft = Math.max(12, Math.min(vw - pw - 12, hlLeft + (hlWidth - pw) / 2));
            } else if (hlTop - gap - ph >= 12) {
                // Place above target
                popTop = hlTop - gap - ph;
                popLeft = Math.max(12, Math.min(vw - pw - 12, hlLeft + (hlWidth - pw) / 2));
            } else if (hlLeft - gap - pw >= 12) {
                // Place to the left (ideal for bottom-right AI launcher)
                popLeft = hlLeft - gap - pw;
                popTop = Math.max(12, Math.min(vh - ph - 12, hlTop + hlHeight - ph));
            } else {
                // Fallback centered near top
                popLeft = Math.max(12, (vw - pw) / 2);
                popTop = Math.max(12, Math.min(vh - ph - 12, 84));
            }

            popover.style.left = popLeft + 'px';
            popover.style.top = popTop + 'px';
        }

        function renderStep() {
            const step = STEPS[stepIdx];
            if (!step) return;
            step.prepare();

            pillEl.textContent = `Adım ${stepIdx + 1} / ${STEPS.length}`;
            titleEl.textContent = step.title;
            descEl.textContent = step.desc;

            dotsEl.innerHTML = STEPS.map((_, i) =>
                `<span class="qf-tour-dot${i === stepIdx ? ' is-active' : ''}"></span>`
            ).join('');

            prevBtn.disabled = stepIdx === 0;
            nextBtn.textContent = stepIdx === STEPS.length - 1 ? 'Bitir ✓' : 'İleri →';

            window.setTimeout(() => {
                const target = step.getTarget();
                if (target && typeof target.scrollIntoView === 'function') {
                    target.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' });
                }
                // Position immediately and again after smooth scroll settles
                positionForTarget(target);
                window.setTimeout(() => positionForTarget(step.getTarget()), 320);
            }, 60);
        }

        function onResize() {
            const step = STEPS[stepIdx];
            if (step) positionForTarget(step.getTarget());
        }

        function onKey(e) {
            if (e.key === 'Escape') {
                cleanup();
            } else if (e.key === 'ArrowRight') {
                if (stepIdx < STEPS.length - 1) {
                    stepIdx++;
                    renderStep();
                } else {
                    cleanup();
                }
            } else if (e.key === 'ArrowLeft' && stepIdx > 0) {
                stepIdx--;
                renderStep();
            }
        }

        function cleanup() {
            window.removeEventListener('resize', onResize);
            document.removeEventListener('keydown', onKey);
            if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
            if (highlight.parentNode) highlight.parentNode.removeChild(highlight);
            if (popover.parentNode) popover.parentNode.removeChild(popover);
            activeTourCleanup = null;
        }

        activeTourCleanup = cleanup;

        prevBtn.addEventListener('click', () => {
            if (stepIdx > 0) {
                stepIdx--;
                renderStep();
            }
        });

        nextBtn.addEventListener('click', () => {
            if (stepIdx < STEPS.length - 1) {
                stepIdx++;
                renderStep();
            } else {
                cleanup();
                if (typeof window.showToast === 'function') {
                    window.showToast('QuantFlux vitrin turu tamamlandı! ⌘K ile tüm kısayollara ulaşabilirsiniz.', 'success');
                }
            }
        });

        closeBtn.addEventListener('click', cleanup);
        overlay.addEventListener('click', cleanup);
        window.addEventListener('resize', onResize, { passive: true });
        document.addEventListener('keydown', onKey);

        renderStep();
    }

    window.startQuantFluxTour = startQuantFluxTour;

    function initTourButton() {
        const tourBtn = document.getElementById('qfTourBtn');
        if (tourBtn && tourBtn.dataset.qfTourBound !== '1') {
            tourBtn.dataset.qfTourBound = '1';
            tourBtn.addEventListener('click', () => {
                const displayPop = document.getElementById('qfDisplayPopover');
                if (displayPop) displayPop.classList.remove('open');
                const displayBtn = document.getElementById('qfDisplayMenuBtn');
                if (displayBtn) displayBtn.setAttribute('aria-expanded', 'false');
                startQuantFluxTour();
            });
        }
    }

    // =========================================================================
    // 13. SIDEBAR COLLAPSE, HEADER POPOVERS & CONTEXTUAL STOCK BAR
    // =========================================================================
    function initShellChrome() {
        const SIDEBAR_STORAGE_KEY = 'quantflux_sidebar_collapsed';
        const collapseBtn = document.getElementById('sidebarCollapseBtn');
        const mobileOpenBtn = document.getElementById('mobileSidebarBtn');
        const sidebar = document.getElementById('qfSidebar') || document.querySelector('.sidebar');

        function isNarrowViewport() {
            return (window.innerWidth || 1280) <= 820;
        }

        function triggerLayoutReflow() {
            window.setTimeout(() => {
                window.dispatchEvent(new Event('resize'));
            }, 260);
        }

        function setSidebarCollapsed(collapsed, persist) {
            const next = Boolean(collapsed);
            document.body.classList.toggle('qf-sidebar-collapsed', next);
            if (collapseBtn) {
                collapseBtn.setAttribute('aria-expanded', String(!next));
                collapseBtn.title = next ? 'Kenar çubuğunu genişlet' : 'Kenar çubuğunu daralt';
            }
            if (persist) {
                try {
                    localStorage.setItem(SIDEBAR_STORAGE_KEY, next ? '1' : '0');
                } catch (e) {}
            }
            triggerLayoutReflow();
        }

        // Restore saved desktop sidebar state
        try {
            if (!isNarrowViewport() && localStorage.getItem(SIDEBAR_STORAGE_KEY) === '1') {
                setSidebarCollapsed(true, false);
            }
        } catch (e) {}

        // Create mobile drawer backdrop once
        let backdrop = document.getElementById('qfSidebarBackdrop');
        if (!backdrop && sidebar) {
            backdrop = document.createElement('div');
            backdrop.id = 'qfSidebarBackdrop';
            backdrop.className = 'qf-sidebar-backdrop';
            backdrop.addEventListener('click', () => {
                document.body.classList.remove('qf-sidebar-mobile-open');
            });
            document.body.appendChild(backdrop);
        }

        function toggleSidebar() {
            if (isNarrowViewport()) {
                document.body.classList.toggle('qf-sidebar-mobile-open');
            } else {
                const next = !document.body.classList.contains('qf-sidebar-collapsed');
                setSidebarCollapsed(next, true);
            }
        }

        if (collapseBtn) {
            collapseBtn.addEventListener('click', toggleSidebar);
        }
        if (mobileOpenBtn) {
            mobileOpenBtn.addEventListener('click', toggleSidebar);
        }

        // Secondary page sidebar section anchors: highlight active item & close mobile drawer
        if (sidebar) {
            sidebar.querySelectorAll('.nav-item').forEach((link) => {
                link.addEventListener('click', () => {
                    if (isNarrowViewport()) {
                        document.body.classList.remove('qf-sidebar-mobile-open');
                    }
                    const href = link.getAttribute('href') || '';
                    if (href.startsWith('#') && !link.hasAttribute('data-view')) {
                        sidebar.querySelectorAll('.nav-item').forEach((n) => n.classList.remove('active'));
                        link.classList.add('active');
                    }
                });
            });
        }

        // Header Popovers (Display Settings & CSV/Data)
        const displayBtn = document.getElementById('qfDisplayMenuBtn');
        const displayPop = document.getElementById('qfDisplayPopover');
        const csvBtn = document.getElementById('csvDataMenuBtn');
        const csvPop = document.getElementById('csvDataPopover');
        const notifPop = document.getElementById('notificationPopover');

        function closeAllHeaderPopovers(exceptEl) {
            [
                { btn: displayBtn, pop: displayPop },
                { btn: csvBtn, pop: csvPop }
            ].forEach(({ btn, pop }) => {
                if (pop && pop !== exceptEl) {
                    pop.classList.remove('open');
                    if (btn) btn.setAttribute('aria-expanded', 'false');
                }
            });
            if (notifPop && notifPop !== exceptEl) {
                notifPop.classList.remove('open');
            }
        }

        function bindPopover(btn, pop) {
            if (!btn || !pop) return;
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                const willOpen = !pop.classList.contains('open');
                closeAllHeaderPopovers(willOpen ? pop : null);
                pop.classList.toggle('open', willOpen);
                btn.setAttribute('aria-expanded', String(willOpen));
            });
            pop.addEventListener('click', (e) => e.stopPropagation());
        }

        bindPopover(displayBtn, displayPop);
        bindPopover(csvBtn, csvPop);

        document.addEventListener('click', () => closeAllHeaderPopovers(null));
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                closeAllHeaderPopovers(null);
                document.body.classList.remove('qf-sidebar-mobile-open');
            }
        });

        // Close CSV popover once sample download or file upload is triggered
        const sampleLink = document.getElementById('downloadSampleBtn');
        if (sampleLink && csvPop) {
            sampleLink.addEventListener('click', () => {
                csvPop.classList.remove('open');
                if (csvBtn) csvBtn.setAttribute('aria-expanded', 'false');
            });
        }
        const uploadInput = document.getElementById('dataset-upload');
        if (uploadInput && csvPop) {
            uploadInput.addEventListener('change', () => {
                csvPop.classList.remove('open');
                if (csvBtn) csvBtn.setAttribute('aria-expanded', 'false');
            });
        }

        // Bind 1-click Ticker Restore Button in Header (visible when ticker tape is hidden)
        const tickerRestoreBtn = document.getElementById('qfTickerToggleBtn');
        if (tickerRestoreBtn) {
            tickerRestoreBtn.addEventListener('click', () => {
                if (typeof window.setQuantFluxTickerVisible === 'function') {
                    const currentlyHidden = document.body.classList.contains('qf-ticker-hidden');
                    window.setQuantFluxTickerVisible(currentlyHidden, false);
                }
            });
        }

        // Bind Display Popover Toggles (Ticker Visible, Ticker Pause, FX Enabled)
        const tickerVisToggle = document.getElementById('qfTickerVisibleToggle');
        if (tickerVisToggle) {
            tickerVisToggle.checked = !document.body.classList.contains('qf-ticker-hidden');
            tickerVisToggle.addEventListener('change', () => {
                if (typeof window.setQuantFluxTickerVisible === 'function') {
                    window.setQuantFluxTickerVisible(tickerVisToggle.checked, false);
                }
            });
        }

        const tickerPauseToggle = document.getElementById('qfTickerPauseToggle');
        if (tickerPauseToggle) {
            const tapeEl = document.getElementById('quantflux-ticker-tape');
            tickerPauseToggle.checked = Boolean(tapeEl && tapeEl.classList.contains('is-paused'));
            tickerPauseToggle.addEventListener('change', () => {
                if (typeof window.setQuantFluxTickerPaused === 'function') {
                    window.setQuantFluxTickerPaused(tickerPauseToggle.checked);
                }
            });
        }

        const fxToggle = document.getElementById('qfFxEnabledToggle');
        if (fxToggle) {
            fxToggle.checked = isFxEnabled();
            fxToggle.addEventListener('change', () => {
                setFxEnabled(fxToggle.checked, false);
            });
            window.addEventListener('qf:fx-toggle', (e) => {
                if (e.detail && typeof e.detail.enabled === 'boolean') {
                    fxToggle.checked = e.detail.enabled;
                }
            });
        }

        // Market-Wide View Stock Bar Toggle (#qfStockBarToggleBtn)
        const stockBarBtn = document.getElementById('qfStockBarToggleBtn');
        const topHeader = document.getElementById('qfTopHeader');
        if (stockBarBtn && topHeader) {
            stockBarBtn.addEventListener('click', () => {
                const expanded = topHeader.classList.toggle('is-toolbar-expanded');
                stockBarBtn.setAttribute('aria-expanded', String(expanded));
                if (expanded) {
                    const searchEl = document.getElementById('searchInput');
                    if (searchEl) window.setTimeout(() => searchEl.focus(), 60);
                }
            });
        }

        // Sync Stock Chip Label with active ticker
        const stockChipLabel = document.getElementById('qfStockChipLabel');
        const companySel = document.getElementById('companySelector');
        function syncStockChipLabel() {
            if (!stockChipLabel) return;
            const active = (window.QuantData && window.QuantData.activeTicker)
                || (companySel && companySel.value)
                || 'THYAO';
            if (active && active !== 'CUSTOM') {
                stockChipLabel.textContent = String(active).toUpperCase();
            } else if (active === 'CUSTOM') {
                stockChipLabel.textContent = 'CSV';
            }
        }
        if (companySel) {
            syncStockChipLabel();
            companySel.addEventListener('change', syncStockChipLabel);
            const statusBadge = document.getElementById('uploadStatusBadge');
            if (statusBadge) {
                const obs = new MutationObserver(syncStockChipLabel);
                obs.observe(statusBadge, { childList: true, characterData: true, subtree: true });
            }
        }
    }

    // =========================================================================
    // BOOTSTRAP
    // =========================================================================
    function bootFx() {
        if (!fxEnabled) {
            document.body.classList.add('qf-fx-off');
        }
        initAuroraAndScrollLaser();
        initCanvasAndSpotlight();
        initFlipFormulaCards();
        initCardSpotlights();
        initHoloSheen();
        initMagneticTilt();
        initMagneticButtons();
        initBistTickerTape();
        initShellChrome();
        initCommandPalette();
        initTourButton();
        initMetricCounters();
        initViewTransitionsAndScrollReveal();
        playQuantFluxBootSplash(false);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', bootFx);
    } else {
        bootFx();
    }
})();
