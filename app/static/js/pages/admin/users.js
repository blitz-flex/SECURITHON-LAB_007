/* Admin: accounts, their sessions and what can be done with them. */
import { handleActions } from '../../utils/actions.js';
import { attemptsTable, fetchAttempts, ofStudent, solvedIn } from './attempts.js?v=2';
import { fetchResults, fetchUsers, forgetResults, known, labLink } from './data.js?v=4';
import { Listing } from './listing.js?v=4';
import { ask } from './prompt.js?v=3';
import { Refusal, ago, api, facts, html, jump, moment, number, saveTable, showToast, stamp, t, tags } from './shared.js?v=6';

export const every = 15;

const own = user => user.name === localStorage.getItem('username');
const role = user => t(user.admin ? 'role_admin' : 'role_student');

const address = user => html`${user.ip || '—'}${user.sharing > 1 && html`<span class="is-warning" title="${t('shared_address_title', { n: user.sharing })}"> ×${user.sharing}</span>`}`;

const DAY = 24 * 60 * 60 * 1000;
const unseen = days => ({ seen }) => seen && Date.now() - seen > days * DAY;
const SEEN = { day: ({ seen }) => seen && Date.now() - seen <= DAY, week: unseen(7), month: unseen(30), out: ({ seen }) => !seen };

/** What the list of accounts leaves out is asked for once a row is opened. */
const more = new Map();

async function lookUp({ id }) {
    const attempts = fetchAttempts(ofStudent(id), list);
    try {
        const [account] = await Promise.all([api(`/admin/users/${id}`), fetchResults()]);  // these know the titles of the labs
        more.set(id, { ...account, since: moment(account.registered_at) });
    } catch (error) {
        if (!(error instanceof Refusal)) throw error;
    }
    list.refresh();
    await attempts;
}

function limit({ limit: n, own_limit: own, used }, plan) {
    return `${n ? t('limit_of', { n }) : t('limit_off')} · ${t(own !== null ? 'limit_own' : plan === 'pro' ? 'plan_pro' : 'limit_common')}. ${t('limit_used', { n: used })}`;
}

/** What can be done with several accounts at once, for which of them, and how the server calls it. */
const TOGETHER = {
    block: { name: 'deactivate', suits: user => !user.blocked },
    unblock: { name: 'activate', suits: user => user.blocked },
    grant_pro: { name: 'grant_pro', suits: user => user.plan === 'free' },
    revoke_pro: { name: 'revoke_pro', suits: user => user.plan === 'pro' },
    reset_xp: { name: 'reset_xp', suits: () => true },
};
const SAFE = ['unblock', 'grant_pro'];  // these only give something: no name has to be typed for them
const reachable = user => !user.blocked;  // whoever is blocked could not read a message

const messageKey = user => html`<button type="button" class="key" data-action="askMessage" data-key="${user.id}" data-press="m"><kbd>m</kbd>${t('message')}</button>`;
const limitKey = user => html`<button type="button" class="key" data-action="askLimit" data-key="${user.id}" data-press="l"><kbd>l</kbd>${t('mentor_limit')}</button>`;
const key = (user, step, press, risky = true) => html`
    <button type="button" class="key ${risky && 'is-risky'}" data-action="askAccount" data-key="${user.id}" data-step="${step}" data-press="${press}"><kbd>${press}</kbd>${t(step)}</button>`;

/** Everything is open to administrators, whatever their plan. */
const planKey = user => user.plan !== 'admin' && key(user, user.plan === 'pro' ? 'revoke_pro' : 'grant_pro', 'g', false);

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
        plan: (user, wanted) => user.plan === wanted,
        progress: (user, wanted) => (user.solved > 0) === (wanted === 'some'),
    },
    tickable: user => !own(user),
    bulk: chosen => html`<b>${t('chosen', { n: chosen.length })}</b>
        ${chosen.some(reachable) && html`<button type="button" class="key" id="usersAll-message" data-action="askMessage">${t('message')} · ${chosen.filter(reachable).length}</button>`}
        <button type="button" class="key" id="usersAll-limit" data-action="askLimit">${t('mentor_limit')} · ${chosen.length}</button>
        ${Object.entries(TOGETHER).map(([step, { suits }]) => {
            const n = chosen.filter(suits).length;
            return n > 0 && html`<button type="button" class="key ${!SAFE.includes(step) && 'is-risky'}" id="usersAll-${step}" data-action="askChosen" data-step="${step}">${t(step)} · ${n}</button>`;
        })}
        <button type="button" class="key" id="usersUntick" data-action="untickRows" data-list="users" aria-label="${t('untick')}" title="${t('untick')}">✕</button>`,
    opened: lookUp,
    sort: 'last_activity',
    empty: () => t('no_users'),
    detail: user => {
        const { since, mentor, failed_sign_ins: refused } = more.get(user.id) ?? {};
        const recorded = solvedIn(ofStudent(user.id));
        const others = recorded.length ? user.labs.filter(id => !recorded.includes(id)) : [];
        return html`
        ${facts([
            [t('email'), user.email], [t('full_name'), user.fullName], [t('role'), role(user)], [t('plan'), t(`plan_${user.plan}`)],
            [t('registered'), since && stamp(since)],
            [t('last_activity'), user.seen ? `${stamp(user.seen)} · ${ago(user.seen)}` : t('signed_out')],
            [t('last_address'), address(user)], [t('browser'), user.device],
            [t('xp'), number(user.points)], [t('email_code'), user.emailCode ? t('on') : t('email_code_off')],
            [t('mentor'), mentor && limit(mentor, user.plan)], [t('failed_sign_ins'), refused ? html`${jump('failures', user.name, String(refused))} · ${t('last_month')}` : refused],
        ])}
        <div class="row-keys">${own(user) ? html`<p>${t('own_account')}</p>${limitKey(user)}${key(user, 'reset_xp', 'x')}` : html`
            ${reachable(user) && messageKey(user)}${limitKey(user)}${planKey(user)}${key(user, 'sign_out', 'k', false)}${key(user, user.blocked ? 'unblock' : 'block', 'b', !user.blocked)}
            ${!user.blocked && key(user, user.admin ? 'demote' : 'promote', 'p')}${key(user, 'reset_xp', 'x')}${key(user, 'delete', 'd')}`}
        </div>
        ${attemptsTable(ofStudent(user.id))}
        ${others.length > 0 && facts([[t('solved_unrecorded'), tags(others.map(id => labLink(id, 'tag'))), true]])}
        <p class="row-links">${t('see_also')}
            ${jump('attempts', user.name, t('latest_attempts'))}${jump('chats', user.name, t('latest_chats'))}${jump('audit', user.name, t('journal'))}</p>`;
    },
});

export const load = () => list.load(fetchUsers);

/** After a change: the list, and what the open row had looked up before it. */
async function reload() {
    await load();
    const shown = list.open && list.item(list.open);
    if (shown) await lookUp(shown);
}

/** The server only turns a block around, so the outcome is read from its answer. */
async function turnBlock(user) {
    const { is_active: free } = await api(`/admin/users/${user.id}/action`, 'POST', { action: 'ban' });
    showToast(t(free ? 'done_unblock' : 'done_block', user), free === user.blocked ? 'success' : 'error');
}

const turn = action => async user => {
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
    promote: turn('promote'),
    demote: turn('demote'),
    grant_pro: turn('grant_pro'),
    revoke_pro: turn('revoke_pro'),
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
        word: !['sign_out', 'revoke_pro', ...SAFE].includes(step) && user.name,
        risky: !SAFE.includes(step),
        act: () => STEPS[step](user),
        done: reload,
    });
}

const NAMED = 8;
const headline = () => document.getElementById('fleetHeadAsk');
const listed = users => `${users.slice(0, NAMED).map(user => user.name).join(', ')}${users.length > NAMED ? ` ${t('and_more', { n: users.length - NAMED })}` : ''}.`;

/** The account of an opened row or, without a key, all that are ticked; and where to ask about them. */
function meant(key) {
    const user = key && list.item(key);
    return user ? { users: [user], host: list.place(user) } : { users: list.chosen(), host: headline() };
}

/** A conversation in "Help & Support" that the administrator begins. */
function askMessage({ key }) {
    const { users: all, host } = meant(key);
    const users = all.filter(reachable);
    ask(host, {
        question: users.length === 1 ? t('ask_message', users[0]) : t('ask_message_all', { n: users.length }),
        effect: [users.length > 1 && listed(users), t('ask_message_effect'), all.length > users.length && t('ask_message_left', { n: all.length - users.length })]
            .filter(Boolean).join(' '),
        label: t('send'), risky: false,
        fields: html`
            <label class="is-wide"><span>${t('message_subject')}</span><input type="text" name="subject" maxlength="120" required></label>
            <label class="is-wide"><span>${t('message_body')}</span><textarea name="body" rows="5" maxlength="4000" required></textarea></label>`,
        act: async answers => {
            const [subject, body] = ['subject', 'body'].map(name => answers.get(name).trim());
            if (!subject || !body) throw new Refusal(t('message_empty'));
            const { sent } = await api('/admin/messages', 'POST', { user_ids: users.map(user => user.id), subject, body });
            showToast(t('done_message', { n: sent }));
        },
        done: () => { if (!key) list.untick(); },
    });
}

function askLimit({ key }) {
    const { users, host } = meant(key);
    const own = key && more.get(users[0].id)?.mentor.own_limit;
    ask(host, {
        question: key ? t('ask_limit', users[0]) : t('ask_limit_all', { n: users.length }),
        effect: `${key ? '' : `${listed(users)} `}${t('ask_limit_effect', { n: known.settings?.mentor_weekly_limit ?? '—' })}`,
        label: t('save'), risky: false,
        fields: html`<label><span>${t('limit_field')}</span>
            <input type="number" name="limit" value="${own ?? ''}" placeholder="${known.settings?.mentor_weekly_limit ?? ''}" min="0" max="1000" step="1" inputmode="numeric"></label>`,
        act: async answers => {
            const limit = answers.get('limit') === '' ? null : Number(answers.get('limit'));
            const { affected } = await api('/admin/mentor-limit', 'PUT', { user_ids: users.map(user => user.id), limit });
            showToast(t('done_limit', { n: affected }));
        },
        done: () => {
            if (!key) list.untick();
            if (list.open) lookUp(list.item(list.open));
        },
    });
}

function askChosen({ step }) {
    const { name: action, suits } = TOGETHER[step];
    const users = list.chosen().filter(suits);
    const n = users.length;
    ask(headline(), {
        question: t(`ask_all_${step}`, { n }), label: t(step),
        effect: `${listed(users)} ${t(`ask_all_${step}_effect`)} ${t('ask_all_note')}`,
        word: !SAFE.includes(step) && String(n), risky: !SAFE.includes(step),
        act: async () => {
            const { affected } = await api('/admin/users/bulk-action', 'POST', { user_ids: users.map(user => user.id), action });
            forgetResults();
            showToast(t('done_all', { n: affected }));
        },
        done: () => {
            list.untick();
            reload();
        },
    });
}

function signOutEveryone() {
    const others = known.users.filter(user => user.online && !own(user)).length;
    ask(headline(), {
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
        id: user.id, username: user.name, email: user.email, full_name: user.fullName, role: user.admin ? 'admin' : 'student', plan: user.plan,
        state: user.state, last_active: user.seen?.toISOString() ?? '', last_ip: user.ip, xp: user.points, solved_labs: user.solved,
        solved_lab_ids: user.labs.join(' '),
    })), format);
}

handleActions({
    askAccount,
    askMessage,
    askLimit,
    askChosen,
    signOutEveryone,
    exportUsers,
});
