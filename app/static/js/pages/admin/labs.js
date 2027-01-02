/* Admin: the labs of the catalog, and those that arrive from the public feed. */
import { handleActions } from '../../utils/actions.js';
import { localizeLab } from '../../utils/labLocale.js?v=2';
import { attemptsTable, fetchAttempts, ofLab } from './attempts.js?v=2';
import { fetchResults, fetchUsers, forgetResults, known, nameLabs } from './data.js?v=4';
import { Listing } from './listing.js?v=4';
import { ask } from './prompt.js?v=3';
import { Refusal, api, facts, html, jump, number, showToast, t } from './shared.js?v=6';

const LEVELS = ['Easy', 'Medium', 'High', 'Hard', 'Critical'];
const category = name => ui.categories?.[name] ?? name;
const difficulty = lab => LEVELS.includes(lab.difficulty) ? t(`difficulty_${lab.difficulty.toLowerCase()}`) : lab.difficulty;
const risk = lab => lab.cvss >= 9 ? 'is-critical' : lab.cvss >= 7 ? 'is-warning' : '';
const states = { suspended: 'is-blocked', open: 'is-active', outside: 'is-away' };  // those that can be changed come first

/** What a lab of our own is about. The server checks the repairs by it, so it is the beginning of the id. */
const KINDS = ['ID', 'IAC', 'NET', 'CONT', 'K8S', 'ARCH', 'SLS', 'CICD'];
const GROUPS = ['Secret Management & IAM', 'Zero-Trust Network Segmentation', 'Terraform State & Drift Detection', 'Cloud-Native Configuration',
    'Infrastructure', 'Cloud Security'];
const SKILLS = ['defense', 'analysis', 'exploitation', 'cloud_security'];

const PROGRESS = { solved: lab => lab.solves > 0, unsolved: lab => lab.attempts > 0 && !lab.solves, untried: lab => !lab.attempts };

export const list = new Listing('labs', {
    columns: [
        { label: 'lab', value: lab => lab.name, cell: lab => lab.name, wide: true },
        { label: 'category', value: lab => category(lab.group), cell: lab => category(lab.group), minor: true },
        { label: 'difficulty', value: lab => LEVELS.indexOf(lab.difficulty), cell: difficulty },
        { label: 'cvss', value: lab => lab.cvss, cell: lab => html`<span class="${risk(lab)}">${Number(lab.cvss).toFixed(1)}</span>`, right: true, spare: true },
        { label: 'attempts', value: lab => lab.attempts, cell: lab => number(lab.attempts), right: true, minor: true },
        { label: 'passed', value: lab => lab.solves, cell: lab => number(lab.solves), right: true },
        { label: 'state', value: lab => Object.keys(states).indexOf(lab.state), cell: lab => html`<span class="dot ${states[lab.state]}">${t(`lab_${lab.state}`)}</span>` },
    ],
    words: lab => [lab.name, lab.title, lab.id, lab.cwe, lab.about],
    filters: {
        category: (lab, name) => lab.group === name,
        difficulty: (lab, level) => lab.difficulty === level,
        state: (lab, state) => lab.state === state,
        progress: (lab, wanted) => PROGRESS[wanted](lab),
    },
    sort: 'state', down: false,
    empty: () => t('no_labs'),
    opened: lab => fetchAttempts(ofLab(lab.id), list),
    detail: lab => html`
        <p class="about">${lab.about}</p>
        ${facts([['ID', lab.id], ['CWE', lab.cwe], [t('category'), category(lab.group)], [t('difficulty'), difficulty(lab)], [t('code_file'), lab.file_context],
            [t('failed_share'), lab.attempts > 0 && `${lab.failed}%`]])}
        <div class="row-keys">${lab.state === 'outside' ? html`<p>${t('lab_outside_note')}</p>` : html`
            <button type="button" class="key" data-action="editLab" data-key="${lab.id}" data-press="e"><kbd>e</kbd>${t('edit')}</button>
            <button type="button" class="key" data-action="turnLab" data-key="${lab.id}" data-press="t"><kbd>t</kbd>${t(lab.disabled ? 'open_lab' : 'suspend_lab')}</button>
            <button type="button" class="key is-risky" data-action="deleteLab" data-key="${lab.id}" data-press="d"><kbd>d</kbd>${t('delete')}</button>`}
        </div>
        ${attemptsTable(ofLab(lab.id))}
        <p class="row-links">${t('see_also')}
            ${jump('attempts', lab.id, t('latest_attempts'))}${jump('chats', lab.id, t('latest_chats'))}</p>`,
});

export const load = () => list.load(async () => {
    const [catalog, { friction }] = await Promise.all([api('/admin/curriculum'), fetchResults(), fetchUsers()]);
    nameLabs(catalog);
    const results = new Map(friction.map(item => [item.challenge_id, item]));
    const labs = catalog.map(lab => {
        const view = localizeLab(lab);
        const { attempts = 0, solves = 0, friction_score: failed } = results.get(lab.id) ?? {};
        return { ...lab, attempts, solves, failed, name: view.title, about: view.description || view.task,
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
            forgetResults();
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
            forgetResults();
            showToast(t('done_delete_lab', { name: lab.id }));
        },
        done: load,
    });
}

const choices = (values, label) => values.map(value => html`<option value="${value}">${label(value)}</option>`);

/** A lab whose code the students repair. Its number is the next one of its kind; those of deleted labs stay with their answers. */
function addLab() {
    if (!list.items) return;
    ask(document.getElementById('curriculumHeadAsk'), {
        question: t('ask_add_lab'), effect: t('ask_add_lab_effect'), label: t('add_lab'), risky: false,
        fields: html`
            <label><span>${t('topic')}</span><select name="kind">${choices(KINDS, kind => t(`kind_${kind.toLowerCase()}`))}</select></label>
            <label><span>${t('category')}</span><select name="category">${choices(GROUPS, category)}</select></label>
            <label><span>${t('difficulty')}</span><select name="difficulty">${choices(['Easy', 'Medium', 'Hard', 'Critical'], level => difficulty({ difficulty: level }))}</select></label>
            <label><span>${t('skill')}</span><select name="skill">${choices(SKILLS, skill => t(`skill_${skill}`))}</select></label>
            <label class="is-double"><span>${t('lab_title')}</span><input type="text" name="title" maxlength="200" required></label>
            <label><span>CWE</span><input type="text" name="cwe" placeholder="CWE-798" pattern="CWE-[0-9]+" maxlength="20" required></label>
            <label><span>${t('cvss_range')}</span><input type="number" name="cvss" min="0" max="10" step="0.1" required inputmode="decimal"></label>
            <label class="is-double"><span>${t('lab_story')}</span><textarea name="description" rows="3" required></textarea></label>
            <label class="is-double"><span>${t('lab_task')}</span><textarea name="task" rows="3" required></textarea></label>
            <label class="is-double"><span>${t('lab_starter')}</span><textarea name="starter" class="code" rows="7" spellcheck="false" required></textarea></label>
            <div class="is-double"><label><span>${t('code_file')}</span><input type="text" name="file_context" class="code" placeholder="main.tf" maxlength="200" spellcheck="false" required></label>
            <label><span>${t('lab_hint')}</span><textarea name="hint" rows="2"></textarea></label></div>`,
        act: async answers => {
            const { kind, ...lab } = Object.fromEntries(answers);
            const used = [...list.items.map(({ id }) => id), ...known.results.friction.map(item => item.challenge_id)];
            const taken = used.map(id => id.match(`^${kind}_(\\d+)$`)).filter(Boolean).map(([, n]) => Number(n));
            const id = `${kind}_${Math.max(0, ...taken) + 1}`;
            for (const [name, text] of Object.entries(lab)) if (!text.trim()) delete lab[name];
            try {
                await api('/admin/curriculum', 'POST', { ...lab, id, cvss: Number(lab.cvss) });
            } catch (error) {
                // The server names the mistakes that it can check, in English.
                const checks = error instanceof Refusal && error.message.match(/^The starter needs a weakness the checks recognise: (.*)\.$/)?.[1];
                throw checks ? new Refusal(t('refused_starter', { checks })) : error;
            }
            showToast(t('done_add_lab', { name: id }));
        },
        done: load,
    });
}

handleActions({
    addLab,
    editLab,
    turnLab,
    deleteLab,
});
