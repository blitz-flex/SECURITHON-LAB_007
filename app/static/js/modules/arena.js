import { $, $$, escapeHtml } from '../utils/dom.js?v=2';
import { readEditorSettings } from '../utils/editorPreferences.js';

const themeMap = {
    'default': 'material-darker',
    'cyberpunk': 'monokai',
    'high-contrast': 'darcula',
    'dracula': 'dracula',
    'nord': 'nord',
    'gruvbox': 'gruvbox-dark'
};
export class Arena {
    applyEditorTheme() {
        const { editorTheme } = readEditorSettings();
        const theme = Object.hasOwn(themeMap, editorTheme) ? themeMap[editorTheme] : themeMap.default;
        this.editorInstance?.setOption?.('theme', theme);
    }

    constructor(config) {
        this.challenges = config.challenges || {};
        this.terminal = config.terminal || null;
        this.onChallengeSelect = config.onChallengeSelect || null;
        this.editorInstance = null;
        this.state = {
            currentChallenge: null,
            fixApplied: false,
            openChallengeGroups: new Set(),
            focusedChallengeGroup: null,
            activeTab: 'briefing'
        };
        this.elements = {
            list: $('#challengeList'),
            editor: $('#codeEditor'),
            fileName: $('#fileName'),
            instLabel: $('#challengeLabel'),
            instText: $('#instText'),
            briefingText: $('#briefingText'),
            cweBadge: $('#cweBadge'),
            attackBtn: $('#attackBtn'),
            resetBtn: $('#resetBtn'),
            startCodeBtn: $('#startCodeBtn'),
            tabs: $$('.instr-tab'),
            panes: $$('.tab-pane')
        };
        
        this.initAcademyListeners();
    }

    initAcademyListeners() {
        if (this.elements.attackBtn) this.elements.attackBtn.addEventListener('click', () => this.executeAttack());
        if (this.elements.resetBtn) this.elements.resetBtn.addEventListener('click', () => this.resetCode());
        if (this.elements.startCodeBtn) this.elements.startCodeBtn.addEventListener('click', () => this.switchTab('code'));
        
        this.elements.tabs.forEach(tab => {
            tab.addEventListener('click', () => this.switchTab(tab.dataset.tab));
        });
    }

    switchTab(tabName) {
        console.log(`Arena: Switching to tab [${tabName}]`);
        this.state.activeTab = tabName;
        this.elements.tabs.forEach(t => t.classList.toggle('active', t.dataset.tab === tabName));
        this.elements.panes.forEach(p => {
            const isActive = p.id === `${tabName}Pane`;
            p.classList.toggle('active', isActive);
            console.log(`Arena: Pane [${p.id}] active: ${isActive}`);
        });
        
        if (tabName === 'code' && this.editorInstance) {
            setTimeout(() => {
                this.editorInstance.refresh();
                console.log('Arena: CodeMirror refreshed');
            }, 10);
        }
    }

    init() {
        this.elements.list = this.elements.list || document.getElementById('challengeList');
        this.elements.editor = this.elements.editor || document.getElementById('codeEditor');
        this.elements.fileName = this.elements.fileName || document.getElementById('fileName');
        this.elements.instLabel = this.elements.instLabel || document.getElementById('challengeLabel');
        this.elements.instText = this.elements.instText || document.getElementById('instText');
        this.elements.briefingText = this.elements.briefingText || document.getElementById('briefingText');
        this.elements.cweBadge = this.elements.cweBadge || document.getElementById('cweBadge');
        this.elements.attackBtn = this.elements.attackBtn || document.getElementById('attackBtn');
        this.elements.resetBtn = this.elements.resetBtn || document.getElementById('resetBtn');
        this.elements.startCodeBtn = this.elements.startCodeBtn || document.getElementById('startCodeBtn');

        this.renderChallengeList();
        this.renderEmptyState();
        this.updateCoreIntegrity();
        
        document.addEventListener('userLoaded', () => {
            this.renderChallengeList();
            this.updateCoreIntegrity();
            this.updateResetState();
        });
    }

    solvedIds() {
        try {
            const ids = JSON.parse(localStorage.getItem('solved_challenges') || '[]');
            return Array.isArray(ids) ? ids : [];
        } catch {
            return [];
        }
    }

    difficultyMeta(entry) {
        let key = String(entry.difficulty || '').trim().toLowerCase();

        // Fall back to a CVSS-derived rating when the curriculum has no explicit difficulty.
        if (!key) {
            const cvss = Number(entry.cvss) || 0;
            if (cvss >= 9) key = 'critical';
            else if (cvss >= 7) key = 'hard';
            else if (cvss >= 4) key = 'medium';
            else key = 'easy';
        }

        // Normalize curriculum vocabulary to the four semantic tiers.
        if (key === 'high') key = 'hard';
        if (key === 'low' || key === 'beginner') key = 'easy';
        if (key === 'intermediate') key = 'medium';
        if (key === 'expert' || key === 'extreme') key = 'critical';

        const labels = {
            easy: ui.easy,
            medium: ui.medium,
            hard: ui.hard,
            critical: ui.critical
        };

        if (!labels[key]) key = 'medium';
        return { key, label: labels[key] };
    }

    groupChallengesByYear(challengesArr) {
        const groups = new Map();
        const staticGroupOrder = new Map([
            ['NVD NIST: Application Security', 1],
            ['GitHub Advisory: Supply Chain', 2],
            ['Artifact Hub CNCF: Kubernetes Policy', 3],
            ['COMMIT: Secure Code Analysis', 4],
            ['COMMIT: OWASP API & Auth', 5],
            ['BUILD: Supply-Chain & Dependencies', 6],
            ['CLUSTER: Container Hardening (K8s)', 7],
            ['CORE LABS', 99]
        ]);

        challengesArr.forEach(entry => {
            const groupKey = entry.isLive && entry.year === 2026 && entry.month
                ? String(entry.month)
                : entry.isLive && entry.year ? String(entry.year) : (entry.category || 'CORE LABS');
            if (!groups.has(groupKey)) groups.set(groupKey, []);
            groups.get(groupKey).push(entry);
        });

        return Array.from(groups.entries())
            .map(([label, items]) => {
                const isYear = /^\d{4}$/.test(label);
                const isMonth = /^\d{4}-\d{2}$/.test(label);
                const difficultyWeights = { 'easy': 1, 'medium': 2, 'hard': 3, 'critical': 4 };
                const sortedItems = items.sort((a, b) => {
                    const diffA = difficultyWeights[this.difficultyMeta(a).key];
                    const diffB = difficultyWeights[this.difficultyMeta(b).key];
                    if (diffA !== diffB) return diffA - diffB;
                    const rankA = Number(a.yearRank || a.topRank || a.level || 0);
                    const rankB = Number(b.yearRank || b.topRank || b.level || 0);
                    return rankA - rankB;
                });
                return { label, isYear, isMonth, items: sortedItems };
            })
            .sort((a, b) => {
                if (a.isMonth && b.isMonth) return b.label.localeCompare(a.label);
                if (a.isMonth) return -1;
                if (b.isMonth) return 1;
                if (a.isYear && b.isYear) return Number(b.label) - Number(a.label);
                if (a.isYear) return -1;
                if (b.isYear) return 1;
                const orderA = staticGroupOrder.get(a.label) ?? 50;
                const orderB = staticGroupOrder.get(b.label) ?? 50;
                if (orderA !== orderB) return orderA - orderB;
                return a.label.localeCompare(b.label);
            });
    }

    cleanChallengeTitle(title) {
        if (!title) return '';
        return String(title)
            .replace(/^(CVE-\d+-\d+[\s:·–-]*)*(CWE-\d+[\s:·–-]*)*(NVD Live CVE:[\s:·–-]*)*(GitHub Advisory:[\s:·–-]*)*(Artifact Hub CNCF:[\s:·–-]*)*/i, '')
            .trim();
    }

    renderChallengeItem(entry, solved = [], isLocked = false, prevChallengeTitle = '') {
        const diff = this.difficultyMeta(entry);
        const isSolved = solved.includes(entry.id);
        const activeClass = entry.id === this.state.currentChallenge ? 'active' : '';
        const solvedClass = isSolved ? 'solved' : '';
        const lockedClass = isLocked ? 'locked' : '';
        const liveClass = entry.isLive ? 'live-item' : '';
        const category = this.escapeHtml(ui.categories[entry.category] || entry.category || '');
        const file = this.escapeHtml(entry.file || entry.file_context || '');
        const stage = entry.stage ? entry.stage.toUpperCase() : '';
        const rawTitle = entry.label || entry.display_title || entry.targetLabel || entry.title || entry.id;
        const listTitle = this.cleanChallengeTitle(rawTitle);

        if (entry.requiresPro) {
            return `
                <button class="ch-item needs-pro ${solvedClass}" data-challenge="${this.escapeHtml(entry.id)}" data-locked="true">
                    <div class="ch-item-top">
                         <span class="diff-badge diff-${diff.key}">${diff.label}</span>
                         ${isSolved ? `<i class="fas fa-check-circle ch-solved-icon" title="${ui.solved}"></i>` : ''}
                         <span class="ch-lock-badge"><i class="fas fa-lock" aria-hidden="true"></i> PRO</span>
                    </div>
                    <div class="ch-name">${this.escapeHtml(String(listTitle))}</div>
                </button>
            `;
        }

        if (isLocked) {
            return `
                <button class="ch-item ${lockedClass} ${liveClass}" data-challenge="${this.escapeHtml(entry.id)}" data-locked="true" data-prev="${this.escapeHtml(prevChallengeTitle)}">
                    <div class="ch-item-top">
                         <span class="diff-badge diff-${diff.key}" style="opacity:0.4;">${diff.label}</span>
                         <span class="ch-lock-badge"><i class="fas fa-lock"></i> ${ui.locked}</span>
                    </div>
                    <div class="ch-name" style="opacity:0.65;"><i class="fas fa-lock" style="font-size:0.72rem; margin-right:6px; color:#f85149;"></i>${this.escapeHtml(String(listTitle))}</div>
                    <div class="ch-meta">
                        <span class="ch-cat" style="color:rgba(248,81,73,0.8);"><i class="fas fa-key"></i> ${ui.requires}</span>
                    </div>
                </button>
            `;
        }

        let apiTag = '';

        return `
            <button class="ch-item ${activeClass} ${solvedClass} ${liveClass}" data-challenge="${this.escapeHtml(entry.id)}">
                <div class="ch-item-top">
                     <span class="diff-badge diff-${diff.key}" title="CVSS ${entry.cvss ?? 'N/A'}">${diff.label}</span>
                     ${stage ? `<span class="intel-stage-badge stage-${entry.stage}" style="font-size:0.5rem; padding:1px 5px; margin-left:4px;">${stage}</span>` : ''}
                     ${apiTag}
                     ${isSolved ? `<i class="fas fa-check-circle ch-solved-icon" title="${ui.solved}"></i>` : ''}
                </div>
                <div class="ch-name">${this.escapeHtml(String(listTitle))}</div>
                <div class="ch-meta">
                    ${category ? `<span class="ch-cat">${category}</span>` : ''}
                    ${file ? `<span class="ch-file"><i class="fas fa-file-code"></i> ${file}</span>` : ''}
                </div>
            </button>
        `;
    }

    showLockNotice(id, prevTitle) {
        const challenge = this.challenges[id];
        const title = challenge ? (challenge.label || challenge.targetLabel || id) : id;
        
        let noticeContainer = document.getElementById('lockNoticeToast');
        if (!noticeContainer) {
            noticeContainer = document.createElement('div');
            noticeContainer.id = 'lockNoticeToast';
            noticeContainer.style.cssText = `
                position: fixed;
                bottom: 24px;
                right: 24px;
                z-index: 99999;
                background: rgba(13, 17, 23, 0.95);
                border: 1px solid rgba(248, 81, 73, 0.5);
                border-left: 4px solid #f85149;
                border-radius: 10px;
                padding: 14px 20px;
                color: #fff;
                box-shadow: 0 10px 30px rgba(0,0,0,0.8), 0 0 20px rgba(248, 81, 73, 0.2);
                backdrop-filter: blur(12px);
                max-width: 420px;
                font-family: var(--font-main, sans-serif);
                animation: slideInUp 0.3s cubic-bezier(0.16, 1, 0.3, 1);
            `;
            document.body.appendChild(noticeContainer);
        }

        const requiredMsg = challenge?.requiresPro ? `${ui.plan_lab_locked} <a class="plan-link" href="/#plans">${ui.plan_see}</a>`
            : prevTitle && document.documentElement.lang === 'en' ? `Complete <strong style="color: #6ee7b7;">${this.escapeHtml(prevTitle)}</strong> first to unlock.` : ui.complete_the_previous_lab_to_unlock;

        noticeContainer.innerHTML = `
            <div style="display: flex; align-items: flex-start; gap: 12px;">
                <div style="font-size: 1.4rem; color: #f85149; margin-top: 2px;">
                    <i class="fas fa-lock"></i>
                </div>
                <div>
                    <div style="font-weight: 800; font-size: 0.88rem; color: #fff; letter-spacing: 0.5px; font-family: var(--font-mono, monospace);">
                        ${ui.locked} 🔒
                    </div>
                    <div style="font-size: 0.78rem; color: rgba(255,255,255,0.75); margin-top: 4px; line-height: 1.4;">
                        ${requiredMsg}
                    </div>
                </div>
            </div>
        `;

        if (this._lockToastTimer) clearTimeout(this._lockToastTimer);
        this._lockToastTimer = setTimeout(() => {
            if (noticeContainer) noticeContainer.remove();
        }, 4000);
    }

    renderChallengeList() {
        if (!this.elements.list) {
            this.elements.list = document.getElementById('challengeList');
        }
        if (!this.elements.list) return;
        
        const challengesArr = Object.entries(this.challenges).map(([id, entry]) => ({ id, ...entry }));
        const solved = this.solvedIds();
        const isAdmin = localStorage.getItem('is_admin') === 'true';
        const openLabs = challengesArr.filter(entry => !entry.requiresPro);
        const open = openLabs.length;
        // With locked labs around, those that the plan opens come first: none of them waits for another.
        const groupedChallenges = open && open < challengesArr.length
            ? [{ label: ui.plan_open_group, isOpen: true, items: openLabs },
                ...this.groupChallengesByYear(challengesArr.filter(entry => entry.requiresPro))]
            : this.groupChallengesByYear(challengesArr);
        const note = document.getElementById('planNote');
        if (note) {
            note.hidden = open === challengesArr.length;
            note.querySelector('span').textContent = ui.plan_labs_open.replace('{open}', open).replace('{total}', challengesArr.length);
        }
        this.elements.list.innerHTML = '';

        groupedChallenges.forEach((group, groupIdx) => {
            const hasActiveChallenge = group.items.some(entry => entry.id === this.state.currentChallenge);
            const staysOpen = this.state.openChallengeGroups.has(group.label);
            const openAttr = groupIdx === 0 || staysOpen || hasActiveChallenge ? 'open' : '';
            const yearLimit = Number(group.items[0]?.yearLimit || group.items.length);
            const groupTitle = group.isMonth
                ? `${group.label} CVE`
                : group.isYear ? `${group.label} INFRASEC TOP ${yearLimit}` : (ui.categories[group.label] || group.label);
            const groupMeta = group.isYear ? `${group.items.length}/${yearLimit} ${ui.tasks}` : `${group.items.length} ${ui.tasks}`;

            let isPrevSolvedInGroup = true;

            const itemsHtml = group.items.map((entry, idx) => {
                const isSolved = solved.includes(entry.id);
                // First lab in group or lab after a solved lab is unlocked. Admins bypass.
                const isUnlocked = group.isOpen || idx === 0 || isPrevSolvedInGroup || isSolved || isAdmin;
                const prevEntry = idx > 0 ? group.items[idx - 1] : null;
                const prevTitle = prevEntry ? (prevEntry.label || prevEntry.targetLabel || prevEntry.id) : '';

                isPrevSolvedInGroup = isSolved;

                return this.renderChallengeItem(entry, solved, !isUnlocked, prevTitle);
            }).join('');

            this.elements.list.innerHTML += `
                <details class="ch-year-group" data-group-label="${this.escapeHtml(group.label)}" ${openAttr}>
                    <summary class="ch-year-summary">
                        <span>${this.escapeHtml(groupTitle)}</span>
                        <span>${this.escapeHtml(groupMeta)}</span>
                    </summary>
                    <div class="ch-year-items">
                        ${itemsHtml}
                    </div>
                </details>
            `;
        });

        this.elements.list.querySelectorAll('.ch-year-group').forEach(groupEl => {
            const groupLabel = groupEl.dataset.groupLabel;
            const summary = groupEl.querySelector('summary');

            groupEl.addEventListener('toggle', () => {
                if (groupEl.open) this.state.openChallengeGroups.add(groupLabel);
                else this.state.openChallengeGroups.delete(groupLabel);
                this.state.focusedChallengeGroup = groupLabel;
            });

            summary?.addEventListener('focus', () => {
                this.state.focusedChallengeGroup = groupLabel;
            });
        });

        this.elements.list.querySelectorAll('[data-challenge]').forEach(btn => {
            btn.addEventListener('click', () => this.selectChallenge(btn.dataset.challenge));
        });

        if (this.state.focusedChallengeGroup) {
            const focusedGroup = this.elements.list.querySelector(
                `.ch-year-group[data-group-label="${CSS.escape(this.state.focusedChallengeGroup)}"] summary`
            );
            focusedGroup?.focus({ preventScroll: true });
        }
    }

    renderBriefing(challenge) {
        if (!challenge) return;
        const rawTitle = challenge.label || challenge.display_title || challenge.title || challenge.id;
        this.elements.instLabel.textContent = this.cleanChallengeTitle(rawTitle);
        this.elements.cweBadge.textContent = challenge.cwe || 'CWE';
        this.elements.instText.textContent = challenge.task || challenge.inst || '';

        // Reset scroll to top
        const briefingPane = document.getElementById('briefingPane');
        if (briefingPane) {
            briefingPane.scrollTop = 0;
        }

        // Typewriter effect for briefing / situation report
        this.typeWriter(
            challenge.situationReport || challenge.briefing,
            this.elements.briefingText
        );
    }

    selectChallenge(id) {
        const btn = this.elements.list?.querySelector(`[data-challenge="${CSS.escape(id)}"]`);
        if (btn && btn.dataset.locked === 'true') {
            const prevTitle = btn.dataset.prev || 'the previous lab';
            this.showLockNotice(id, prevTitle);
            return;
        }

        const isSameChallenge = this.state.currentChallenge === id;
        this.state.currentChallenge = id;
        this.renderChallengeList();
        
        const standby = document.getElementById('arenaStandby');
        const activeContent = document.getElementById('arenaActiveContent');
        if (standby && activeContent) {
            standby.style.display = 'none';
            activeContent.style.display = 'flex';
        }
        
        this.renderCode(id);
        
        this.renderBriefing(this.challenges[id]);

        if (!isSameChallenge || this.state.activeTab !== 'code') {
            this.switchTab('briefing');
        }

        this.recordChallengeOpen(id);
        
        if (typeof this.fetchIntel === 'function') {
            this.fetchIntel(id);
        }
        if (typeof this.onChallengeSelect === 'function') {
            this.onChallengeSelect(id);
        }
    }


    async recordChallengeOpen(id) {
        const session = localStorage.getItem('session');
        if (!session) return;
        try {
            const response = await fetch('/api/v1/arena/open', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({ challenge_id: id })
            });
            if (!response.ok) return;
            const result = await response.json();
            if (result.last_successful_code !== null && result.last_successful_code !== undefined) {
                const previousSavedCode = this.getSolvedCode(id);
                const currentCode = this.editorInstance ? this.editorInstance.getValue() : null;
                const canRefreshEditor = (
                    this.state.currentChallenge === id
                    && this.isChallengeSolved(id)
                    && (
                        currentCode === null
                        || currentCode === this.getOriginalCode(id)
                        || currentCode === previousSavedCode
                    )
                );

                this.setSolvedCode(id, result.last_successful_code);
                if (canRefreshEditor) {
                    this.renderCode(id);
                }
            }
        } catch {
            console.warn('Saved code could not be retrieved.');
        }
    }

    typeWriter(text, element) {
        element.textContent = '';
        if (this.typeInterval) {
            clearInterval(this.typeInterval);
            this.typeInterval = null;
        }
        if (this.typeTimeout) {
            clearTimeout(this.typeTimeout);
            this.typeTimeout = null;
        }
        
        const settings = JSON.parse(localStorage.getItem('seclab_settings') || '{}');
        const style = settings.terminalTyping || 'standard';
        
        if (style === 'standard') {
            element.textContent = text;
            return;
        }
        
        let speed = 15;
        if (style === 'fast') speed = 4;
        if (style === 'slow') speed = 55;
        
        let i = 0;
        const runType = () => {
            if (i < text.length) {
                if (style === 'glitch') {
                    speed = Math.random() * 40 + 5;
                    const glitchedChar = Math.random() > 0.85 ? '█' : (Math.random() > 0.9 ? '_' : '');
                    element.textContent = text.slice(0, i + 1) + glitchedChar;
                } else {
                    element.textContent = text.slice(0, i + 1);
                }
                i++;
                this.typeTimeout = setTimeout(runType, speed);
            } else {
                element.textContent = text;
            }
        };
        
        runType();
    }

    async fetchIntel(id) {
        // Threat intelligence logging to active shell has been disabled to keep the terminal workspace clean.
    }

    renderCode(id) {
        const challenge = this.challenges[id];
        if (!challenge) return;

        const rawCode = this.getOriginalCode(id);
        const savedCode = this.isChallengeSolved(id) ? this.getSolvedCode(id) : null;
        const editorCode = savedCode || rawCode;
        
        // Determine language mode based on file extension
        let mode = 'javascript';
        if (challenge.file.endsWith('.py')) mode = 'python';
        if (challenge.file.endsWith('.tf') || challenge.file.endsWith('.yml') || challenge.file.endsWith('.yaml')) mode = 'yaml';
        if (challenge.file.endsWith('.sh')) mode = 'shell';
        if (challenge.file.includes('Dockerfile')) mode = 'dockerfile';

        this.elements.editor.innerHTML = '';
        
        if (!window.CodeMirror) {
            const input = document.createElement('textarea');
            input.className = 'arena-source';
            input.setAttribute('aria-label', challenge.file);
            input.spellcheck = false;
            input.value = editorCode;
            this.elements.editor.appendChild(input);
            this.editorInstance = { getValue: () => input.value, refresh: () => input.focus() };
        } else {
            this.editorInstance = CodeMirror(this.elements.editor, {
                value: editorCode,
                mode: mode,
                lineNumbers: true,
                indentUnit: 4,
                tabSize: 4,
                lineWrapping: true,
                viewportMargin: Infinity
            });

            challenge.vulnCode.forEach((line, index) => {
                if (!savedCode && line?.vuln) {
                    this.editorInstance.addLineClass(index, 'background', 'cm-vulnerable-line');
                }
            });

        }
        this.applyEditorTheme();
        this.elements.fileName.textContent = challenge.file;
        const rawCodeTitle = challenge.label || challenge.display_title || challenge.title || id;
        this.elements.instLabel.textContent = `Active Challenge: ${this.cleanChallengeTitle(rawCodeTitle)}`;
        this.elements.instText.textContent = challenge.inst;
        this.updateResetState(id);
    }

    async resetCode() {
        if (!this.state.currentChallenge) return;
        const id = this.state.currentChallenge;

        if (this.isChallengeSolved(id)) {
            this.updateResetState(id);
            if (this.terminal) {
                this.terminal.log(ui.completed_challenge_is_locked_reset_is, 'SYS', '#d29922');
            }
            return;
        }

        // Reset only restores the editor draft for unsolved challenges.
        this.renderCode(id);
        this.updateCoreIntegrity();
    }

    isChallengeSolved(id) {
        const solved = this.solvedIds();
        return solved.includes(id);
    }

    getSolvedCode(id) {
        return this.challenges[id]?.lastSuccessfulCode;
    }

    setSolvedCode(id, code) {
        if (this.challenges[id]) this.challenges[id].lastSuccessfulCode = code;
    }

    getOriginalCode(id) {
        return this.challenges[id]?.vulnCode?.map(line => line.t).join('\n') || '';
    }

    updateResetState(id = this.state.currentChallenge) {
        if (!this.elements.resetBtn || !id) return;
        const solved = this.isChallengeSolved(id);
        this.elements.resetBtn.disabled = solved;
        this.elements.resetBtn.classList.toggle('is-disabled', solved);
        this.elements.resetBtn.title = solved
            ? ui.challenge_completed_reset_is_disabled_after
            : ui.reset_the_current_unsolved_draft_to;
    }

    async executeAttack() {
        const id = this.state.currentChallenge;
        if (!id || !this.editorInstance || this.elements.attackBtn.disabled) return;
        document.querySelector('.arena-tab-btn[data-target="terminal"]')?.click();
        const status = document.getElementById('verificationStatus');
        const { key: difficulty } = this.difficultyMeta(this.challenges[id]);
        const checkingDuration = { hard: 5400, critical: 7200 }[difficulty] ?? 3600;
        status.closest('.patch-console')?.style.setProperty('--verification-cycle', `${checkingDuration}ms`);
        const code = this.editorInstance.getValue();
        const session = localStorage.getItem('session');
        this.elements.attackBtn.disabled = true;
        const showStatus = (state, message) => {
            status.dataset.result = state;
            status.textContent = message;
            // Restart the visual cycle on each response, regardless of network latency.
            for (const animation of document.querySelector('.patch-chip')?.getAnimations?.({ subtree: true }) ?? []) {
                animation.currentTime = 0;
            }
        };
        this.lastVerification = null;
        showStatus('checking', ui.checking_your_patch);
        const checkingStarted = performance.now();
        try {
            const response = await fetch('/api/v1/arena/verify', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ challenge_id: id, code })
            });
            const result = await response.json();
            if (response.ok && this.state.currentChallenge === id &&
                session === localStorage.getItem('session') &&
                !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
                // Let the existing terminal animation complete one cycle.
                const remaining = checkingDuration - (performance.now() - checkingStarted);
                if (remaining > 0) await new Promise(resolve => setTimeout(resolve, remaining));
            }
            if (session !== localStorage.getItem('session')) return;
            if (response.ok && result.success) {
                const solved = new Set(this.solvedIds());
                solved.add(id);
                this.setSolvedCode(id, code);
                window.updateUI({ ...window.currentUser, points: result.points, solved_labs: JSON.stringify([...solved]) });
            }
            if (this.state.currentChallenge !== id) return;
            const challenge = this.challenges[id];
            const raw = response.ok ? result.message : result.detail;
            let message = typeof raw === 'string' ? ui.errors[raw] || raw : ui.check_your_submission_and_try_again;
            if (response.ok && document.documentElement.lang === 'ka') {
                if (raw === 'Static checks passed.') message = ui.passed;
                else if (raw === challenge.sourceTask) message = challenge.task;
                else if (raw?.startsWith('Check the file syntax and requirements.')) {
                    message = [ui.syntax_check, challenge.hint].filter(Boolean).join(' ');
                }
            }
            this.lastVerification = response.ok
                ? { id, code, message: (result.success ? 'Passed: ' : 'Failed: ') + message }
                : null;
            if (result.reward) message += `  +${result.reward} XP`;
            showStatus(result.success ? 'pass' : 'fail', message);
        } catch {
            if (this.state.currentChallenge === id) {
                showStatus('error', ui.verification_unavailable_please_retry);
            }
        } finally {
            this.elements.attackBtn.disabled = false;
        }
    }

    getSecurityScore() {
        const solved = this.solvedIds();
        const challengesKeys = Object.keys(this.challenges);
        const total = challengesKeys.length;
        if (total === 0) return '--';

        const solvedCount = solved.filter(id => challengesKeys.includes(id)).length;
        return `${Math.round((solvedCount / total) * 100)}%`;
    }

    renderEmptyState() {
        const standby = document.getElementById('arenaStandby');
        const activeContent = document.getElementById('arenaActiveContent');
        if (standby && activeContent) {
            standby.style.display = 'flex';
            activeContent.style.display = 'none';
        }
    }
    
    updateCoreIntegrity() {
        const solved = this.solvedIds();
        const challengesKeys = Object.keys(this.challenges);
        const total = challengesKeys.length;
        
        const scoreBar = document.getElementById('secScoreBar');
        const scoreStatus = document.getElementById('secStatus');
        const footerDesc = document.getElementById('secDesc');

        if (!scoreBar || !scoreStatus) return;

        if (total === 0) {
            scoreBar.style.width = '0%';
            scoreStatus.textContent = '--';
            scoreBar.style.background = 'rgba(255,255,255,0.06)';
            scoreBar.style.boxShadow = 'none';
            scoreStatus.style.color = 'var(--text-muted)';
            if (footerDesc) {
                footerDesc.textContent = ui.loading_challenge_matrix;
                footerDesc.style.color = 'var(--text-muted)';
            }
            return;
        }
        
        const solvedCount = solved.filter(id => challengesKeys.includes(id)).length;
        const percent = Math.round((solvedCount / total) * 100);
        
        scoreBar.style.width = `${percent}%`;
        scoreStatus.textContent = `${percent}%`;
        
        if (percent === 100) {
            scoreBar.style.background = 'var(--primary-app)';
            scoreBar.style.boxShadow = '0 0 10px rgba(63, 185, 80, 0.5)';
            scoreStatus.style.color = 'var(--primary-app)';
            if (footerDesc) {
                footerDesc.textContent = ui.system_secure_all_patches_applied;
                footerDesc.style.color = 'var(--primary-app)';
            }
        } else if (percent > 0) {
            scoreBar.style.background = 'var(--warning)';
            scoreBar.style.boxShadow = '0 0 10px rgba(210, 153, 34, 0.5)';
            scoreStatus.style.color = 'var(--warning)';
            if (footerDesc) {
                footerDesc.textContent = `${solvedCount}/${total} SECTORS HARDENED: HOTFIXES REQUIRED`;
                footerDesc.style.color = 'var(--warning)';
            }
        } else {
            scoreBar.style.background = 'var(--error)';
            scoreBar.style.boxShadow = '0 0 10px rgba(248, 81, 115, 0.5)';
            scoreStatus.style.color = 'var(--error)';
            if (footerDesc) {
                footerDesc.textContent = ui.system_vulnerable_urgent_action_required;
                footerDesc.style.color = 'var(--error)';
            }
        }
    }
    
    refreshChallenges(challenges) {
        const id = this.state.currentChallenge;
        const previous = this.challenges[id];
        this.challenges = challenges;
        const current = challenges[id];
        if (current && ['situationReport', 'label', 'task'].some(key => previous?.[key] !== current[key])) {
            this.renderBriefing(current);
        }
        if (!this.elements.list) {
            this.elements.list = document.getElementById('challengeList');
        }
        this.renderChallengeList();
        this.updateResetState();
        this.updateCoreIntegrity();
    }
    
    escapeHtml(unsafe) {
        return escapeHtml(unsafe);
    }
}
