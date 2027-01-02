/* Admin: the command line under every section and what it prints. */
import { handleActions } from '../../utils/actions.js';
import { fetchUsers, known } from './data.js?v=3';
import { ask, dismiss } from './prompt.js?v=3';
import { Refusal, clock, html, moment, shell, t } from './shared.js?v=6';

/** What each command takes. `ask` ones shut someone out, so they are confirmed first; `writes` ones change the data. */
const COMMANDS = {
    help: {}, clear: {},
    status: {}, sysinfo: {}, dbstats: {},
    users: {}, userinfo: { takes: 'name' }, whois: { takes: 'name' },
    ban: { takes: 'name', ask: true, writes: true }, unban: { takes: 'name', writes: true }, kick: { takes: 'name', ask: true, writes: true },
    labs: {}, labstats: {},
    activeips: {}, securityalerts: {}, auditlog: { takes: 'count' },
    lockdown: { takes: 'on_off', ask: true, writes: true }, announce: { takes: 'text', writes: true },
};
const line = document.getElementById('commandLine');
const output = document.getElementById('output');
const lines = document.getElementById('outputLines');
const history = [];
let at = 0;

const usage = name => COMMANDS[name].takes ? `${name} ${t(`takes_${COMMANDS[name].takes}`)}` : name;

function print(content, tone = '') {
    const block = document.createElement('div');
    block.className = `printed ${tone}`;
    if (typeof content === 'string') block.textContent = content;
    else block.innerHTML = String(content);
    lines.append(block);
    output.hidden = false;
    // A long answer is read from its beginning.
    const command = [...lines.querySelectorAll('.is-command')].at(-1) ?? block;
    document.getElementById('outputScroll').scrollTop = command.offsetTop;
}

/** The shell calls the system NOMINAL and SECURE without checking, and it writes the time in UTC. */
const corrected = text => text
    .replace(/^(OCC_CORE|DB_CONNECTION): .*\n?/gm, '')
    .replace(/(\d{4}-\d\d-\d\d) (\d\d:\d\d)(:\d\d)?/g, (_, date, time, seconds) => {
        const at = moment(`${date} ${time}${seconds ?? ':00'}`);
        return `${at.toLocaleDateString('sv')} ${seconds ? clock(at) : clock(at).slice(0, 5)}`;
    })
    .replace(/\[(\d\d:\d\d:\d\d)\]/g, (_, time) => `[${clock(moment(`${new Date().toISOString().slice(0, 10)} ${time}`))}]`);

export function help() {
    if (!lines.lastElementChild?.matches('.is-command')) print(html`<b>❯</b> help`, 'is-command');
    print(html`<div class="help">
        <dl>${Object.keys(COMMANDS).map(name => html`<div><dt>${usage(name)}</dt><dd>${t(`cmd_${name}`)}</dd></div>`)}</dl>
        <dl>${['1–8', '/', ':', 'r', '↑ ↓', 'Enter', 'PgUp PgDn', 'Esc', '?'].map((key, i) => html`<div><dt><kbd>${key}</kbd></dt><dd>${t(`key_${i + 1}`)}</dd></div>`)}</dl></div>`);
}

async function send(command, { writes } = {}) {
    try {
        const answer = corrected(await shell(command)).trimEnd();
        print(answer, /^(ERROR|DOCKER_UNAVAILABLE)/.test(answer) ? 'is-critical' : '');
        if (writes) document.dispatchEvent(new CustomEvent('adminChanged'));
    } catch (error) {
        if (!(error instanceof Refusal)) throw error;
        print(error.message, 'is-critical');
    }
}

async function run(command) {
    const [first, argument = ''] = command.split(/\s+/);
    const name = first.toLowerCase();
    print(html`<b>❯</b> ${command}`, 'is-command');
    if (!Object.hasOwn(COMMANDS, name)) return print(t('unknown_command', { name: first }), 'is-warning');
    if (name === 'help') return help();
    if (name === 'clear') return lines.replaceChildren();
    const rule = COMMANDS[name];
    const wrong = rule.takes === 'on_off' ? !/^(on|off)$/i.test(argument) : rule.takes && rule.takes !== 'count' && !argument;
    if (wrong) return print(t('usage', { usage: usage(name) }), 'is-warning');
    if (!rule.ask || argument.toLowerCase() === 'off') return send(command, rule);

    if (name !== 'lockdown') {
        const user = (await fetchUsers().catch(() => known.users)).find(other => other.name === argument);
        if (!user || user.admin) return print(t(user ? 'shell_spares_admins' : 'no_such_user', { name: argument }), 'is-warning');
    }
    ask(document.getElementById('outputAsk'), {
        question: t(`ask_shell_${name}`, { name: argument }), effect: t(`ask_shell_${name}_effect`), label: t('run_command'),
        act: () => send(command, rule),
    });
}

/** Finish the word before the cursor. Returns false when there is nothing to add, so Tab still moves on. */
function complete() {
    const [, head = '', part] = line.value.match(/^(\S+\s+)?(\S*)$/) ?? [];
    if (!line.value.trim() || part === undefined) return false;
    const takes = COMMANDS[head.trim().toLowerCase()]?.takes;
    const words = !head ? Object.keys(COMMANDS) : takes === 'name' ? known.users.map(user => user.name) : takes === 'on_off' ? ['on', 'off'] : [];
    const hits = words.filter(word => word.toLowerCase().startsWith(part.toLowerCase()));
    if (!hits.length || hits.length === 1 && hits[0] === part) return false;
    let common = hits[0];
    while (!hits.every(word => word.toLowerCase().startsWith(common.toLowerCase()))) common = common.slice(0, -1);
    if (hits.length > 1 && common.length === part.length) print(hits.join('  '), 'is-quiet');
    else line.value = `${head}${common}${hits.length === 1 && !head && takes === undefined && COMMANDS[common].takes ? ' ' : ''}`;
    return true;
}

export function closeOutput() {
    if (output.hidden) return false;
    dismiss();
    output.hidden = true;
    return true;
}

line.addEventListener('keydown', event => {
    if (event.key === 'Tab' && !event.shiftKey && complete()) event.preventDefault();
    if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
        event.preventDefault();
        at = Math.min(Math.max(at + (event.key === 'ArrowUp' ? -1 : 1), 0), history.length);
        line.value = history[at] ?? '';
    }
    if (event.key === 'Escape') {
        if (line.value) line.value = '';
        else if (!closeOutput()) line.blur();
    }
});

document.getElementById('command').addEventListener('submit', event => {
    event.preventDefault();
    const command = line.value.trim();
    if (!command) return;
    line.value = '';
    if (history.at(-1) !== command) history.push(command);
    at = history.length;
    dismiss();
    run(command);
});

handleActions({
    clearOutput: () => lines.replaceChildren(),
    closeOutput,
});
