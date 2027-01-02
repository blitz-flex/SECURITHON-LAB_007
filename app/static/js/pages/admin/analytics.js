/* Admin: how the labs go, from the answers that students have sent in. */
import { handleActions } from '../../utils/actions.js';
import { attemptsTable, fetchAttempts, ofLab } from './attempts.js?v=1';
import { fetchResults, fetchUsers, forgetResults, known, labLink, labTitle, person } from './data.js?v=3';
import { Listing } from './listing.js?v=4';
import { ago, facts, figure, fill, html, jump, moment, number, paint, saveTable, stamp, t } from './shared.js?v=6';

export const every = 60;

const difficulty = item => item.difficulty ? t(`difficulty_${item.difficulty.toLowerCase()}`) : null;
const pace = item => item.avg_time_mins === null ? '—' : t('minutes', { n: item.avg_time_mins });

const hard = new Listing('hard', {
    columns: [
        { label: 'lab', value: item => item.name, cell: item => html`<span title="${item.name} · ${item.challenge_id}">${item.name}</span>`, wide: true },
        { label: 'difficulty', value: item => ['Easy', 'Medium', 'High', 'Hard', 'Critical'].indexOf(item.difficulty), cell: item => difficulty(item) ?? '—', minor: true },
        { label: 'attempts', value: item => item.attempts, cell: item => number(item.attempts), right: true },
        { label: 'passed', value: item => item.solves, cell: item => number(item.solves), right: true },
        { label: 'failed_share', value: item => item.friction_score, right: true,
          cell: item => html`<span class="share ${item.friction_level === 'HIGH' && 'is-warning'}"><u style="--value:${item.friction_score}%"></u>${item.friction_score}%</span>` },
        { label: 'time_to_solve', value: item => item.avg_time_mins, right: true, minor: true, cell: pace },
    ],
    words: item => [item.name, item.title, item.challenge_id, item.category],
    filters: { level: (item, level) => level === 'NONE' ? !item.solves : item.friction_level === level },
    sort: 'failed_share', key: item => item.challenge_id,
    empty: () => t('no_attempts'),
    opened: item => fetchAttempts(ofLab(item.challenge_id), hard),
    detail: item => html`
        ${facts([[t('lab'), labLink(item.challenge_id)], [t('difficulty'), difficulty(item)], [t('time_to_solve'), pace(item)]])}
        ${attemptsTable(ofLab(item.challenge_id))}
        <p class="row-links">${t('see_also')}
            ${jump('attempts', item.challenge_id, t('latest_attempts'))}${jump('chats', item.challenge_id, t('latest_chats'))}</p>`,
});

const attempts = new Listing('attempts', {
    columns: [
        { label: 'time', value: item => item.at, cell: item => html`<span title="${stamp(item.at)}">${ago(item.at)}</span>`, falling: true },
        { label: 'student', value: item => item.user, cell: item => person(item.user) },
        { label: 'lab', value: item => item.name, cell: item => labLink(item.challenge_id), wide: true },
        { label: 'result', value: item => item.status, falling: true,
          cell: item => item.status === 'SOLVED' ? html`<span class="is-good">${t('result_solved')}</span>` : t('result_open') },
    ],
    words: item => [item.user, item.name, item.challenge_id],
    filters: { status: (item, status) => item.status === status },
    sort: 'time',
    empty: () => t('no_attempts'),
});

export const list = hard;

export async function load() {
    forgetResults();
    const request = Promise.all([fetchResults(), fetchUsers()]).then(([results]) => results);
    await Promise.all([
        fill(['figureSubmissions', 'figureSolved', 'figureRate'], () => request, ({ summary: { total_events: sent, total_solved: solved }, friction }) => {
            paint('figureSubmissions', figure(sent, [[number(friction.length), t('count_labs')], ['', t('all_time')]]));
            paint('figureSolved', figure(solved, [[number(sent - solved), t('count_failed')], ['', t('all_time')]]));
            paint('figureRate', figure(sent ? Math.round(solved * 100 / sent) : 0, [['%', t('of_submissions')],
                [number(friction.filter(item => item.friction_level === 'HIGH').length), t('count_hard')]]));
        }),
        hard.load(async () => (await request).friction.map(item => ({ ...item, name: labTitle(item.challenge_id) }))),
        attempts.load(async () => (await request).events.map(item => ({ ...item, at: moment(item.date), name: labTitle(item.challenge_id) }))),
    ]);
}

function exportResults() {
    saveTable('labs', (hard.items ? hard.found() : []).map(item => ({
        id: item.challenge_id, title: item.name, difficulty: item.difficulty ?? '', attempts: item.attempts, passed: item.solves,
        failed_percent: item.friction_score, average_minutes: item.avg_time_mins ?? '',
    })));
}

/** One line for each student and one column for each lab that somebody has solved. */
function exportGrades() {
    const students = known.users.filter(user => !user.admin).sort((a, b) => a.name.localeCompare(b.name));
    const labs = [...new Set(students.flatMap(user => user.labs))].sort();
    saveTable('students', students.map(user => ({
        username: user.name, full_name: user.fullName, email: user.email, xp: user.points, solved_labs: user.solved,
        ...Object.fromEntries(labs.map(id => [`${id} ${labTitle(id)}`, user.labs.includes(id) ? 1 : 0])),
    })));
}

handleActions({
    exportResults,
    exportGrades,
});
