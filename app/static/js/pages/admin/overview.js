/* Admin: the first section, made to be read at a glance. */
import { fetchAudit, fetchRunningLabs, fetchSettings, fetchUsers, findSignals } from './data.js?v=1';
import { describe } from './journal.js?v=2';
import { ago, figure, fill, html, nothing, number, paint, roomFor, stamp, t } from './shared.js?v=4';
import { challengeName, drawLoad, runningLabs } from './system.js?v=11';

export const every = 15;

export function load() {
    const users = fetchUsers();
    return Promise.all([
        fill(['figureUsers', 'figureSessions', 'overviewOnline'], () => users, drawUsers),
        fill(['figureLabs', 'overviewLabs'], fetchRunningLabs, drawLabs),
        fill(['figureEvents', 'overviewEvents'], () => Promise.all([users, fetchSettings(), fetchAudit()]), drawEvents),
    ]);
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
            <td><button type="button" class="link" data-action="findUsers" data-text="${user.name}">${user.name}</button></td>
            <td class="code ${user.sharing > 1 && 'is-warning'}">${user.ip || '—'}</td><td>${user.seen ? ago(user.seen) : '—'}</td>
            <td class="minor">${user.device || '—'}</td><td class="right spare">${user.solved}</td><td class="right">${number(user.points)}</td></tr>`)}</tbody></table>`
        : nothing(t('nobody_online')));
}

function drawLabs(labs) {
    const names = labs.map(({ challenge }) => challengeName(challenge));
    const kinds = [...new Set(names)].map(name => [names.filter(other => other === name).length, name]);
    paint('figureLabs', figure(labs.length, kinds.length ? kinds.slice(0, 3) : [['', t('no_running_labs')]]));
    paint('overviewLabs', runningLabs(labs));
}

function drawEvents([users, settings, entries]) {
    const signals = findSignals(users, settings);
    const actions = entries.filter(({ sensitive, date }) => sensitive && date);
    const today = actions.filter(({ date }) => date.toDateString() === new Date().toDateString()).length;
    const count = signals.length + today;
    document.getElementById('paneEvents').classList.toggle('is-warning', count > 0);
    paint('figureEvents', figure(count, [[signals.length, t('count_signals')], [today, t('count_today')]]));

    const where = {
        two_factor_optional: () => html`<a href="/admin/settings" data-section="settings">${t('settings')}</a>`,
        shared_address: ({ ip }) => html`<button type="button" class="link code" data-action="findUsers" data-text="${ip}">${ip}</button>`,
    };
    paint('overviewEvents', count + actions.length ? html`<ul class="log">
        ${signals.map(signal => html`<li class="is-warning"><time>${t('now')}</time><i>!</i><span>${t(`signal_${signal.kind}`, signal)}</span><b>${where[signal.kind](signal)}</b></li>`)}
        ${actions.slice(0, 12).map(entry => html`<li title="${entry.by}: ${entry.detail}"><time>${stamp(entry.date)}</time><i></i><span>${describe(entry)}</span><b>${entry.subject}</b></li>`)}
        </ul>` : nothing(t('no_events')));
}

document.addEventListener('systemStats', ({ detail }) => drawLoad('overviewLoad', detail));
