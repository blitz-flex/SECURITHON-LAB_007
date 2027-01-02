/* Admin: what administrators have done, as the audit log has it, and who was refused at sign-in. */
import { handleActions } from '../../utils/actions.js';
import { fetchAudit, fetchFailures, person } from './data.js?v=3';
import { Listing } from './listing.js?v=4';
import { dismiss } from './prompt.js?v=3';
import { ago, clock, facts, html, jump, paint, saveTable, stamp, t } from './shared.js?v=6';

export const every = 15;

const named = kind => ui.console[`audit_${kind}`] ?? kind;

/** An entry in the language of the page. An action that has no wording yet keeps its code. */
export const describe = entry => named(entry.kind);

const SCOPES = {
    sensitive: entry => entry.sensitive,
    today: ({ date }) => date?.toDateString() === new Date().toDateString(),
};

const audit = new Listing('audit', {
    columns: [
        { label: 'time', value: entry => -entry.id, falling: true,
          cell: entry => entry.date ? stamp(entry.date) : html`<span title="${t('no_date')}">—, ${clock(entry.time).slice(0, 5)}</span>` },
        { label: 'administrator', value: entry => entry.by, cell: entry => entry.by, spare: true },
        { label: 'action', value: describe, cell: entry => html`<span class="${entry.sensitive && 'is-notable'}">${describe(entry)}</span>` },
        { label: 'subject', value: entry => entry.subject || null, cell: entry => entry.subject || '—', wide: true },
        { label: 'code', value: entry => entry.action, cell: entry => html`<span class="is-quiet">${entry.action}</span>`, minor: true, code: true },
    ],
    words: entry => [entry.by, describe(entry), entry.action, entry.detail],
    filters: { kind: (entry, kind) => entry.kind === kind, by: (entry, name) => entry.by === name, scope: (entry, scope) => SCOPES[scope](entry) },
    sort: 'time',
    empty: () => t('no_entries'),
    detail: entry => facts([
        [t('time'), entry.date ? `${stamp(entry.date).split(',')[0]}, ${clock(entry.date)}` : `${clock(entry.time)} · ${t('no_date')}`],
        [t('administrator'), person(entry.by)],
        ...entry.action === 'ANNOUNCE_SET' ? [] : [[t('subject'), person(entry.subject)]],  // the text of an announcement is in the entry
        [t('code'), entry.action], [t('server_note'), entry.detail, true],
    ]),
});

// ── Refused sign-ins ────────────────────────────────────────────────────────

const REASONS = ['password', 'second_factor', 'unknown', 'blocked', 'passkey'];
const DAY = 24 * 60 * 60 * 1000;
const account = entry => entry.user ? person(entry.user) : html`<span class="is-quiet">${t('no_account')}</span>`;

const failures = new Listing('failures', {
    columns: [
        { label: 'time', value: entry => entry.id, cell: entry => html`<span title="${ago(entry.date)}">${stamp(entry.date)}</span>`, falling: true },
        { label: 'account', value: entry => entry.user, cell: entry => entry.user ?? html`<span class="is-quiet">${t('no_account')}</span>` },
        // A wrong code after the right password: somebody may know the password.
        { label: 'reason', value: entry => t(`reason_${entry.reason}`),
          cell: entry => html`<span class="${entry.reason === 'second_factor' && 'is-warning'}">${t(`reason_${entry.reason}`)}</span>`, wide: true },
        { label: 'ip', value: entry => entry.address, cell: entry => entry.address, code: true },
        { label: 'browser', value: entry => entry.device || null, cell: entry => entry.device || '—', minor: true },
    ],
    words: entry => [entry.user, entry.address, entry.device, t(`reason_${entry.reason}`)],
    filters: {
        reason: (entry, reason) => entry.reason === reason,
        period: ({ date }, days) => Date.now() - date <= days * DAY,
    },
    sort: 'time',
    empty: () => t('no_failures'),
    detail: entry => html`
        <p class="about">${t(`reason_${entry.reason}_note`)}</p>
        ${facts([[t('time'), `${stamp(entry.date)} · ${ago(entry.date)}`], [t('account'), account(entry)], [t('ip'), entry.address],
            [t('browser'), entry.device], [t('browser_says'), entry.user_agent, true]])}
        <p class="row-links">${t('see_also')}
            ${jump('failures', entry.address, t('failures_from_ip'))}${jump('users', entry.address, t('accounts_from_ip'))}</p>`,
});

const loadFailures = () => failures.load(async () => {
    const { entries, guessing, last_day: n } = await fetchFailures();
    paint('failuresCount', n > 0 && String(n));
    paint('failuresGuessing', guessing.length > 0 && html`<b>${t('guessing')}</b>
        ${guessing.map(({ address, user, count }) => html`<span>${jump('failures', address ?? user, address ?? user, 'tag')} ×${count}</span>`)}`);
    failures.choices('reason', REASONS.map(reason => [reason, t(`reason_${reason}`)]));
    return entries;
});

const loadAudit = () => audit.load(async () => {
    const entries = await fetchAudit();
    const kinds = [...new Set(entries.map(({ kind }) => kind))].map(kind => [kind, named(kind)]);
    audit.choices('kind', kinds.sort(([, a], [, b]) => a.localeCompare(b, document.documentElement.lang)));
    audit.choices('by', [...new Set(entries.map(({ by }) => by))].sort().map(name => [name, name]));
    return entries;
});

export const load = () => Promise.all([loadAudit(), loadFailures()]);

/** The table on the screen: the keys, the search and the export belong to it. */
export let list = audit;

export function reveal(name) {
    dismiss();
    list = name === 'failures' ? failures : audit;
    for (const one of [audit, failures]) {
        document.getElementById(`journal-${one.name}`).hidden = one !== list;
        document.getElementById(`show-${one.name}`).setAttribute('aria-pressed', String(one === list));
    }
    list.refresh();
}

function exportJournal() {
    const found = list.items ? list.found() : [];
    if (list === failures) return saveTable('failed-sign-ins', found.map(entry => ({
        time: entry.date.toISOString(), account: entry.user ?? '', reason: entry.reason, ip: entry.address, browser: entry.user_agent,
    })));
    return saveTable('journal', found.map(entry => ({
        time: entry.date?.toISOString() ?? `${entry.time.toISOString().slice(11, 19)} UTC`,  // of older ones only the hour is known
        administrator: entry.by, action: entry.action, subject: entry.subject, detail: entry.detail,
    })));
}

const showJournal = ({ name }) => reveal(name);

handleActions({
    showJournal,
    exportJournal,
});
