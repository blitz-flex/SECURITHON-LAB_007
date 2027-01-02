/* Admin: the machine, the database and the labs that run on it. Every figure is measured or counted. */
import { handleActions } from '../../utils/actions.js';
import { fetchAudit, fetchRunningLabs, isStale, lastCopy } from './data.js?v=2';
import { ago, api, attempt, clock, facts, failure, fill, html, nothing, number, paint, reason, shell, showToast, stamp, t, waiting } from './shared.js?v=5';

export const every = 30;

const CHALLENGES = { sqli_basic: 'SQL Injection', cmdi_basic: 'Command Injection' };  // those with a real lab behind them
export const challengeName = id => CHALLENGES[id] ?? id;

const runningLabs = labs => labs.length
    ? html`<ul class="lines">${labs.map(({ id, challenge, status }) =>
        html`<li><span class="code">${id}</span><b>${challengeName(challenge)}</b><i class="dot is-active">${status}</i></li>`)}</ul>`
    : nothing(t('no_running_labs'));

// ── The load of the machine: base.html measures it every five seconds ───────

const level = percent => percent >= 90 ? 'is-critical' : percent >= 80 ? 'is-warning' : '';

const meter = (label, percent) => html`
    <div class="meter ${level(percent)}"><span>${label}</span><u style="--value:${Math.round(percent)}%"></u><b>${Math.round(percent)}%</b></div>`;

export const isStrained = stats => [stats.cpu, stats.memory, stats.disk].some(percent => percent >= 80) || stats.active_sandbox_alert;

const unmeasured = status => failure({ message: reason(status) }, false);

export function drawLoad(id, { stats, status }) {
    paint(id, stats ? html`${meter(t('processor'), stats.cpu)}${meter(t('memory'), stats.memory)}${meter(t('disk'), stats.disk)}` : unmeasured(status));
}

const SAMPLES = 60;  // five minutes
const samples = [];

const size = (bytes, unit = bytes >= 2 ** 30 ? 30 : 20) => `${(bytes / 2 ** unit).toFixed(1)}\u00a0${unit === 30 ? 'GiB' : 'MiB'}`;

/** One column for each measurement, from the left edge once there are enough of them. */
function graph(key) {
    const latest = samples.at(-1)[key];
    return html`<p class="graph-value ${level(latest)}"><b>${Math.round(latest)}%</b><span>${t('highest', { n: Math.round(Math.max(...samples.map(sample => sample[key]))) })}</span></p>
        <div class="graph-bars" role="img" aria-label="${t('graph_label', { n: samples.length, latest: Math.round(latest) })}">
        ${samples.map(sample => html`<i class="${level(sample[key])}" style="--value:${Math.max(1, Math.round(sample[key]))}%" title="${clock(sample.at)} · ${Math.round(sample[key])}%"></i>`)}</div>`;
}

for (const id of ['overviewLoad', 'systemProcessor', 'systemMemory', 'systemDisk']) paint(id, waiting());

document.addEventListener('systemStats', ({ detail: { stats, status } }) => {
    if (!stats) {  // what was measured before stays
        if (!samples.length) for (const id of ['systemProcessor', 'systemMemory', 'systemDisk']) paint(id, unmeasured(status));
        return;
    }
    const at = new Date(stats.timestamp * 1000);
    const before = samples.at(-1);
    samples.push({ at, cpu: stats.cpu, memory: stats.memory, received: stats.network.bytes_recv, sent: stats.network.bytes_sent });
    if (samples.length > SAMPLES) samples.shift();
    paint('systemProcessor', graph('cpu'));
    paint('systemMemory', graph('memory'));

    const speed = key => {
        const seconds = before && (at - before.at) / 1000;
        return seconds ? `${number(Math.max(0, Math.round((samples.at(-1)[key] - before[key]) / 1024 / seconds)))}\u00a0KiB/s` : '—';
    };
    paint('systemDisk', html`${meter(t('disk'), stats.disk)}${facts([
        [t('network_in'), speed('received')], [t('network_out'), speed('sent')],
        [t('received_since_start'), size(stats.network.bytes_recv)], [t('sent_since_start'), size(stats.network.bytes_sent)],
    ])}`);
    paint('systemLabsLimit', t('labs_limit', { limit: stats.active_sandbox_warning_threshold }));
});

// ── What the server says about itself ───────────────────────────────────────

const readFacts = output => Object.fromEntries([...output.matchAll(/^ {2}([\w .]+?): *(.+)$/gm)].map(([, name, value]) => [name, value.trim()]));

const uptime = text => text?.replace(/(\d+)h (\d+)m \d+s/, (_, hours, minutes) =>
    t(hours < 48 ? 'uptime_hours' : 'uptime_days', { days: Math.floor(hours / 24), hours: hours < 48 ? hours : hours % 24, minutes }));

export function load() {
    return Promise.all([
        fill(['systemServer'], () => shell('sysinfo'), output => {
            const server = readFacts(output);
            const cores = server['CPU Cores']?.match(/\d+/)?.[0];
            paint('systemServer', facts([
                [t('operating_system'), server.OS], [t('uptime'), uptime(server.Uptime)], [t('processor'), cores && t('cores', { n: cores })],
                [t('memory'), server['RAM Total'] && size(parseInt(server['RAM Total'], 10) * 2 ** 20)],
                [t('disk'), server.Disk?.replace(/ GB used| total/g, '')],
                ['Python', server.Python], ['FastAPI', server.FastAPI],
            ]));
        }),
        fill(['systemDatabase'], () => shell('dbstats'), output => {
            const base = readFacts(output);
            const kilobytes = parseFloat(base['File Size']);
            paint('systemDatabase', facts([
                [t('file_size'), kilobytes ? size(kilobytes * 1024) : ''],  // only a file database has one
                ...[['users', 'users'], ['challenge_attempts', 'attempts'], ['ai_mentor_quotas', 'mentor_chats'], ['audit_logs', 'journal_entries']]
                    .map(([table, label]) => [t(label), number(parseInt(base[table], 10) || 0)]),
            ]));
        }),
        fill(['systemLabs'], fetchRunningLabs, labs => paint('systemLabs', runningLabs(labs))),
        fill(['systemCopies'], fetchAudit, entries => {
            const copies = entries.filter(({ action }) => action === 'DB_BACKUP').slice(0, 8);
            const last = lastCopy(entries);
            paint('systemCopyAge', last && html`<span class="${isStale(last) && 'is-warning'}">${t('last_copy', { when: ago(last) })}</span>`);
            paint('systemCopies', copies.length ? html`<ul class="lines">${copies.map(copy =>
                html`<li><time>${copy.date ? stamp(copy.date) : clock(copy.time)}</time><b class="code">${copy.subject}</b><span>${copy.by}</span></li>`)}</ul>`
                : nothing(t('no_copies'), t('no_copies_note')));
        }),
    ]);
}

handleActions({
    checkDatabase: () => attempt('check', async () => {
        const { message } = await api('/admin/db-check', 'POST');
        showToast(t('done_check', { n: message.match(/(\d+) records/)?.[1] ?? '?' }));
    }),
    copyDatabase: () => attempt('copy', async () => {
        const { filename, message } = await api('/admin/system/backup', 'POST');
        const cloud = message.includes('Uploaded to Cloud') ? 'copy_in_cloud' : message.includes('sync pending') ? 'copy_cloud_failed' : 'copy_on_server';
        showToast(`${t('done_copy', { name: filename })} ${t(cloud)}`, cloud === 'copy_cloud_failed' ? 'error' : 'success');
        await load();
    }),
});
