/* Admin: what administrators have done, as the audit log has it. */
import { handleActions } from '../../utils/actions.js';
import { fetchAudit, person } from './data.js?v=2';
import { Listing } from './listing.js?v=3';
import { clock, facts, html, saveTable, stamp, t } from './shared.js?v=5';

export const every = 15;

const named = kind => ui.console[`audit_${kind}`] ?? kind;

/** An entry in the language of the page. An action that has no wording yet keeps its code. */
export const describe = entry => named(entry.kind);

const SCOPES = {
    sensitive: entry => entry.sensitive,
    today: ({ date }) => date?.toDateString() === new Date().toDateString(),
};

export const list = new Listing('audit', {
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

export const load = () => list.load(async () => {
    const entries = await fetchAudit();
    const kinds = [...new Set(entries.map(({ kind }) => kind))].map(kind => [kind, named(kind)]);
    list.choices('kind', kinds.sort(([, a], [, b]) => a.localeCompare(b, document.documentElement.lang)));
    list.choices('by', [...new Set(entries.map(({ by }) => by))].sort().map(name => [name, name]));
    return entries;
});

function exportJournal() {
    saveTable('journal', (list.items ? list.found() : []).map(entry => ({
        time: entry.date?.toISOString() ?? `${entry.time.toISOString().slice(11, 19)} UTC`,  // of older ones only the hour is known
        administrator: entry.by, action: entry.action, subject: entry.subject, detail: entry.detail,
    })));
}

handleActions({
    exportJournal,
});
