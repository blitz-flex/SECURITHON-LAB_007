/**
 * Arena Page Entry Point — TryHackMe-Style Lab Engine
 * Manages lab lifecycle, status polling, and terminal connection.
 */
import { localizeLab } from '../utils/labLocale.js';
import { Arena } from '../modules/arena.js?v=37';
import { Terminal } from '../modules/terminal.js?v=22';
import { formatMarkdown } from '../utils/markdown.js?v=1';

document.addEventListener('DOMContentLoaded', async () => {

    // ─── DOM References ───────────────────────────────────────
    const terminalConnectionLabel = document.getElementById('terminalConnectionLabel');
    const terminalNode = document.getElementById('terminalContainer');
    const trackTitle = document.getElementById('trackTitle');
    const arenaLayout = document.getElementById('arenaLayout');
    const consolePanel = document.getElementById('consolePanel');

    const historyPrefix = 'seclab_chat_history_' + encodeURIComponent(localStorage.getItem('username') || 'guest') + ':';
    let currentChallengeId = null;
    let terminal;
    let selection = 0;

    function setConsolePanelVisible(visible) {
        if (arenaLayout) {
            arenaLayout.classList.toggle('console-panel-hidden', !visible);
        }
        if (consolePanel) {
            if (visible) {
                consolePanel.style.display = 'flex';
                // Trigger reflow to make the transition play
                void consolePanel.offsetHeight;
            } else {
                setTimeout(() => {
                    if (arenaLayout.classList.contains('console-panel-hidden')) {
                        consolePanel.style.display = 'none';
                    }
                }, 400);
            }
        }
    }

    setConsolePanelVisible(false);

    const consoleFile = document.getElementById('consoleFile');
    consoleFile.addEventListener('click', () => {
        document.querySelector('.arena-tab-btn[data-target="editor"]')?.click();
        window.arena.switchTab('code');
        window.arena.editorInstance?.focus?.();
    });

    async function connectLab(id) {
        const request = ++selection;
        const challenge = window.arena.challenges[id];
        const lab = {
            APPSEC_NVD_001: 'sqli_basic', APPSEC_NVD_003: 'cmdi_basic',
            'FlaskSqliHandler.py': 'sqli_basic', 'SubprocessExecutor.py': 'cmdi_basic'
        }[challenge.isLive ? challenge.file : id];
        const status = document.getElementById('verificationStatus');
        status.dataset.result = '';
        consoleFile.textContent = challenge.file;
        status.textContent = ui.select_validate_patch_in_the_editor;
        terminal?.disconnect();
        terminalNode.hidden = true;
        terminalConnectionLabel.textContent = ui.static_checks;
        if (!lab || !window.Terminal) return;

        terminalConnectionLabel.textContent = ui.connecting;
        try {
            const token = localStorage.getItem('token');
            const response = await fetch('/api/v1/lab/start', {
                method: 'POST',
                headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
                body: JSON.stringify({ challenge_id: lab })
            });
            if (!response.ok) throw new Error(ui.lab_unavailable);
            const data = await response.json();
            if (selection !== request || token !== localStorage.getItem('token')) return;
            localStorage.setItem('lab_session_id', data.session_id);
            localStorage.setItem('lab_challenge_id', lab);
            terminalNode.hidden = false;
            terminal ??= new Terminal('terminalContainer', {
                autoConnect: false,
                onConnect: () => { terminalConnectionLabel.textContent = ui.connected; },
                onDisconnect: () => { terminalConnectionLabel.textContent = ui.static_checks; }
            });
            window.terminalInstance = terminal;
            terminal.clear();
            terminal.connectToLab(data.session_id);
        } catch {
            if (selection === request) terminalConnectionLabel.textContent = ui.static_checks;
        }
    }

    window.arena = new Arena({ challenges: {} });
    window.arena.init();

    const CURRICULUM_POLL_MS = 5 * 60 * 1000;
    const requestedTrack = new URLSearchParams(window.location.search).get('track');
    const serverTrack = document.getElementById('arenaLayout')?.dataset.activeTrack;
    const arenaTrack = serverTrack === 'appsec' || requestedTrack === 'appsec' || window.location.pathname === '/appsec' ? 'appsec' : 'infrasec';
    localStorage.setItem('selected_track_' + (localStorage.getItem('username') || 'guest'), arenaTrack);
    const trackConfig = {
        staticCatalog: arenaTrack === 'appsec',
        curriculumUrl: '/api/v1/' + arenaTrack + '/curriculum'
    };
    const trackSubtitle = document.getElementById('trackSubtitle');
    if (trackTitle) trackTitle.textContent = arenaTrack === 'appsec' ? 'APPSEC FORTRESS' : 'INFRASEC FORGE';
    if (trackSubtitle) {
        trackSubtitle.textContent = arenaTrack === 'appsec'
            ? ui.curated_application_security_labs
            : ui.live_infrastructure_defense_missions;
    }
    // Enforce client-side visibility of the Threat Intelligence button
    const deepThreatIntelBtn = document.getElementById('deepThreatIntelBtn');
    if (deepThreatIntelBtn) {
        deepThreatIntelBtn.style.display = arenaTrack === 'appsec' ? 'inline-flex' : 'none';
    }
    let liveFeedRevision = null;
    let curriculumSyncTimer = null;
    let curriculumLoaded = false;
    let translationsPending = false;
    let translationRevision = null;

    const curriculumModal = document.getElementById('arenaCurriculumModal');
    const retry = document.getElementById('arenaCurriculumModalRetry');
    const enter = document.getElementById('arenaCurriculumModalContinue');
    const initialize = trackConfig.staticCatalog && new URLSearchParams(location.search).get('initialize') === 'true';

    function setCurriculumModal(state, message = '') {
        const ready = state === 'ready';
        const error = state === 'error';
        const visible = state !== 'hidden' && (!ready || initialize);
        curriculumModal.classList.toggle('active', visible);
        curriculumModal.classList.toggle('is-error', error);
        curriculumModal.classList.toggle('is-ready', ready);
        curriculumModal.setAttribute('aria-hidden', String(!visible));
        curriculumModal.setAttribute('aria-busy', String(state === 'loading'));
        document.body.classList.toggle('has-active-modal', visible);
        if (!visible) return;
        if (curriculumModal.parentNode !== document.body) document.body.appendChild(curriculumModal);
        document.getElementById('arenaCurriculumModalTitle').textContent = error
            ? ui.mission_catalog_unavailable : (trackTitle?.textContent || arenaTrack.toUpperCase());
        document.getElementById('arenaCurriculumModalSubtitle').textContent = error
            ? ui.please_retry_the_sync : ready ? ui.application_security_labs : ui.loading_missions;
        document.getElementById('arenaCurriculumModalMessage').textContent = message;
        curriculumModal.querySelector('.elegant-objectives-grid').hidden = !ready;
        enter.hidden = !ready;
        retry.hidden = !error;
        document.getElementById('arenaCurriculumModalClose').hidden = !ready;
    }

    function closeCurriculum() {
        setCurriculumModal('hidden');
        const url = new URL(location.href);
        url.searchParams.delete('initialize');
        history.replaceState({}, '', url);
    }
    document.getElementById('arenaCurriculumModalClose').addEventListener('click', closeCurriculum);
    enter.addEventListener('click', closeCurriculum);
    retry.addEventListener('click', () => {
        setCurriculumModal('loading');
        void syncInfrasecCurriculum();
    });

    function mapCurriculumItem(source) {
        const item = localizeLab(source);
        const displayTitle = item.display_title || item.title;
        return {
            id: item.id,
            label: displayTitle,
            displayTitle,
            title: item.title,
            targetLabel: item.target_label,
            targetVendor: item.target_vendor,
            targetProduct: item.target_product,
            attackTheme: item.attack_theme,
            remediationTheme: item.remediation_theme,
            cveId: item.cve_id,
            level: item.level,
            category: item.category,
            standard: item.standard,
            advisory: item.external_advisory,
            difficulty: item.difficulty,
            cvss: item.cvss,
            file: item.file_context,
            cwe: item.cwe,
            isLive: Boolean(item.is_live),
            year: item.year,
            month: item.month,
            trackGroup: item.track_group,
            threatGroup: item.threat_group,
            topRank: item.top_rank,
            yearRank: item.year_rank,
            yearLimit: item.year_limit,
            task: item.task,
            sourceTask: source.task,
            briefing: item.briefing,
            situationReport: item.situation_report,
            hint: item.hint,
            vulnCode: item.vulnCode || [],
            stage: item.stage || null,
            intelQuery: item.intel_query || null,
            historyCaseStudy: item.history_case_study || null,
            inst: item.task
        };
    }

    function showCurriculumFeedNotice(message) {
        const el = document.getElementById('curriculumFeedStatus');
        if (!el) return;
        el.textContent = message;
        el.hidden = false;
        clearTimeout(el._hideTimer);
        el._hideTimer = setTimeout(() => {
            el.hidden = true;
        }, 10000);
    }

    async function syncInfrasecCurriculum(options = { silent: false }) {
        try {
            const res = await fetch(trackConfig.curriculumUrl);
            if (!res.ok) {
                if (!options.silent && !curriculumLoaded) {
                    setCurriculumModal('error', ui.the_live_mission_catalog_could_not);
                }
                return false;
            }
            const data = await res.json();
            if (!Array.isArray(data) || !data.length) {
                if (!curriculumLoaded) setCurriculumModal('error', ui.no_labs_are_available_please_retry);
                return false;
            }
            translationsPending = data.some(lab => lab.translation_pending);
            translationRevision = res.headers.get('X-Translation-Revision');
            const dynamicChallenges = {};
            data.forEach(item => {
                dynamicChallenges[item.id] = mapCurriculumItem(item);
            });

            const isUpdate = liveFeedRevision !== null;
            window.arena.refreshChallenges(dynamicChallenges);

            if (!curriculumLoaded) {
                curriculumLoaded = true;
                const resume = history.state?.resumeChallenge;
                if (resume && Object.hasOwn(dynamicChallenges, resume)) {
                    history.replaceState({ ...history.state, resumeChallenge: null }, '');
                    window.arena.selectChallenge(resume);
                }
                setCurriculumModal(
                    'ready',
                    data.length + ui.labs_available_choose_a_mission_review
                );
            }

            if (!trackConfig.staticCatalog && isUpdate && options.silent) {
                const count2026 = data.filter(item => item.is_live && item.year === 2026).length;
                showCurriculumFeedNotice(ui.feed_refresh.replace('{count}', count2026));
            }

            return true;
        } catch (err) {
            console.error('Failed to load real curriculum:', err);
            if (!options.silent && !curriculumLoaded) {
                setCurriculumModal('error', ui.a_network_issue_interrupted_the_mission);
            }
            return false;
        }
    }

    async function pollLiveFeedStatus() {
        if (trackConfig.staticCatalog && !translationsPending) return;
        try {
            const res = await fetch('/api/v1/infrasec/live-feed-status');
            if (!res.ok) return;
            const status = await res.json();
            const changed = liveFeedRevision !== null && status.revision !== liveFeedRevision;
            const translated = translationRevision !== res.headers.get('X-Translation-Revision');
            if ((!changed && !translated && curriculumLoaded) || await syncInfrasecCurriculum({ silent: changed })) {
                liveFeedRevision = status.revision;
            }
        } catch (err) {
            console.warn('Live feed status poll failed:', err);
        }
    }

    function startCurriculumAutoSync() {
        if (trackConfig.staticCatalog && !translationsPending) return;
        if (curriculumLoaded) void pollLiveFeedStatus();
        if (curriculumSyncTimer) clearInterval(curriculumSyncTimer);
        curriculumSyncTimer = setInterval(pollLiveFeedStatus, CURRICULUM_POLL_MS);
        document.addEventListener('visibilitychange', () => {
            if (!document.hidden) pollLiveFeedStatus();
        });
    }

    // ── DevSecOps Intel Modal Inspector ────────────────────────
    let lastClickCoords = null;
    document.addEventListener('click', (e) => {
        lastClickCoords = { x: e.clientX, y: e.clientY };
    }, true);

    window.closeHackerModal = function(modalId) {
        const modal = document.getElementById(modalId);
        if (!modal) return;
        modal.classList.remove('active');
        modal.classList.remove('is-closing');
        document.body.classList.remove('has-active-modal');
    };

    function openIntelModal(entry = {}) {
        const arena = window.arena;
        const current = arena.challenges[currentChallengeId];
        const modal = document.getElementById('appsecIntelModal');
        const modalBody = document.getElementById('appsecIntelModalBody');
        if (!current || !modal || !modalBody) return;
        window.closeHackerModal('arenaCurriculumModal');
        document.body.classList.add('has-active-modal');
        if (modal.parentNode !== document.body) document.body.appendChild(modal);

        const escape = value => arena.escapeHtml(String(value ?? ''));
        const advisory = entry.description || entry.summary || current.advisory;
        const reference = entry.id || entry.ghsa_id || entry.name || current.cwe || current.id;
        const cvss = entry.cvss_score ?? current.cvss;
        const history = current.historyCaseStudy?.replace(/^REAL-WORLD INCIDENT CASE STUDY:\s*/i, '');
        const section = (icon, title, content) => `
            <div class="intel-stream-section">
                <div class="intel-stream-section__header"><i class="fas fa-${icon}"></i><span>${title}</span></div>
                ${content}
            </div>`;
        const verified = arena.getSolvedCode(currentChallengeId);
        const samples = [arena.getOriginalCode(currentChallengeId), verified || current.hint];
        const codeBoxes = samples.map((sample, index) => {
            const type = index ? 'secure' : 'vuln';
            const label = index ? (verified ? ui.intel_solution : ui.hint) : ui.intel_original;
            return `<div class="intel-code-box intel-code-box--${type}">
                <div class="intel-code-box__header">
                    <span class="intel-code-box__label">${label}</span>
                    <button type="button" class="intel-code-copy-btn" data-copy="${index}">${ui.intel_copy}</button>
                </div>
                <div class="intel-code-box__body">${String(sample || '').split('\n').map((line, i) => `
                    <div class="intel-code-line intel-code-line--${type}">
                        <span class="intel-code-line__num">${i + 1}</span>
                        <span class="intel-code-line__content">${escape(line)}</span>
                    </div>`).join('')}
                </div>
            </div>`;
        }).join('');
        modalBody.innerHTML = `
            <div class="intel-modal-hero">
                <div class="intel-modal-hero__main">
                    <div class="intel-modal-hero__title"><span class="intel-modal-hero__id">${escape(reference)}</span></div>
                    <div class="intel-modal-hero__meta">${escape(current.title)} · <code>${escape(current.file)}</code></div>
                </div>
                ${cvss != null ? `<span class="intel-badge intel-badge--cvss">CVSS ${escape(cvss)}</span>` : ''}
            </div>
            <div class="intel-stream-container">
                ${section('microchip', ui.intel_profile, `
                    <div class="intel-card intel-card--briefing">
                        <div class="intel-card__title">${ui.intel_risk}</div>
                        <div class="intel-briefing-box intel-briefing-box--accent">
                            <p class="intel-briefing-box__text">${escape(current.briefing)}</p>
                        </div>
                        <div class="intel-briefing-details">
                            <div class="intel-briefing-detail-item"><strong>${ui.intel_file}</strong><code>${escape(current.file)}</code></div>
                            <div class="intel-briefing-detail-item"><strong>${ui.intel_reference}</strong>${escape(current.standard || current.cwe)}</div>
                        </div>
                    </div>`)}
                ${section('bolt', ui.intel_history, `
                    <div class="intel-card intel-card--breach">
                        <div class="intel-card__title">${ui.intel_history_label}</div>
                        <div class="intel-card__dossier-body">${escape(history || current.briefing)}</div>
                    </div>`)}
                ${section('satellite-dish', ui.intel_advisory, `
                    <div class="intel-card intel-card--advisory">
                        <div class="intel-card__title">${ui.source_note}</div>
                        <p${advisory ? ' lang="en"' : ''}>${escape(advisory || ui.intel_unavailable)}</p>
                    </div>`)}
                ${section('shield-alt', ui.intel_guidance, `
                    <div class="intel-briefing-box"><strong>${ui.objective}</strong>
                        <p class="intel-briefing-box__text">${escape(current.task)}</p>
                    </div>
                    <div class="intel-code-grid">${codeBoxes}</div>`)}
            </div>`;
        modalBody.querySelectorAll('[data-copy]').forEach(button => {
            button.onclick = async () => {
                try {
                    await navigator.clipboard.writeText(samples[button.dataset.copy]);
                    button.textContent = ui.intel_copied;
                } catch {
                    button.textContent = ui.intel_copy_fail;
                }
                setTimeout(() => { button.textContent = ui.intel_copy; }, 1500);
            };
        });

        let cx = lastClickCoords ? lastClickCoords.x : (window.innerWidth / 2);
        let cy = lastClickCoords ? lastClickCoords.y : (window.innerHeight / 2);
        modal.style.setProperty('--click-x', `${cx}px`);
        modal.style.setProperty('--click-y', `${cy}px`);

        const intelPanel = modal.querySelector('.appsec-intel-modal__panel');
        if (intelPanel) {
            intelPanel.scrollTop = 0;
            intelPanel.style.setProperty('--click-x', `${cx}px`);
            intelPanel.style.setProperty('--click-y', `${cy}px`);
            intelPanel.style.transformOrigin = `${cx}px ${cy}px`;
        }

        modal.classList.add('active');
        modal.scrollTop = 0;
        const intelBody = modal.querySelector('.appsec-intel-modal__body');
        if (intelBody) intelBody.scrollTop = 0;
        const intelStream = modal.querySelector('.intel-stream-container');
        if (intelStream) intelStream.scrollTop = 0;
    }

    window.openCurrentChallengeIntel = () => {
        if (arenaTrack === 'appsec') openIntelModal();
    };

    // ── DevSecOps Intel Panel ───────────────────────────────────
    async function loadIntelPanel(challengeId) {
        const panel = document.getElementById('intelPanel');
        const loading = document.getElementById('intelLoading');
        const items = document.getElementById('intelItems');
        const empty = document.getElementById('intelEmpty');
        const badge = document.getElementById('intelStageBadge');
        if (!panel) return;

        const challenge = window.arena?.challenges?.[challengeId];
        if (!challenge || !challenge.stage || !challenge.intelQuery) {
            panel.style.display = 'none';
            return;
        }

        // Keep panel hidden initially during fetch
        panel.style.display = 'none';
        loading.style.display = 'none';
        items.innerHTML = '';
        items.style.display = 'none';
        empty.style.display = 'none';

        // Set stage badge
        const stageLabels = { commit: ui.commit_stage, build: ui.build_stage, cluster: ui.cluster_stage };
        badge.textContent = stageLabels[challenge.stage] || challenge.stage.toUpperCase();
        badge.className = 'intel-stage-badge stage-' + challenge.stage;

        try {
            let data = [];
            const q = challenge.intelQuery;

            if (challenge.stage === 'commit' && q.nvd_cwe) {
                const res = await fetch(`/api/v1/appsec/intel/cwe/${encodeURIComponent(q.nvd_cwe)}`);
                if (res.ok) data = await res.json();
            } else if (challenge.stage === 'build' && q.github_ecosystem && q.github_package) {
                const res = await fetch(`/api/v1/appsec/intel/supply/${encodeURIComponent(q.github_ecosystem)}/${encodeURIComponent(q.github_package)}`);
                if (res.ok) data = await res.json();
            } else if (challenge.stage === 'cluster' && q.k8s_cwe) {
                const res = await fetch(`/api/v1/appsec/intel/k8s/${encodeURIComponent(q.k8s_cwe)}`);
                if (res.ok) data = await res.json();
            }

            if (challengeId !== currentChallengeId) return;
            if (!Array.isArray(data) || !data.length) {
                panel.style.display = 'none';
                return;
            }

            items.style.display = 'flex';
            panel.style.display = 'block';
            data.forEach(entry => {
                const card = document.createElement('div');
                card.className = 'intel-card';
                card.style.cursor = 'pointer';

                if (challenge.stage === 'commit') {
                    // NVD CVE card
                    const sevClass = (entry.severity || '').toLowerCase();
                    card.innerHTML = `
                        <div class="intel-card-header">
                            <span class="intel-card-id">${entry.id || 'N/A'}</span>
                            ${entry.severity ? `<span class="intel-card-severity sev-${sevClass}">${entry.severity}</span>` : ''}
                            ${entry.cvss_score ? `<span class="intel-card-severity sev-medium">CVSS ${entry.cvss_score}</span>` : ''}
                            <span class="intel-card-date">${entry.published || ''}</span>
                        </div>
                        <div class="intel-card-desc">${entry.description || ui.no_description_available}</div>
                        <div style="margin-top: 6px; font-size: 0.62rem; color: #00ff87; font-weight: 700;">
                            <i class="fas fa-expand-alt" style="margin-right: 4px;"></i> ${ui.intel_view}
                        </div>
                    `;
                } else if (challenge.stage === 'build') {
                    // GitHub Advisory card (Restored to original external GitHub link)
                    const sevClass = (entry.severity || '').toLowerCase();
                    card.innerHTML = `
                        <div class="intel-card-header">
                            <span class="intel-card-id">${entry.ghsa_id || 'N/A'}</span>
                            ${entry.cve_id ? `<span class="intel-card-id" style="opacity: 0.6;">${entry.cve_id}</span>` : ''}
                            ${entry.severity ? `<span class="intel-card-severity sev-${sevClass}">${entry.severity}</span>` : ''}
                            <span class="intel-card-date">${entry.published_at || ''}</span>
                        </div>
                        <div class="intel-card-desc">${entry.summary || ui.no_summary}</div>
                        ${entry.html_url ? `<a class="intel-card-link" href="${entry.html_url}" target="_blank" rel="noopener"><i class="fas fa-external-link-alt"></i> ${ui.inspect_ghsa}</a>` : ''}
                    `;
                } else if (challenge.stage === 'cluster') {
                    // Artifact Hub policy card
                    card.innerHTML = `
                        <div class="intel-card-header">
                            <span class="intel-card-id">${entry.name || 'N/A'}</span>
                            ${entry.version ? `<span class="intel-card-severity sev-medium">v${entry.version}</span>` : ''}
                            ${entry.repository ? `<span class="intel-card-date">${entry.repository}</span>` : ''}
                        </div>
                        <div class="intel-card-desc">${entry.description || ui.no_description}</div>
                        <button class="intel-card-link" style="background: none; border: none; padding: 0; font-family: inherit; cursor: pointer; text-align: left;">
                            <i class="fas fa-expand-alt" style="margin-right: 4px; color: #a371f7;"></i> ${ui.intel_view}
                        </button>
                    `;
                }

                if (challenge.stage === 'commit' || challenge.stage === 'cluster') {
                    card.addEventListener('click', (e) => {
                        e.stopPropagation();
                        openIntelModal(entry);
                    });
                }

                items.appendChild(card);
            });

        } catch (err) {
            console.warn('Intel panel fetch failed:', err);
            loading.style.display = 'none';
            panel.style.display = 'none';
        }
    }

    // Wire up onChallengeSelect BEFORE curriculum sync
    window.arena.onChallengeSelect = async (challengeId) => {
        // Automatically switch to Editor tab on mobile screens
        const editorTabBtn = document.querySelector('.arena-tab-btn[data-target="editor"]');
        if (editorTabBtn) {
            editorTabBtn.click();
        }

        currentChallengeId = challengeId;
        if (window.arena) {
            if (!window.arena.state) window.arena.state = {};
            window.arena.state.currentChallenge = challengeId;
        }
        setConsolePanelVisible(true);

        // Fetch DevSecOps Intel for AppSec labs
        if (arenaTrack === 'appsec') {
            void loadIntelPanel(challengeId);
        }

        void connectLab(challengeId);

        if (window.loadAIHistory) {
            window.loadAIHistory(challengeId);
        }
    };

    try {
        if (initialize) setCurriculumModal('loading');
        await syncInfrasecCurriculum();
        startCurriculumAutoSync();

    } catch (err) {
        console.error("Failed to load real curriculum:", err);
        if (!curriculumLoaded) {
            setCurriculumModal('error', ui.the_arena_could_not_complete_its);
        }
    }

    // ─── AI Assistant Integration ────────────────────────────
    function initAIAssistant() {
        const launcher = document.getElementById('ai-assistant-launcher');
        const chatWindow = document.getElementById('ai-assistant-window');
        const closeBtn = document.getElementById('ai-assistant-close');
        const newChatBtn = document.getElementById('ai-new-chat');
        const chatMessages = document.getElementById('ai-chat-messages');
        const typingIndicator = document.getElementById('ai-typing-indicator');
        const form = document.getElementById('ai-chat-input-form');
        const input = document.getElementById('ai-chat-input');
        const sendBtn = document.getElementById('ai-chat-send');
        const scrollBottomBtn = document.getElementById('ai-scroll-bottom');
        const statusDot = document.querySelector('#ai-assistant-window .status-dot');
        const toggleHistoryBtn = document.getElementById('ai-toggle-history');
        const historyPanel = document.getElementById('ai-history-panel');
        const historyBackBtn = document.getElementById('ai-history-back');
        const historyList = document.getElementById('ai-history-list');
        const actionTrigger = document.getElementById('ai-action-trigger');
        const actionPopover = document.getElementById('ai-action-popover');
        const actionItems = document.querySelectorAll('.mentor-action-item');
        const modeBadge = document.getElementById('ai-mode-badge');

        let currentMode = "socratic";

        const standbyMarkup = chatMessages.innerHTML;
        chatMessages.addEventListener('click', event => {
            const prompt = event.target.closest('.mentor-prompt-chip');
            if (prompt && !input.disabled) {
                input.value = prompt.textContent.trim();
                input.dispatchEvent(new Event('input'));
                input.focus();
            }
        });

        let chatHistory = [];
        let activeChallengeId = null;
        let isStreaming = false;

        // AI Assistant is included directly in console.html inside #terminalWrapper,
        // so it stays within the terminal boundaries naturally without manual JS positioning.
        function positionMentorOverlay() {
            // No-op: handled entirely by CSS position: absolute; inset: 0;
        }

        // ─── Quota & Popover Helpers ─────────────────────────────
        const DEFAULT_QUOTA_LIMIT = Number(chatWindow.dataset.quotaLimit);
        const quotaStateByChallenge = {};

        function defaultQuota() {
            return {
                used: 0,
                limit: DEFAULT_QUOTA_LIMIT,
                remaining: DEFAULT_QUOTA_LIMIT,
                reset_at: null,
            };
        }

        function normalizeQuota(quota) {
            const limit = Number(quota?.limit) || DEFAULT_QUOTA_LIMIT;
            const used = Math.max(0, Number(quota?.used) || 0);
            return {
                used,
                limit,
                remaining: Math.max(0, Number.isFinite(Number(quota?.remaining)) ? Number(quota.remaining) : limit - used),
                reset_at: quota?.reset_at || null,
            };
        }

        function setQuotaState(challengeId, quota) {
            const normalized = normalizeQuota(quota);
            if (challengeId) {
                quotaStateByChallenge[challengeId] = normalized;
            }
            return normalized;
        }

        function getQuotaState(challengeId) {
            return challengeId && quotaStateByChallenge[challengeId]
                ? quotaStateByChallenge[challengeId]
                : defaultQuota();
        }

        function getQuotaResetLabel(quota) {
            const resetAt = quota?.reset_at ? new Date(quota.reset_at).getTime() : 0;
            if (!resetAt || Number.isNaN(resetAt)) return ui.resets_on_monday;

            const remainingMs = Math.max(0, resetAt - Date.now());
            const days = Math.floor(remainingMs / (24 * 60 * 60 * 1000));
            const hours = Math.floor((remainingMs % (24 * 60 * 60 * 1000)) / (60 * 60 * 1000));
            const minutes = Math.ceil((remainingMs % (60 * 60 * 1000)) / (60 * 1000));

            if (document.documentElement.lang === 'ka') {
                return days > 0 ? `განახლება ${days} დ. ${hours} სთ-ში` : `განახლება ${hours} სთ ${minutes} წთ-ში`;
            }
            if (days > 0) return `Resets in ${days}d ${hours}h`;
            if (hours > 0) return `Resets in ${hours}h ${minutes}m`;
            return `Resets in ${minutes}m`;
        }

        async function fetchQuota(challengeId) {
            if (!challengeId) {
                updateQuotaUI(null);
                return;
            }

            const token = localStorage.getItem('token');
            if (!token) {
                updateQuotaUI(challengeId);
                return;
            }

            try {
                const response = await fetch(`/api/v1/ai/quota/${encodeURIComponent(challengeId)}`, {
                    headers: { 'Authorization': `Bearer ${token}` }
                });
                if (response.status === 401) return;
                if (!response.ok) throw new Error(ui.quota_status_unavailable);
                const quota = await response.json();
                updateQuotaUI(challengeId, quota);
            } catch (err) {
                console.warn('Failed to load AI Mentor quota:', err);
                updateQuotaUI(challengeId);
            }
        }

        function updateQuotaUI(challengeId, quotaData = null) {
            const quota = quotaData ? setQuotaState(challengeId, quotaData) : getQuotaState(challengeId);
            const count = quota.used;
            const effLimit = quota.limit;
            const overQuota = quota.remaining <= 0;
            const remaining = quota.remaining;

            // ── SVG Ring ──
            const ringArc = document.getElementById('ai-quota-ring-arc');
            const ringWrap = document.getElementById('ai-quota-ring-wrap');

            if (ringArc) {
                const CIRC = 75.4;  // 2 * π * 12
                const progress = Math.min(count / effLimit, 1);
                ringArc.style.strokeDashoffset = CIRC * (1 - progress);
            }
            if (ringWrap) ringWrap.classList.toggle('over-quota', overQuota);

            // ── Popover Indicators ──
            const popoverUsed = document.getElementById('popover-used');
            const popoverLeft = document.getElementById('popover-left');
            const popoverProgressBar = document.getElementById('popover-progress-bar');
            const popoverPercent = document.getElementById('popover-percent');
            const popoverReset = document.getElementById('popover-reset');
            const quotaPopover = document.getElementById('ai-quota-popover');
            const pct = Math.min((count / effLimit) * 100, 100);

            if (popoverUsed) popoverUsed.textContent = `${count} / ${effLimit}`;
            if (popoverReset) popoverReset.textContent = getQuotaResetLabel(quota);
            if (popoverLeft) {
                popoverLeft.textContent = remaining;
                popoverLeft.className = 'value ' + (overQuota ? 'status-error' : remaining <= 3 ? 'status-warn' : 'status-ok');
            }
            if (popoverPercent) popoverPercent.textContent = `${Number(pct.toFixed(1))}%`;
            if (quotaPopover) {
                quotaPopover.classList.toggle('quota-state-error', overQuota);
                quotaPopover.classList.toggle('quota-state-warn', !overQuota && remaining <= 3);
            }
            if (popoverProgressBar) {
                popoverProgressBar.style.width = `${pct}%`;
                popoverProgressBar.classList.toggle('warning-progress', overQuota || remaining <= 3);
            }

            // ── Disable/Enable Input when limit is reached ──
            if (input) {
                if (overQuota) {
                    input.disabled = true;
                    input.placeholder = ui.quota_exceeded_for_this_task;
                    input.value = '';
                    input.style.height = 'auto';
                } else {
                    input.disabled = false;
                    input.placeholder = ui.ask_mentor;
                }
            }
            if (sendBtn) {
                sendBtn.disabled = overQuota;
            }

            // ── Quota Exceeded Banner ──
            const banner = document.getElementById('ai-quota-banner');
            if (banner) banner.classList.toggle('hidden', !overQuota);
        }

        if (statusDot) {
            statusDot.classList.add('breathing');
        }

        // Cyberpunk synthesised sound effects (zero dependency, pure Web Audio)
        function playCyberBeep(isIncoming = false) {
            try {
                const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
                const osc = audioCtx.createOscillator();
                const gainNode = audioCtx.createGain();

                osc.connect(gainNode);
                gainNode.connect(audioCtx.destination);

                if (isIncoming) {
                    // High double chirp for incoming AI message
                    osc.type = 'sine';
                    osc.frequency.setValueAtTime(880, audioCtx.currentTime); // A5
                    osc.frequency.setValueAtTime(1200, audioCtx.currentTime + 0.05); // D6
                    gainNode.gain.setValueAtTime(0.04, audioCtx.currentTime);
                    gainNode.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.15);
                    osc.start(audioCtx.currentTime);
                    osc.stop(audioCtx.currentTime + 0.15);
                } else {
                    // Short clicky beep for outgoing user message
                    osc.type = 'triangle';
                    osc.frequency.setValueAtTime(600, audioCtx.currentTime);
                    gainNode.gain.setValueAtTime(0.03, audioCtx.currentTime);
                    gainNode.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.06);
                    osc.start(audioCtx.currentTime);
                    osc.stop(audioCtx.currentTime + 0.06);
                }
            } catch (e) {
                // Browser blocked audio context or audio unsupported
            }
        }

        // ─── Chat History Panel Logic ────────────────────────────
        function loadAllHistories() {
            if (!historyList) return;

            historyList.innerHTML = "";
            let historyCount = 0;

            const keys = [];
            for (let i = 0; i < localStorage.length; i++) {
                const key = localStorage.key(i);
                if (key && key.startsWith(historyPrefix)) {
                    keys.push(key);
                }
            }

            keys.sort().reverse();

            for (const key of keys) {
                const rawId = key.replace(historyPrefix, '');
                if (!rawId || rawId === 'undefined' || rawId === 'null') continue;

                let challengeId = rawId;
                const match = rawId.match(/^(.*)_(\d{13})$/);
                if (match) {
                    challengeId = match[1];
                }

                const challenge = (window.arena && window.arena.challenges) ? window.arena.challenges[challengeId] : null;
                const challengeName = challenge ? challenge.label : challengeId;

                let historyData = [];
                try {
                    historyData = JSON.parse(localStorage.getItem(key)) || [];
                } catch (e) {
                    console.error("Failed to parse history data", e);
                }

                if (historyData.length === 0) continue;

                historyCount++;

                const lastMsg = historyData[historyData.length - 1];
                const lastMsgText = lastMsg ? lastMsg.content : ui.empty_conversation;
                const isModel = lastMsg ? lastMsg.role === 'model' : false;
                const previewText = (isModel ? ui.mentor : ui.you) + lastMsgText;

                const itemEl = document.createElement('div');
                itemEl.className = `history-item ${key === `${historyPrefix}${activeChallengeId}` ? 'active' : ''}`;
                itemEl.dataset.key = key;
                itemEl.dataset.challengeId = challengeId;

                itemEl.innerHTML = `
                    <div class="history-item-header">
                        <span class="history-item-title">${challengeName}</span>
                        <button class="history-item-delete" data-key="${key}" title="${ui.delete_chat_history}">
                            <i class="fas fa-trash-alt"></i>
                        </button>
                    </div>
                    <div class="history-item-preview">${previewText}</div>
                    <div class="history-item-meta">
                        <span>${historyData.length} ${ui.messages}</span>
                        <span>${challengeId.toUpperCase()}</span>
                    </div>
                `;

                itemEl.addEventListener('click', (e) => {
                    if (e.target.closest('.history-item-delete')) return;
                    if (window.arena && typeof window.arena.selectChallenge === 'function') {
                        window.arena.selectChallenge(challengeId);
                    }
                    if (window.loadAIHistoryKey) {
                        window.loadAIHistoryKey(key, challengeId);
                    } else if (window.loadAIHistory) {
                        window.loadAIHistory(challengeId);
                    }

                    if (historyPanel) {
                        historyPanel.classList.add('hidden');
                    }
                    playCyberBeep(true);
                });

                const deleteBtn = itemEl.querySelector('.history-item-delete');
                if (deleteBtn) {
                    deleteBtn.addEventListener('click', (e) => {
                        e.stopPropagation();
                        const targetKey = deleteBtn.dataset.key;
                        playCyberBeep(false);
                        localStorage.removeItem(targetKey);
                        if (targetKey === `${historyPrefix}${activeChallengeId}`) {
                            chatHistory = [];
                            chatMessages.innerHTML = standbyMarkup;
                        }
                        loadAllHistories();
                    });
                }

                historyList.appendChild(itemEl);
            }

            if (historyCount === 0) {
                historyList.innerHTML = `
                    <div class="history-empty">
                        <i class="fas fa-folder-open"></i>
                        <span>${ui.no_history}</span>
                        <small style="opacity: 0.5; font-size: 0.65rem;">${ui.start_chat}</small>
                    </div>
                `;
            }
        }

        if (toggleHistoryBtn && historyPanel) {
            toggleHistoryBtn.addEventListener('click', () => {
                historyPanel.classList.remove('hidden');
                loadAllHistories();
                playCyberBeep(false);
            });
        }

        if (historyBackBtn && historyPanel) {
            historyBackBtn.addEventListener('click', () => {
                historyPanel.classList.add('hidden');
                playCyberBeep(false);
            });
        }

        // Persistence functions
        window.loadAIHistoryKey = function (key, challengeId) {
            const cid = challengeId || activeChallengeId || currentChallengeId;
            if (cid) activeChallengeId = cid;

            const savedHistory = localStorage.getItem(key);
            if (savedHistory) {
                try {
                    chatHistory = JSON.parse(savedHistory);
                    renderHistory();
                } catch (e) {
                    chatHistory = [];
                    chatMessages.innerHTML = standbyMarkup;
                }
            } else {
                chatHistory = [];
                chatMessages.innerHTML = standbyMarkup;
            }
            if (scrollBottomBtn) scrollBottomBtn.classList.add('hidden');
            updateQuotaUI(cid);
            fetchQuota(cid);
        };

        window.loadAIHistory = function (challengeId) {
            const cid = challengeId || activeChallengeId || currentChallengeId || (window.arena && window.arena.state && window.arena.state.currentChallenge);
            if (!cid || cid === 'undefined' || cid === 'null') return;
            activeChallengeId = cid;
            if (window.arena) {
                if (!window.arena.state) window.arena.state = {};
                window.arena.state.currentChallenge = cid;
            }

            // Reset typing and input states when switching challenges
            if (typingIndicator) typingIndicator.classList.add('hidden');
            if (statusDot) {
                statusDot.classList.remove('active-typing');
                statusDot.classList.add('breathing');
            }
            if (input) input.disabled = false;
            if (sendBtn) sendBtn.disabled = false;

            const historyKey = `${historyPrefix}${cid}`;
            const savedHistory = localStorage.getItem(historyKey);

            if (savedHistory) {
                chatHistory = JSON.parse(savedHistory);
                renderHistory();
            } else {
                chatHistory = [];
                chatMessages.innerHTML = standbyMarkup;
            }
            if (scrollBottomBtn) scrollBottomBtn.classList.add('hidden');
            updateQuotaUI(cid);
            fetchQuota(cid);
        };

        function renderHistory() {
            if (chatHistory.length === 0) {
                chatMessages.innerHTML = standbyMarkup;
                return;
            }
            chatMessages.innerHTML = "";
            const userName = (localStorage.getItem('full_name') || localStorage.getItem('username') || ui.student).toUpperCase();
            chatHistory.forEach(msg => {
                const isUser = msg.role === 'user';
                const msgEl = document.createElement('div');
                msgEl.className = `message ${isUser ? 'user' : 'assistant'}`;
                msgEl.innerHTML = `
                    <div class="message-sender">${isUser ? ui.student : ui.mentor_alt}</div>
                    <div class="message-content">${formatMarkdown(msg.content)}</div>
                `;
                chatMessages.appendChild(msgEl);
            });
            scrollToBottom();
        }

        function saveHistory() {
            const cid = activeChallengeId || currentChallengeId || (window.arena && window.arena.state && window.arena.state.currentChallenge);
            if (cid && cid !== 'undefined' && cid !== 'null') {
                const historyKey = `${historyPrefix}${cid}`;
                localStorage.setItem(historyKey, JSON.stringify(chatHistory));
            }
        }

        // ─── Popover & Quota Purchase Actions ─────────────────────
        const quotaRingWrap = document.getElementById('ai-quota-ring-wrap');
        const quotaPopover = document.getElementById('ai-quota-popover');
        const popoverClose = document.getElementById('ai-quota-popover-close');

        function showQuota(open) {
            quotaPopover.classList.toggle('hidden', !open);
            quotaRingWrap.setAttribute('aria-expanded', String(open));
        }

        quotaRingWrap.addEventListener('click', () => showQuota(quotaPopover.classList.contains('hidden')));
        popoverClose.addEventListener('click', () => {
            showQuota(false);
            quotaRingWrap.focus();
        });
        document.addEventListener('click', (event) => {
            if (!quotaPopover.classList.contains('hidden') && !event.target.closest('#ai-quota-ring-wrap, #ai-quota-popover')) showQuota(false);
        });
        chatWindow.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && !quotaPopover.classList.contains('hidden')) {
                event.stopPropagation();
                popoverClose.click();
            }
        });

        function setMentorOpen(isOpen) {
            if (!isOpen) showQuota(false);
            if (chatWindow) {
                chatWindow.classList.toggle('hidden', !isOpen);
            }
            if (launcher) {
                launcher.classList.toggle('is-open', isOpen);
                launcher.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
            }
            // Let the terminal wrapper remain in place to preserve container height
            // The mentor window overlay with inset:0 will cover it completely
            if (isOpen) {
                positionMentorOverlay();
                if (input) input.focus();
                scrollToBottom();
            } else {
                if (chatWindow) {
                    chatWindow.style.top = chatWindow.style.left =
                    chatWindow.style.width = chatWindow.style.height = '';
                }
                if (historyPanel) historyPanel.classList.add('hidden');
            }
        }

        // Toggle chat window
        launcher.addEventListener('click', () => {
            // Switch to Terminal tab on mobile since the mentor window resides inside it
            const terminalTabBtn = document.querySelector('.arena-tab-btn[data-target="terminal"]');
            if (terminalTabBtn) {
                terminalTabBtn.click();
            }
            const willOpen = chatWindow.classList.contains('hidden');
            setMentorOpen(willOpen);
        });

        window.addEventListener('resize', () => {
            if (!chatWindow.classList.contains('hidden')) {
                positionMentorOverlay();
            }
        });

        closeBtn.addEventListener('click', () => {
            setMentorOpen(false);
        });
        // New Chat
        if (newChatBtn) {
            newChatBtn.addEventListener('click', () => {
                const cid = activeChallengeId || currentChallengeId || (window.arena && window.arena.state && window.arena.state.currentChallenge);
                if (cid && chatHistory.length > 0) {
                    // Archive current conversation so it remains preserved in History panel
                    const archiveKey = `${historyPrefix}${cid}_${Date.now()}`;
                    localStorage.setItem(archiveKey, JSON.stringify(chatHistory));
                    localStorage.removeItem(`${historyPrefix}${cid}`);
                }
                chatHistory = [];
                chatMessages.innerHTML = standbyMarkup;
                if (scrollBottomBtn) scrollBottomBtn.classList.add('hidden');
                playCyberBeep(false);
                input.value = "";
                input.style.height = 'auto';
                input.focus();
            });
        }

        function scrollToBottom() {
            chatMessages.scrollTo({
                top: chatMessages.scrollHeight,
                behavior: 'smooth'
            });
        }

        function appendMessage(sender, text, isUser, stream = false) {
            const msgEl = document.createElement('div');
            msgEl.className = `message ${isUser ? 'user' : 'assistant'}`;
            const userName = (localStorage.getItem('full_name') || localStorage.getItem('username') || ui.student).toUpperCase();

            msgEl.innerHTML = `
                <div class="message-sender">${isUser ? ui.student : ui.mentor_alt}</div>
                <div class="message-content"></div>
            `;
            chatMessages.appendChild(msgEl);

            const contentEl = msgEl.querySelector('.message-content');

            if (isUser || !stream) {
                contentEl.innerHTML = formatMarkdown(text);
                scrollToBottom();
            } else {
                isStreaming = true;
                msgEl.classList.add('streaming');
                const tokens = text.match(/\s+|\S+/g) || [];
                let tokenIndex = 0;
                let streamedText = '';

                // Natural assistant-style streaming: quick words, brief punctuation pauses.
                function getDelay(token) {
                    const t = token.trim();
                    if (!t) return 12;
                    if (/[.!?。！？]$/.test(t)) return 120;
                    if (/[,;:،،؛\-–—]$/.test(t)) return 55;
                    if (t.length > 16) return 18;
                    return 24;
                }

                function renderStreaming(textChunk) {
                    contentEl.innerHTML = `${formatMarkdown(textChunk)}<span class="stream-cursor" aria-hidden="true"></span>`;
                }

                input.disabled = true;
                sendBtn.disabled = true;

                function streamText() {
                    if (tokenIndex < tokens.length) {
                        const currentToken = tokens[tokenIndex];
                        tokenIndex++;
                        streamedText += currentToken;
                        renderStreaming(streamedText);
                        scrollToBottom();
                        setTimeout(streamText, getDelay(currentToken));
                    } else {
                        msgEl.classList.remove('streaming');
                        contentEl.innerHTML = formatMarkdown(text);
                        scrollToBottom();
                        isStreaming = false;
                        updateQuotaUI(activeChallengeId);
                        if (!input.disabled) input.focus();
                    }
                }
                renderStreaming('');
                streamText();
            }
        }

        // Monitor scroll to show/hide scroll-to-bottom floating button
        chatMessages.addEventListener('scroll', () => {
            if (!scrollBottomBtn) return;
            const threshold = 120; // px from bottom
            const distanceToBottom = chatMessages.scrollHeight - chatMessages.scrollTop - chatMessages.clientHeight;

            if (distanceToBottom > threshold) {
                scrollBottomBtn.classList.remove('hidden');
            } else {
                scrollBottomBtn.classList.add('hidden');
            }
        });

        // Click handler for scroll-to-bottom button
        if (scrollBottomBtn) {
            scrollBottomBtn.addEventListener('click', () => {
                scrollToBottom();
            });
        }

        // Event delegation for copy buttons inside code blocks
        chatMessages.addEventListener('click', async (e) => {
            const copyBtn = e.target.closest('.code-copy-btn');
            if (copyBtn) {
                const container = copyBtn.closest('.code-block-container');
                const pre = container.querySelector('pre');
                if (pre) {
                    // Extract code without HTML tags
                    const code = pre.innerText || pre.textContent;
                    try {
                        await navigator.clipboard.writeText(code);
                        copyBtn.classList.add('success');
                        copyBtn.innerHTML = '<i class="fas fa-check"></i> Copied!';

                        setTimeout(() => {
                            copyBtn.classList.remove('success');
                            copyBtn.innerHTML = '<i class="fas fa-copy"></i> Copy';
                        }, 2000);
                    } catch (err) {
                        console.error('Failed to copy text: ', err);
                    }
                }
            }
        });

        // Auto-expand textarea
        input.addEventListener('input', () => {
            input.style.height = 'auto';
            input.style.height = (input.scrollHeight - 4) + 'px';
        });

        // Send on enter (without shift)
        input.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                form.dispatchEvent(new Event('submit'));
            }
        });

        // Action Menu Logic
        if (actionTrigger && actionPopover) {
            actionTrigger.addEventListener('click', (e) => {
                e.stopPropagation();
                actionPopover.classList.toggle('hidden');
                actionTrigger.classList.toggle('active');
            });

            document.addEventListener('click', (e) => {
                if (!actionPopover.contains(e.target) && e.target !== actionTrigger && !actionTrigger.contains(e.target)) {
                    actionPopover.classList.add('hidden');
                    actionTrigger.classList.remove('active');
                }
            });

            actionItems.forEach(item => {
                item.addEventListener('click', (e) => {
                    const isAlreadyActive = item.classList.contains('active');
                    actionItems.forEach(i => i.classList.remove('active'));
                    
                    if (isAlreadyActive) {
                        currentMode = "socratic";
                        modeBadge.classList.add('hidden');
                    } else {
                        item.classList.add('active');
                        currentMode = item.dataset.mode;
                        
                        if (currentMode === "step_by_step") {
                            modeBadge.innerHTML = '<i class="fas fa-paw"></i> ' + ui.step_mode;
                            modeBadge.classList.remove('hidden');
                        } else if (currentMode === "analyze_code") {
                            modeBadge.innerHTML = '<i class="fas fa-search"></i> ' + ui.analyze;
                            modeBadge.classList.remove('hidden');
                            
                            // Optional: automatically populate input for quick action
                            input.value = ui.please_analyze_my_code_and_find;
                            input.style.height = 'auto';
                            input.style.height = (input.scrollHeight) + 'px';
                            input.focus();
                        }
                    }
                    
                    actionPopover.classList.add('hidden');
                    actionTrigger.classList.remove('active');
                });
            });
        }

        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            const text = input.value.trim();
            if (!text) return;

            const challengeId = activeChallengeId || currentChallengeId || (window.arena && window.arena.state && window.arena.state.currentChallenge);
            if (!challengeId || challengeId === 'undefined' || challengeId === 'null') {
                appendMessage('SYSTEM', ui.please_select_a_challenge_from_the, false);
                input.value = '';
                input.style.height = 'auto';
                return;
            }
            activeChallengeId = challengeId;

            // Use the last backend quota snapshot to avoid avoidable submissions.
            if (getQuotaState(challengeId).remaining <= 0) {
                updateQuotaUI(challengeId);
                return;
            }

            // Audio feedback (click)
            playCyberBeep(false);

            // Clear input
            input.value = '';
            input.style.height = 'auto';

            // Clear standby if it is shown
            if (chatMessages.querySelector('.system-standby')) {
                chatMessages.innerHTML = "";
            }

            // Add user message to UI and history
            appendMessage('USER', text, true);
            chatHistory.push({ role: 'user', content: text });
            saveHistory();

            // Show typing indicator & animate status dot
            typingIndicator.classList.remove('hidden');
            if (statusDot) {
                statusDot.classList.remove('breathing');
                statusDot.classList.add('active-typing');
            }
            scrollToBottom();

            // Disable inputs
            input.disabled = true;
            sendBtn.disabled = true;

            const token = localStorage.getItem('token');
            const userCode = (window.arena && window.arena.editorInstance) ? window.arena.editorInstance.getValue() : "";
            const targetChallengeId = challengeId;

            try {
                const response = await fetch('/api/v1/ai/chat', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'Authorization': `Bearer ${token}`
                    },
                    body: JSON.stringify({
                        challenge_id: targetChallengeId,
                        user_code: userCode,
                        messages: chatHistory,
                        language: document.documentElement.lang,
                        mode: currentMode
                    })
                });

                const data = await response.json().catch(() => ({}));

                if (response.status === 401) {
                    if (activeChallengeId === targetChallengeId) {
                        appendMessage('SYSTEM', ui.session_expired_please_log_in_again, false);
                    }
                    localStorage.removeItem('token');
                    setTimeout(() => window.location.replace('/login'), 2000);
                    return;
                }

                if (response.status === 429) {
                    if (activeChallengeId === targetChallengeId) {
                        typingIndicator.classList.add('hidden');
                        if (statusDot) {
                            statusDot.classList.remove('active-typing');
                            statusDot.classList.add('breathing');
                        }
                    }

                    const detail = data.detail || {};
                    if (detail.quota) updateQuotaUI(targetChallengeId, detail.quota);
                    if (activeChallengeId === targetChallengeId) {
                        appendMessage('SYSTEM', ui.weekly_ai_mentor_quota_reached_resets, false);
                        playCyberBeep(true);
                    }
                    return;
                }

                if (!response.ok) {
                    if (activeChallengeId === targetChallengeId) {
                        typingIndicator.classList.add('hidden');
                        if (statusDot) {
                            statusDot.classList.remove('active-typing');
                            statusDot.classList.add('breathing');
                        }
                        const detail = data.detail;
                        const errorMessage = typeof detail === 'string'
                            ? detail
                            : detail?.message || `Request failed (${response.status})`;
                        appendMessage('SYSTEM', `⚠️ ${errorMessage}`, false);
                        playCyberBeep(true);
                    }
                    return;
                }

                if (data.quota) updateQuotaUI(targetChallengeId, data.quota);

                if (data.points !== null && data.points !== undefined) {
                    localStorage.setItem('user_xp', data.points);
                }

                // Always persist reply to the target challenge's localStorage
                const historyKey = `${historyPrefix}${targetChallengeId}`;
                const savedHistStr = localStorage.getItem(historyKey);
                let savedHist = savedHistStr ? JSON.parse(savedHistStr) : [];
                savedHist.push({ role: 'model', content: data.reply });
                localStorage.setItem(historyKey, JSON.stringify(savedHist));

                // ONLY stream response & update UI if student is STILL on the target challenge
                if (activeChallengeId === targetChallengeId) {
                    chatHistory = savedHist;
                    typingIndicator.classList.add('hidden');
                    if (statusDot) {
                        statusDot.classList.remove('active-typing');
                        statusDot.classList.add('breathing');
                    }
                    appendMessage('SYSTEM', data.reply, false, true);
                    playCyberBeep(true);
                }

            } catch (err) {
                if (activeChallengeId === targetChallengeId) {
                    typingIndicator.classList.add('hidden');
                    if (statusDot) {
                        statusDot.classList.remove('active-typing');
                        statusDot.classList.add('breathing');
                    }
                    appendMessage('SYSTEM', ui.connection_error_please_try_again_later, false);
                }
                console.error(err);
            } finally {
                if (!isStreaming && activeChallengeId === targetChallengeId) {
                    updateQuotaUI(targetChallengeId);
                    if (!input.disabled) input.focus();
                }
            }
        });

        // Initialize history and quota badge on load if challenge is already selected
        const initialChallenge = activeChallengeId || currentChallengeId || (window.arena && window.arena.state && window.arena.state.currentChallenge);
        if (initialChallenge && initialChallenge !== 'undefined' && initialChallenge !== 'null') {
            window.loadAIHistory(initialChallenge);
        } else {
            updateQuotaUI(null);
        }
    }

    initAIAssistant();
});
