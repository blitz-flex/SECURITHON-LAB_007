/* ═══════════════════════════════════════════════════════════
   SECURITHON LAB — GLOBAL LEADERBOARD
   Renders a real, XP-ranked leaderboard from the backend.
   ═══════════════════════════════════════════════════════════ */

import { loadAccountAvatars } from '../utils/avatars.js?v=2';

const REFRESH_INTERVAL_MS = 5 * 60 * 1000;
const PAGE_SIZE = 10;
const MAX_RANKS = 100;
const numberFormat = new Intl.NumberFormat(document.documentElement.lang);

function escapeHtml(value) {
    return String(value ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

function rankCell(rank) {
    const medal = ['lb-gold', 'lb-silver', 'lb-bronze'][rank - 1];
    return `<span class="lb-rank-num ${medal || ''}">${Number(rank)}</span>`;
}

function securityClass(pct) {
    if (pct >= 80) return 'lb-sec-high';
    if (pct >= 40) return 'lb-sec-mid';
    if (pct > 0) return 'lb-sec-low';
    return 'lb-sec-none';
}

function deltaMarkup(delta) {
    if (delta === null || delta === undefined || Number(delta) === 0) {
        return '<span class="lb-delta-flat">−</span>';
    }
    const numeric = Number(delta);
    const sign = numeric > 0 ? '+' : '';
    const className = numeric > 0 ? 'lb-delta-up' : 'lb-delta-down';
    return `<span class="${className}">${sign}${numeric}</span>`;
}

function metricMarkup(value) {
    if (value === null || value === undefined) {
        return '<span class="lb-metric lb-metric-empty">−</span>';
    }
    return `<span class="lb-metric">${numberFormat.format(value)}</span>`;
}

function avatarMarkup(entry, name) {
    const initials = Array.from(name).slice(0, 2).join('').toUpperCase();
    const photo = entry.has_avatar ? ` data-avatar-username="${escapeHtml(entry.username)}"` : '';
    return `<span class="lb-avatar" aria-hidden="true"${photo}>${escapeHtml(initials)}</span>`;
}

function playerName(entry, name) {
    if (!entry.profile_visible) return `<span class="lb-player-name">${escapeHtml(name)}</span>`;
    return `<button type="button" class="lb-player-name lb-profile-trigger" data-profile="${escapeHtml(entry.username)}">${escapeHtml(name)}</button>`;
}

function rowMarkup(entry, { sticky = false } = {}) {
    const classes = ['lb-row'];
    if (entry.is_me) classes.push('lb-row-me');

    const name = entry.full_name || entry.username;
    const handle = escapeHtml(entry.username);
    const meTag = entry.is_me ? `<span class="lb-you">${ui.you_alt}</span>` : '';
    return `
        <div class="${classes.join(' ')}" role="row"${sticky ? ` aria-label="${ui.your_ranking}"` : ''}>
            <span class="lb-col-rank" role="cell">${rankCell(entry.rank)}</span>
            <span class="lb-col-player" role="cell">
                ${avatarMarkup(entry, name)}
                <span class="lb-player-id">
                    <span class="lb-player-line">${playerName(entry, name)} ${meTag}</span>
                    ${entry.is_alias ? '' : `<span class="lb-player-handle">@${handle}</span>`}
                </span>
            </span>
            <span class="lb-col-num lb-col-security" role="cell">
                <span class="lb-metric-label">${ui.completion}</span>
                <span class="lb-sec ${securityClass(entry.security)}">${Number(entry.security)}%</span>
            </span>
            <span class="lb-col-num lb-col-efficiency" role="cell">
                <span class="lb-metric-label">${ui.efficiency}</span>
                ${metricMarkup(entry.efficiency)}
            </span>
            <span class="lb-col-num lb-col-quality" role="cell">
                <span class="lb-metric-label">${ui.clean_code}</span>
                ${metricMarkup(entry.clean_code)}
            </span>
            <span class="lb-col-num lb-col-total" role="cell">
                <span class="lb-metric-label">XP</span>
                <span class="lb-xp">${numberFormat.format(entry.total ?? entry.points)}</span>
            </span>
            <span class="lb-col-num lb-col-delta" role="cell">
                <span class="lb-metric-label">${ui.change}</span>
                ${deltaMarkup(entry.delta)}
            </span>
        </div>
    `;
}

const body = document.getElementById('lb-body');
const tableHead = document.getElementById('lb-table-head');
const pinned = document.getElementById('lb-me-sticky');
const pagination = document.getElementById('lb-pagination');
const status = document.getElementById('lb-status');
const refresh = document.getElementById('lb-refresh');
const totalPlayers = document.getElementById('lb-total-players');
const yourRank = document.getElementById('lb-your-rank');
const podiumSection = document.getElementById('lb-podium-section');
const podium = document.getElementById('lb-podium');

let currentPage = 1;
let activeRequest;
let lastUpdated = 0;

function renderPagination(totalPages) {
    const restoreFocus = pagination.contains(document.activeElement);
    const pages = [];
    for (let page = 1; page <= totalPages; page++) {
        if (page === 1 || page === totalPages || Math.abs(page - currentPage) <= 1) {
            if (pages.length && page - pages.at(-1) > 1) pages.push(null);
            pages.push(page);
        }
    }

    pagination.hidden = totalPages <= 1;
    pagination.innerHTML = pagination.hidden ? '' : `
        <button class="lb-control lb-page-btn" type="button" data-page="${currentPage - 1}" aria-label="${ui.previous_page}"${currentPage === 1 ? ' disabled' : ''}>
            <i class="fas fa-chevron-left" aria-hidden="true"></i>
        </button>
        ${pages.map(page => page === null
            ? '<span class="lb-page-dots" aria-hidden="true">…</span>'
            : `<button class="lb-control lb-page-btn" type="button" data-page="${page}"${page === currentPage ? ' aria-current="page"' : ''}>${page}</button>`
        ).join('')}
        <button class="lb-control lb-page-btn" type="button" data-page="${currentPage + 1}" aria-label="${ui.next_page}"${currentPage === totalPages ? ' disabled' : ''}>
            <i class="fas fa-chevron-right" aria-hidden="true"></i>
        </button>
    `;
    if (restoreFocus) {
        (pagination.querySelector('[aria-current="page"]') || refresh).focus({ preventScroll: true });
    }
}

function renderPodium(leaders) {
    const places = [ui.n_1st_place, ui.n_2nd_place, ui.n_3rd_place];
    podiumSection.hidden = leaders.length === 0;
    podium.dataset.count = String(leaders.length);
    podium.innerHTML = leaders.map(entry => {
        const rank = Number(entry.rank);
        const name = entry.full_name || entry.username;
        return `
            <li class="lb-podium-card" data-rank="${rank}">
                <div class="lb-podium-place">
                    <i class="fas ${rank === 1 ? 'fa-trophy' : 'fa-medal'}" aria-hidden="true"></i>
                    <span>${places[rank - 1]}</span>
                </div>
                <div class="lb-podium-player">
                    ${avatarMarkup(entry, name)}
                    <div class="lb-player-id">
                        <h3>${playerName(entry, name)}</h3>
                        ${entry.is_alias ? '' : `<span class="lb-player-handle">@${escapeHtml(entry.username)}</span>`}
                    </div>
                </div>
                <div class="lb-podium-score">
                    <strong>${numberFormat.format(entry.total ?? entry.points)}</strong>
                    <span>XP</span>
                </div>
            </li>
        `;
    }).join('');
}

function renderPage(data, totalPages) {
    const { top, me, total_players: total } = data;
    renderPodium(currentPage === 1 ? top.slice(0, 3) : data.leaders ?? []);
    const showPinned = me && !top.some(entry => entry.is_me);
    totalPlayers.textContent = numberFormat.format(total);
    yourRank.textContent = me ? `#${numberFormat.format(me.rank)}` : '—';
    body.innerHTML = top.map(entry => rowMarkup(entry)).join('');
    pinned.innerHTML = showPinned ? rowMarkup(me, { sticky: true }) : '';
    loadAccountAvatars(document.getElementById('leaderboard-page'));
    pinned.hidden = !showPinned;
    tableHead.hidden = top.length === 0 && !showPinned;
    status.hidden = !tableHead.hidden;
    status.classList.remove('lb-error');
    status.textContent = status.hidden ? '' : ui.no_ranked_players_yet;
    renderPagination(totalPages);
}

async function loadLeaderboard(page = currentPage) {
    const token = localStorage.getItem('token');
    if (!token) {
        window.location.assign('/login');
        return;
    }

    activeRequest?.abort();
    const request = new AbortController();
    activeRequest = request;
    refresh.disabled = true;
    refresh.classList.add('is-spinning');
    body.setAttribute('aria-busy', 'true');

    try {
        const params = new URLSearchParams({ limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE });
        if (page > 1) params.set('include_leaders', 'true');
        const res = await fetch(`/api/v1/users/leaderboard?${params}`, {
            headers: { Authorization: `Bearer ${token}` },
            cache: 'no-store',
            signal: request.signal,
        });
        if (request.signal.aborted) return;
        if (res.status === 401) {
            window.location.assign('/login');
            return;
        }
        if (!res.ok) throw new Error(ui.leaderboard_request_failed);

        const data = await res.json();
        if (request.signal.aborted) return;
        const totalPages = Math.max(1, Math.ceil(Math.min(data.total_players, MAX_RANKS) / PAGE_SIZE));
        if (page > totalPages) {
            await loadLeaderboard(totalPages);
            return;
        }
        currentPage = page;
        lastUpdated = Date.now();
        renderPage(data, totalPages);
    } catch (error) {
        if (request.signal.aborted) return;
        console.error('Leaderboard load failed:', error);
        status.classList.add('lb-error');
        status.hidden = false;
        status.textContent = ui.could_not_load_the_rankings_select;
    } finally {
        if (activeRequest === request) {
            activeRequest = undefined;
            refresh.disabled = false;
            refresh.classList.remove('is-spinning');
            body.removeAttribute('aria-busy');
        }
    }
}

function refreshIfVisible() {
    if (!document.hidden && !activeRequest && Date.now() - lastUpdated >= REFRESH_INTERVAL_MS) {
        loadLeaderboard();
    }
}

pagination.addEventListener('click', event => {
    const button = event.target.closest('button[data-page]');
    if (button && Number(button.dataset.page) !== currentPage) {
        loadLeaderboard(Number(button.dataset.page));
    }
});
refresh.addEventListener('click', () => loadLeaderboard());
document.addEventListener('visibilitychange', refreshIfVisible);
setInterval(refreshIfVisible, REFRESH_INTERVAL_MS);
loadLeaderboard();


const profileDialog = document.getElementById('lb-profile');
let profileRequest;
profileDialog.addEventListener('close', () => profileRequest?.abort());
document.querySelector('main').addEventListener('click', async event => {
    const button = event.target.closest('[data-profile]');
    if (!button) return;

    profileRequest?.abort();
    const request = new AbortController();
    profileRequest = request;
    const name = document.getElementById('lb-profile-name');
    const bio = document.getElementById('lb-profile-bio');
    const links = document.getElementById('lb-profile-links');
    name.textContent = button.textContent;
    bio.textContent = '…';
    links.replaceChildren();
    profileDialog.showModal();
    try {
        const response = await fetch('/api/v1/users/profiles/' + encodeURIComponent(button.dataset.profile), {
            cache: 'no-store', signal: request.signal,
            headers: { Authorization: 'Bearer ' + localStorage.getItem('token') },
        });
        if (!response.ok) throw new Error();
        const profile = await response.json();
        if (request.signal.aborted) return;
        name.textContent = profile.full_name || profile.username;
        bio.textContent = profile.bio || '';
        for (const [address, label] of [[profile.github_url, 'GitHub'], [profile.portfolio_url, ui.security_profile_portfolio]]) {
            if (!address) continue;
            const url = new URL(address);
            if (!['https:', 'http:'].includes(url.protocol)) continue;
            const link = document.createElement('a');
            link.href = url.href;
            link.rel = 'noopener noreferrer';
            link.target = '_blank';
            link.textContent = label;
            links.append(link);
        }
    } catch {
        if (!request.signal.aborted) bio.textContent = ui.security_request_failed;
    }
});
