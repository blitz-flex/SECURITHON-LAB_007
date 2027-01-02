/* Admin: everything that one student has tried, or everybody who has tried one lab. */
import { handleActions } from '../../utils/actions.js';
import { labLink, labTitle, person } from './data.js?v=4';
import { Refusal, ago, api, attempt, failure, html, moment, nothing, number, saveTable, stamp, t, waiting } from './shared.js?v=6';

export const ofStudent = id => `user_id=${id}`;
export const ofLab = id => `challenge_id=${encodeURIComponent(id)}`;

/** For each question: the rows or why there are none, and the listing that shows them. */
const answers = new Map();
let code = null;  // the accepted solution on the screen

export async function fetchAttempts(question, list) {
    const before = answers.get(question);
    try {
        const rows = await api(`/admin/attempts?${question}`);
        answers.set(question, { list, rows: rows.map(row => ({ ...row, opened: moment(row.opened_at), last: moment(row.updated_at) })) });
    } catch (error) {
        if (!(error instanceof Refusal)) throw error;
        answers.set(question, { ...before, list, message: error.message });
    }
    list.refresh();
}

const result = row => row.solved ? html`<span class="is-good">${t('result_solved')}</span>` : t(row.attempts ? 'result_open' : 'result_opened');

export const solvedIn = question => (answers.get(question)?.rows ?? []).filter(row => row.solved).map(row => row.challenge_id);

export function attemptsTable(question) {
    const { rows, message } = answers.get(question) ?? {};
    const student = question.startsWith('user_id');
    if (!rows) return message ? failure({ message }, false) : waiting();
    if (!rows.length) return nothing(t(student ? 'tried_nothing' : 'tried_by_nobody'));
    const read = rows.find(row => row.id === code?.id);
    return html`<section class="tries">
        <header><h3>${t(student ? 'all_attempts' : 'tried_by', { n: rows.length, solved: rows.filter(row => row.solved).length })}</h3><p>${t('attempts_note')}</p>
            <button type="button" class="key" data-action="exportAttempts" data-question="${question}">CSV</button></header>
        <div class="tries-scroll" id="tries-${question}" data-keep><table><thead><tr>
            <th scope="col">${t(student ? 'lab' : 'student')}</th><th scope="col">${t('result')}</th><th scope="col" class="right">${t('submissions')}</th>
            <th scope="col" class="right minor">${t('score')}</th><th scope="col" class="right minor">${t('took')}</th>
            <th scope="col" class="minor">${t('first_opened')}</th><th scope="col">${t('last_submission')}</th><th scope="col"></th></tr></thead>
        <tbody>${rows.map(row => html`<tr>
            <td class="wide">${student ? labLink(row.challenge_id) : person(row.user)}</td><td>${result(row)}</td><td class="right">${number(row.attempts)}</td>
            <td class="right minor">${row.score ?? '—'}</td><td class="right minor">${row.seconds === null ? '—' : t('minutes', { n: Math.max(1, Math.round(row.seconds / 60)) })}</td>
            <td class="minor">${row.opened ? stamp(row.opened) : '—'}</td>
            <td>${row.attempts && row.last ? html`<span title="${stamp(row.last)}">${ago(row.last)}</span>` : '—'}</td>
            <td class="right">${row.has_code && html`<button type="button" class="link" id="code-${row.id}" data-action="showCode" data-question="${question}" data-id="${row.id}" aria-expanded="${row === read}" aria-label="${t('accepted_code')}: ${student ? labTitle(row.challenge_id) : row.user}">${t('code')}</button>`}</td></tr>`)}</tbody></table></div>
        ${read && html`<figure class="answer"><figcaption>${t('accepted_code')}: <b>${student ? labTitle(read.challenge_id) : read.user}</b>
            <button type="button" class="link" data-action="showCode" data-question="${question}" data-id="${read.id}">${t('close')}</button></figcaption>
            <pre id="answer-${read.id}" data-keep tabindex="0">${code.text}</pre></figure>`}</section>`;
}

/** Show the solution under the table, or close it again. */
const showCode = ({ question, id }) => attempt('solution', async () => {
    code = code?.id === Number(id) ? null : { id: Number(id), text: (await api(`/admin/attempts/${id}/code`)).code };
    answers.get(question).list.refresh();
});

function exportAttempts({ question }) {
    saveTable('attempts', answers.get(question).rows.map(row => ({
        student: row.user, lab: row.challenge_id, title: labTitle(row.challenge_id), solved: row.solved ? 1 : 0, submissions: row.attempts,
        score: row.score ?? '', seconds: row.seconds ?? '', first_opened: row.opened_at ?? '', last_submission: row.attempts ? row.updated_at : '',
    })));
}

handleActions({
    showCode,
    exportAttempts,
});
