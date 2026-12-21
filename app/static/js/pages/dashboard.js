import { loadAccountAvatars } from '../utils/avatars.js?v=1';

// Immediate Auth Check
if (!localStorage.getItem('token')) {
    window.location.href = '/login';
}

// ── Coming Soon Modal ─────────────────────────────────────────────────────────
// Rich config registry: keyed by exact title string passed from onclick.
const MODAL_CONFIGS = {
    'LLM Security Hub': {
        subtitle: '',
        badges: [],
        lead: `<strong><i class="fas fa-rocket"></i> ${ui.llm_lead}</strong> ${ui.llm_details}`,
        vectors: [
            { icon: 'fas fa-bolt',       color: '#58a6ff', label: 'Prompt Injection',   detail: ui.direct_indirect_instruction_overrides },
            { icon: 'fas fa-brain',      color: '#a371f7', label: ui.rag_corpus_poisoning, detail: ui.vector_db_embedding_manipulation },
            { icon: 'fas fa-shield-alt', color: '#3fb950', label: ui.guardrail_bypass,   detail: ui.safety_alignment_output_sanitization_flaws },
            { icon: 'fas fa-code',       color: '#f0883e', label: ui.tool_function_abuse, detail: ui.malicious_tool_calls_via_chain_of },
        ],
    },
};

window.showComingSoonModal = (title, desc) => {
    const modal    = document.getElementById('comingSoonModal');
    const titleEl  = document.getElementById('cs-title');
    const descEl   = document.getElementById('cs-desc');
    const subEl    = document.getElementById('cs-subtitle');
    if (!modal || !titleEl || !descEl) return;

    if (modal.parentNode !== document.body) {
        document.body.appendChild(modal);
    }

    const cfg = MODAL_CONFIGS[title] || null;

    // Title
    titleEl.innerHTML = `<i class="fas fa-lock"></i> ${(title === 'LLM Security Hub' ? ui.llm : title).toUpperCase()}`;

    // Subtitle
    if (subEl) {
        if (cfg && !cfg.subtitle) {
            subEl.style.display = 'none';
        } else {
            subEl.textContent = cfg ? cfg.subtitle : ui.in_development;
            subEl.style.display = '';
        }
    }

    // Badge row — inject once, replace on re-open
    let badgeRow = modal.querySelector('.cs-badge-row');
    if (!badgeRow) {
        badgeRow = document.createElement('div');
        badgeRow.className = 'cs-badge-row';
        descEl.before(badgeRow);
    }
    if (cfg?.badges?.length) {
        badgeRow.innerHTML = cfg.badges
            .map(b => `<span class="cs-badge">${b}</span>`)
            .join('');
        badgeRow.style.display = 'flex';
    } else {
        badgeRow.innerHTML = '';
        badgeRow.style.display = 'none';
    }

    // Description body
    if (cfg) {
        descEl.innerHTML =
            `<p class="cs-lead-text">${cfg.lead}</p>` +
            `<ul class="cs-vector-list">` +
            cfg.vectors.map(v =>
                `<li style="--vec-color: ${v.color}">
                    <span class="cs-vector-icon"><i class="${v.icon}"></i></span>
                    <span class="cs-vector-text"><strong>${v.label}</strong> ${v.detail}</span>
                </li>`
            ).join('') +
            `</ul>`;
    } else {
        descEl.innerHTML = `<p class="cs-lead-text">${desc}</p>`;
    }

    modal.classList.add('active');
    document.body.classList.add('has-active-modal');
};

window.closeComingSoonModal = () => {
    const modal = document.getElementById('comingSoonModal');
    if (modal) modal.classList.remove('active');
    document.body.classList.remove('has-active-modal');
};

document.addEventListener('DOMContentLoaded', () => {
    // Modal closing options (overlay click and Escape key)
    const csModal = document.getElementById('comingSoonModal');
    if (csModal) {
        csModal.addEventListener('click', (e) => {
            if (e.target === csModal) {
                closeComingSoonModal();
            }
        });
    }
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            closeComingSoonModal();
        }
    });

    function setPercentMetric(container, valueEl, value, precision = 0) {
        const percent = Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : null;
        valueEl.textContent = percent === null ? '—' : `${percent.toFixed(precision)}%`;
        container.style.setProperty('--metric-progress', `${percent ?? 0}%`);
    }

    function renderTacticalStatus(stats) {
        if (!stats) return;

        const node = document.getElementById('security-node');
        const score = document.getElementById('security-node-pct');
        setPercentMetric(node, score, stats.security_node);
        const percent = new Intl.NumberFormat(document.documentElement.lang, {
            style: 'percent', maximumFractionDigits: 1,
        });
        document.querySelectorAll('[data-track-progress]').forEach(panel => {
            const progress = stats.track_progress?.[panel.dataset.trackProgress];
            const started = Boolean(progress?.started);
            const summary = panel.querySelector('.module-progress-summary');
            summary.hidden = !started || !progress?.total;
            if (!summary.hidden) {
                const ratio = progress.solved / progress.total;
                panel.querySelector('[data-progress-value]').textContent = percent.format(ratio);
                panel.style.setProperty('--metric-progress', `${ratio * 100}%`);
            }
        });

        const sourceTitles = {
            completed_labs_by_skill: ui.completed_labs_as_a_share_of,
            measured_static_patch_quality: ui.real_metric_average_static_clean_code,
            not_enough_data: ui.no_measured_clean_code_submissions_yet,
        };

        document.querySelectorAll('[data-tactical-skill]').forEach(card => {
            const key = card.dataset.tacticalSkill;
            const valueEl = card.querySelector('.skill-pct');
            const source = stats.metric_sources?.[key];
            setPercentMetric(card, valueEl, stats.skills?.[key]);
            valueEl.title = sourceTitles[source] || '';
        });
    }

    let loadingStats = false;
    async function loadTacticalStatus() {
        const token = localStorage.getItem('token');
        if (!token || loadingStats || document.hidden) return;
        loadingStats = true;
        try {
            const res = await fetch('/api/v1/users/me/tactical-stats', {
                headers: { Authorization: 'Bearer ' + token },
            });
            if (!res.ok) return;
            const stats = await res.json();
            if (token !== localStorage.getItem('token')) return;
            if (window.currentUser && window.currentUser.points !== stats.points) {
                window.updateUI({ ...window.currentUser, points: stats.points });
            }
            renderTacticalStatus(stats);
        } catch (e) {
            console.error('Tactical status load failed:', e);
        } finally {
            loadingStats = false;
        }
    }

    loadTacticalStatus();

    async function loadDashboardPreview(panelId, url, recordsKey, renderRow, options) {
        const panel = document.getElementById(panelId);
        const list = panel.querySelector('.dashboard-preview-list');
        const status = panel.querySelector('.dashboard-preview-status');
        try {
            const response = await fetch(url, options);
            if (!response.ok) throw new Error('Preview unavailable');
            const records = (await response.json())[recordsKey];
            if (!records.length) {
                status.textContent = status.dataset.empty;
                return;
            }
            list.replaceChildren(...records.map(renderRow));
            loadAccountAvatars(list);
            list.hidden = false;
            status.hidden = true;
        } catch {
            status.textContent = status.dataset.empty;
        }
    }

    const locale = document.documentElement.lang;
    const dates = new Intl.DateTimeFormat(locale, {
        day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
    });
    const points = new Intl.NumberFormat(locale);

    loadDashboardPreview('recent-incidents', '/api/v1/infrasec/archive-feed?limit=3', 'records', record => {
        const row = document.createElement('li');
        const vendor = document.createElement('strong');
        const summary = document.createElement('p');
        const cve = document.createElement('span');
        const time = document.createElement('time');
        const date = new Date(record.date_added + 'T00:00:00Z');
        vendor.textContent = record.vendor;
        cve.textContent = record.cve;
        if (Number.isFinite(date.getTime())) {
            time.dateTime = record.date_added;
            time.textContent = dates.format(date);
        }
        row.append(vendor);
        if (record.title && record.title !== record.cve) {
            summary.lang = 'en';
            summary.textContent = record.title;
            row.append(summary);
        }
        row.append(cve, time);
        return row;
    });

    loadDashboardPreview('leaderboard-preview', '/api/v1/users/leaderboard?limit=3', 'top', player => {
        const row = document.createElement('li');
        const rank = document.createElement('span');
        const name = document.createElement('strong');
        const xp = document.createElement('span');
        rank.textContent = '#' + player.rank;
        name.textContent = player.full_name || player.username;
        if (player.has_avatar) {
            const avatar = document.createElement('span');
            avatar.className = 'dashboard-player-avatar';
            avatar.dataset.avatarUsername = player.username;
            avatar.setAttribute('aria-hidden', 'true');
            avatar.textContent = Array.from(name.textContent).slice(0, 2).join('').toUpperCase();
            const label = document.createElement('span');
            label.textContent = name.textContent;
            name.replaceChildren(avatar, label);
            name.classList.add('dashboard-player-with-avatar');
        }
        xp.textContent = points.format(player.points) + ' XP';
        row.append(rank, name, xp);
        return row;
    }, { headers: { Authorization: 'Bearer ' + localStorage.getItem('token') } });

    // Auto-refresh Tactical HUD every 30 seconds so the dashboard reflects
    // challenge completions without requiring a hard page reload.
    setInterval(loadTacticalStatus, 30_000);

    // Also refresh immediately when the tab regains focus after being hidden
    // (e.g. student completes a challenge in the Arena tab and switches back).
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') loadTacticalStatus();
    });
});
