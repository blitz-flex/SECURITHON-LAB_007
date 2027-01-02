/* Admin: the console itself: which section is open, what a key does and how fresh the data are. */
import { handleActions } from '../../utils/actions.js';
import * as analytics from './analytics.js?v=13';
import { closeOutput, help } from './commands.js?v=1';
import { fetchSettings, fetchUsers, known } from './data.js?v=1';
import * as journal from './journal.js?v=2';
import * as labs from './labs.js?v=11';
import { watchSizes } from './listing.js?v=2';
import * as mentor from './mentor.js?v=2';
import * as overview from './overview.js?v=3';
import { asking, dismiss } from './prompt.js?v=1';
import * as settings from './settings.js?v=1';
import { Refusal, api, clock, day, html, paint, t } from './shared.js?v=4';
import * as system from './system.js?v=11';
import * as users from './users.js?v=11';

/** In the order of the menu and of the keys 1 to 8. */
const SECTIONS = {
    overview, fleet: users, intelligence: analytics, aimentor: mentor, infra: system, curriculum: labs, logs: journal, settings,
};
const names = Object.keys(SECTIONS);
const byId = id => document.getElementById(id);
const fromAddress = () => names.find(name => location.pathname.replace(/\/+$/, '') === `/admin/${name}`) ?? 'overview';
const pageTitle = document.title;

let current = fromAddress();
let loadedAt = 0;

function refresh() {
    loadedAt = Date.now();
    return SECTIONS[current].load();
}

function show(name) {
    dismiss();
    current = name;
    for (const other of names) byId(`view-${other}`).hidden = other !== name;
    for (const link of document.querySelectorAll('.menu [data-section]')) {
        if (link.dataset.section !== name) link.removeAttribute('aria-current');
        else {
            link.setAttribute('aria-current', 'page');
            document.title = `${link.querySelector('span').textContent} · ${pageTitle}`;
        }
    }
    byId('statusHint').textContent = ui.console[`hint_${name}`] ?? t('hint');
    refresh();
}

function open(name) {
    if (name !== current) history.pushState(null, '', `/admin/${name}`);
    show(name);
    byId(`view-${name}`).querySelector('h1').focus({ preventScroll: true });
}

function findUsers(text, picked) {
    users.list.reset(text, picked);
    open('fleet');
}

document.addEventListener('click', event => {
    const link = event.target.closest('a[data-section]');
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    open(link.dataset.section);
});
window.addEventListener('popstate', () => show(fromAddress()));

handleActions({
    refresh,
    showOnline: () => findUsers('', { state: 'online' }),
    findUsers: ({ text }) => findUsers(text),
});

// ── Keys ────────────────────────────────────────────────────────────────────

/** What the key says on a Latin keyboard: with the Georgian layout the key of "b" types „ბ“. */
function pressed({ key, code, shiftKey }) {
    if (key.length > 1 || key.charCodeAt(0) < 128) return key;
    const letter = code.match(/^Key([A-Z])$/)?.[1];
    return letter ? shiftKey ? letter : letter.toLowerCase() : key;
}

function handleKey(key) {
    const view = byId(`view-${current}`);
    const { list } = SECTIONS[current];
    const search = view.querySelector('input[type=search]');
    if (names[key - 1]) open(names[key - 1]);
    else if (key === '/' && search) search.select();
    else if (key === ':') byId('commandLine').focus();
    else if (key === '?') help();
    else if (key === 'Escape') return asking() ? dismiss() || true : closeOutput();
    else {
        if (/^[a-z]$/i.test(key)) list?.openFocused();
        const button = view.querySelector(`[data-press="${CSS.escape(key)}"]`);
        if (!button) return list?.press(key);
        button.click();
    }
    return true;
}

document.addEventListener('keydown', event => {
    if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
    const { target } = event;
    if (target.closest('input:not([type=checkbox]), textarea, select')) {
        if (event.key === 'Escape' && target.type === 'search') target.blur();
        return;
    }
    if (target.closest('.topbar')) return;
    if (handleKey(pressed(event))) event.preventDefault();
});

// ── Menu and status bar ─────────────────────────────────────────────────────

const warning = text => html`<span title="${text}">!</span>`;

document.addEventListener('adminKnown', () => {
    paint('menu-fleet', known.users.length > 0 && String(known.users.length));
    paint('menu-settings', known.settings?.maintenance_mode && warning(t('menu_maintenance')));
});

document.addEventListener('systemStats', ({ detail: { stats, status } }) => {
    paint('menu-infra', stats && system.isStrained(stats) && warning(t('menu_strained')));
    byId('statusLoad').textContent = stats
        ? `cpu ${Math.round(stats.cpu)}%  mem ${Math.round(stats.memory)}%  disk ${Math.round(stats.disk)}%` : status ? '' : t('offline_short');
});

let freshAt = null;
document.addEventListener('adminData', ({ detail: { fresh } }) => {
    if (fresh) freshAt = new Date();
    const status = byId('statusFresh');
    status.classList.toggle('is-stale', !fresh);
    status.textContent = fresh ? '' : freshAt ? t('stale', { time: clock(freshAt) }) : t('load_failed');
});
document.addEventListener('adminChanged', refresh);

function tick() {
    const now = new Date();
    byId('statusClock').textContent = `${clock(now)} · ${day(now)}`;
    const { every } = SECTIONS[current];
    if (every && !document.hidden && !asking() && now - loadedAt >= every * 1000) refresh();
}

async function introduce() {
    const name = localStorage.getItem('username') ?? '';
    document.querySelectorAll('.whoami').forEach(place => { place.textContent = name || 'admin'; });
    try {
        const { method } = await api('/users/me/security');
        const factor = byId('ownFactor');
        factor.textContent = t(method ? 'own_factor_on' : 'own_factor_off');
        factor.classList.toggle('is-warning', !method);
    } catch (error) {
        if (!(error instanceof Refusal)) throw error;
    }
}

watchSizes();
show(current);
tick();
setInterval(tick, 1000);
introduce();
// The menu counts and warns in every section, also where these are not shown.
if (current !== 'overview' && current !== 'fleet') fetchUsers().catch(() => {});
if (current !== 'overview' && current !== 'settings') fetchSettings().catch(() => {});
