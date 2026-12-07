/**
 * QuantFlux AI Copilot — Modular Rich UI Engine (Layer 5)
 * - XSS-safe Financial Markdown Renderer (`renderCopilotMarkdown`)
 * - Animated Multi-Step Thinking Trace Loader (`createThinkingLoader`)
 * - Collapsible Execution Trace Accordion (`createExecutionTraceAccordion`)
 * - Smooth Staggered Block Reveal + One-Click Copy + Markdown Chat Export
 * - Expandable Docked Analyst Panel (`⤢`) & Live `/api/copilot/status` Badge
 */

(function (root, factory) {
    if (typeof module === 'object' && module.exports) {
        module.exports = factory();
    } else {
        root.QuantCopilotUI = factory();
    }
}(typeof self !== 'undefined' ? self : this, function () {
    'use strict';

    const EXPANDED_STORAGE_KEY = 'quantflux_copilot_expanded';

    /**
     * Strict HTML escaping — ALWAYS invoked BEFORE any Markdown conversion
     * so raw HTML tags (`<script>`, `<img onerror=...>`, etc.) can never execute.
     */
    function escapeHtml(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    /**
     * Applies financial semantic color highlights ONLY on text segments outside HTML tags.
     */
    function highlightFinancialTokens(safeHtml) {
        const parts = safeHtml.split(/(<[^>]+>)/g);
        for (let i = 0; i < parts.length; i += 2) {
            let text = parts[i];
            if (!text) continue;

            // Positive percentage/change: +%12.4, +12.4%
            text = text.replace(
                /(^|[\s([,:])(\+%\d+(?:[.,]\d+)?|\+\d+(?:[.,]\d+)?%)(?=[\s)\],.;:!?]|$)/g,
                '$1<span class="ai-metric-pos">$2</span>'
            );

            // Negative percentage/change: -%5.44, -5.44%
            text = text.replace(
                /(^|[\s([,:])(-%\d+(?:[.,]\d+)?|-\d+(?:[.,]\d+)?%)(?=[\s)\],.;:!?]|$)/g,
                '$1<span class="ai-metric-neg">$2</span>'
            );

            // Risk / Balance Sheet Verdict Badges
            text = text.replace(
                /\b(GÜVENLİ BÖLGE|Güvenli Bölge|DAYANIKLI \/ SAĞLAM|DAYANIKLI|RESILIENT|STABLE)\b/g,
                '<span class="ai-badge-pos">$1</span>'
            );
            text = text.replace(
                /\b(AĞIR ZARAR BÖLGESİ|YÜKSEK BASKI ALTINDA|RİSKLİ BÖLGE|RİSKLİ|Riskli|CRITICAL|HIGH RISK|DISTRESSED)\b/g,
                '<span class="ai-badge-neg">$1</span>'
            );
            text = text.replace(
                /\b(GRİ BÖLGE|Gri Bölge|ORTA SEVİYE ERİME|PRESSURED|MODERATE)\b/g,
                '<span class="ai-badge-warn">$1</span>'
            );

            parts[i] = text;
        }
        return parts.join('');
    }

    /**
     * Formats safe inline Markdown on ALREADY HTML-escaped text.
     */
    function formatInlineMarkdown(escapedText) {
        if (!escapedText) return '';

        // 1. Protect inline code spans (`code`) with opaque tokens first
        const codeTokens = [];
        let out = escapedText.replace(/`([^`\n]+)`/g, function (_m, inner) {
            const idx = codeTokens.length;
            codeTokens.push('<code class="ai-md-code">' + inner + '</code>');
            return '\u0000CODE' + idx + '\u0000';
        });

        // 2. Bold (**text**)
        out = out.replace(/\*\*([^*\n]+?)\*\*/g, '<strong>$1</strong>');

        // 3. Italic (*text*) — conservative match avoiding bullet/multiplication markers
        out = out.replace(/(^|[\s([,:])\*([^*\n]+?)\*(?=[\s)\],.;:!?]|$)/g, '$1<em>$2</em>');

        // 4. Financial highlights on non-tag text
        out = highlightFinancialTokens(out);

        // 5. Restore inline code tokens
        out = out.replace(/\u0000CODE(\d+)\u0000/g, function (_m, idx) {
            return codeTokens[Number(idx)] || '';
        });

        return out;
    }

    function isTableRowLine(line) {
        const trimmed = line.trim();
        return trimmed.startsWith('|') && trimmed.endsWith('|') && trimmed.length >= 3;
    }

    function isTableSeparatorLine(line) {
        const trimmed = line.trim();
        if (!trimmed.includes('|')) return false;
        const inner = trimmed.replace(/^\|/, '').replace(/\|$/, '');
        const cells = inner.split('|').map(function (c) { return c.trim(); });
        return cells.length >= 2 && cells.every(function (c) { return /^:?-{2,}:?$/.test(c); });
    }

    function splitTableCells(line) {
        const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
        return trimmed.split('|').map(function (c) { return c.trim(); });
    }

    /**
     * XSS-safe Financial Markdown Renderer.
     * Escapes ALL HTML first via `escapeHtml()`, then converts only whitelisted
     * Markdown constructs (tables, headings, blockquotes/EvalOps alerts, lists,
     * bold/italic/inline code, and subtle financial highlights).
     */
    function renderCopilotMarkdown(rawText) {
        const normalized = String(rawText == null ? '' : rawText).replace(/\r\n?/g, '\n');
        const escapedAll = escapeHtml(normalized);
        const lines = escapedAll.split('\n');

        const blocks = [];
        let i = 0;

        while (i < lines.length) {
            const rawLine = lines[i];
            const trimmed = rawLine.trim();

            // Skip empty lines
            if (!trimmed) {
                i += 1;
                continue;
            }

            // 1. Markdown Table: header row + separator row (+ body rows)
            if (isTableRowLine(trimmed) && (i + 1) < lines.length && isTableSeparatorLine(lines[i + 1])) {
                const headers = splitTableCells(trimmed);
                i += 2; // consume header & separator
                const bodyRows = [];
                while (i < lines.length && isTableRowLine(lines[i])) {
                    bodyRows.push(splitTableCells(lines[i]));
                    i += 1;
                }

                let tbl = '<div class="ai-md-table-wrap ai-reveal-block"><table class="ai-md-table"><thead><tr>';
                for (let h = 0; h < headers.length; h += 1) {
                    tbl += '<th>' + formatInlineMarkdown(headers[h]) + '</th>';
                }
                tbl += '</tr></thead><tbody>';
                for (let r = 0; r < bodyRows.length; r += 1) {
                    tbl += '<tr>';
                    const row = bodyRows[r];
                    for (let c = 0; c < headers.length; c += 1) {
                        const cellVal = c < row.length ? row[c] : '';
                        tbl += '<td>' + formatInlineMarkdown(cellVal) + '</td>';
                    }
                    tbl += '</tr>';
                }
                tbl += '</tbody></table></div>';
                blocks.push(tbl);
                continue;
            }

            // 2. Blockquote / EvalOps Warning Card (`>` was escaped to `&gt;`)
            if (/^&gt;\s?/.test(trimmed)) {
                const quoteLines = [];
                while (i < lines.length && /^&gt;\s?/.test(lines[i].trim())) {
                    quoteLines.push(lines[i].trim().replace(/^&gt;\s?/, ''));
                    i += 1;
                }
                const joined = quoteLines.join('\n');
                const isEvalOpsWarn = /EvalOps\s+Notu|⚠️|⚠/i.test(joined);
                const formatted = quoteLines.map(formatInlineMarkdown).join('<br>');
                if (isEvalOpsWarn) {
                    blocks.push('<div class="ai-md-alert-warning ai-reveal-block">' + formatted + '</div>');
                } else {
                    blocks.push('<blockquote class="ai-md-quote ai-reveal-block">' + formatted + '</blockquote>');
                }
                continue;
            }

            // 3. Headings (#, ##, ###)
            const headingMatch = trimmed.match(/^(#{1,3})\s+(.+)$/);
            if (headingMatch) {
                const level = headingMatch[1].length;
                blocks.push(
                    '<div class="ai-md-heading ai-md-h' + level + ' ai-reveal-block">' +
                    formatInlineMarkdown(headingMatch[2]) +
                    '</div>'
                );
                i += 1;
                continue;
            }

            // 4. Unordered List (- , • , * )
            if (/^(?:[-•*]|\u2022)\s+/.test(trimmed)) {
                const items = [];
                while (i < lines.length && /^(?:[-•*]|\u2022)\s+/.test(lines[i].trim())) {
                    const itemText = lines[i].trim().replace(/^(?:[-•*]|\u2022)\s+/, '');
                    items.push('<li>' + formatInlineMarkdown(itemText) + '</li>');
                    i += 1;
                }
                blocks.push('<ul class="ai-md-list ai-reveal-block">' + items.join('') + '</ul>');
                continue;
            }

            // 5. Ordered List (1. , 2. )
            if (/^\d{1,2}\.\s+/.test(trimmed)) {
                const items = [];
                while (i < lines.length && /^\d{1,2}\.\s+/.test(lines[i].trim())) {
                    const itemText = lines[i].trim().replace(/^\d{1,2}\.\s+/, '');
                    items.push('<li>' + formatInlineMarkdown(itemText) + '</li>');
                    i += 1;
                }
                blocks.push('<ol class="ai-md-list ai-md-olist ai-reveal-block">' + items.join('') + '</ol>');
                continue;
            }

            // 6. Standard Paragraph (merge consecutive plain lines until blank/block boundary)
            const paraLines = [];
            while (i < lines.length) {
                const cur = lines[i].trim();
                if (
                    !cur ||
                    /^&gt;\s?/.test(cur) ||
                    /^#{1,3}\s+/.test(cur) ||
                    /^(?:[-•*]|\u2022)\s+/.test(cur) ||
                    /^\d{1,2}\.\s+/.test(cur) ||
                    (isTableRowLine(cur) && (i + 1) < lines.length && isTableSeparatorLine(lines[i + 1]))
                ) {
                    break;
                }
                paraLines.push(formatInlineMarkdown(cur));
                i += 1;
            }
            if (paraLines.length > 0) {
                blocks.push('<p class="ai-md-p ai-reveal-block">' + paraLines.join('<br>') + '</p>');
            }
        }

        return '<div class="ai-md-content">' + blocks.join('') + '</div>';
    }

    /**
     * Animated multi-step Thinking Trace Loader shown while backend engines execute.
     */
    function createThinkingLoader(streamEl) {
        if (!streamEl || typeof document === 'undefined') {
            return { finish: function () {} };
        }

        const steps = [
            { icon: '🔍', label: 'Niyet & BIST-100 Varlık Analizi' },
            { icon: '🧮', label: 'Ekonometri & Araç Motoru' },
            { icon: '🛡️', label: 'EvalOps Sayısal Doğrulama' }
        ];

        const card = document.createElement('div');
        card.className = 'ai-thinking-card';
        card.setAttribute('aria-live', 'polite');

        let html = '<div class="ai-thinking-header"><span class="ai-thinking-spinner"></span><span>QuantFlux Agentic Pipeline Çalışıyor...</span></div>';
        html += '<div class="ai-thinking-steps">';
        for (let idx = 0; idx < steps.length; idx += 1) {
            const stateCls = idx === 0 ? ' active' : '';
            html +=
                '<div class="ai-thinking-step' + stateCls + '" data-step-idx="' + idx + '">' +
                '<span class="ai-thinking-step-dot">' + steps[idx].icon + '</span>' +
                '<span class="ai-thinking-step-label">' + escapeHtml(steps[idx].label) + '</span>' +
                '</div>';
        }
        html += '</div>';
        card.innerHTML = html;

        streamEl.appendChild(card);
        streamEl.scrollTop = streamEl.scrollHeight;

        let activeIdx = 0;
        const stepEls = card.querySelectorAll('.ai-thinking-step');
        const intervalId = setInterval(function () {
            if (activeIdx < stepEls.length - 1) {
                stepEls[activeIdx].classList.remove('active');
                stepEls[activeIdx].classList.add('done');
                activeIdx += 1;
                stepEls[activeIdx].classList.add('active');
                streamEl.scrollTop = streamEl.scrollHeight;
            }
        }, 420);

        return {
            finish: function () {
                clearInterval(intervalId);
                if (card.parentNode) {
                    card.parentNode.removeChild(card);
                }
            }
        };
    }

    /**
     * Builds a collapsible `<details class="ai-trace-box">` accordion for `execution_trace`.
     */
    function createExecutionTraceAccordion(executionTrace, totalLatencyMs) {
        if (typeof document === 'undefined' || !Array.isArray(executionTrace) || executionTrace.length === 0) {
            return null;
        }

        const details = document.createElement('details');
        details.className = 'ai-trace-box';

        const summedMs = executionTrace.reduce(function (acc, item) {
            return acc + (Number.isFinite(Number(item && item.duration_ms)) ? Number(item.duration_ms) : 0);
        }, 0);
        const displayMs = Number.isFinite(Number(totalLatencyMs)) && Number(totalLatencyMs) > 0
            ? Math.round(Number(totalLatencyMs))
            : Math.max(1, Math.round(summedMs));

        const summary = document.createElement('summary');
        summary.className = 'ai-trace-summary';
        summary.innerHTML =
            '<span class="ai-trace-summary-left">⚡ Analiz Adımları (' +
            escapeHtml(String(executionTrace.length)) +
            ' araç · ' +
            escapeHtml(String(displayMs)) +
            ' ms)</span><span class="ai-trace-chevron">▾</span>';
        details.appendChild(summary);

        const body = document.createElement('div');
        body.className = 'ai-trace-steps';

        for (let i = 0; i < executionTrace.length; i += 1) {
            const step = executionTrace[i] || {};
            const ok = step.status !== 'error' && step.status !== 'warning';
            const badgeCls = step.status === 'error' ? 'err' : (step.status === 'warning' ? 'warn' : 'ok');
            const badgeIcon = ok ? '✓' : '⚠';
            const dur = Number.isFinite(Number(step.duration_ms)) ? (Math.round(Number(step.duration_ms)) + ' ms') : '';

            const row = document.createElement('div');
            row.className = 'ai-trace-step';
            row.innerHTML =
                '<span class="ai-trace-status ' + badgeCls + '">' + badgeIcon + '</span>' +
                '<div class="ai-trace-step-body">' +
                '<div class="ai-trace-step-title">' + escapeHtml(step.title || step.step || 'Adım') + '</div>' +
                '<div class="ai-trace-step-detail">' + escapeHtml(step.detail || '') + '</div>' +
                '</div>' +
                '<span class="ai-trace-duration">' + escapeHtml(dur) + '</span>';
            body.appendChild(row);
        }

        details.appendChild(body);
        return details;
    }

    /**
     * Copies raw text to clipboard with graceful fallback when Clipboard API is unavailable.
     */
    async function copyTextToClipboard(text) {
        const str = String(text == null ? '' : text);
        if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
            try {
                await navigator.clipboard.writeText(str);
                return true;
            } catch (_e) {
                // fall through to textarea fallback
            }
        }
        if (typeof document !== 'undefined') {
            try {
                const ta = document.createElement('textarea');
                ta.value = str;
                ta.style.position = 'fixed';
                ta.style.opacity = '0';
                document.body.appendChild(ta);
                ta.select();
                const ok = document.execCommand('copy');
                document.body.removeChild(ta);
                return Boolean(ok);
            } catch (_e2) {
                return false;
            }
        }
        return false;
    }

    /**
     * Renders an assistant response with:
     *   1. Collapsible Execution Trace accordion above the bubble (if trace present)
     *   2. XSS-safe Financial Markdown inside the bubble + one-click Copy button
     *   3. Smooth, non-blocking staggered block reveal + gentle auto-scroll
     *   4. Post-reveal callback (e.g. EvalOps strip & Lucide icon refresh)
     */
    function renderAssistantMessage(streamEl, rawText, options) {
        if (!streamEl || typeof document === 'undefined') return null;
        const opts = options || {};
        const executionTrace = Array.isArray(opts.executionTrace)
            ? opts.executionTrace
            : (opts.evalMeta && Array.isArray(opts.evalMeta.execution_trace) ? opts.evalMeta.execution_trace : []);
        const latencyMs = opts.evalMeta ? opts.evalMeta.latency_ms : null;

        // 1. Execution trace accordion immediately above message bubble
        if (executionTrace.length > 0) {
            const traceEl = createExecutionTraceAccordion(executionTrace, latencyMs);
            if (traceEl) {
                streamEl.appendChild(traceEl);
            }
        }

        // 2. Message bubble with copy toolbar + rendered Markdown
        const msg = document.createElement('div');
        msg.className = 'ai-message ai-system ai-md-rendered';

        const toolbar = document.createElement('div');
        toolbar.className = 'ai-msg-toolbar';

        const copyBtn = document.createElement('button');
        copyBtn.type = 'button';
        copyBtn.className = 'ai-copy-btn';
        copyBtn.title = 'Yanıtı Markdown olarak kopyala';
        copyBtn.innerHTML = '<span>Kopyala</span>';
        copyBtn.addEventListener('click', async function () {
            const ok = await copyTextToClipboard(rawText);
            if (ok) {
                copyBtn.classList.add('copied');
                copyBtn.innerHTML = '<span>✓ Kopyalandı</span>';
                setTimeout(function () {
                    copyBtn.classList.remove('copied');
                    copyBtn.innerHTML = '<span>Kopyala</span>';
                }, 1600);
            }
        });
        toolbar.appendChild(copyBtn);
        msg.appendChild(toolbar);

        const bodyWrap = document.createElement('div');
        bodyWrap.className = 'ai-msg-body';
        bodyWrap.innerHTML = renderCopilotMarkdown(rawText);
        msg.appendChild(bodyWrap);

        streamEl.appendChild(msg);

        // 3. Smooth fast block-by-block reveal (no sluggish per-character delay on tables)
        const revealBlocks = bodyWrap.querySelectorAll('.ai-reveal-block');
        if (revealBlocks.length <= 1) {
            msg.classList.add('ai-msg-visible');
            if (typeof opts.onComplete === 'function') opts.onComplete();
            streamEl.scrollTo({ top: streamEl.scrollHeight, behavior: 'smooth' });
            return msg;
        }

        for (let b = 0; b < revealBlocks.length; b += 1) {
            revealBlocks[b].classList.add('ai-reveal-pending');
        }

        let idx = 0;
        const delayMs = revealBlocks.length > 8 ? 14 : 26;
        function revealNext() {
            if (idx < revealBlocks.length) {
                revealBlocks[idx].classList.remove('ai-reveal-pending');
                revealBlocks[idx].classList.add('ai-reveal-shown');
                idx += 1;
                streamEl.scrollTop = streamEl.scrollHeight;
                setTimeout(revealNext, delayMs);
            } else {
                if (typeof opts.onComplete === 'function') opts.onComplete();
                streamEl.scrollTo({ top: streamEl.scrollHeight, behavior: 'smooth' });
            }
        }
        revealNext();
        return msg;
    }

    /**
     * Exports conversation history as a downloadable `.md` analyst note.
     */
    function exportChatAsMarkdown(history, activeTicker) {
        if (typeof document === 'undefined' || typeof Blob === 'undefined') return false;
        const ticker = String(activeTicker || 'BIST').toUpperCase();
        const now = new Date();
        const dateTag = now.toISOString().slice(0, 10);
        const timeTag = now.toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit' });

        const lines = [
            '# QuantFlux AI Copilot — Kantitatif Analist Notu',
            '',
            '- **Aktif Hisse:** ' + ticker,
            '- **Tarih:** ' + dateTag + ' ' + timeTag,
            '- **Motor:** QuantFlux EvalOps Grounded Copilot',
            '',
            '---',
            ''
        ];

        const turns = Array.isArray(history) ? history : [];
        if (turns.length === 0) {
            lines.push('_Henüz kaydedilmiş sohbet mesajı bulunmamaktadır._');
        } else {
            for (let i = 0; i < turns.length; i += 1) {
                const t = turns[i] || {};
                const heading = t.role === 'user' ? '### 👤 Kullanıcı' : '### 🤖 QuantFlux AI Copilot';
                lines.push(heading);
                lines.push('');
                lines.push(String(t.content || '').trim());
                lines.push('');
                lines.push('---');
                lines.push('');
            }
        }

        const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'QuantFlux_Copilot_' + ticker + '_' + dateTag + '.md';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
        return true;
    }

    /**
     * Wires the Expand / Collapse (`⤢`) Docked Analyst Panel toggle with localStorage persistence.
     */
    function initExpandablePanel(chatWindowEl, expandBtnEl) {
        if (!chatWindowEl || !expandBtnEl) return;

        function applyState(expanded) {
            chatWindowEl.classList.toggle('expanded', Boolean(expanded));
            expandBtnEl.classList.toggle('is-expanded', Boolean(expanded));
            expandBtnEl.title = expanded ? 'Normal pencere boyutuna daralt' : 'Analist panelini genişlet';
            expandBtnEl.setAttribute('aria-pressed', expanded ? 'true' : 'false');
            expandBtnEl.innerHTML = expanded
                ? '<span class="ai-expand-glyph" aria-hidden="true">⤡</span>'
                : '<span class="ai-expand-glyph" aria-hidden="true">⤢</span>';
        }

        let initialExpanded = false;
        try {
            initialExpanded = localStorage.getItem(EXPANDED_STORAGE_KEY) === '1';
        } catch (_e) {
            initialExpanded = false;
        }
        applyState(initialExpanded);

        expandBtnEl.addEventListener('click', function () {
            const next = !chatWindowEl.classList.contains('expanded');
            applyState(next);
            try {
                localStorage.setItem(EXPANDED_STORAGE_KEY, next ? '1' : '0');
            } catch (_e) {
                // ignore storage errors
            }
        });
    }

    /**
     * Fetches `GET /api/copilot/status` and updates the live header status badge
     * (`● GEMINI LLM` / `● OPENAI LLM` / `● KANTİTATİF MOTOR`).
     */
    async function refreshCopilotStatusBadge(badgeEl, apiBase, standaloneMode) {
        if (!badgeEl) return null;

        if (standaloneMode) {
            badgeEl.className = 'ai-engine-pill offline';
            badgeEl.textContent = '● ÇEVRİMDIŞI ÖZET';
            badgeEl.title = 'Yerel dosya modu (FastAPI sunucusu bağlı değil)';
            return null;
        }

        try {
            const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
            const timer = controller ? setTimeout(function () { controller.abort(); }, 4500) : null;
            const res = await fetch(apiBase + '/api/copilot/status', {
                method: 'GET',
                signal: controller ? controller.signal : undefined
            });
            if (timer) clearTimeout(timer);
            if (!res.ok) throw new Error('status_' + res.status);
            const data = await res.json();

            const mode = data.engine_mode || 'deterministic_quant';
            const model = data.active_model || '';
            const toolsCount = Array.isArray(data.supported_tools) ? data.supported_tools.length : 0;
            const coverage = data.bist100_coverage || 100;

            if (mode === 'llm_gemini') {
                badgeEl.className = 'ai-engine-pill llm';
                badgeEl.textContent = '● GEMINI LLM';
                badgeEl.title = 'Aktif Model: ' + model + ' · BIST-' + coverage + ' · ' + toolsCount + ' Agentic Araç';
            } else if (mode === 'llm_openai') {
                badgeEl.className = 'ai-engine-pill llm';
                badgeEl.textContent = '● OPENAI LLM';
                badgeEl.title = 'Aktif Model: ' + model + ' · BIST-' + coverage + ' · ' + toolsCount + ' Agentic Araç';
            } else {
                badgeEl.className = 'ai-engine-pill quant';
                badgeEl.textContent = '● KANTİTATİF MOTOR';
                badgeEl.title = 'Deterministik EvalOps Motoru (' + model + ') · BIST-' + coverage + ' · ' + toolsCount + ' Agentic Araç';
            }
            return data;
        } catch (_err) {
            badgeEl.className = 'ai-engine-pill offline';
            badgeEl.textContent = '● KANTİTATİF MOTOR';
            badgeEl.title = 'Sunucu durumu alınamadı (yerel güvenlik modu)';
            return null;
        }
    }

    const ALLOWED_VIEW_IDS = new Set([
        'view-overview',
        'view-fundamental',
        'view-eventstudy',
        'view-multifactor',
        'view-timeseries',
        'view-risk',
        'view-stress'
    ]);

    function formatEngineModeLabel(engineMode) {
        if (engineMode === 'llm_gemini') return 'LLM Gemini';
        if (engineMode === 'llm_openai') return 'LLM OpenAI';
        if (engineMode === 'offline_fallback') return 'Çevrimdışı Özet';
        return 'Deterministik Kantitatif';
    }

    function clampSliderValue(sliderEl, rawVal) {
        if (!sliderEl || !Number.isFinite(Number(rawVal))) return null;
        const min = sliderEl.min !== '' ? Number(sliderEl.min) : -Infinity;
        const max = sliderEl.max !== '' ? Number(sliderEl.max) : Infinity;
        const clamped = Math.max(min, Math.min(max, Number(rawVal)));
        const step = sliderEl.step && sliderEl.step !== 'any' ? Number(sliderEl.step) : 1;
        if (Number.isFinite(step) && step > 0 && Math.abs(clamped % step) > 1e-6) {
            sliderEl.step = '1';
        }
        sliderEl.value = String(Math.round(clamped));
        return Number(sliderEl.value);
    }

    /**
     * Executes a safe, standardized `ui_action` returned by the Agentic Copilot backend.
     * Directly binds to verified QuantFlux DOM IDs (`#stressFxSlider`, `#stressCostSlider`,
     * `#stressRateSlider`, `#stressRevSlider`, `view-*`, `#quantfluxSignalReportModal`).
     */
    async function executeCopilotUiAction(action, callbacks) {
        if (!action || typeof action !== 'object') return false;
        const cb = callbacks || {};
        const notify = function (msg, type) {
            if (typeof cb.showToast === 'function') {
                cb.showToast(msg, type || 'info');
            } else if (typeof window !== 'undefined' && typeof window.showToast === 'function') {
                window.showToast(msg, type || 'info');
            }
        };

        const type = String(action.type || '');

        if (type === 'switch_ticker') {
            const target = String(action.ticker || '').trim().toUpperCase();
            if (!target) return false;
            if (action.auto) {
                notify('Copilot: ' + target + ' ekranına geçiliyor...', 'info');
            }
            if (typeof cb.switchTicker === 'function') {
                await cb.switchTicker(target, action);
                return true;
            }
            if (typeof window !== 'undefined' && typeof window.selectOrFetchBistTicker === 'function') {
                await window.selectOrFetchBistTicker(target);
                return true;
            }
            return false;
        }

        if (type === 'navigate_view') {
            const viewId = String(action.view_id || '');
            if (!ALLOWED_VIEW_IDS.has(viewId)) return false;
            if (typeof cb.navigateView === 'function') {
                cb.navigateView(viewId);
            } else if (typeof window !== 'undefined' && typeof window.switchView === 'function') {
                window.switchView(viewId);
            }
            if (action.auto) {
                notify('Copilot: ' + (action.label || viewId) + ' açıldı.', 'info');
            }
            return true;
        }

        if (type === 'apply_stress_shock') {
            const targetTicker = String(action.ticker || '').trim().toUpperCase();
            const currentTicker = (typeof window !== 'undefined' && window.QuantData && window.QuantData.activeTicker)
                ? String(window.QuantData.activeTicker).toUpperCase()
                : '';

            if (targetTicker && currentTicker && targetTicker !== currentTicker) {
                if (typeof cb.switchTicker === 'function') {
                    await cb.switchTicker(targetTicker, action);
                } else if (typeof window !== 'undefined' && typeof window.selectOrFetchBistTicker === 'function') {
                    await window.selectOrFetchBistTicker(targetTicker);
                }
            }

            if (typeof cb.navigateView === 'function') {
                cb.navigateView('view-stress');
            } else if (typeof window !== 'undefined' && typeof window.switchView === 'function') {
                window.switchView('view-stress');
            }

            if (typeof document !== 'undefined') {
                const applySliders = function () {
                    const fxSlider = document.getElementById('stressFxSlider');
                    const costSlider = document.getElementById('stressCostSlider');
                    const rateSlider = document.getElementById('stressRateSlider');
                    const revSlider = document.getElementById('stressRevSlider');

                    const fxApplied = clampSliderValue(fxSlider, action.fx_shock_pct != null ? action.fx_shock_pct : 0);
                    const costApplied = clampSliderValue(costSlider, action.energy_shock_pct != null ? action.energy_shock_pct : 0);
                    const rateApplied = clampSliderValue(rateSlider, action.interest_shock_bps != null ? action.interest_shock_bps : 0);
                    const revApplied = clampSliderValue(revSlider, action.demand_shock_pct != null ? action.demand_shock_pct : 0);

                    // Reset active preset highlight since this is a custom Copilot shock
                    document.querySelectorAll('.scenario-card.active').forEach(function (el) {
                        el.classList.remove('active');
                    });

                    // Dispatch standard input/change events so stress simulation recalculates & redraws immediately
                    const sliders = [fxSlider, costSlider, rateSlider, revSlider];
                    for (let s = 0; s < sliders.length; s += 1) {
                        if (sliders[s]) {
                            sliders[s].dispatchEvent(new Event('change', { bubbles: true }));
                        }
                    }
                    const triggerSlider = fxSlider || rateSlider || revSlider || costSlider;
                    if (triggerSlider) {
                        triggerSlider.dispatchEvent(new Event('input', { bubbles: true }));
                    }

                    const summaryParts = [];
                    if (fxApplied) summaryParts.push('Kur ' + (fxApplied > 0 ? '+' : '') + '%' + fxApplied);
                    if (rateApplied) summaryParts.push('Faiz ' + (rateApplied > 0 ? '+' : '') + rateApplied + ' bps');
                    if (revApplied) summaryParts.push('Talep ' + (revApplied > 0 ? '+' : '') + '%' + revApplied);
                    if (costApplied) summaryParts.push('Maliyet +%' + costApplied);

                    notify(
                        'Özel şok Stres Simülatörüne uygulandı' +
                        (summaryParts.length ? ' (' + summaryParts.join(', ') + ')' : '') + '.',
                        'success'
                    );
                };

                // Delay slightly so activateView('view-stress') finishes its 40ms render cycle first
                setTimeout(applySliders, 90);
            }
            return true;
        }

        if (type === 'open_signal_report') {
            const repTicker = String(action.ticker || '').trim().toUpperCase() ||
                ((typeof window !== 'undefined' && window.QuantData && window.QuantData.activeTicker) ? window.QuantData.activeTicker : 'THYAO');
            if (typeof cb.openSignalReport === 'function') {
                cb.openSignalReport(repTicker);
            } else if (typeof window !== 'undefined' && typeof window.compileSignalReport === 'function') {
                window.compileSignalReport(repTicker);
            }
            if (action.auto) {
                notify(repTicker + ' Kurumsal Sinyal Raporu açıldı.', 'info');
            }
            return true;
        }

        if (type === 'open_markets_filter') {
            const sector = String(action.sector || '').trim();
            const query = sector ? ('?sector=' + encodeURIComponent(sector)) : '';
            const targetUrl = 'piyasalar.html' + query;
            if (typeof cb.openMarkets === 'function') {
                cb.openMarkets(targetUrl, action);
            } else if (typeof window !== 'undefined' && window.location) {
                window.location.href = targetUrl;
            }
            return true;
        }

        return false;
    }

    function getUiActionIcon(actionType) {
        if (actionType === 'apply_stress_shock') return '⚡';
        if (actionType === 'navigate_view') return '↗';
        if (actionType === 'switch_ticker') return '⇄';
        if (actionType === 'open_signal_report') return '📄';
        if (actionType === 'open_markets_filter') return '📊';
        return '▸';
    }

    /**
     * Renders neon-bordered interactive UI action buttons below an assistant response.
     */
    function renderUiActionsBar(streamEl, uiActions, callbacks) {
        if (!streamEl || typeof document === 'undefined' || !Array.isArray(uiActions) || uiActions.length === 0) {
            return null;
        }

        const bar = document.createElement('div');
        bar.className = 'ai-actions-bar';

        for (let i = 0; i < uiActions.length; i += 1) {
            const act = uiActions[i];
            if (!act || !act.type) continue;

            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'ai-action-btn ai-action-' + escapeHtml(act.type);
            btn.setAttribute('data-action-type', String(act.type));

            const icon = getUiActionIcon(act.type);
            const label = act.label || act.type;
            btn.innerHTML =
                '<span class="ai-action-icon" aria-hidden="true">' + icon + '</span>' +
                '<span class="ai-action-label">' + escapeHtml(label) + '</span>';

            btn.addEventListener('click', async function () {
                if (btn.disabled) return;
                btn.disabled = true;
                btn.classList.add('is-running');
                try {
                    const ok = await executeCopilotUiAction(act, callbacks);
                    if (ok) {
                        btn.classList.add('is-done');
                        const lblEl = btn.querySelector('.ai-action-label');
                        if (lblEl) {
                            const origText = lblEl.textContent;
                            lblEl.textContent = '✓ ' + origText;
                            setTimeout(function () {
                                lblEl.textContent = origText;
                                btn.disabled = false;
                                btn.classList.remove('is-running', 'is-done');
                            }, 1600);
                            return;
                        }
                    }
                } catch (_err) {
                    // keep UI responsive on error
                }
                btn.disabled = false;
                btn.classList.remove('is-running');
            });

            bar.appendChild(btn);
        }

        if (bar.children.length === 0) return null;
        streamEl.appendChild(bar);
        streamEl.scrollTop = streamEl.scrollHeight;
        return bar;
    }

    /**
     * Executes any `auto: true` UI actions sequentially (e.g. "PGSUS risk sekmesini aç").
     */
    async function runAutoUiActions(uiActions, callbacks) {
        if (!Array.isArray(uiActions) || uiActions.length === 0) return;
        const autoActs = uiActions.filter(function (a) { return a && a.auto === true; });
        for (let i = 0; i < autoActs.length; i += 1) {
            await executeCopilotUiAction(autoActs[i], callbacks);
        }
    }

    /**
     * Builds the clickable interactive EvalOps Audit Card & expandable Audit Detail Drawer
     * with faithfulness progress bar, `audit_summary`, `verified_claims`, proxy warnings,
     * unverified numbers, connected engines, cache status, and latency.
     */
    function createInteractiveEvalOpsCard(evalMeta, evalOptions) {
        if (typeof document === 'undefined' || !evalMeta) return null;
        const opts = evalOptions || {};

        const wrapper = document.createElement('div');
        wrapper.className = 'ai-evalops-card';

        const strip = document.createElement('div');
        strip.className = 'ai-evalops-strip';

        const modeLabel = escapeHtml(formatEngineModeLabel(evalMeta.engine_mode));
        const sources = Array.isArray(evalMeta.grounded_sources) ? evalMeta.grounded_sources : [];
        const proxyWarnings = Array.isArray(evalMeta.proxy_warnings) ? evalMeta.proxy_warnings : [];
        const verifiedClaims = Array.isArray(evalMeta.verified_claims) ? evalMeta.verified_claims : [];
        const unverifiedNums = Array.isArray(evalMeta.unverified_numbers) ? evalMeta.unverified_numbers : [];

        const isVerified = evalMeta.faithfulness_check === 'VERIFIED';
        const isPartial = evalMeta.faithfulness_check === 'PARTIAL';
        const scorePct = Number.isFinite(Number(evalMeta.faithfulness_score_pct))
            ? Math.max(0, Math.min(100, Math.round(Number(evalMeta.faithfulness_score_pct))))
            : (isVerified ? 100 : (isPartial ? 85 : 50));

        const statusCls = isVerified ? 'verified' : (isPartial ? 'partial' : 'warning');
        const statusText = isVerified
            ? ('✓ %' + scorePct + ' Doğrulandı')
            : (isPartial ? ('◐ %' + scorePct + ' Kısmi') : ('⚠ %' + scorePct + ' Uyarı'));

        const latencyMs = Number.isFinite(Number(evalMeta.latency_ms)) ? (Math.round(Number(evalMeta.latency_ms)) + 'ms') : '--';
        const cacheTag = evalMeta.context_cached ? ' · Önbellek' : '';
        const auditSummary = evalMeta.audit_summary ||
            (isVerified ? 'Yanıt canlı QuantFlux motorlarıyla doğrulandı.' : 'Bazı sayısal ifadeler bağlamda eşleştirilemedi.');

        let stripHtml =
            '<span class="ai-evalops-chip mode">' + modeLabel + '</span>' +
            '<span class="ai-evalops-chip ' + statusCls + '" title="' + escapeHtml(auditSummary) + '">' + escapeHtml(statusText) + '</span>' +
            '<button type="button" class="ai-evalops-audit-toggle" aria-expanded="false">Denetim Detayı ▾</button>' +
            '<span class="ai-evalops-chip">' + escapeHtml(latencyMs + cacheTag) + '</span>';

        if (proxyWarnings.length > 0) {
            stripHtml += '<span class="ai-evalops-chip warning" title="' + escapeHtml(proxyWarnings.join(' | ')) + '">' + escapeHtml(String(proxyWarnings.length)) + ' Proxy</span>';
        }

        const comparedTickers = Array.isArray(opts.comparedTickers)
            ? opts.comparedTickers.map(function (t) { return String(t).toUpperCase(); }).filter(Boolean)
            : [];
        if (comparedTickers.length >= 2) {
            stripHtml += '<span class="ai-evalops-chip mode">' + escapeHtml(comparedTickers.join(' vs ')) + '</span>';
        }

        strip.innerHTML = stripHtml;
        wrapper.appendChild(strip);

        // Collapsible Audit Detail Panel
        const drawer = document.createElement('div');
        drawer.className = 'ai-evalops-audit-drawer';
        drawer.hidden = true;

        const barCls = scorePct >= 95 ? 'high' : (scorePct >= 80 ? 'mid' : 'low');
        let drawerHtml =
            '<div class="ai-audit-score-row">' +
            '<span class="ai-audit-score-title">EvalOps Sayısal Sadakat Skoru</span>' +
            '<strong class="ai-audit-score-val ' + barCls + '">%' + escapeHtml(String(scorePct)) + '</strong>' +
            '</div>' +
            '<div class="ai-audit-progress"><div class="ai-audit-progress-fill ' + barCls + '" style="width:' + scorePct + '%"></div></div>' +
            '<p class="ai-audit-summary-text">' + escapeHtml(auditSummary) + '</p>';

        if (verifiedClaims.length > 0) {
            drawerHtml += '<div class="ai-audit-section-title">Doğrulanan Sayısal İddialar (' + escapeHtml(String(verifiedClaims.length)) + ')</div>';
            drawerHtml += '<div class="ai-audit-claims-grid">';
            for (let c = 0; c < verifiedClaims.length; c += 1) {
                const cl = verifiedClaims[c] || {};
                drawerHtml +=
                    '<div class="ai-audit-claim-item">' +
                    '<span class="ai-audit-claim-val">' + escapeHtml(cl.value) + '</span>' +
                    '<span class="ai-audit-claim-arrow">→</span>' +
                    '<span class="ai-audit-claim-src">' + escapeHtml(cl.source) + '</span>' +
                    '</div>';
            }
            drawerHtml += '</div>';
        }

        if (unverifiedNums.length > 0) {
            drawerHtml +=
                '<div class="ai-audit-warning-box">' +
                '<strong>⚠ Doğrulanamayan Değerler:</strong> ' +
                escapeHtml(unverifiedNums.join(', ')) +
                '</div>';
        }

        if (proxyWarnings.length > 0) {
            drawerHtml += '<div class="ai-audit-section-title">Proxy &amp; Veri Şeffaflığı Notları</div>';
            drawerHtml += '<ul class="ai-audit-proxy-list">';
            for (let p = 0; p < proxyWarnings.length; p += 1) {
                drawerHtml += '<li>' + escapeHtml(proxyWarnings[p]) + '</li>';
            }
            drawerHtml += '</ul>';
        }

        const cacheLabel = evalMeta.context_cached ? 'Önbellek (TTL Hit)' : 'Taze Hesaplama';
        const intentLabel = evalMeta.intent ? String(evalMeta.intent) : 'company_overview';
        drawerHtml +=
            '<div class="ai-audit-meta-footer">' +
            '<span><strong>Bağlı Motorlar (' + escapeHtml(String(sources.length)) + '):</strong> ' + escapeHtml(sources.join(', ') || 'yerel') + '</span>' +
            '<span><strong>Önbellek:</strong> ' + escapeHtml(cacheLabel) + ' · <strong>Niyet:</strong> ' + escapeHtml(intentLabel) + ' · <strong>Gecikme:</strong> ' + escapeHtml(latencyMs) + '</span>' +
            '</div>';

        drawer.innerHTML = drawerHtml;
        wrapper.appendChild(drawer);

        const toggleBtn = strip.querySelector('.ai-evalops-audit-toggle');
        if (toggleBtn) {
            toggleBtn.addEventListener('click', function () {
                const opening = drawer.hidden;
                drawer.hidden = !opening;
                toggleBtn.setAttribute('aria-expanded', opening ? 'true' : 'false');
                toggleBtn.textContent = opening ? 'Denetim Detayı ▴' : 'Denetim Detayı ▾';
                wrapper.classList.toggle('audit-open', opening);
            });
        }

        return wrapper;
    }

    /**
     * Native Web Speech API (tr-TR) Voice Command controller for `#aiVoiceBtn`.
     * Gracefully hides/disables button when unsupported without throwing console errors.
     */
    function initVoiceCommand(voiceBtnEl, inputEl, onFinalTranscript, showToastFn) {
        if (!voiceBtnEl || !inputEl || typeof window === 'undefined') return null;

        const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
        if (!SpeechRecognition) {
            voiceBtnEl.style.display = 'none';
            voiceBtnEl.disabled = true;
            voiceBtnEl.setAttribute('aria-hidden', 'true');
            return null;
        }

        let recognition = null;
        let isListening = false;
        let manualStop = false;
        let finalTranscript = '';
        const originalPlaceholder = inputEl.getAttribute('placeholder') || '';

        function setListeningState(active) {
            isListening = active;
            voiceBtnEl.classList.toggle('listening', active);
            voiceBtnEl.setAttribute('aria-pressed', active ? 'true' : 'false');
            voiceBtnEl.title = active ? 'Dinleniyor... Durdurmak için tıklayın' : 'Türkçe sesli komut (Mikrofon)';
            inputEl.placeholder = active ? 'Dinleniyor... Türkçe konuşun' : originalPlaceholder;
        }

        voiceBtnEl.addEventListener('click', function () {
            if (isListening && recognition) {
                manualStop = true;
                try { recognition.stop(); } catch (_e) { /* ignore */ }
                setListeningState(false);
                return;
            }

            try {
                recognition = new SpeechRecognition();
                recognition.lang = 'tr-TR';
                recognition.interimResults = true;
                recognition.continuous = false;
                recognition.maxAlternatives = 1;
                finalTranscript = '';
                manualStop = false;

                recognition.onstart = function () {
                    setListeningState(true);
                };

                recognition.onresult = function (event) {
                    let interim = '';
                    let confirmed = '';
                    for (let i = 0; i < event.results.length; i += 1) {
                        const res = event.results[i];
                        const transcript = res && res[0] ? res[0].transcript : '';
                        if (res.isFinal) {
                            confirmed += transcript;
                        } else {
                            interim += transcript;
                        }
                    }
                    finalTranscript = (confirmed || interim).trim();
                    inputEl.value = (confirmed + interim).trim();
                };

                recognition.onerror = function (event) {
                    setListeningState(false);
                    if (event && event.error === 'not-allowed' && typeof showToastFn === 'function') {
                        showToastFn('Mikrofon izni verilmedi. Tarayıcı izinlerinden mikrofonu etkinleştirebilirsiniz.', 'warning');
                    }
                };

                recognition.onend = function () {
                    const spoken = (finalTranscript || inputEl.value || '').trim();
                    setListeningState(false);
                    if (!manualStop && spoken && typeof onFinalTranscript === 'function') {
                        inputEl.value = '';
                        onFinalTranscript(spoken);
                    }
                };

                recognition.start();
            } catch (_err) {
                setListeningState(false);
            }
        });

        return {
            stop: function () {
                if (isListening && recognition) {
                    manualStop = true;
                    try { recognition.stop(); } catch (_e) { /* ignore */ }
                    setListeningState(false);
                }
            }
        };
    }

    return {
        escapeHtml: escapeHtml,
        renderCopilotMarkdown: renderCopilotMarkdown,
        createThinkingLoader: createThinkingLoader,
        createExecutionTraceAccordion: createExecutionTraceAccordion,
        renderAssistantMessage: renderAssistantMessage,
        copyTextToClipboard: copyTextToClipboard,
        exportChatAsMarkdown: exportChatAsMarkdown,
        initExpandablePanel: initExpandablePanel,
        refreshCopilotStatusBadge: refreshCopilotStatusBadge,
        executeCopilotUiAction: executeCopilotUiAction,
        renderUiActionsBar: renderUiActionsBar,
        runAutoUiActions: runAutoUiActions,
        createInteractiveEvalOpsCard: createInteractiveEvalOpsCard,
        initVoiceCommand: initVoiceCommand
    };
}));
