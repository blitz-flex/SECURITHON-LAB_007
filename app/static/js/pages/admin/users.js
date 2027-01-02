/* Admin: accounts, their sessions and what can be done with them. */
import { handleActions } from '../../utils/actions.js';
import { fetchUsers, known } from './data.js?v=1';
import { Listing } from './listing.js?v=2';
import { ask } from './prompt.js?v=1';
import { ago, api, facts, html, number, showToast, stamp, t } from './shared.js?v=4';

export const every = 15;

const own = user => user.name === localStorage.getItem('username');
const role = user => t(user.admin ? 'role_admin' : 'role_student');

const address = user => html`${user.ip || '—'}${user.sharing > 1 && html`<span class="is-warning" title="${t('shared_address_title', { n: user.sharing })}"> ×${user.sharing}</span>`}`;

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
    },
    sort: 'last_activity',
    empty: () => t('no_users'),
    detail: user => html`
        ${facts([
            [t('email'), user.email], [t('full_name'), user.fullName], [t('role'), role(user)],
            [t('last_activity'), user.seen ? `${stamp(user.seen)} · ${ago(user.seen)}` : t('signed_out')],
            [t('last_address'), address(user)], [t('browser'), user.device],
            [t('xp'), number(user.points)], [t('solved'), user.solved], [t('email_code'), user.emailCode ? t('on') : t('email_code_off')],
        ])}
        <div class="row-keys">${own(user) ? html`<p>${t('own_account')}</p>` : html`
            <button type="button" class="key" data-action="askAccount" data-key="${user.id}" data-step="sign_out" data-press="k"><kbd>k</kbd>${t('sign_out')}</button>
            <button type="button" class="key ${!user.blocked && 'is-risky'}" data-action="askAccount" data-key="${user.id}" data-step="${user.blocked ? 'unblock' : 'block'}" data-press="b"><kbd>b</kbd>${t(user.blocked ? 'unblock' : 'block')}</button>`}
            <button type="button" class="key is-risky" data-action="askAccount" data-key="${user.id}" data-step="reset_xp" data-press="x"><kbd>x</kbd>${t('reset_xp')}</button>
            ${!own(user) && html`<button type="button" class="key is-risky" data-action="askAccount" data-key="${user.id}" data-step="delete" data-press="d"><kbd>d</kbd>${t('delete')}</button>`}
        </div>`,
});

export const load = () => list.load(fetchUsers);

/** The server only turns a block around, so the outcome is read from its answer. */
async function turnBlock(user) {
    const { is_active: free } = await api(`/admin/users/${user.id}/action`, 'POST', { action: 'ban' });
    showToast(t(free ? 'done_unblock' : 'done_block', user), free === user.blocked ? 'success' : 'error');
}

const STEPS = {
    sign_out: async user => {
        await api(`/admin/sessions/${user.id}/kick`, 'POST');
        showToast(t('done_sign_out', user));
    },
    block: turnBlock,
    unblock: turnBlock,
    reset_xp: async user => {
        await api(`/admin/users/${user.id}/action`, 'POST', { action: 'reset_xp' });
        showToast(t('done_reset_xp', user));
    },
    delete: async user => {
        await api(`/admin/users/${user.id}`, 'DELETE');
        showToast(t('done_delete', user));
    },
};

function askAccount({ key, step }) {
    const user = list.item(key);
    ask(list.place(user), {
        question: t(`ask_${step}`, user), effect: t(`ask_${step}_effect`, { name: user.name, solved: user.solved }), label: t(step),
        word: ['block', 'reset_xp', 'delete'].includes(step) && user.name,
        risky: step !== 'unblock',
        act: () => STEPS[step](user),
        done: load,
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

/** Everything that the search and the filters leave, on all pages and in the same order. */
function exportUsers({ format }) {
    const rows = (list.items ? list.found() : []).map(user => ({
        id: user.id, username: user.name, email: user.email, full_name: user.fullName, role: user.admin ? 'admin' : 'student',
        state: user.state, last_active: user.seen?.toISOString() ?? '', last_ip: user.ip, xp: user.points, solved_labs: user.solved,
    }));
    if (!rows.length) return showToast(t('nothing_to_export'), 'error');
    // A spreadsheet would run a cell that starts like a formula.
    const cell = value => `"${String(value).replace(/^[=+\-@\t\r]/, "'$&").replaceAll('"', '""')}"`;
    const text = format === 'json' ? JSON.stringify(rows, null, 2)
        : `\ufeff${[Object.keys(rows[0]), ...rows.map(Object.values)].map(row => row.map(cell).join(',')).join('\r\n')}`;
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([text], { type: format === 'json' ? 'application/json' : 'text/csv' }));
    link.download = `users-${new Date().toLocaleDateString('sv')}.${format}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    showToast(t('exported', { n: rows.length }));
}

handleActions({
    askAccount,
    signOutEveryone,
    exportUsers,
});
