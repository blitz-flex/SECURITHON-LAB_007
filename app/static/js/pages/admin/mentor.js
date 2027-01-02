/* Admin: what students ask the AI mentor. */
import { fetchResults, fetchSettings, fetchUsers, known, labLink, labTitle, person } from './data.js?v=3';
import { Listing } from './listing.js?v=4';
import { api, facts, figure, fill, html, jump, nothing, number, paint, t } from './shared.js?v=6';

export const every = 60;

const UNITS = { s: 1, m: 60, h: 3600, d: 86400 };

/** The server sends "3h ago" in English: the number is kept, the words are the page's own. */
function age(text) {
    const [, n, unit] = text?.match(/^(\d+)([smhd]) ago$/) ?? [];
    const words = { m: 'minutes_ago', h: 'hours_ago', d: 'days_ago' }[unit];
    return { seconds: n ? n * UNITS[unit] : 0, text: words ? t(words, { n }) : t('now') };
}

const category = name => name === 'Archived' ? t('removed_labs') : ui.categories?.[name] ?? name;
const questions = chat => (Array.isArray(chat.chat_history) ? chat.chat_history : [])
    .map(message => message.content || message.text).filter(Boolean);

export const list = new Listing('chats', {
    columns: [
        { label: 'student', value: chat => chat.student, cell: chat => chat.student },
        { label: 'question', value: chat => chat.prompt, cell: chat => chat.saved.length ? chat.prompt : t('not_saved'), wide: true },
        { label: 'topic', value: chat => category(chat.category), cell: chat => category(chat.category), minor: true },
        { label: 'time', value: chat => -chat.age.seconds, cell: chat => chat.age.text, falling: true },
        { label: 'used', value: chat => chat.used_count, cell: chat => chat.used_count, right: true },
    ],
    words: chat => [chat.student, chat.category, category(chat.category), chat.challenge_id, chat.lab, ...chat.saved],
    filters: { category: (chat, name) => chat.category === name },
    sort: 'time',
    empty: () => t('no_chats'),
    detail: chat => html`
        ${facts([[t('student'), person(chat.student)], [t('lab'), labLink(chat.challenge_id)], [t('topic'), category(chat.category)], [t('used'), chat.used_count], [t('time'), chat.age.text]])}
        ${chat.saved.length ? html`<ol class="questions">${chat.saved.map(text => html`<li>${text}</li>`)}</ol>`
            : nothing(t('not_saved'), t('not_saved_note'))}
        <p class="row-links">${t('see_also')} ${jump('attempts', chat.student, t('latest_attempts'))}</p>`,
});

export function load() {
    const request = api('/admin/ai-analytics');
    return Promise.all([
        fill(['figureQuestions', 'mentorTopics'], () => Promise.all([request, known.settings ?? fetchSettings()]), ([{ stats, topics = [] }]) => {
            paint('figureQuestions', figure(stats?.total_prompts ?? 0, [[number(topics.length), t('count_topics')], ['', t('all_time')],
                [known.settings?.mentor_weekly_limit ?? '—', t('count_limit')]]));
            paint('mentorTopics', topics.length ? topics.map(({ name, percent }) => html`
                <div class="meter"><span title="${category(name)}">${category(name)}</span><u style="--value:${percent}%"></u><b>${percent}%</b></div>`).join('') : nothing(t('no_chats')));
        }),
        list.load(async () => {
            const [{ queries }] = await Promise.all([request, fetchResults(), fetchUsers()]);
            list.choices('category', [...new Set(queries.map(chat => chat.category))].map(name => [name, category(name)]));
            return queries.map(chat => ({ ...chat, age: age(chat.time), lab: labTitle(chat.challenge_id), saved: questions(chat) }));
        }),
    ]);
}
