/* Admin: the console itself: which section is open, what a key does and how fresh the data are. */
import { handleActions } from '../../utils/actions.js';
import * as analytics from './analytics.js?v=16';
import { fetchOwnFactor, fetchSettings, fetchUsers, forgetResults, known } from './data.js?v=4';
import * as journal from './journal.js?v=5';
import * as labs from './labs.js?v=14';
import { listing, watchSizes } from './listing.js?v=4';
import * as mentor from './mentor.js?v=5';
import * as overview from './overview.js?v=7';
import { asking, dismiss } from './prompt.js?v=3';
import * as settings from './settings.js?v=4';
import { clock, day, html, paint, t } from './shared.js?v=6';
import * as system from './system.js?v=15';
import * as users from './users.js?v=14';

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

/** Whoever asks for it gets new results too, which are otherwise kept for a minute. */
function refreshAll() {
    forgetResults();
    refresh();
}

/** The keys of the open section. The text holds them as "key meaning", three spaces apart. */
function drawHint(text) {
    paint('statusHint', html`${text.split('   ').map(part => {
        const [key, ...meaning] = part.split(' ');
        return html`<span><kbd>${key}</kbd>${meaning.join(' ')}</span>`;
    })}`);
}

function toggleHelp() {
    const help = byId('help');
    const inside = help.contains(document.activeElement);
    help.hidden = !help.hidden;
    byId('statusHelp').setAttribute('aria-expanded', String(!help.hidden));
    if (inside) byId('statusHelp').focus();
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
    drawHint(ui.console[`hint_${name}`] ?? t('hint'));
    refresh();
}

function open(name) {
    if (name !== current) history.pushState(null, '', `/admin/${name}`);
    show(name);
    byId(`view-${name}`).querySelector('h1').focus({ preventScroll: true });
}

/** Which section holds the table that a link leads to. */
const PLACES = { users: 'fleet', hard: 'intelligence', attempts: 'intelligence', chats: 'aimentor', labs: 'curriculum', audit: 'logs', failures: 'logs' };

/** The table is reset after its section is shown: only then it knows how many rows fit. */
function jump({ to, text, picked }) {
    if (PLACES[to] !== current) open(PLACES[to]);
    SECTIONS[current].reveal?.(to);
    listing(to).reset(text, Object.fromEntries(new URLSearchParams(picked)), text);
    byId(`${to}Scroll`).scrollIntoView({ block: 'nearest' });
}

document.addEventListener('click', event => {
    const link = event.target.closest('a[data-section]');
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    open(link.dataset.section);
});
window.addEventListener('popstate', () => show(fromAddress()));

handleActions({
    refresh: refreshAll,
    jump,
    toggleHelp,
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
    const search = view.querySelector('.view-body:not([hidden]) input[type=search]');
    if (names[key - 1]) open(names[key - 1]);
    else if (key === '/' && search) search.select();
    else if (key === '?') toggleHelp();
    else if (key === 'Escape') {
        if (asking()) dismiss();
        else if (!byId('help').hidden) toggleHelp();
        else return false;
    }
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
    if (known.factor === null) return;
    byId('ownFactor').textContent = t(known.factor ? 'own_factor_on' : 'own_factor_off');
    byId('ownFactor').classList.toggle('is-warning', !known.factor);
});

document.addEventListener('systemStats', ({ detail: { stats, status } }) => {
    paint('menu-infra', stats && system.isStrained(stats) && warning(t('menu_strained')));
    paint('statusLoad', stats
        ? html`${[['cpu', stats.cpu], ['mem', stats.memory], ['disk', stats.disk]].map(([name, percent]) =>
            html`<span>${name} <b class="${system.level(percent)}">${Math.round(percent)}%</b></span>`)}`
        : !status && html`${t('offline_short')}`);
});

let freshAt = null;
document.addEventListener('adminData', ({ detail: { fresh } }) => {
    if (fresh) freshAt = new Date();
    const status = byId('statusFresh');
    status.classList.toggle('is-stale', !fresh);
    status.textContent = fresh ? '' : freshAt ? t('stale', { time: clock(freshAt) }) : t('load_failed');
});

function tick() {
    const now = new Date();
    byId('statusClock').textContent = `${clock(now)} · ${day(now)}`;
    const { every } = SECTIONS[current];
    if (every && !document.hidden && !asking() && now - loadedAt >= every * 1000) refresh();
}

document.querySelectorAll('.whoami').forEach(place => { place.textContent = localStorage.getItem('username') || 'admin'; });
watchSizes();
show(current);
tick();
setInterval(tick, 1000);
// The menu counts and warns in every section, also where these are not shown.
if (['infra', 'settings'].includes(current)) fetchUsers().catch(() => {});
if (current !== 'overview' && current !== 'settings') {
    fetchSettings().catch(() => {});
    fetchOwnFactor().catch(() => {});
}
