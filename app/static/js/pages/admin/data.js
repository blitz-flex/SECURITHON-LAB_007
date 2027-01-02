/* Admin: the facts that more than one section shows, brought into one shape. */
import { Refusal, api, html, jump, moment, shell, t } from './shared.js?v=6';

/** What was loaded last, for the menu and the names in other sections. */
export const known = { users: [], settings: null, results: null, factor: null };

function remember(facts) {
    Object.assign(known, facts);
    document.dispatchEvent(new CustomEvent('adminKnown'));
}

function solvedLabs(solved) {
    try {
        return JSON.parse(solved || '[]');
    } catch {
        return [];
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
        admin: user.is_superuser, plan: user.is_superuser ? 'admin' : user.is_pro ? 'pro' : 'free', blocked: !user.is_active, emailCode: user.is_mfa_enabled,
        points: user.points, labs: solvedLabs(user.solved_labs),
        seen: moment(user.last_active),  // empty after signing out
        ip: user.last_ip ?? '', device: device(user.user_agent), online: online.has(user.id),
        state: !user.is_active ? 'blocked' : online.get(user.id) ?? 'away',
    }));
    // Accounts that used one address within a day. This machine's own address says nothing about them.
    const recent = list.filter(({ ip, seen }) => seen && Date.now() - seen < DAY && !onThisMachine(ip));
    for (const user of list) {
        user.solved = user.labs.length;
        user.sharing = recent.includes(user) ? recent.filter(({ ip }) => ip === user.ip).length : 1;
    }
    remember({ users: list });
    return list;
}

const plain = (name, look) => look === 'tag' ? html`<span class="tag">${name}</span>` : name;

/** A name that leads to the account, unless the account is gone. */
export const person = (name, look = 'link') => known.users.some(user => user.name === name) ? jump('users', name, name, look) : plain(name, look);

export async function fetchSettings() {
    remember({ settings: await api('/admin/settings') });
    return known.settings;
}

/** How this administrator's own account is protected: the second factor, or nothing. */
export async function fetchOwnFactor() {
    remember({ factor: (await api('/users/me/security')).method ?? '' });
    return known.factor;
}

/** Requests for help that nobody has answered yet. */
export const fetchWaiting = async () => (await api('/support/pending-count')).count;

// ── How the labs go ─────────────────────────────────────────────────────────

const MINUTE = 60 * 1000;
const titles = new Map();
let results = null;

/** The catalog holds the English title; the Georgian page knows its translation by the lab's id. */
export const labTitle = id => window.labTranslations?.[id]?.title ?? titles.get(id) ?? id;

export const nameLabs = labs => labs.forEach(({ id, title }) => titles.set(id, title));

/** A title that leads to the lab in the catalog, unless the lab is gone. */
export const labLink = (id, look = 'link') => titles.has(id) ? jump('labs', id, labTitle(id), look) : plain(labTitle(id), look);

export const forgetResults = () => { results = null; };

/** All answers, counted for each lab, and the newest 50 of them. The server reads every answer for it, so it is asked once a minute. */
export async function fetchResults() {
    if (!results || Date.now() - results.at > MINUTE) results = { at: Date.now(), answer: api('/admin/intelligence') };
    try {
        const answer = await results.answer;
        // The server calls the labs archived that students cannot open now, and it has no title for them.
        nameLabs(answer.friction.filter(({ category }) => category !== 'Archived').map(({ challenge_id: id, title }) => ({ id, title })));
        remember({ results: answer });
        return answer;
    } catch (error) {
        forgetResults();
        throw error;
    }
}

/** Several people behind one address is common, three accounts in a day is where it is worth a look. */
const CROWD = 3;

export const findCrowds = users =>
    [...new Map(users.filter(({ sharing }) => sharing >= CROWD).map(({ ip, sharing }) => [ip, sharing]))].map(([ip, n]) => ({ ip, n }));

const STALE = 7;  // days
const TRIES = 5;

/** The copies of the database on the server, the newest first. Only an SQLite database is copied here. */
export async function fetchCopies() {
    const { supported, copies } = await api('/admin/system/backups');
    return { supported, copies: copies.map(copy => ({ ...copy, date: moment(copy.created_at) })) };
}

export const isStale = copy => !copy || Date.now() - copy > STALE * DAY;

/** What waits for an administrator, the most pressing first. */
export function findTasks({ settings, waiting, factor, copies: { supported, copies: [last] }, results: { friction } }) {
    const copy = last?.date;
    const hopeless = friction.filter(({ attempts, solves }) => attempts >= TRIES && !solves).length;
    return [
        settings.maintenance_mode && { kind: 'closed' },
        waiting && { kind: 'support', n: waiting },
        supported && isStale(copy) && (copy ? { kind: 'copy_old', n: Math.floor((Date.now() - copy) / DAY) } : { kind: 'copy_missing' }),
        // The server lets only a protected administrator ask the others for a second factor.
        !factor ? { kind: 'own_factor' } : !settings.enforce_2fa && { kind: 'two_factor_optional' },
        hopeless && { kind: 'unsolved', n: hopeless, tries: TRIES },
    ].filter(Boolean);
}

/** Labs that run now. The server names only the challenge, not whose lab it is. */
export async function fetchRunningLabs() {
    const output = await shell('labstats');
    if (output.startsWith('DOCKER_UNAVAILABLE')) throw new Refusal(t('labs_unavailable'));
    return [...output.matchAll(/^- Session: (\w+)\.* \| Challenge: (.*) \| Status: (\w+)$/gm)]
        .map(([, id, challenge, status]) => ({ id, challenge, status }));
}

/** Sign-ins that the server refused, the newest first, and what looks like guessing among those of the last day. */
export async function fetchFailures() {
    const { guessing, entries, ...rest } = await api('/admin/failed-sign-ins');
    return {
        ...rest, guessing: guessing.map(found => ({ ...found, last: moment(found.last) })),
        entries: entries.map(entry => ({ ...entry, date: moment(entry.time), device: device(entry.user_agent) })),
    };
}

// ── The audit log ───────────────────────────────────────────────────────────

/** What an entry is about. The wording belongs to the server: an unknown one is shown as it is. */
const SUBJECTS = [
    /^Applied '\w+' to (\S+) \(ID: \d+\)$/, /^User (\S+) \(ID: \d+\) signed out\.$/,
    /^Operative (\S+) \(ID: \d+\) permanently removed\.$/, /^Admin (?:un)?(?:banned|kicked) operative: (\S+)$/,
    /^(?:Archived|Downloaded|Deleted) snapshot (\S+)$/, /^Restored snapshot ([\w.]+);/, /^Announcement set: (.+)$/s,
    /^(?:Message '.*' to|Mentor limit \w+ for) (\S+) \(ID: \d+\)$/s, /^(?:Message '.*' to|Mentor limit \w+ for) \d+ operatives: (.+)$/s,
];
// The panel's own button only turns the block around; the shell says which way it went.
const VARIANTS = {
    USER_BAN: detail => detail.startsWith('Applied') ? 'USER_BAN_TOGGLE' : 'USER_BAN',
    SESSION_KICK: detail => detail.startsWith('Admin kicked') ? 'SESSION_KICK_BAN' : 'SESSION_KICK',
    LOCKDOWN: detail => detail.endsWith('ENABLED') ? 'LOCKDOWN_ON' : 'LOCKDOWN_OFF',
};
/** The name of a copy says when it was made. */
function madeAt(name) {
    const [, year, month, date, hour, minute, second] = name.match(/(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)(\d\d)/) ?? [];
    return year ? moment(`${year}-${month}-${date} ${hour}:${minute}:${second}`) : null;
}
const SENSITIVE = /^(USER_|SESSION_KICK|MASS_SESSION_KICK|BULK_USER_ACTION|LOCKDOWN|EMERGENCY_RESET|DB_RESTORE|DB_BACKUP_)/;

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
        const subject = SUBJECTS.map(pattern => text.match(pattern)?.[1]).find(Boolean) ?? '';
        const date = dates[i]?.[2] === time ? moment(`${dates[i][1]} ${time}`) : action === 'DB_BACKUP' ? madeAt(subject) : null;
        return {
            id: i, action, detail: text, subject, date, time: date ?? moment(`${new Date().toISOString().slice(0, 10)} ${time}`),
            by: names.get(by) ?? `#${by}`, kind: VARIANTS[action]?.(text) ?? action,
            sensitive: SENSITIVE.test(action),
        };
    });
}
