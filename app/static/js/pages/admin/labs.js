/* Admin: the labs of the catalog, and those that arrive from the public feed. */
import { handleActions } from '../../utils/actions.js';
import { localizeLab } from '../../utils/labLocale.js';
import { Listing } from './listing.js?v=2';
import { ask } from './prompt.js?v=1';
import { api, facts, html, showToast, t } from './shared.js?v=4';

const LEVELS = ['Easy', 'Medium', 'High', 'Hard', 'Critical'];
const category = name => ui.categories?.[name] ?? name;
const difficulty = lab => LEVELS.includes(lab.difficulty) ? t(`difficulty_${lab.difficulty.toLowerCase()}`) : lab.difficulty;
const risk = lab => lab.cvss >= 9 ? 'is-critical' : lab.cvss >= 7 ? 'is-warning' : '';
const states = { suspended: 'is-blocked', open: 'is-active', outside: 'is-away' };  // those that can be changed come first

export const list = new Listing('labs', {
    columns: [
        { label: 'lab', value: lab => lab.name, cell: lab => lab.name, wide: true },
        { label: 'category', value: lab => category(lab.group), cell: lab => category(lab.group), minor: true },
        { label: 'difficulty', value: lab => LEVELS.indexOf(lab.difficulty), cell: difficulty },
        { label: 'cvss', value: lab => lab.cvss, cell: lab => html`<span class="${risk(lab)}">${Number(lab.cvss).toFixed(1)}</span>`, right: true },
        { label: 'state', value: lab => Object.keys(states).indexOf(lab.state), cell: lab => html`<span class="dot ${states[lab.state]}">${t(`lab_${lab.state}`)}</span>` },
    ],
    words: lab => [lab.name, lab.title, lab.id, lab.cwe, lab.about],
    filters: {
        category: (lab, name) => lab.group === name,
        difficulty: (lab, level) => lab.difficulty === level,
        state: (lab, state) => lab.state === state,
    },
    sort: 'state', down: false,
    empty: () => t('no_labs'),
    detail: lab => html`
        <p class="about">${lab.about}</p>
        ${facts([['ID', lab.id], ['CWE', lab.cwe], [t('category'), category(lab.group)], [t('difficulty'), difficulty(lab)], [t('code_file'), lab.file_context]])}
        <div class="row-keys">${lab.state === 'outside' ? html`<p>${t('lab_outside_note')}</p>` : html`
            <button type="button" class="key" data-action="editLab" data-key="${lab.id}" data-press="e"><kbd>e</kbd>${t('edit')}</button>
            <button type="button" class="key" data-action="turnLab" data-key="${lab.id}" data-press="t"><kbd>t</kbd>${t(lab.disabled ? 'open_lab' : 'suspend_lab')}</button>
            <button type="button" class="key is-risky" data-action="deleteLab" data-key="${lab.id}" data-press="d"><kbd>d</kbd>${t('delete')}</button>`}
        </div>`,
});

export const load = () => list.load(async () => {
    const labs = (await api('/admin/curriculum')).map(lab => {
        const view = localizeLab(lab);
        return { ...lab, name: view.title, about: view.description || view.task,
            group: lab.track_group || lab.category,  // a lab of the feed has its year in the category
            state: lab.is_live ? 'outside' : lab.disabled ? 'suspended' : 'open' };
    });
    const groups = [...new Set(labs.map(lab => lab.group))].map(name => [name, category(name)]);
    list.choices('category', groups.sort(([, a], [, b]) => a.localeCompare(b, document.documentElement.lang)));
    const levels = LEVELS.filter(level => labs.some(lab => lab.difficulty === level));
    list.choices('difficulty', levels.map(level => [level, difficulty({ difficulty: level })]));
    return labs;
});

function editLab({ key }) {
    const lab = list.item(key);
    const groups = [...new Set(list.items.filter(other => !other.is_live).map(other => other.category))];
    ask(list.place(lab), {
        question: t('ask_edit_lab', { name: lab.id }), effect: t('ask_edit_lab_effect'), label: t('save'), risky: false,
        fields: html`
            <label class="is-wide"><span>${t('catalog_title')}</span><input type="text" name="title" value="${lab.title}" maxlength="200" required></label>
            <label><span>${t('category')}</span><select name="category">${groups.map(name => html`<option value="${name}" ${name === lab.category && html`selected`}>${category(name)}</option>`)}</select></label>
            <label><span>${t('cvss_range')}</span><input type="number" name="cvss" value="${lab.cvss}" min="0" max="10" step="0.1" required inputmode="decimal"></label>`,
        act: async answers => {
            await api(`/admin/curriculum/${lab.id}`, 'PUT', {
                title: answers.get('title'), category: answers.get('category'), cvss: Number(answers.get('cvss')),
            });
            showToast(t('done_edit_lab', { name: lab.id }));
        },
        done: load,
    });
}

function turnLab({ key }) {
    const lab = list.item(key);
    const [step, enabled] = lab.disabled ? ['open_lab', true] : ['suspend_lab', false];
    ask(list.place(lab), {
        question: t(`ask_${step}`, { name: lab.name }), effect: t(`ask_${step}_effect`), label: t(step), risky: !enabled,
        act: async () => {
            await api(`/admin/curriculum/${lab.id}/toggle`, 'POST', { enabled });
            showToast(t(`done_${step}`, { name: lab.id }));
        },
        done: load,
    });
}

function deleteLab({ key }) {
    const lab = list.item(key);
    ask(list.place(lab), {
        question: t('ask_delete_lab', { name: lab.name }), effect: t('ask_delete_lab_effect'), label: t('delete'), word: lab.id,
        act: async () => {
            await api(`/admin/curriculum/${lab.id}`, 'DELETE');
            showToast(t('done_delete_lab', { name: lab.id }));
        },
        done: load,
    });
}

handleActions({
    editLab,
    turnLab,
    deleteLab,
});
