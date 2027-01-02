/* Admin: the first section, made to be read at a glance. */
import {
    fetchAudit, fetchCopies, fetchFailures, fetchOwnFactor, fetchResults, fetchRunningLabs, fetchSettings, fetchUsers, fetchWaiting, findCrowds,
    findTasks, known, person,
} from './data.js?v=3';
import { describe } from './journal.js?v=4';
import { ago, figure, fill, html, jump, nothing, number, paint, roomFor, stamp, t } from './shared.js?v=6';
import { challengeName, drawLoad } from './system.js?v=13';

export const every = 15;

export function load() {
    const [users, entries] = [fetchUsers(), fetchAudit()];
    return Promise.all([
        fill(['figureUsers', 'figureSessions', 'overviewOnline'], () => users, drawUsers),
        fill(['figureLabs'], fetchRunningLabs, drawLabs),
        fill(['figureEvents', 'overviewEvents'], () => Promise.all([users, entries, fetchFailures()]), drawEvents),
        fill(['overviewTasks'], async () => {
            const settings = await fetchSettings();
            const [waiting, factor, copies, results] = await Promise.all([
                settings.maintenance_mode ? 0 : fetchWaiting(),  // the requests are closed too while the site is
                known.factor ?? fetchOwnFactor(), fetchCopies(), fetchResults()]);
            return findTasks({ settings, waiting, factor, copies, results });
        }, drawTasks),
    ]);
}

/** Where each task is settled. */
const WAYS = {
    closed: label => html`<a class="key" href="/admin/settings" data-section="settings">${label}</a>`,
    support: label => html`<a class="key" href="/settings/support?inbox=1">${label}</a>`,
    copy_old: label => html`<button type="button" class="key" data-action="copyDatabase">${label}</button>`,
    copy_missing: label => html`<button type="button" class="key" data-action="copyDatabase">${label}</button>`,
    own_factor: label => html`<a class="key" href="/settings/security">${label}</a>`,
    two_factor_optional: label => html`<a class="key" href="/admin/settings" data-section="settings">${label}</a>`,
    unsolved: label => jump('hard', '', label, 'key', 'level=NONE'),
};

function drawTasks(tasks) {
    paint('overviewTasksCount', tasks.length > 0 && String(tasks.length));
    paint('overviewTasks', tasks.length ? html`<ul class="tasks">${tasks.map(task => html`<li>
        <p><b class="dot is-idle">${t(`task_${task.kind}`, task)}</b><small>${t(`task_${task.kind}_note`, task)}</small></p>${WAYS[task.kind](t(`task_${task.kind}_do`))}</li>`)}</ul>`
        : nothing(t('no_tasks')));
}

function drawUsers(users) {
    const count = test => number(users.filter(test).length);
    const online = users.filter(user => user.online).sort((a, b) => b.seen - a.seen);
    paint('figureUsers', figure(users.length, [
        [count(user => user.admin), t('count_admins')], [count(user => user.blocked), t('count_blocked')],
        [count(user => user.seen && Date.now() - user.seen < 24 * 60 * 60 * 1000), t('count_day')],
    ]));
    paint('figureSessions', figure(online.length, [
        [count(user => user.online && user.state !== 'idle'), t('count_active')], [count(user => user.state === 'idle'), t('count_idle')],
        ['', t('last_half_hour')],
    ]));
    const shown = online.slice(0, roomFor(document.getElementById('overviewOnline'), 6));
    paint('overviewOnlineCount', online.length ? `· 1–${shown.length} / ${online.length}` : '');
    paint('overviewOnline', shown.length ? html`<table><thead><tr>
        <th scope="col">${t('user')}</th><th scope="col">IP</th><th scope="col">${t('last_activity')}</th>
        <th scope="col" class="minor">${t('browser')}</th><th scope="col" class="right spare">${t('solved')}</th><th scope="col" class="right">XP</th>
        </tr></thead><tbody>${shown.map(user => html`<tr>
            <td>${jump('users', user.name)}</td>
            <td class="code ${user.sharing > 1 && 'is-warning'}">${user.ip || '—'}</td><td>${user.seen ? ago(user.seen) : '—'}</td>
            <td class="minor">${user.device || '—'}</td><td class="right spare">${user.solved}</td><td class="right">${number(user.points)}</td></tr>`)}</tbody></table>`
        : nothing(t('nobody_online')));
}

function drawLabs(labs) {
    const names = labs.map(({ challenge }) => challengeName(challenge));
    const kinds = [...new Set(names)].map(name => [names.filter(other => other === name).length, name]);
    paint('figureLabs', figure(labs.length, kinds.length ? kinds.slice(0, 3) : [['', t('no_running_labs')]]));
}

function drawEvents([users, entries, { guessing }]) {
    const crowds = findCrowds(users);
    const actions = entries.filter(({ sensitive, date }) => sensitive && date);
    const today = actions.filter(({ date }) => date.toDateString() === new Date().toDateString()).length;
    const total = guessing.length + crowds.length + today;
    document.getElementById('paneEvents').classList.toggle('is-warning', total > 0);
    paint('figureEvents', figure(total, [[guessing.length, t('count_guessing')], [crowds.length, t('count_shared')], [today, t('count_today')]]));
    paint('overviewEvents', guessing.length + crowds.length + actions.length ? html`<ul class="log">
        ${guessing.map(({ address, user, count, last }) => html`<li class="is-warning"><time>${stamp(last)}</time><i>!</i><span>${t(address ? 'guessing_address' : 'guessing_account', { n: count })}</span><b>${jump('failures', address ?? user, address ?? user, `link ${address ? 'code' : ''}`, 'period=1')}</b></li>`)}
        ${crowds.map(crowd => html`<li class="is-warning"><time>${t('now')}</time><i>!</i><span>${t('shared_address', crowd)}</span><b>${jump('users', crowd.ip, crowd.ip, 'link code', 'seen=day')}</b></li>`)}
        ${actions.slice(0, 12).map(entry => html`<li title="${entry.by}: ${entry.detail}"><time>${stamp(entry.date)}</time><i></i><span>${describe(entry)}</span><b>${person(entry.subject)}</b></li>`)}
        </ul>` : nothing(t('no_events')));
}

document.addEventListener('systemStats', ({ detail }) => drawLoad('overviewLoad', detail));
