/* Admin: how the labs go, from the answers that students have sent in. */
import { Listing } from './listing.js?v=2';
import { ago, api, figure, fill, html, moment, number, paint, stamp, t } from './shared.js?v=4';

export const every = 60;

/** The catalog holds the English title; the Georgian page knows its translation by the lab's id. */
export const labTitle = (id, title = id) => window.labTranslations?.[id]?.title ?? title;

const lab = item => html`<span title="${item.name} · ${item.challenge_id}">${item.name}</span>`;
const difficulty = item => item.difficulty ? t(`difficulty_${item.difficulty.toLowerCase()}`) : null;

const hard = new Listing('hard', {
    columns: [
        { label: 'lab', value: item => item.name, cell: lab, wide: true },
        { label: 'difficulty', value: item => ['Easy', 'Medium', 'High', 'Hard', 'Critical'].indexOf(item.difficulty), cell: item => difficulty(item) ?? '—', minor: true },
        { label: 'attempts', value: item => item.attempts, cell: item => number(item.attempts), right: true },
        { label: 'passed', value: item => item.solves, cell: item => number(item.solves), right: true },
        { label: 'failed_share', value: item => item.friction_score, right: true,
          cell: item => html`<span class="share ${item.friction_level === 'HIGH' && 'is-warning'}"><u style="--value:${item.friction_score}%"></u>${item.friction_score}%</span>` },
        { label: 'time_to_solve', value: item => item.avg_time_mins, right: true, minor: true,
          cell: item => item.avg_time_mins === null ? '—' : t('minutes', { n: item.avg_time_mins }) },
    ],
    words: item => [item.name, item.title, item.challenge_id, item.category],
    filters: { level: (item, level) => item.friction_level === level },
    sort: 'failed_share', key: item => item.challenge_id,
    empty: () => t('no_attempts'),
});

const attempts = new Listing('attempts', {
    columns: [
        { label: 'time', value: item => item.at, cell: item => html`<span title="${stamp(item.at)}">${ago(item.at)}</span>`, falling: true },
        { label: 'student', value: item => item.user, cell: item => item.user },
        { label: 'lab', value: item => item.name, cell: lab, wide: true },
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
    const request = api('/admin/intelligence');
    const titles = async () => {
        const data = await request;
        return new Map(data.friction.map(item => [item.challenge_id, labTitle(item.challenge_id, item.title)]));
    };
    await Promise.all([
        fill(['figureSubmissions', 'figureSolved', 'figureRate'], () => request, ({ summary: { total_events: sent, total_solved: solved }, friction }) => {
            paint('figureSubmissions', figure(sent, [[number(friction.length), t('count_labs')], ['', t('all_time')]]));
            paint('figureSolved', figure(solved, [[number(sent - solved), t('count_failed')], ['', t('all_time')]]));
            paint('figureRate', figure(sent ? Math.round(solved * 100 / sent) : 0, [['%', t('of_submissions')],
                [number(friction.filter(item => item.friction_level === 'HIGH').length), t('count_hard')]]));
        }),
        hard.load(async () => {
            const names = await titles();
            return (await request).friction.map(item => ({ ...item, name: names.get(item.challenge_id) }));
        }),
        attempts.load(async () => {
            const names = await titles();
            return (await request).events.map(item => ({ ...item, at: moment(item.date), name: names.get(item.challenge_id) ?? item.challenge_id }));
        }),
    ]);
}
