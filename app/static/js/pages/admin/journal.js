/* Admin: what administrators have done, as the audit log has it. */
import { fetchAudit } from './data.js?v=1';
import { Listing } from './listing.js?v=2';
import { clock, facts, html, stamp, t } from './shared.js?v=4';

export const every = 15;

const named = kind => ui.console[`audit_${kind}`] ?? kind;

/** An entry in the language of the page. An action that has no wording yet keeps its code. */
export const describe = entry => named(entry.kind);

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
    filters: { kind: (entry, kind) => entry.kind === kind, by: (entry, name) => entry.by === name },
    sort: 'time',
    empty: () => t('no_entries'),
    detail: entry => facts([
        [t('time'), entry.date ? `${stamp(entry.date).split(',')[0]}, ${clock(entry.date)}` : `${clock(entry.time)} · ${t('no_date')}`],
        [t('administrator'), entry.by], [t('code'), entry.action], [t('server_note'), entry.detail, true],
    ]),
});

export const load = () => list.load(async () => {
    const entries = await fetchAudit();
    const kinds = [...new Set(entries.map(({ kind }) => kind))].map(kind => [kind, named(kind)]);
    list.choices('kind', kinds.sort(([, a], [, b]) => a.localeCompare(b, document.documentElement.lang)));
    list.choices('by', [...new Set(entries.map(({ by }) => by))].sort().map(name => [name, name]));
    return entries;
});
