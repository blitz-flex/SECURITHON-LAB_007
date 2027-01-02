/* Admin: what every section uses to ask the server, draw an answer and tell the time. */
import { escapeHtml } from '../../utils/dom.js?v=2';

export { escapeHtml };

/** The console's wording: `t('found', { shown: 3, total: 58 })` fills in {shown} and {total}. */
export const t = (key, values = {}) =>
    (ui.console[key] ?? key).replace(/\{(\w+)\}/g, (_, name) => values[name] ?? '');

// ── Markup ──────────────────────────────────────────────────────────────────

class Markup {
    constructor(text) { this.text = text; }
    toString() { return this.text; }
}

const shown = value => value instanceof Markup ? value.text
    : Array.isArray(value) ? value.map(shown).join('')
    : value === false || value == null ? '' : escapeHtml(value);

/** A template whose values are text: only a value that is itself such a template stays markup. */
export const html = (strings, ...values) =>
    new Markup(strings.reduce((out, part, i) => out + shown(values[i - 1]) + part));

const painted = new Map();

/**
 * Put markup into an element unless it is there already.
 * A control in focus that has an id stays in focus, and a box marked with `data-keep` stays scrolled where it was.
 */
export function paint(id, markup) {
    const text = String(markup || '');
    if (painted.get(id) === text) return;
    painted.set(id, text);
    const focused = document.activeElement?.id;
    const place = document.getElementById(id);
    const scrolled = [...place.querySelectorAll('[data-keep]')].map(box => [box.id, box.scrollTop]).filter(([, top]) => top);
    place.innerHTML = text;
    for (const [box, top] of scrolled) if (document.getElementById(box)) document.getElementById(box).scrollTop = top;
    if (focused && document.activeElement.id !== focused) document.getElementById(focused)?.focus({ preventScroll: true });
}

// ── Server ──────────────────────────────────────────────────────────────────

/** The server said no, or did not answer. `message` can be shown as it is. */
export class Refusal extends Error {
    constructor(message, status = 0) {
        super(message);
        this.status = status;
    }
}

/** What a status alone says; 0 stands for no answer at all. */
export const reason = status => t(status === 0 ? 'offline' : status === 401 ? 'session_over' : 'server_error', { status });

async function request(path, method, body) {
    let response;
    try {
        response = await fetch(`/api/v1${path}`, {
            method, cache: 'no-store',
            ...(body !== undefined && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
        });
    } catch {
        throw new Refusal(reason(0));
    }
    const { ok, status } = response;
    if (ok) return response;
    const { detail } = await response.json().catch(() => ({}));
    const spoken = typeof detail === 'string' && status !== 401 && status < 500 ? detail : reason(status);
    throw new Refusal(ui.console.refusals?.[detail] ?? ui.errors?.[detail] ?? spoken, status);
}

export const api = async (path, method = 'GET', body) => (await request(path, method, body)).json();

/** The file that the server answers with. */
export const fetchFile = async (path, body) => (await request(path, 'POST', body)).blob();

/** Read-only commands of the server's shell hold a few facts that no other address gives. */
export const shell = async command => (await api('/system/shell', 'POST', { command })).output;

// ── Panes ───────────────────────────────────────────────────────────────────

/** How many table rows fit under the headings of a pane. Its --row is the height of each. */
export function roomFor(pane, padding = 0) {
    const row = parseFloat(getComputedStyle(pane).getPropertyValue('--row'));
    return Math.max(3, Math.floor((pane.clientHeight - padding) / row) - 1);
}

export const waiting = () => html`<p class="state is-waiting" role="status">${t('loading')}</p>`;

export const nothing = (title, hint = '') =>
    html`<p class="state"><b>${title}</b>${hint && html`<span>${hint}</span>`}</p>`;

/** Why a pane has no data. One that is measured again and again by itself needs no button. */
export const failure = ({ message }, button = true) => html`
    <div class="state is-failed" role="alert"><b>${t('load_failed')}</b><span>${message}</span>
    ${button && html`<button type="button" class="key" data-action="refresh"><kbd>r</kbd>${t('try_again')}</button>`}</div>`;

export const reportFreshness = fresh => document.dispatchEvent(new CustomEvent('adminData', { detail: { fresh } }));

const drawn = new Set();
const latest = new Map();

/**
 * Load one part of a section into the panes named by `ids`.
 * A pane says that it is loading, then holds the data or the reason why there is none.
 * Once it holds data it keeps them: a failed refresh is reported in the status bar instead.
 */
export async function fill(ids, load, draw) {
    const request = Symbol();
    ids.forEach(id => latest.set(id, request));
    for (const id of ids) if (!painted.has(id)) paint(id, waiting());
    try {
        const data = await load();
        if (latest.get(ids[0]) !== request) return;  // a newer request is on its way
        draw(data);
        ids.forEach(id => drawn.add(id));
        reportFreshness(true);
    } catch (error) {
        if (!(error instanceof Refusal)) throw error;
        ids.filter(id => !drawn.has(id)).forEach(id => paint(id, failure(error)));
        reportFreshness(false);
    }
}

// Three cells across and five down for every digit.
const DIGITS = ['111101101101111', '110010010010111', '111001111100111', '111001111001111', '101101111001001',
    '111100111001111', '111100111101111', '111001001001001', '111101111101111', '111101111001111'];

function blocks(value) {
    const digits = [...String(value)];
    const cells = digits.flatMap((digit, at) => [...DIGITS[digit]].map((on, i) =>
        on === '1' && html`<rect x="${at * 36 + i % 3 * 10}" y="${Math.floor(i / 3) * 10}" width="10.2" height="10.2"/>`));
    return html`<svg viewBox="0 0 ${digits.length * 36 - 6} 50" style="--digits:${digits.length}" role="img" aria-label="${value}">${cells}</svg>`;
}

/** A count in block digits and what it is made of. */
export const figure = (value, lines) =>
    html`${blocks(value)}<ul>${lines.map(([n, text]) => html`<li><b>${n}</b> ${text}</li>`)}</ul>`;

/** Names and values, in as many columns as fit. A `long` value has a line of its own. */
export const facts = pairs => html`<dl class="facts">${pairs.map(([name, value, long]) =>
    html`<div class="${long && 'is-long'}"><dt>${name}</dt><dd>${value || value === 0 ? value : '—'}</dd></div>`)}</dl>`;

/**
 * What one section shows and another one lists: a click looks `text` up in that table.
 * `picked` sets its filters, as in "state=online".
 */
export const jump = (table, text, label = text, look = 'link', picked = '') => html`
    <button type="button" class="${look}" data-action="jump" data-to="${table}" data-text="${text}" data-picked="${picked}">${label}</button>`;

const MANY = 40;

/** Several names in a row, or nothing if there are none. */
export const tags = names => names.length > 0 && html`<span class="tags">${names.slice(0, MANY)}
    ${names.length > MANY && html`<span>${t('and_more', { n: names.length - MANY })}</span>`}</span>`;

export function showToast(message, type = 'success') {
    const container = document.getElementById('toastContainer');
    if (!container) return;
    const toast = document.createElement('div');
    toast.className = `toast is-${type}`;
    const label = document.createElement('span');
    label.textContent = type === 'success' ? '[OK]' : '[!]';
    toast.append(label, ` ${message}`);
    container.appendChild(toast);
    setTimeout(() => toast.remove(), type === 'success' ? 5000 : 9000);
}

const underWay = new Set();

/** Run a step that needs no question, once at a time, and say why if the server refuses it. */
export async function attempt(name, step) {
    if (underWay.has(name)) return;
    underWay.add(name);
    try {
        await step();
    } catch (error) {
        if (!(error instanceof Refusal)) throw error;
        showToast(error.message, 'error');
    } finally {
        underWay.delete(name);
    }
}

export function saveFile(name, blob) {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

/** Hand rows over as a file: `csv` for a spreadsheet, `json` for a program. */
export function saveTable(name, rows, format = 'csv') {
    if (!rows.length) return showToast(t('nothing_to_export'), 'error');
    // A spreadsheet would run a cell that starts like a formula.
    const cell = value => `"${String(value).replace(/^[=+\-@\t\r]/, "'$&").replaceAll('"', '""')}"`;
    const text = format === 'json' ? JSON.stringify(rows, null, 2)
        : `\ufeff${[Object.keys(rows[0]), ...rows.map(Object.values)].map(row => row.map(cell).join(',')).join('\r\n')}`;
    saveFile(`${name}-${new Date().toLocaleDateString('sv')}.${format}`,
        new Blob([text], { type: format === 'json' ? 'application/json' : 'text/csv' }));
    showToast(t('exported', { n: rows.length }));
}

// ── Numbers and time ────────────────────────────────────────────────────────

export const number = value => Number(value).toLocaleString('en-US');

const two = value => String(value).padStart(2, '0');

/** The server writes UTC without saying so. */
export const moment = value => value ? new Date(/Z|[+-]\d\d:\d\d$/.test(value) ? value : `${value.replace(' ', 'T')}Z`) : null;

export const clock = date => `${two(date.getHours())}:${two(date.getMinutes())}:${two(date.getSeconds())}`;

/** "29 Dec", with the year once it is not this one. */
export function day(date) {
    const text = `${date.getDate()} ${ui.months[date.getMonth()].slice(0, 3)}`;
    return date.getFullYear() === new Date().getFullYear() ? text : `${text} ${date.getFullYear()}`;
}

export const stamp = date => `${day(date)}, ${clock(date).slice(0, 5)}`;

export function ago(date) {
    const minutes = Math.floor((Date.now() - date) / 60_000);
    if (minutes < 1) return t('now');
    if (minutes < 60) return t('minutes_ago', { n: minutes });
    if (minutes < 24 * 60) return t('hours_ago', { n: Math.floor(minutes / 60) });
    const days = Math.floor(minutes / 24 / 60);
    return days <= 30 ? t('days_ago', { n: days }) : day(date);
}
