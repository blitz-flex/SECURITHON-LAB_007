/**
 * Arena Page Entry Point — TryHackMe-Style Lab Engine
 * Manages lab lifecycle, status polling, and terminal connection.
 */
import { readEditorSettings } from '../utils/editorPreferences.js';
import { localizeLab } from '../utils/labLocale.js';
import { Arena } from '../modules/arena.js?v=48';
import { Terminal } from '../modules/terminal.js?v=23';
import { mentorHistoryPrefix, mentorPrivacyKey, readMentorPrivacy, rememberMentorPrivacy, requestMentorPrivacy } from '../utils/mentorPrivacy.js';
import { formatMarkdown } from '../utils/markdown.js?v=1';

document.addEventListener('DOMContentLoaded', async () => {

    // ─── DOM References ───────────────────────────────────────
    const terminalConnectionLabel = document.getElementById('terminalConnectionLabel');
    const terminalNode = document.getElementById('terminalContainer');
    const trackTitle = document.getElementById('trackTitle');
    const arenaLayout = document.getElementById('arenaLayout');
    const consolePanel = document.getElementById('consolePanel');

    const username = localStorage.getItem('username') || 'guest';
    const historyPrefix = mentorHistoryPrefix(username);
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
        if (arenaLayout.dataset.terminalConfigured !== 'true' || !lab || !window.Terminal) return;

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

    const themeTrigger = document.getElementById('arena-editor-theme-trigger');
    const themeMenu = document.getElementById('arena-editor-theme-menu');
    const themeSelect = document.getElementById('arena-editor-theme');
    const { editorTheme } = readEditorSettings();
    if ([...themeSelect.options].some(option => option.value === editorTheme)) {
        themeSelect.value = editorTheme;
    }
    themeSelect.addEventListener('change', () => {
        localStorage.setItem('seclab_settings', JSON.stringify({
            ...readEditorSettings(), editorTheme: themeSelect.value,
        }));
        window.arena.applyEditorTheme();
    });

    function positionThemeMenu() {
        const trigger = themeTrigger.getBoundingClientRect();
        themeMenu.dataset.placement = trigger.left >= 166 ? 'left' : 'above';
        themeMenu.style.setProperty('--editor-theme-anchor-x', `${trigger.left}px`);
        themeMenu.style.setProperty('--editor-theme-anchor-top', `${trigger.top}px`);
        themeMenu.style.setProperty('--editor-theme-control-height', `${trigger.height}px`);
        themeMenu.style.setProperty('--editor-theme-anchor-y', `${trigger.top + trigger.height / 2}px`);
    }

    themeMenu.addEventListener('beforetoggle', (event) => {
        if (event.newState === 'open') positionThemeMenu();
    });
    window.addEventListener('resize', () => {
        if (themeMenu.matches(':popover-open')) positionThemeMenu();
    });
    window.addEventListener('scroll', () => {
        if (themeMenu.matches(':popover-open')) positionThemeMenu();
    }, { capture: true, passive: true });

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
        const statusDot = chatWindow.querySelector('.mentor-status-dot');
        const toggleHistoryBtn = document.getElementById('ai-toggle-history');
        const historyPanel = document.getElementById('ai-history-panel');
        const historyBackBtn = document.getElementById('ai-history-back');
        const historyList = document.getElementById('ai-history-list');
        const actionTrigger = document.getElementById('ai-action-trigger');
        const actionPopover = document.getElementById('ai-action-popover');
        const actionItems = document.querySelectorAll('.mentor-action-item');
        const modeBadge = document.getElementById('ai-mode-badge');

        let currentMode = "step_by_step";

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
        let activeKey = null;
        let quotaTimer;
        const pending = new Map();
        const drafts = new Map();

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

            const totalMinutes = Math.max(0, Math.ceil((resetAt - Date.now()) / 60000));
            const days = Math.floor(totalMinutes / 1440);
            const hours = Math.floor(totalMinutes / 60) % 24;
            const minutes = totalMinutes % 60;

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

            const previous = quotaStateByChallenge[challengeId];
            try {
                const response = await fetch(`/api/v1/ai/quota/${encodeURIComponent(challengeId)}`, {
                    headers: { 'Authorization': `Bearer ${token}` }
                });
                if (response.status === 401) return;
                if (!response.ok) throw new Error(ui.quota_status_unavailable);
                const quota = await response.json();
                if (quotaStateByChallenge[challengeId] === previous) updateQuotaUI(challengeId, quota);
            } catch (err) {
                console.warn('Failed to load AI Mentor quota:', err);
                updateQuotaUI(challengeId);
            }
        }

        function updateQuotaUI(challengeId, quotaData = null) {
            const quota = quotaData ? setQuotaState(challengeId, quotaData) : getQuotaState(challengeId);
            if (challengeId !== activeChallengeId) return;
            clearTimeout(quotaTimer);
            const reset = Date.parse(quota.reset_at);
            if (reset > Date.now()) {
                quotaTimer = setTimeout(() => fetchQuota(challengeId), reset - Date.now() + 500);
            }
            const effLimit = quota.limit;
            const overQuota = quota.remaining <= 0;
            const remaining = quota.remaining;

            const state = overQuota ? 'empty' : remaining <= 3 ? 'low' : 'available';
            document.getElementById('ai-quota-trigger').dataset.quotaState = state;
            document.getElementById('ai-quota-popover').dataset.quotaState = state;
            const fraction = effLimit > 0 ? Math.min(remaining / effLimit, 1) : 0;
            document.getElementById('quota-arc').style.strokeDashoffset = 100 * (1 - fraction);
            const remainingPercent = Math.round(fraction * 1000) / 10;
            document.getElementById('popover-left').textContent = `${remainingPercent}%`;
            document.getElementById('popover-used').textContent = `${(100 - remainingPercent).toFixed(1).replace(/\.0$/, "")}%`;
            document.getElementById('popover-reset').textContent = getQuotaResetLabel(quota);
            document.getElementById('popover-progress-bar').style.width = `${fraction * 100}%`;

            const waiting = pending.has(activeKey);
            input.disabled = sendBtn.disabled = overQuota || waiting;
            input.placeholder = overQuota ? ui.quota_exceeded_for_this_task : ui.ask_mentor;
            if (newChatBtn) newChatBtn.disabled = waiting || pending.has(historyPrefix + challengeId);
            typingIndicator.classList.toggle('hidden', !waiting);
            statusDot?.classList.toggle('active-typing', waiting);
            statusDot?.classList.toggle('breathing', !waiting);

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

            keys.sort((a, b) => Number(b === activeKey) - Number(a === activeKey) || b.localeCompare(a));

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

                const historyData = readConversation(key);
                if (historyData.length === 0) continue;

                historyCount++;

                const lastMsg = historyData[historyData.length - 1];
                const lastMsgText = lastMsg ? lastMsg.content : ui.empty_conversation;
                const isModel = lastMsg ? lastMsg.role === 'model' : false;
                const previewText = (isModel ? ui.mentor : ui.you) + ' ' + lastMsgText;
                const escape = value => window.arena.escapeHtml(value);

                const itemEl = document.createElement('div');
                itemEl.className = `history-item ${key === activeKey ? 'active' : ''}`;
                itemEl.dataset.key = key;
                itemEl.dataset.challengeId = challengeId;

                itemEl.innerHTML = `
                    <button type="button" class="history-open" ${challenge ? '' : 'disabled'}>
                        <span class="history-item-title">${escape(challengeName)}</span>
                        <span class="history-item-preview">${escape(previewText)}</span>
                        <span class="history-item-meta">${historyData.length} ${ui.messages}</span>
                    </button>
                    <button type="button" class="history-item-delete" aria-label="${ui.delete_chat_history}" title="${ui.delete_chat_history}">
                        <i class="fas fa-trash-alt" aria-hidden="true"></i>
                    </button>
                `;

                itemEl.querySelector('.history-open').addEventListener('click', () => {
                    if (!challenge) return;
                    if (window.arena.state.currentChallenge !== challengeId) {
                        window.arena.selectChallenge(challengeId);
                        if (window.arena.state.currentChallenge !== challengeId) return;
                    }
                    if (key !== activeKey) loadConversation(key, challengeId);

                    setHistoryOpen(false);
                    if (!input.disabled) input.focus();
                    playCyberBeep(true);
                });

                const deleteBtn = itemEl.querySelector('.history-item-delete');
                if (deleteBtn) {
                    deleteBtn.addEventListener('click', (e) => {
                        e.stopPropagation();
                        playCyberBeep(false);
                        localStorage.removeItem(key);
                        pending.delete(key);
                        drafts.delete(key);
                        if (key === activeKey) {
                            input.value = '';
                            window.loadAIHistory(challengeId);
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
                        <small>${ui.start_chat}</small>
                    </div>
                `;
            }
        }

        function setHistoryOpen(open) {
            historyPanel.classList.toggle('hidden', !open);
            historyPanel.setAttribute('aria-hidden', String(!open));
            toggleHistoryBtn.setAttribute('aria-expanded', String(open));
            for (const panel of chatWindow.querySelectorAll('.mentor-header, .mentor-body')) {
                panel.inert = open;
            }
            if (open) {
                loadAllHistories();
                historyBackBtn.focus();
            } else {
                toggleHistoryBtn.focus();
            }
        }

        toggleHistoryBtn.addEventListener('click', () => setHistoryOpen(true));
        historyBackBtn.addEventListener('click', () => setHistoryOpen(false));
        historyPanel.addEventListener('keydown', event => {
            if (event.key === 'Escape') {
                event.stopPropagation();
                setHistoryOpen(false);
            }
        });

        let privacy = readMentorPrivacy(username);

        function applyPrivacy(next) {
            if (!next || (privacy && next.revision < privacy.revision)) return;
            const cleared = next.revision > (privacy?.revision ?? 0);
            const resumedSaving = next.enabled && !privacy?.enabled;
            privacy = next;
            if (!cleared && !resumedSaving) return;
            chatHistory = !cleared && activeKey ? readConversation(activeKey) : [];
            pending.clear();
            drafts.clear();
            input.value = '';
            input.dispatchEvent(new Event('input'));
            renderHistory();
            updateQuotaUI(activeChallengeId);
            if (!historyPanel.classList.contains('hidden')) loadAllHistories();
        }

        function syncPrivacy() {
            requestMentorPrivacy().then(applyPrivacy).catch(() => {});
        }

        window.addEventListener('storage', (event) => {
            if (event.key === mentorPrivacyKey(username)) applyPrivacy(readMentorPrivacy(username));
        });
        document.addEventListener('visibilitychange', () => {
            if (!document.hidden) syncPrivacy();
        });
        syncPrivacy();

        function readConversation(key) {
            try {
                const saved = JSON.parse(localStorage.getItem(key) || '[]');
                if (!Array.isArray(saved)) return [];
                return saved.filter(msg => ['user', 'model'].includes(msg?.role) &&
                    typeof msg.content === 'string' && msg.content.trim());
            } catch {
                return [];
            }
        }

        function loadConversation(key, cid) {
            if (activeKey) drafts.set(activeKey, input.value);
            activeKey = key;
            activeChallengeId = cid;
            input.value = drafts.get(key) || '';
            input.dispatchEvent(new Event('input'));
            chatHistory = readConversation(key);
            renderHistory();
            if (pending.has(key)) appendMessage(pending.get(key).content, true);
            scrollBottomBtn?.classList.add('hidden');
            updateQuotaUI(cid);
            fetchQuota(cid);
        }

        window.loadAIHistory = function (cid) {
            if (cid) loadConversation(historyPrefix + cid, cid);
        };

        function renderHistory() {
            if (chatHistory.length === 0) {
                chatMessages.innerHTML = standbyMarkup;
                return;
            }
            chatMessages.innerHTML = "";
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

        const quotaTrigger = document.getElementById('ai-quota-trigger');
        const quotaPopover = document.getElementById('ai-quota-popover');
        const popoverClose = document.getElementById('ai-quota-popover-close');

        function showQuota(open) {
            quotaPopover.classList.toggle('hidden', !open);
            quotaTrigger.setAttribute('aria-expanded', String(open));
        }

        quotaTrigger.addEventListener('click', () => showQuota(quotaPopover.classList.contains('hidden')));
        popoverClose.addEventListener('click', () => {
            showQuota(false);
            quotaTrigger.focus();
        });
        document.addEventListener('click', (event) => {
            if (!quotaPopover.classList.contains('hidden') && !event.target.closest('#ai-quota-trigger, #ai-quota-popover')) showQuota(false);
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
            chatWindow.setAttribute('aria-hidden', String(!isOpen));
            if (isOpen) {
                syncPrivacy();
                if (activeChallengeId) fetchQuota(activeChallengeId);
                positionMentorOverlay();
                resizeInput();
                if (input) input.focus();
                scrollToBottom();
            } else {
                if (chatWindow) {
                    chatWindow.style.top = chatWindow.style.left =
                    chatWindow.style.width = chatWindow.style.height = '';
                }
                if (!historyPanel.classList.contains('hidden')) setHistoryOpen(false);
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
                resizeInput();
            }
        });

        closeBtn.addEventListener('click', () => {
            setMentorOpen(false);
        });
        // New Chat
        if (newChatBtn) {
            newChatBtn.addEventListener('click', () => {
                const cid = activeChallengeId;
                if (!cid || pending.has(activeKey) || pending.has(historyPrefix + cid)) return;
                const mainKey = historyPrefix + cid;
                const current = readConversation(mainKey);
                if (privacy?.enabled && current.length) {
                    localStorage.setItem(mainKey + '_' + Date.now(), JSON.stringify(current));
                    localStorage.removeItem(mainKey);
                }
                input.value = '';
                drafts.delete(mainKey);
                if (privacy?.enabled) {
                    loadConversation(mainKey, cid);
                } else {
                    activeKey = mainKey;
                    chatHistory = [];
                    renderHistory();
                }
                playCyberBeep(false);
                input.value = "";
                resizeInput();
                input.focus();
            });
        }

        function scrollToBottom() {
            chatMessages.scrollTo({
                top: chatMessages.scrollHeight,
                behavior: 'smooth'
            });
        }

        function appendMessage(text, isUser = false, reveal = false) {
            const wasNearBottom = chatMessages.scrollHeight - chatMessages.scrollTop
                - chatMessages.clientHeight <= 120;
            const msgEl = document.createElement('div');
            msgEl.className = `message ${isUser ? 'user' : 'assistant'}`;
            if (reveal) msgEl.classList.add('mentor-reply-new');

            msgEl.innerHTML = `
                <div class="message-sender">${isUser ? ui.student : ui.mentor_alt}</div>
                <div class="message-content"></div>
            `;
            msgEl.querySelector('.message-content').innerHTML = formatMarkdown(text);
            chatMessages.appendChild(msgEl);
            if (!reveal) {
                scrollToBottom();
            } else if (wasNearBottom) {
                chatMessages.scrollTo({
                    top: Math.min(msgEl.offsetTop - 16, chatMessages.scrollHeight - chatMessages.clientHeight),
                    behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'
                });
            } else {
                scrollBottomBtn?.classList.remove('hidden');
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
        function resizeInput() {
            input.style.height = '';
            if (input.scrollHeight > input.clientHeight) {
                input.style.height = input.scrollHeight + 'px';
            }
        }
        input.addEventListener('input', resizeInput);

        // Send on enter (without shift)
        input.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
                e.preventDefault();
                form.dispatchEvent(new Event('submit'));
            }
        });

        const modeIcon = modeBadge.querySelector('.mentor-mode-icon');
        const modeLabel = modeBadge.querySelector('.mentor-mode-label');
        const stepModeLabel = modeLabel.textContent;

        function setMentorMode(mode) {
            currentMode = mode;
            actionItems.forEach(option => {
                const active = option.dataset.mode === mode;
                option.classList.toggle('active', active);
                option.setAttribute('aria-checked', String(active));
            });
            modeBadge.classList.toggle('hidden', mode === 'socratic');
            modeIcon.classList.toggle('fa-paw', mode === 'step_by_step');
            modeIcon.classList.toggle('fa-search', mode === 'analyze_code');
            modeLabel.textContent = mode === 'analyze_code' ? ui.analyze : stepModeLabel;
        }

        modeBadge.querySelector('.mentor-mode-clear').addEventListener('click', () => {
            setMentorMode('socratic');
            if (input.disabled) actionTrigger.focus();
            else input.focus();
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
                item.addEventListener('click', () => {
                    setMentorMode(item.dataset.mode === currentMode ? 'socratic' : item.dataset.mode);
                    if (currentMode === 'analyze_code') {
                        if (!input.value.trim()) input.value = ui.please_analyze_my_code_and_find;
                        resizeInput();
                        input.focus();
                    }

                    actionPopover.classList.add('hidden');
                    actionTrigger.classList.remove('active');
                });
            });
        }

        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            const text = input.value.trim();
            if (!text || input.disabled || pending.has(activeKey)) return;

            const challengeId = activeChallengeId || currentChallengeId || (window.arena && window.arena.state && window.arena.state.currentChallenge);
            if (!challengeId || challengeId === 'undefined' || challengeId === 'null') {
                appendMessage(ui.please_select_a_challenge_from_the, false);
                input.value = '';
                resizeInput();
                return;
            }
            if (!activeKey) loadConversation(historyPrefix + challengeId, challengeId);
            if (getQuotaState(challengeId).remaining <= 0) {
                updateQuotaUI(challengeId);
                return;
            }

            // Audio feedback (click)
            playCyberBeep(false);

            // Clear input
            input.value = '';
            resizeInput();

            // Clear standby if it is shown
            if (chatMessages.querySelector('.system-standby')) {
                chatMessages.innerHTML = "";
            }

            const key = activeKey;
            const sentPrivacy = privacy;
            const question = { role: 'user', content: text };
            const history = chatHistory;
            const turns = [];
            for (let i = 1; i < history.length; i++) {
                if (history[i - 1].role === 'user' && history[i].role === 'model' &&
                        history[i - 1].content.length <= 8192 && history[i].content.length <= 8192) {
                    turns.push(history[i - 1], history[i]);
                }
            }
            pending.set(key, question);
            appendMessage(text, true);
            updateQuotaUI(challengeId);
            const token = localStorage.getItem('token');
            const userCode = window.arena.editorInstance?.getValue() || '';
            const check = window.arena.lastVerification;
            const checkFeedback = check?.id === challengeId && check.code === userCode ? check.message : null;

            try {
                const response = await fetch('/api/v1/ai/chat', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                    body: JSON.stringify({
                        challenge_id: challengeId,
                        history_revision: sentPrivacy?.revision ?? null,
                        save_history: sentPrivacy?.enabled === true,
                        user_code: userCode,
                        check_feedback: checkFeedback?.slice(0, 1024),
                        messages: [...turns.slice(-20), question],
                        language: document.documentElement.lang,
                        mode: currentMode
                    })
                });
                const data = await response.json().catch(() => ({}));
                if (token !== localStorage.getItem('token')) return;
                const quota = data.quota || data.detail?.quota;
                if (quota) updateQuotaUI(challengeId, quota);
                if (data.history_privacy && data.history_privacy.revision > (privacy?.revision ?? 0)) {
                    applyPrivacy(rememberMentorPrivacy(username, data.history_privacy));
                }
                applyPrivacy(readMentorPrivacy(username));
                if (pending.get(key) !== question) return;
                if (response.status === 401) {
                    localStorage.removeItem('token');
                    window.location.replace('/login');
                    return;
                }
                if (!response.ok || data.answered === false || !data.reply) {
                    const reason = response.status === 429 ? ui.weekly_ai_mentor_quota_reached_resets
                        : data.reply || ui.connection_error_please_try_again_later;
                    if (key === activeKey) appendMessage(reason, false);
                    drafts.set(key, text);
                    if (key === activeKey) {
                        input.value = text;
                        resizeInput();
                    }
                    return;
                }

                const completed = [...history, question, { role: 'model', content: data.reply }];
                if (key === activeKey) {
                    chatHistory = completed;
                    appendMessage(data.reply, false, true);
                    playCyberBeep(true);
                }
                try {
                    if (data.history_saved && sentPrivacy?.enabled && privacy?.enabled &&
                        sentPrivacy.revision === privacy.revision) {
                        localStorage.setItem(key, JSON.stringify(completed));
                    }
                } catch {
                    console.warn('Could not persist mentor history');
                }
            } catch {
                if (pending.get(key) === question) {
                    drafts.set(key, text);
                    if (key === activeKey) {
                        input.value = text;
                        resizeInput();
                        appendMessage(ui.connection_error_please_try_again_later, false);
                    }
                }
            } finally {
                if (pending.get(key) === question) pending.delete(key);
                if (key === activeKey) {
                    updateQuotaUI(challengeId);
                    if (!input.disabled && !chatWindow.classList.contains('hidden')) input.focus();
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
