/* Admin: accounts, their sessions and what can be done with them. */
import { handleActions } from '../../utils/actions.js';
import { fetchResults, fetchUsers, forgetResults, known, labLink, unsolved } from './data.js?v=2';
import { Listing } from './listing.js?v=3';
import { ask } from './prompt.js?v=2';
import { Refusal, ago, api, facts, html, jump, moment, number, saveTable, shell, showToast, stamp, t, tags } from './shared.js?v=5';

export const every = 15;

const own = user => user.name === localStorage.getItem('username');
const role = user => t(user.admin ? 'role_admin' : 'role_student');

const address = user => html`${user.ip || '—'}${user.sharing > 1 && html`<span class="is-warning" title="${t('shared_address_title', { n: user.sharing })}"> ×${user.sharing}</span>`}`;

const DAY = 24 * 60 * 60 * 1000;
const unseen = days => ({ seen }) => seen && Date.now() - seen > days * DAY;
const SEEN = { day: ({ seen }) => seen && Date.now() - seen <= DAY, week: unseen(7), month: unseen(30), out: ({ seen }) => !seen };

/** When an account was made. Only the shell of the server tells it, one account at a time. */
const since = new Map();

async function lookUp({ id, name }) {
    try {
        const [answer] = await Promise.all([since.has(id) ? '' : shell(`userinfo ${name}`), fetchResults()]);
        const [, found, made] = answer.match(/^ID: +(\d+)$[^]*^CREATED: +(\d{4}-.+)$/m) ?? [];
        if (Number(found) === id) since.set(id, moment(made));
    } catch (error) {
        if (!(error instanceof Refusal)) throw error;
    }
    list.refresh();
}

/** What can be done with several accounts at once, for which of them, and how the server calls it. */
const TOGETHER = {
    block: { name: 'deactivate', suits: user => !user.blocked },
    unblock: { name: 'activate', suits: user => user.blocked },
    reset_xp: { name: 'reset_xp', suits: () => true },
};

const key = (user, step, press, risky = true) => html`
    <button type="button" class="key ${risky && 'is-risky'}" data-action="askAccount" data-key="${user.id}" data-step="${step}" data-press="${press}"><kbd>${press}</kbd>${t(step)}</button>`;

export const list = new Listing('users', {
    columns: [
        { label: 'user', value: user => user.name, cell: user => user.name },
        { label: 'role', value: role, cell: role, minor: true },
        { label: 'state', value: user => ['active', 'idle', 'away', 'blocked'].indexOf(user.state),
          cell: user => html`<span class="dot is-${user.state}">${t(`state_${user.state}`)}</span>` },
        { label: 'last_activity', value: user => user.seen, cell: user => user.seen ? ago(user.seen) : t('signed_out'), falling: true },
        { label: 'ip', value: user => user.ip || null, cell: address, code: true, spare: true },
        { label: 'xp', value: user => user.points, cell: user => number(user.points), right: true },
        { label: 'solved', value: user => user.solved, cell: user => user.solved, right: true, minor: true },
        { label: 'email_code', value: user => Number(user.emailCode), minor: true, falling: true,
          cell: user => user.emailCode ? html`<span class="is-good">${t('on')}</span>` : '—' },
    ],
    words: user => [user.name, user.email, user.fullName, user.ip],
    filters: {
        state: (user, state) => state === 'online' ? user.online : user.state === state,
        role: (user, wanted) => user.admin === (wanted === 'admin'),
        seen: (user, when) => SEEN[when](user),
        progress: (user, wanted) => (user.solved > 0) === (wanted === 'some'),
    },
    tickable: user => !own(user),
    bulk: chosen => html`<b>${t('chosen', { n: chosen.length })}</b>
        ${Object.entries(TOGETHER).map(([step, { suits }]) => {
            const n = chosen.filter(suits).length;
            return n > 0 && html`<button type="button" class="key ${step !== 'unblock' && 'is-risky'}" id="usersAll-${step}" data-action="askChosen" data-step="${step}">${t(step)} · ${n}</button>`;
        })}
        <button type="button" class="key" id="usersUntick" data-action="untickRows" data-list="users" aria-label="${t('untick')}" title="${t('untick')}">✕</button>`,
    opened: lookUp,
    sort: 'last_activity',
    empty: () => t('no_users'),
    detail: user => {
        const tried = unsolved(event => event.user === user.name);
        return html`
        ${facts([
            [t('email'), user.email], [t('full_name'), user.fullName], [t('role'), role(user)],
            [t('registered'), since.has(user.id) ? stamp(since.get(user.id)) : ''],
            [t('last_activity'), user.seen ? `${stamp(user.seen)} · ${ago(user.seen)}` : t('signed_out')],
            [t('last_address'), address(user)], [t('browser'), user.device],
            [t('xp'), number(user.points)], [t('email_code'), user.emailCode ? t('on') : t('email_code_off')],
        ])}
        <div class="row-keys">${own(user) ? html`<p>${t('own_account')}</p>${key(user, 'reset_xp', 'x')}` : html`
            ${key(user, 'sign_out', 'k', false)}${key(user, user.blocked ? 'unblock' : 'block', 'b', !user.blocked)}
            ${!user.blocked && key(user, user.admin ? 'demote' : 'promote', 'p')}${key(user, 'reset_xp', 'x')}${key(user, 'delete', 'd')}`}
        </div>
        ${facts([
            [`${t('solved_labs')} · ${user.solved}`, tags(user.labs.map(id => labLink(id, 'tag'))), true],
            ...tried.length ? [[t('still_trying'), tags(tried.map(({ challenge_id: id }) => labLink(id, 'tag'))), true]] : [],
        ])}
        <p class="row-links">${t('see_also')}
            ${jump('attempts', user.name, t('latest_attempts'))}${jump('chats', user.name, t('latest_chats'))}${jump('audit', user.name, t('journal'))}</p>`;
    },
});

export const load = () => list.load(fetchUsers);

/** The server only turns a block around, so the outcome is read from its answer. */
async function turnBlock(user) {
    const { is_active: free } = await api(`/admin/users/${user.id}/action`, 'POST', { action: 'ban' });
    showToast(t(free ? 'done_unblock' : 'done_block', user), free === user.blocked ? 'success' : 'error');
}

const turnRole = action => async user => {
    await api(`/admin/users/${user.id}/action`, 'POST', { action });
    showToast(t(`done_${action}`, user));
};

const STEPS = {
    sign_out: async user => {
        await api(`/admin/sessions/${user.id}/kick`, 'POST');
        showToast(t('done_sign_out', user));
    },
    block: turnBlock,
    unblock: turnBlock,
    promote: turnRole('promote'),
    demote: turnRole('demote'),
    reset_xp: async user => {
        await api(`/admin/users/${user.id}/action`, 'POST', { action: 'reset_xp' });
        forgetResults();
        showToast(t('done_reset_xp', user));
    },
    delete: async user => {
        await api(`/admin/users/${user.id}`, 'DELETE');
        forgetResults();
        showToast(t('done_delete', user));
    },
};

function askAccount({ key, step }) {
    const user = list.item(key);
    ask(list.place(user), {
        question: t(`ask_${step}`, user), effect: t(`ask_${step}_effect`, { name: user.name, solved: user.solved }), label: t(step),
        word: !['sign_out', 'unblock'].includes(step) && user.name,
        risky: step !== 'unblock',
        act: () => STEPS[step](user),
        done: load,
    });
}

const NAMED = 8;

function askChosen({ step }) {
    const { name: action, suits } = TOGETHER[step];
    const users = list.chosen().filter(suits);
    const [n, names] = [users.length, users.slice(0, NAMED).map(user => user.name).join(', ')];
    ask(document.getElementById('fleetHeadAsk'), {
        question: t(`ask_all_${step}`, { n }), label: t(step),
        effect: `${names}${n > NAMED ? ` ${t('and_more', { n: n - NAMED })}` : ''}. ${t(`ask_all_${step}_effect`)} ${t('ask_all_note')}`,
        word: step !== 'unblock' && String(n), risky: step !== 'unblock',
        act: async () => {
            const { affected } = await api('/admin/users/bulk-action', 'POST', { user_ids: users.map(user => user.id), action });
            forgetResults();
            showToast(t('done_all', { n: affected }));
        },
        done: () => {
            list.untick();
            load();
        },
    });
}

function signOutEveryone() {
    const others = known.users.filter(user => user.online && !own(user)).length;
    ask(document.getElementById('fleetHeadAsk'), {
        question: t('ask_sign_out_everyone', { n: others }), effect: t('ask_sign_out_everyone_effect'),
        word: t('sign_out_everyone_word'), label: t('sign_out_everyone'),
        act: async () => {
            await api('/admin/sessions/kick-all', 'POST');
            showToast(t('done_sign_out_everyone'));
        },
        done: load,
    });
}

/** Everything that the search and the filters leave, on all pages and in the same order, or only what is ticked. */
function exportUsers({ format }) {
    const found = list.items ? list.found() : [];
    const chosen = found.filter(user => list.ticked.has(String(user.id)));
    saveTable('users', (chosen.length ? chosen : found).map(user => ({
        id: user.id, username: user.name, email: user.email, full_name: user.fullName, role: user.admin ? 'admin' : 'student',
        state: user.state, last_active: user.seen?.toISOString() ?? '', last_ip: user.ip, xp: user.points, solved_labs: user.solved,
        solved_lab_ids: user.labs.join(' '),
    })), format);
}

handleActions({
    askAccount,
    askChosen,
    signOutEveryone,
    exportUsers,
});
