/* Admin: the facts that more than one section shows, brought into one shape. */
import { Refusal, api, moment, shell, t } from './shared.js?v=4';

/** What was loaded last, for the menu, the names in the journal and the completion of commands. */
export const known = { users: [], settings: null };

function remember(facts) {
    Object.assign(known, facts);
    document.dispatchEvent(new CustomEvent('adminKnown'));
}

function solvedCount(solved) {
    try {
        return JSON.parse(solved || '[]').length;
    } catch {
        return 0;
    }
}

/** Only what the browser says about itself. There is no location and no guess in it. */
export function device(agent) {
    if (!agent) return '';
    const browser = [['Edg', 'Edge'], ['OPR', 'Opera'], ['FxiOS', 'Firefox'], ['Firefox', 'Firefox'], ['CriOS', 'Chrome'],
        ['Chrome', 'Chrome'], ['Version', 'Safari']]
        .map(([token, name]) => [name, agent.match(new RegExp(`${token}/(\\d+)`))?.[1]]).find(([, version]) => version);
    const system = ['iPhone', 'iPad', 'Android', 'Windows', 'Ubuntu', 'Linux'].find(name => agent.includes(name))
        ?? (agent.includes('Mac OS X') ? 'macOS' : '');
    return [browser?.join(' ') ?? agent.slice(0, 24), system].filter(Boolean).join(' · ');
}

const DAY = 24 * 60 * 60 * 1000;
const onThisMachine = ip => !ip || ip === '0.0.0.0' || ip === '::1' || ip.startsWith('127.');

export async function fetchUsers() {
    const [users, sessions] = await Promise.all([api('/admin/users'), api('/admin/sessions')]);
    // The server decides who counts as signed in: active in the last 30 minutes, idle after five.
    const online = new Map(sessions.map(({ id, activity }) => [id, activity === 'Idle' ? 'idle' : 'active']));
    const list = users.map(user => ({
        id: user.id, name: user.username, email: user.email ?? '', fullName: user.full_name ?? '',
        admin: user.is_superuser, blocked: !user.is_active, emailCode: user.is_mfa_enabled,
        points: user.points, solved: solvedCount(user.solved_labs),
        seen: moment(user.last_active),  // empty after signing out
        ip: user.last_ip ?? '', device: device(user.user_agent), online: online.has(user.id),
        state: !user.is_active ? 'blocked' : online.get(user.id) ?? 'away',
    }));
    // Accounts that used one address within a day. This machine's own address says nothing about them.
    const recent = list.filter(({ ip, seen }) => seen && Date.now() - seen < DAY && !onThisMachine(ip));
    for (const user of list) user.sharing = recent.includes(user) ? recent.filter(({ ip }) => ip === user.ip).length : 1;
    remember({ users: list });
    return list;
}

export async function fetchSettings() {
    remember({ settings: await api('/admin/settings') });
    return known.settings;
}

/** Several people behind one address is common, three accounts in a day is where it is worth a look. */
const CROWD = 3;

/** What deserves a look right now. An event says what happened, a signal says what is so. */
export function findSignals(users, settings) {
    const crowds = new Map(users.filter(({ sharing }) => sharing >= CROWD).map(({ ip, sharing }) => [ip, sharing]));
    return [
        ...(settings.enforce_2fa ? [] : [{ kind: 'two_factor_optional' }]),
        ...[...crowds].map(([ip, n]) => ({ kind: 'shared_address', ip, n })),
    ];
}

/** Labs that run now. The server names only the challenge, not whose lab it is. */
export async function fetchRunningLabs() {
    const output = await shell('labstats');
    if (output.startsWith('DOCKER_UNAVAILABLE')) throw new Refusal(t('labs_unavailable'));
    return [...output.matchAll(/^- Session: (\w+)\.* \| Challenge: (.*) \| Status: (\w+)$/gm)]
        .map(([, id, challenge, status]) => ({ id, challenge, status }));
}

// ── The audit log ───────────────────────────────────────────────────────────

/** What an entry is about. The wording belongs to the server: an unknown one is shown as it is. */
const SUBJECTS = [
    /^Applied '\w+' to (\S+) \(ID: \d+\)$/, /^User (\S+) \(ID: \d+\) signed out\.$/,
    /^Operative (\S+) \(ID: \d+\) permanently removed\.$/, /^Admin (?:un)?(?:banned|kicked) operative: (\S+)$/,
    /^Archived snapshot (\S+)$/, /^Announcement set: (.+)$/s,
];
// The panel's own button only turns the block around; the shell says which way it went.
const VARIANTS = {
    USER_BAN: detail => detail.startsWith('Applied') ? 'USER_BAN_TOGGLE' : 'USER_BAN',
    SESSION_KICK: detail => detail.startsWith('Admin kicked') ? 'SESSION_KICK_BAN' : 'SESSION_KICK',
    LOCKDOWN: detail => detail.endsWith('ENABLED') ? 'LOCKDOWN_ON' : 'LOCKDOWN_OFF',
};
const SENSITIVE = /^(USER_|SESSION_KICK|MASS_SESSION_KICK|BULK_USER_ACTION|LOCKDOWN|EMERGENCY_RESET)/;

/**
 * The newest 200 entries. That list has the time of day only; the shell gives the full date of the newest 50,
 * so an older entry keeps its time without a date rather than a guessed one.
 */
export async function fetchAudit() {
    const [entries, output] = await Promise.all([api('/admin/audit-logs'), shell('auditlog 50')]);
    if (!known.users.length) await fetchUsers();
    const dates = [...output.matchAll(/^ {2}\[(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)\] uid=/gm)];
    const names = new Map(known.users.map(user => [user.id, user.name]));
    return entries.map(({ time, user_id: by, action, detail }, i) => {
        const text = detail ?? '';
        const date = dates[i]?.[2] === time ? moment(`${dates[i][1]} ${time}`) : null;
        return {
            id: i, action, detail: text, date, time: date ?? moment(`${new Date().toISOString().slice(0, 10)} ${time}`),
            by: names.get(by) ?? `#${by}`, kind: VARIANTS[action]?.(text) ?? action,
            subject: SUBJECTS.map(pattern => text.match(pattern)?.[1]).find(Boolean) ?? '',
            sensitive: SENSITIVE.test(action),
        };
    });
}
