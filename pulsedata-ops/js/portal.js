// QuantFlux 4-Sayfalık Web Portalı Ortak Etkileşim Betiği (portal.js)

function portalEscapeHtml(val) {
    if (typeof window.escapeHtml === 'function') return window.escapeHtml(val);
    if (val === null || val === undefined) return '';
    return String(val)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

document.addEventListener('DOMContentLoaded', () => {
    if (window.lucide) {
        lucide.createIcons();
    }

    // 1. Sayfalar Arası Senkronize Tema Yönetimi (localStorage)
    const savedTheme = localStorage.getItem('quantflux_theme') || 'dark';
    document.body.setAttribute('data-theme', savedTheme);
    const themeSelector = document.getElementById('themeSelector');
    if (themeSelector) {
        themeSelector.value = savedTheme;
        themeSelector.addEventListener('change', (e) => {
            const val = e.target.value;
            document.body.setAttribute('data-theme', val);
            localStorage.setItem('quantflux_theme', val);
        });
    }

    // 2. Bildirim (Toast) Yardımcısı (eğer app.js yüklü değilse)
    if (typeof window.showToast !== 'function') {
        window.showToast = function (message, type = 'info') {
            const container = document.getElementById('toastContainer');
            if (!container) return;
            const toast = document.createElement('div');
            toast.className = 'toast';
            const iconName = type === 'success' ? 'check-circle' : (type === 'warning' ? 'alert-triangle' : 'info');
            const iconColor = type === 'success' ? 'text-emerald' : (type === 'warning' ? 'text-amber' : 'text-cyan');
            toast.innerHTML = `<i data-lucide="${iconName}" class="${iconColor}"></i> <span>${portalEscapeHtml(message)}</span>`;
            container.appendChild(toast);
            if (window.lucide) lucide.createIcons();
            setTimeout(() => {
                toast.style.animation = 'fadeOut 0.3s forwards';
                setTimeout(() => toast.remove(), 300);
            }, 3200);
        };
    }

    // 3. PİYASALAR SAYFASI (piyasalar.html) — BIST-100 Canlı Tarayıcı, Filtreleme, Sıralama ve Iframe Geçişi
    const marketTableBody = document.getElementById('bistComparisonBody');
    if (marketTableBody) {
        const OFFLINE_CORE_READY = new Set(['THYAO', 'PGSUS', 'KCHOL', 'AGHOL', 'BERA']);

        function foldTurkishText(val) {
            return String(val || '')
                .replace(/İ/g, 'i')
                .replace(/I/g, 'i')
                .toLowerCase()
                .replace(/\u0307/g, '')
                .replace(/ş/g, 's')
                .replace(/ğ/g, 'g')
                .replace(/ü/g, 'u')
                .replace(/ö/g, 'o')
                .replace(/ç/g, 'c')
                .replace(/ı/g, 'i');
        }

        function formatPriceTR(val) {
            const num = Number(val);
            if (!Number.isFinite(num)) return '--';
            return num.toLocaleString('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
        }

        function formatTimestampTR(isoStr) {
            if (!isoStr) return null;
            const d = new Date(isoStr);
            if (Number.isNaN(d.getTime())) return isoStr;
            return d.toLocaleString('tr-TR', {
                day: '2-digit',
                month: '2-digit',
                year: 'numeric',
                hour: '2-digit',
                minute: '2-digit',
            });
        }

        function normalizeCompanyRow(raw, isOfflineFallback) {
            const ticker = String(raw.ticker || '').trim().toUpperCase();
            const rawPrice = raw.price !== undefined && raw.price !== null ? Number(raw.price) : Number(raw.fallback_price);
            const rawChange = raw.daily_change_pct !== undefined && raw.daily_change_pct !== null
                ? Number(raw.daily_change_pct)
                : null;
            const rawVol = raw.daily_volume !== undefined && raw.daily_volume !== null
                ? Number(raw.daily_volume)
                : null;

            return {
                ticker,
                name: String(raw.name || ticker),
                sector: String(raw.sector || 'BIST'),
                bist30: Boolean(raw.bist30),
                price: Number.isFinite(rawPrice) && rawPrice > 0 ? rawPrice : 0,
                daily_change_pct: rawChange !== null && Number.isFinite(rawChange) ? rawChange : null,
                daily_volume: rawVol !== null && Number.isFinite(rawVol) ? rawVol : null,
                has_full_data: isOfflineFallback ? OFFLINE_CORE_READY.has(ticker) : Boolean(raw.has_full_data),
                price_bars_count: Number(raw.price_bars_count) || 0,
                quote_source: raw.quote_source || 'REFERANS',
                quote_updated_at: raw.quote_updated_at || null,
            };
        }

        function buildOfflineFallbackRows() {
            const source = typeof window.getBist100Universe === 'function'
                ? window.getBist100Universe()
                : (Array.isArray(window.QUANTFLUX_BIST100) ? window.QUANTFLUX_BIST100 : []);
            return source.map(item => normalizeCompanyRow(item, true));
        }

        let marketRows = buildOfflineFallbackRows();
        let dataMode = 'offline';
        let latestUpdatedAt = null;
        let quickFilter = 'ALL'; // 'ALL' | 'BIST30' | 'FULL_DATA'
        let sortField = null;    // null | 'ticker' | 'name' | 'sector' | 'price' | 'daily_change_pct' | 'has_full_data'
        let sortAsc = true;

        const searchInput = document.getElementById('marketSearchInput');
        const sectorFilter = document.getElementById('marketSectorFilter');
        const syncQuotesBtn = document.getElementById('syncBist100QuotesBtn');
        const lastUpdatedEl = document.getElementById('bist100LastUpdated');
        const quickPillButtons = document.querySelectorAll('[data-quick-filter]');

        function populateSectorDropdown() {
            if (!sectorFilter) return;
            const prevValue = sectorFilter.value || 'ALL';
            const sectorCounts = new Map();
            marketRows.forEach(r => {
                sectorCounts.set(r.sector, (sectorCounts.get(r.sector) || 0) + 1);
            });
            const uniqueSectors = Array.from(sectorCounts.keys()).sort((a, b) => a.localeCompare(b, 'tr'));

            sectorFilter.innerHTML = '';
            const allOpt = document.createElement('option');
            allOpt.value = 'ALL';
            allOpt.textContent = `Tüm Sektörler (${marketRows.length})`;
            sectorFilter.appendChild(allOpt);

            uniqueSectors.forEach(sec => {
                const opt = document.createElement('option');
                opt.value = sec;
                opt.textContent = `${sec} (${sectorCounts.get(sec)})`;
                sectorFilter.appendChild(opt);
            });

            if (prevValue !== 'ALL' && sectorCounts.has(prevValue)) {
                sectorFilter.value = prevValue;
            } else {
                sectorFilter.value = 'ALL';
            }
        }

        function updateSummaryKpisAndPills() {
            const total = marketRows.length;
            const bist30Count = marketRows.filter(r => r.bist30).length;
            const readyCount = marketRows.filter(r => r.has_full_data).length;
            const liveCount = marketRows.filter(r => r.quote_source === 'CANLI BIST').length;

            let advancers = 0;
            let decliners = 0;
            let withChange = 0;
            marketRows.forEach(r => {
                if (r.daily_change_pct !== null) {
                    withChange += 1;
                    if (r.daily_change_pct > 0) advancers += 1;
                    else if (r.daily_change_pct < 0) decliners += 1;
                }
            });

            const kpiTotalEl = document.getElementById('kpiTotalCompanies');
            const kpiSourceBadge = document.getElementById('kpiTotalSourceBadge');
            const kpiBist30El = document.getElementById('kpiBist30Count');
            const kpiBist30Badge = document.getElementById('kpiBist30ShareBadge');
            const kpiAdvDecEl = document.getElementById('kpiAdvDecCount');
            const kpiBreadthBadge = document.getElementById('kpiBreadthBadge');
            const kpiReadyEl = document.getElementById('kpiReadyCount');
            const kpiReadyBadge = document.getElementById('kpiReadyBadge');

            if (kpiTotalEl) kpiTotalEl.textContent = String(total);
            if (kpiSourceBadge) {
                if (liveCount > 0) {
                    kpiSourceBadge.className = 'trend positive';
                    kpiSourceBadge.textContent = `${liveCount} Canlı BIST`;
                } else {
                    kpiSourceBadge.className = 'trend neutral';
                    kpiSourceBadge.textContent = dataMode === 'api' ? 'Referans Fiyat' : 'Çevrimdışı Dizin';
                }
            }
            if (kpiBist30El) kpiBist30El.textContent = String(bist30Count);
            if (kpiBist30Badge) {
                const share = total > 0 ? Math.round((bist30Count / total) * 100) : 0;
                kpiBist30Badge.textContent = `Ana Endeks (%${share})`;
            }
            if (kpiAdvDecEl) {
                if (withChange > 0) {
                    kpiAdvDecEl.innerHTML = `<span class="bist-chg-up">${portalEscapeHtml(advancers)} ▲</span> <span class="bist-kpi-sep">/</span> <span class="bist-chg-down">${portalEscapeHtml(decliners)} ▼</span>`;
                } else {
                    kpiAdvDecEl.textContent = '0 ▲ / 0 ▼';
                }
            }
            if (kpiBreadthBadge) {
                if (withChange > 0) {
                    kpiBreadthBadge.className = advancers >= decliners ? 'trend positive' : 'trend negative';
                    kpiBreadthBadge.textContent = `${withChange} Hisse Akışı`;
                } else {
                    kpiBreadthBadge.className = 'trend neutral';
                    kpiBreadthBadge.textContent = 'Canlı Güncelleme Bekliyor';
                }
            }
            if (kpiReadyEl) kpiReadyEl.textContent = `${readyCount} / ${total}`;
            if (kpiReadyBadge) {
                kpiReadyBadge.textContent = readyCount > 0 ? 'Bilanço + Risk Aktif' : 'Bilanço Bekleniyor';
            }

            const pillAll = document.getElementById('pillFilterAll');
            const pillBist30 = document.getElementById('pillFilterBist30');
            const pillReady = document.getElementById('pillFilterReady');
            if (pillAll) pillAll.textContent = `Tümü (${total})`;
            if (pillBist30) pillBist30.textContent = `BIST 30 (${bist30Count})`;
            if (pillReady) pillReady.textContent = `Analizi Hazır (${readyCount})`;

            if (lastUpdatedEl) {
                if (dataMode === 'api') {
                    const tsText = formatTimestampTR(latestUpdatedAt);
                    lastUpdatedEl.textContent = tsText
                        ? `Son Canlı Güncelleme: ${tsText} (${liveCount}/${total} canlı)`
                        : `API Bağlı · ${liveCount}/${total} canlı fiyat`;
                } else {
                    lastUpdatedEl.textContent = 'Çevrimdışı Referans Evreni (100 Hisse)';
                }
            }
        }

        function updateSortHeaderIndicators() {
            document.querySelectorAll('.bist100-table .sortable-th').forEach(th => {
                const field = th.getAttribute('data-sort');
                const indicator = th.querySelector('.sort-indicator');
                if (field === sortField) {
                    th.classList.add('sort-active');
                    if (indicator) indicator.textContent = sortAsc ? '▲' : '▼';
                } else {
                    th.classList.remove('sort-active');
                    if (indicator) indicator.textContent = '⇅';
                }
            });
        }

        function renderDailyChangeHtml(val) {
            if (val === null || val === undefined || !Number.isFinite(Number(val))) {
                return '<span class="bist-chg bist-chg-na">—</span>';
            }
            const num = Number(val);
            if (num > 0) {
                return `<span class="bist-chg bist-chg-up">▲ +%${portalEscapeHtml(num.toFixed(2))}</span>`;
            }
            if (num < 0) {
                return `<span class="bist-chg bist-chg-down">▼ -%${portalEscapeHtml(Math.abs(num).toFixed(2))}</span>`;
            }
            return '<span class="bist-chg bist-chg-flat">• %0.00</span>';
        }

        function renderMarketTable() {
            const rawQuery = (searchInput ? searchInput.value : '').trim();
            const qFolded = foldTurkishText(rawQuery);
            const selectedSector = sectorFilter ? sectorFilter.value : 'ALL';

            const filtered = marketRows.filter(r => {
                if (quickFilter === 'BIST30' && !r.bist30) return false;
                if (quickFilter === 'FULL_DATA' && !r.has_full_data) return false;
                if (selectedSector !== 'ALL' && r.sector !== selectedSector) return false;
                if (qFolded) {
                    const hay = `${foldTurkishText(r.ticker)} ${foldTurkishText(r.name)} ${foldTurkishText(r.sector)}`;
                    if (!hay.includes(qFolded)) return false;
                }
                return true;
            });

            if (sortField) {
                filtered.sort((a, b) => {
                    const va = a[sortField];
                    const vb = b[sortField];

                    // Keep null/undefined values cleanly at the bottom regardless of sort direction
                    const aNull = va === null || va === undefined;
                    const bNull = vb === null || vb === undefined;
                    if (aNull && bNull) return a.ticker.localeCompare(b.ticker, 'tr');
                    if (aNull) return 1;
                    if (bNull) return -1;

                    if (typeof va === 'boolean' && typeof vb === 'boolean') {
                        const diff = Number(va) - Number(vb);
                        return diff !== 0 ? (sortAsc ? diff : -diff) : a.ticker.localeCompare(b.ticker, 'tr');
                    }
                    if (typeof va === 'string' && typeof vb === 'string') {
                        const cmp = va.localeCompare(vb, 'tr');
                        return cmp !== 0 ? (sortAsc ? cmp : -cmp) : a.ticker.localeCompare(b.ticker, 'tr');
                    }
                    const numDiff = Number(va) - Number(vb);
                    return numDiff !== 0 ? (sortAsc ? numDiff : -numDiff) : a.ticker.localeCompare(b.ticker, 'tr');
                });
            }

            marketTableBody.innerHTML = '';

            if (filtered.length === 0) {
                const emptyTr = document.createElement('tr');
                emptyTr.innerHTML = `
                    <td colspan="7" class="bist-empty-cell">
                        Filtre kriterlerine uyan BIST-100 şirketi bulunamadı. Arama metnini veya sektör seçimini temizleyebilirsiniz.
                    </td>
                `;
                marketTableBody.appendChild(emptyTr);
            } else {
                const frag = document.createDocumentFragment();
                filtered.forEach(r => {
                    const tr = document.createElement('tr');
                    const bist30Badge = r.bist30
                        ? '<span class="bist30-mini-badge">BIST30</span>'
                        : '';
                    const statusBadge = r.has_full_data
                        ? '<span class="bist-status-badge status-ready">Hazır</span>'
                        : '<span class="bist-status-badge status-fetchable">Canlı Çekilebilir</span>';
                    const sourceDot = r.quote_source === 'CANLI BIST'
                        ? '<span class="bist-price-live-dot" title="Canlı BIST verisi"></span>'
                        : '';
                    const analyzeHref = `index.html?ticker=${encodeURIComponent(r.ticker)}`;

                    tr.innerHTML = `
                        <td class="bist-ticker-cell">
                            <div class="bist-ticker-wrap">
                                <span class="bist-ticker-code">${portalEscapeHtml(r.ticker)}</span>
                                ${bist30Badge}
                            </div>
                        </td>
                        <td class="bist-name-cell">${portalEscapeHtml(r.name)}</td>
                        <td><span class="cluster-ticker-tag">${portalEscapeHtml(r.sector)}</span></td>
                        <td class="bist-price-cell text-right">${sourceDot}₺${portalEscapeHtml(formatPriceTR(r.price))}</td>
                        <td class="text-right">${renderDailyChangeHtml(r.daily_change_pct)}</td>
                        <td>${statusBadge}</td>
                        <td class="text-right">
                            <a href="${portalEscapeHtml(analyzeHref)}" class="bist-analyze-link">Terminalde Analiz Et →</a>
                        </td>
                    `;
                    frag.appendChild(tr);
                });
                marketTableBody.appendChild(frag);
            }

            // Update tfoot summary for active filtered rows
            const countEl = document.getElementById('tfootCount');
            const avgPriceEl = document.getElementById('tfootAvgPrice');
            const avgChangeEl = document.getElementById('tfootAvgChange');
            const readySummaryEl = document.getElementById('tfootReadySummary');
            const sourceBadgeEl = document.getElementById('tfootSourceBadge');

            const filteredCount = filtered.length;
            if (countEl) {
                countEl.textContent = `${filteredCount} / ${marketRows.length} Şirket Listelendi — Filtre Ortalamaları:`;
            }
            if (avgPriceEl) {
                if (filteredCount > 0) {
                    const sumPx = filtered.reduce((acc, item) => acc + (Number(item.price) || 0), 0);
                    avgPriceEl.textContent = `Ort. ₺${formatPriceTR(sumPx / filteredCount)}`;
                } else {
                    avgPriceEl.textContent = '--';
                }
            }
            if (avgChangeEl) {
                const withChg = filtered.filter(item => item.daily_change_pct !== null);
                if (withChg.length > 0) {
                    const avgChg = withChg.reduce((acc, item) => acc + item.daily_change_pct, 0) / withChg.length;
                    avgChangeEl.innerHTML = renderDailyChangeHtml(avgChg);
                } else {
                    avgChangeEl.textContent = '--';
                }
            }
            if (readySummaryEl) {
                const readyInFilter = filtered.filter(item => item.has_full_data).length;
                readySummaryEl.textContent = `${readyInFilter} Hazır · ${filteredCount - readyInFilter} Çekilebilir`;
            }
            if (sourceBadgeEl) {
                const liveInFilter = filtered.filter(item => item.quote_source === 'CANLI BIST').length;
                sourceBadgeEl.textContent = liveInFilter > 0 ? `CANLI BIST (${liveInFilter})` : 'REFERANS';
            }

            updateSortHeaderIndicators();
        }

        async function loadBist100Universe() {
            if (window.location.protocol !== 'file:') {
                try {
                    const resp = await fetch('/api/bist100', { headers: { Accept: 'application/json' } });
                    if (resp.ok) {
                        const payload = await resp.json();
                        if (payload && Array.isArray(payload.companies) && payload.companies.length > 0) {
                            marketRows = payload.companies.map(item => normalizeCompanyRow(item, false));
                            dataMode = 'api';
                            latestUpdatedAt = payload.quote_updated_at || null;
                        }
                    }
                } catch (_err) {
                    // Server unreachable: silently keep window.QUANTFLUX_BIST100 fallback
                }
            }
            populateSectorDropdown();
            updateSummaryKpisAndPills();
            renderMarketTable();
        }

        if (searchInput) searchInput.addEventListener('input', renderMarketTable);
        if (sectorFilter) sectorFilter.addEventListener('change', renderMarketTable);

        quickPillButtons.forEach(btn => {
            btn.addEventListener('click', () => {
                quickFilter = btn.getAttribute('data-quick-filter') || 'ALL';
                quickPillButtons.forEach(b => b.classList.toggle('active', b === btn));
                renderMarketTable();
            });
        });

        document.querySelectorAll('.bist100-table .sortable-th').forEach(th => {
            th.addEventListener('click', () => {
                const field = th.getAttribute('data-sort');
                if (!field) return;
                if (sortField === field) {
                    sortAsc = !sortAsc;
                } else {
                    sortField = field;
                    sortAsc = (field === 'ticker' || field === 'name' || field === 'sector');
                }
                renderMarketTable();
            });
        });

        if (syncQuotesBtn) {
            syncQuotesBtn.addEventListener('click', async () => {
                if (window.location.protocol === 'file:') {
                    window.showToast('Canlı BIST-100 güncellemesi için uygulamayı FastAPI sunucusu üzerinden açın.', 'warning');
                    return;
                }
                if (syncQuotesBtn.disabled) return;

                syncQuotesBtn.disabled = true;
                syncQuotesBtn.classList.add('is-loading');
                const originalHtml = syncQuotesBtn.innerHTML;
                syncQuotesBtn.innerHTML = '<span class="bist-btn-spinner" aria-hidden="true"></span><span>Canlı Fiyatlar Çekiliyor...</span>';

                try {
                    const resp = await fetch('/api/pipeline/sync-bist100-quotes', {
                        method: 'POST',
                        headers: { Accept: 'application/json' },
                    });
                    if (!resp.ok) {
                        throw new Error(`HTTP ${resp.status}`);
                    }
                    const summary = await resp.json();
                    await loadBist100Universe();

                    const updated = Number(summary.updated_count) || 0;
                    const total = Number(summary.total_tickers) || marketRows.length;
                    const failed = Number(summary.failed_count) || 0;

                    if (updated > 0) {
                        const failNote = failed > 0 ? ` (${failed} hisse atlandı)` : '';
                        window.showToast(`${updated} / ${total} BIST-100 hissesi canlı fiyatlarla güncellendi${failNote}.`, 'success');
                    } else {
                        window.showToast('Canlı fiyat çekilemedi; mevcut referans fiyatlar gösteriliyor.', 'warning');
                    }
                } catch (_err) {
                    window.showToast('Sunucuya veya Yahoo Finance akışına ulaşılamadı; çevrimdışı veriler korunuyor.', 'warning');
                } finally {
                    syncQuotesBtn.disabled = false;
                    syncQuotesBtn.classList.remove('is-loading');
                    syncQuotesBtn.innerHTML = originalHtml;
                    if (window.lucide) lucide.createIcons();
                }
            });
        }

        // Initial render from local BIST-100 directory, then hydrate live from /api/bist100
        populateSectorDropdown();
        updateSummaryKpisAndPills();
        renderMarketTable();
        loadBist100Universe();

        // Iframe switcher on piyasalar.html
        const marketIframe = document.getElementById('marketLiveIframe');
        document.querySelectorAll('[data-frame-src]').forEach(btn => {
            btn.addEventListener('click', () => {
                document.querySelectorAll('[data-frame-src]').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                if (marketIframe) {
                    marketIframe.src = btn.getAttribute('data-frame-src');
                }
            });
        });
    }

    // 4. AKADEMİ & MEDYA SAYFASI (akademi.html) — Video, Ses ve Galeri Etkileşimleri
    const promoVideo = document.getElementById('quantPromoVideo');
    if (promoVideo) {
        document.querySelectorAll('[data-seek]').forEach(btn => {
            btn.addEventListener('click', () => {
                const sec = parseFloat(btn.getAttribute('data-seek')) || 0;
                promoVideo.currentTime = sec;
                promoVideo.play().catch(() => {});
                document.querySelectorAll('[data-seek]').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                window.showToast(`Video ${sec}. saniyeye (${btn.textContent.trim()}) sarıldı.`, 'info');
            });
        });

        const speedSelect = document.getElementById('videoSpeedSelect');
        if (speedSelect) {
            speedSelect.addEventListener('change', (e) => {
                promoVideo.playbackRate = parseFloat(e.target.value) || 1.0;
                window.showToast(`Oynatma hızı ${e.target.value}x olarak ayarlandı.`, 'info');
            });
        }
    }

    // Transcript toggle
    const toggleTranscriptBtn = document.getElementById('toggleTranscriptBtn');
    const transcriptBox = document.getElementById('audioTranscriptBox');
    if (toggleTranscriptBtn && transcriptBox) {
        toggleTranscriptBtn.addEventListener('click', () => {
            const isHidden = transcriptBox.style.display === 'none';
            transcriptBox.style.display = isHidden ? 'block' : 'none';
            toggleTranscriptBtn.textContent = isHidden ? 'Bülten Metnini Gizle' : 'Bülten Metnini Göster';
        });
    }

    // Gallery Lightbox
    const lightbox = document.getElementById('imageLightbox');
    const lightboxImg = document.getElementById('lightboxImg');
    const lightboxTitle = document.getElementById('lightboxTitle');
    const lightboxClose = document.getElementById('lightboxClose');
    if (lightbox && lightboxImg) {
        document.querySelectorAll('.gallery-figure').forEach(fig => {
            fig.addEventListener('click', () => {
                const img = fig.querySelector('img');
                const title = fig.querySelector('strong');
                if (img) {
                    lightboxImg.src = img.src;
                    lightboxImg.alt = img.alt;
                }
                if (lightboxTitle && title) {
                    lightboxTitle.textContent = title.textContent;
                }
                lightbox.classList.add('active');
            });
        });
        if (lightboxClose) {
            lightboxClose.addEventListener('click', () => lightbox.classList.remove('active'));
        }
        lightbox.addEventListener('click', (e) => {
            if (e.target === lightbox) lightbox.classList.remove('active');
        });
    }

    // 5. İLETİŞİM & ANALİZ TALEBİ SAYFASI (iletisim.html) — Form Doğrulama ve Talep Tablosu
    const requestForm = document.getElementById('analysisRequestForm');
    const riskRange = document.getElementById('riskAppetite');
    const riskRangeVal = document.getElementById('riskAppetiteVal');
    if (riskRange && riskRangeVal) {
        riskRange.addEventListener('input', () => {
            const v = Number(riskRange.value);
            const label = v <= 3 ? 'Düşük Risk (Defansif)' : (v <= 7 ? 'Orta Risk (Dengeli)' : 'Yüksek Risk (Agresif)');
            riskRangeVal.textContent = `${v} / 10 — ${label}`;
        });
    }

    const requestsTableBody = document.getElementById('submittedRequestsBody');
    const clearRequestsBtn = document.getElementById('clearRequestsBtn');
    const STORAGE_KEY = 'quantflux_analysis_requests';

    function loadRequests() {
        try {
            const raw = localStorage.getItem(STORAGE_KEY);
            if (raw) return JSON.parse(raw);
        } catch (e) {}
        return [
            {
                id: 'QF-2026-101',
                name: 'Bera Yolcu',
                email: 'bera@quantflux.io',
                company: 'THYAO - Türk Hava Yolları',
                type: 'Tam Kantitatif Paket',
                risk: '7/10',
                date: '2026-11-28',
                status: 'Onaylandı'
            }
        ];
    }

    function renderRequestsTable() {
        if (!requestsTableBody) return;
        const list = loadRequests();
        requestsTableBody.innerHTML = '';
        list.forEach(item => {
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td style="font-family:monospace; color:var(--color-cyan); font-weight:700;">${portalEscapeHtml(item.id)}</td>
                <td style="font-weight:600;">${portalEscapeHtml(item.name)}</td>
                <td>${portalEscapeHtml(item.company)}</td>
                <td>${portalEscapeHtml(item.type)}</td>
                <td style="font-family:monospace;">${portalEscapeHtml(item.risk)}</td>
                <td style="font-family:monospace;">${portalEscapeHtml(item.date)}</td>
                <td><span class="badge-signal signal-buy">${portalEscapeHtml(item.status)}</span></td>
            `;
            requestsTableBody.appendChild(tr);
        });
    }

    if (requestsTableBody) {
        renderRequestsTable();
    }

    if (clearRequestsBtn) {
        clearRequestsBtn.addEventListener('click', () => {
            localStorage.removeItem(STORAGE_KEY);
            renderRequestsTable();
            window.showToast('Kayıtlı analiz talepleri varsayılan duruma sıfırlandı.', 'warning');
        });
    }

    if (requestForm) {
        requestForm.addEventListener('submit', (e) => {
            e.preventDefault();
            const fullName = document.getElementById('reqFullName').value.trim();
            const email = document.getElementById('reqEmail').value.trim();
            const company = document.getElementById('reqCompany').value;
            const targetDate = document.getElementById('reqDate').value || '2026-11-28';
            const selectedRadio = requestForm.querySelector('input[name="analysisType"]:checked');
            const analysisType = selectedRadio ? selectedRadio.value : 'Temel Analiz';
            const riskScore = riskRange ? `${riskRange.value}/10` : '5/10';
            const kvkk = document.getElementById('chkKvkk');

            if (!fullName || !email) {
                window.showToast('Lütfen Ad Soyad ve E-posta alanlarını eksiksiz doldurun.', 'warning');
                return;
            }
            if (kvkk && !kvkk.checked) {
                window.showToast('Devam etmek için bilgilendirme onay kutusunu işaretlemelisiniz.', 'warning');
                return;
            }

            const existing = loadRequests();
            const newItem = {
                id: `QF-2026-${100 + existing.length + 1}`,
                name: fullName,
                email: email,
                company: company,
                type: analysisType,
                risk: riskScore,
                date: targetDate,
                status: 'Kuyruğa Alındı'
            };
            existing.unshift(newItem);
            localStorage.setItem(STORAGE_KEY, JSON.stringify(existing));
            renderRequestsTable();

            const feedback = document.getElementById('formFeedbackBanner');
            if (feedback) {
                feedback.style.display = 'flex';
                feedback.innerHTML = `<i data-lucide="check-circle-2" class="text-emerald" style="width:18px; flex-shrink:0;"></i> <span><strong>${portalEscapeHtml(newItem.id)}</strong> numaralı analiz talebiniz başarıyla alındı! (${portalEscapeHtml(fullName)} — ${portalEscapeHtml(company)} / ${portalEscapeHtml(analysisType)})</span>`;
                if (window.lucide) lucide.createIcons();
            }

            window.showToast(`${newItem.id} numaralı analiz talebi kaydedildi.`, 'success');
            requestForm.reset();
            if (riskRange && riskRangeVal) {
                riskRange.value = 6;
                riskRangeVal.textContent = '6 / 10 — Orta Risk (Dengeli)';
            }
        });
    }
});
