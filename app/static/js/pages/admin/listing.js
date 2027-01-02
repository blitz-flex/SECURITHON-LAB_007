/* Admin: a table that can be searched, filtered, sorted and turned page by page. */
import { handleActions } from '../../utils/actions.js';
import { asking, dismiss } from './prompt.js?v=3';
import { Refusal, failure, html, nothing, paint, reportFreshness, roomFor, t, waiting } from './shared.js?v=6';

const listings = new Map();
export const listing = name => listings.get(name);
const ADDRESS = /^\d+\.\d+\.\d+\.\d+$/;

function compare(a, b) {
    if (typeof a === 'string') return a.localeCompare(b, document.documentElement.lang, { numeric: true });
    return a - b;
}

/** The first page, the last one and the neighbours of the current one, with a gap where some are left out. */
function pageLinks(page, pages) {
    const near = [0, page - 1, page, page + 1, pages - 1].filter((n, i, all) => n >= 0 && n < pages && all.indexOf(n) === i);
    return near.flatMap((n, i) => i && n - near[i - 1] > 1 ? [null, n] : [n]);
}

const look = column => ['right', 'code', 'wide', 'minor', 'spare'].filter(kind => column[kind]).join(' ');

export class Listing {
    /**
     * `name` starts the ids of the elements it fills: nameHead, nameRows, nameFound and nameFoot.
     * A column has a `label`, a `cell` to show and a `value` to sort by. A `right` one holds numbers, a `code` one what
     * a machine wrote, a `wide` one takes the room that the others leave and a `falling` one starts from its
     * highest value, as numbers do. A `minor` one is left out on small screens and a `spare` one on the smallest.
     * `words` are searched, `filters` map the name of a select to a test, `detail` is shown under an opened row and
     * `opened` may look up more for it. With `bulk` the rows that are `tickable` can be ticked: it says what can be
     * done with them.
     */
    constructor(name, { columns, words, filters = {}, sort, down = true, detail, opened, bulk, tickable = () => true, key = item => item.id, empty, ready }) {
        Object.assign(this, { name, columns, words, filters, sort, down, detail, opened, bulk, tickable, key, empty, ready });
        this.ticked = new Set();
        this.items = null;
        this.text = '';
        this.picked = {};
        this.page = 0;
        this.open = null;
        this.told = null;
        this.sought = '';
        listings.set(name, this);
    }

    /** Load the rows, or say in the table itself why there are none. */
    async load(fetchItems) {
        const request = this.request = Symbol();
        if (!this.items) this.say(waiting());
        try {
            const items = await fetchItems();
            if (this.request !== request) return;  // a newer request is on its way
            this.items = items;
            for (const key of this.ticked) if (!this.item(key) || !this.tickable(this.item(key))) this.ticked.delete(key);
        } catch (error) {
            if (!(error instanceof Refusal)) throw error;
            reportFreshness(false);
            if (!this.items) this.say(failure(error));
            return;
        }
        reportFreshness(true);
        this.refresh();
    }

    /** Draw again unless nobody sees it or that would take away a question or a form that is being answered. */
    refresh() {
        if (this.items && !asking() && document.getElementById(`${this.name}Scroll`).clientHeight) this.draw();
    }

    get width() { return this.columns.length + Boolean(this.bulk); }

    say(message) {
        paint(`${this.name}Rows`, html`<tr class="row-state"><td colspan="${this.width}">${message}</td></tr>`);
    }

    found() {
        const words = this.text.toLowerCase().split(/\s+/).filter(Boolean);
        const picked = Object.entries(this.picked).filter(([, value]) => value);
        const { value } = this.columns.find(column => column.label === this.sort);
        return this.items
            .filter(item => picked.every(([name, choice]) => this.filters[name](item, choice)))
            .filter(item => {
                const texts = this.words(item).filter(Boolean).map(text => text.toLowerCase());
                // A whole IP address does not stand for a longer one that starts the same.
                return words.every(word => texts.some(text => ADDRESS.test(word) ? text === word : text.includes(word)));
            })
            .sort((first, second) => {
                const [a, b] = [value(first), value(second)];
                if (a == null || b == null) return (a == null) - (b == null);  // unknown ones come last either way
                return this.down ? compare(b, a) : compare(a, b);
            });
    }

    draw() {
        const { name, columns } = this;
        const found = this.found();
        const size = roomFor(document.getElementById(`${name}Scroll`));  // a page is never longer than the screen
        const pages = Math.max(1, Math.ceil(found.length / size));
        const sought = this.sought && this.detail ? found.filter(item => this.words(item).includes(this.sought)) : [];
        this.sought = '';
        if (sought.length === 1) Object.assign(this, { open: String(this.key(sought[0])), page: Math.floor(found.indexOf(sought[0]) / size) });
        this.page = Math.min(Math.max(this.page, 0), pages - 1);
        const first = this.page * size;
        const rows = found.slice(first, first + size);
        if (!rows.some(item => String(this.key(item)) === this.open)) this.open = null;

        if (this.bulk) paint(`${name}Bulk`, this.ticked.size > 0 && this.bulk(this.chosen()));
        paint(`${name}Head`, html`<tr>${this.bulk && html`<th scope="col" class="pick">${this.box(found.filter(this.tickable).map(item => String(this.key(item))))}</th>`}${columns.map(column => {
            const { label } = column;
            const active = label === this.sort;
            return html`<th scope="col" class="${look(column)}" aria-sort="${active ? this.down ? 'descending' : 'ascending' : 'none'}">
                <button type="button" id="${name}By-${label}" data-action="sortRows" data-list="${name}" data-column="${label}">${t(label)}<i aria-hidden="true">${active && (this.down ? '▼' : '▲')}</i></button></th>`;
        })}</tr>`);
        paint(`${name}Found`, t('found', { shown: found.length, total: this.items.length }));

        if (rows.length) paint(`${name}Rows`, rows.map(item => this.row(item)).join(''));
        else this.say(this.items.length
            ? html`${nothing(t('nothing_found'), t('change_search'))}<p class="state"><button type="button" class="key" data-action="clearSearch" data-list="${name}">${t('clear_search')}</button></p>`
            : nothing(this.empty()));

        paint(`${name}Foot`, rows.length > 0 && html`
            <span>${first + 1}–${first + rows.length} / ${found.length}</span>
            ${pages > 1 && html`
                <button type="button" id="${name}Back" data-action="turnPage" data-list="${name}" data-page="${this.page - 1}" ${this.page === 0 && html`disabled`} aria-label="${t('previous_page')}">◂ PgUp</button>
                ${pageLinks(this.page, pages).map(n => n === null ? html`<i>…</i>`
                    : html`<button type="button" id="${name}Page-${n}" class="page" data-action="turnPage" data-list="${name}" data-page="${n}" ${n === this.page && html`aria-current="page"`}>${n + 1}</button>`)}
                <button type="button" id="${name}Next" data-action="turnPage" data-list="${name}" data-page="${this.page + 1}" ${this.page === pages - 1 && html`disabled`} aria-label="${t('next_page')}">PgDn ▸</button>`}`);
        this.ready?.(rows);
        if (this.open !== this.told) {
            this.told = this.open;
            if (this.open) this.opened?.(this.item(this.open));
        }
    }

    /** A box for one row or, in the heading, for all that the search and the filters leave. */
    box(keys, name) {
        const ticked = keys.filter(key => this.ticked.has(key)).length;
        return keys.length > 0 && html`<button type="button" role="checkbox" class="tick" id="${this.name}Tick-${name ? keys[0] : 'all'}"
            aria-checked="${ticked === 0 ? 'false' : ticked === keys.length ? 'true' : 'mixed'}" aria-label="${name ?? t('tick_all')}"
            data-action="tickRows" data-list="${this.name}" data-key="${name && keys[0]}"></button>`;
    }

    chosen() { return this.items.filter(item => this.ticked.has(String(this.key(item)))); }

    row(item) {
        const { name, columns } = this;
        const key = String(this.key(item));
        const open = key === this.open;
        const cells = columns.map((column, i) => html`<td class="${look(column)}">${i === 0 && this.detail
            ? html`<button type="button" class="row-open" id="${name}Row-${key}" aria-expanded="${open}"><span>${column.cell(item)}</span></button>`
            : column.cell(item)}</td>`);
        return html`<tr data-key="${key}" class="${open && 'is-open'}" ${this.detail && html`data-action="openRow" data-list="${name}"`}>
            ${this.bulk && html`<td class="pick">${this.tickable(item) && this.box([key], columns[0].cell(item))}</td>`}${cells}</tr>
            ${open && html`<tr class="row-detail"><td colspan="${this.width}"><div><div id="${name}Ask"></div>${this.detail(item)}</div></td></tr>`}`;
    }

    // ── What the reader does ────────────────────────────────────────────────

    /** Whatever the reader changes, an unanswered question goes away with the rows it was about. */
    change(changes) {
        dismiss();
        Object.assign(this, changes);
        if (this.items) this.draw();
    }

    search(text) { this.change({ text, page: 0, sought: '' }); }

    pick(filter, value) { this.change({ picked: { ...this.picked, [filter]: value }, page: 0 }); }

    sortBy(label) {
        const { right, falling } = this.columns.find(column => column.label === label);
        this.change({ sort: label, down: label === this.sort ? !this.down : Boolean(right || falling), page: 0 });
    }

    turn(page) { this.change({ page, open: null }); }

    toggle(key) {
        this.change({ open: this.open === key ? null : key });
        document.getElementById(`${this.name}Row-${key}`)?.focus({ preventScroll: true });
        document.querySelector(`#${this.name}Rows .row-detail`)?.scrollIntoView({ block: 'nearest' });
    }

    /** Tick these rows, or untick them if all of them are ticked. */
    tick(key) {
        const keys = key ? [key] : this.found().filter(this.tickable).map(item => String(this.key(item)));
        const all = keys.every(one => this.ticked.has(one));
        for (const one of keys) this.ticked[all ? 'delete' : 'add'](one);
        this.change({});
    }

    untick() {
        this.ticked.clear();
        this.change({});
    }

    /** Start again from this search and these filters; without them everything is shown. The row `sought` is opened. */
    reset(text = '', picked = {}, sought = '') {
        for (const field of document.querySelectorAll(`[data-list="${this.name}"]:is(input, select)`)) {
            field.value = field.dataset.filter ? picked[field.dataset.filter] ?? '' : text;
        }
        this.change({ text, picked, sought, page: 0, open: null });
    }

    /** Offer the choices that the loaded rows have. */
    choices(filter, options) {
        const id = `${this.name}-${filter}`;
        paint(id, html`<option value="">${t('any')}</option>${options.map(([value, label]) => html`<option value="${value}">${label}</option>`)}`);
        document.getElementById(id).value = this.picked[filter] ?? '';
    }

    item(key) { return this.items?.find(item => String(this.key(item)) === key); }

    /** Open the row in focus, so that a key pressed on it finds the buttons that belong to it. */
    openFocused() {
        const key = document.activeElement?.closest?.(`#${this.name}Rows tr[data-key]`)?.dataset.key;
        if (key && key !== this.open) this.toggle(key);
    }

    /** Open the item's row and return the place for a question about it. */
    place(item) {
        const key = String(this.key(item));
        if (this.open !== key) {
            this.open = key;
            this.draw();
        }
        return document.getElementById(`${this.name}Ask`);
    }

    /** Arrow keys walk through the rows, PgUp and PgDn through the pages. */
    press(key) {
        if (key === 'PageDown' || key === 'PageUp') {
            this.turn(this.page + (key === 'PageDown' ? 1 : -1));
            return true;
        }
        if (key !== 'ArrowDown' && key !== 'ArrowUp') return false;
        const rows = [...document.querySelectorAll(`#${this.name}Rows .row-open`)];
        const at = rows.indexOf(document.activeElement);
        rows[at < 0 ? 0 : at + (key === 'ArrowDown' ? 1 : -1)]?.focus();
        return rows.length > 0;
    }
}

document.addEventListener('input', ({ target }) => {
    const list = listings.get(target.dataset.list);
    if (target.dataset.filter) list?.pick(target.dataset.filter, target.value);
    else list?.search(target.value);
});

// What was loaded while a question was open is shown after it.
document.addEventListener('adminAnswered', () => listings.forEach(list => list.refresh()));

handleActions({
    sortRows: ({ list, column }) => listings.get(list).sortBy(column),
    turnPage: ({ list, page }) => listings.get(list).turn(Number(page)),
    openRow: ({ list, key }) => { if (!String(getSelection())) listings.get(list).toggle(key); },
    clearSearch: ({ list }) => listings.get(list).reset(),
    tickRows: ({ list, key }) => listings.get(list).tick(key),
    untickRows: ({ list }) => listings.get(list).untick(),
});

/** A pane that grows or shrinks holds another number of rows. */
export function watchSizes() {
    const observer = new ResizeObserver(entries => {
        for (const { target } of entries) if (target.clientHeight) listings.get(target.dataset.scroll)?.refresh();
    });
    document.querySelectorAll('[data-scroll]').forEach(pane => observer.observe(pane));
}
