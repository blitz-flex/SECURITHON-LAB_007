/**
 * The live range beside the sign-in and registration forms: a looping demonstration of an attack on
 * a practice lab and of its fix, covered by cards that answer what the visitor is doing in the form.
 * It only reads the page; nothing it does changes what the forms send.
 */
import { PASSWORD_RULES } from './passwordPolicy.js';

const WIDE = '(min-width: 1024px)'; // auth-range.css hides the panel below this
const SCENE = { width: 667, height: 736 };
const STORAGE_KEY = 'securithon.range';
const CODE_LENGTH = 6;
const SNOWFLAKE = '\u2744\uFE0E'; // drawn as text, not as a colour emoji
const HOVERS = '.btn-google, #passkey-login, #forgotPasswordBtn';

/** Made-up files, hosts and data. A line that starts with "range_" is taken from the catalog. */
const SCENARIOS = [
    {
        name: 'SQL Injection', file: 'app/search.py', xp: 150,
        code: ['from app.db import get_db', '', '@router.get("/search")', 'def search(q: str):', '    db = get_db()',
            `    sql = f"SELECT * FROM items WHERE name = '{q}'"`, '    return db.execute(sql).fetchall()'],
        bad: [5, 6],
        fix: ['    sql = "SELECT * FROM items WHERE name = ?"', '    return db.execute(sql, (q,)).fetchall()'],
        recon: ['nmap -sV shop.lab.test', '80/tcp  open  http   uvicorn', '443/tcp open  https'],
        attack: `curl "shop.lab.test/search?q=' OR '1'='1"`,
        leak: ['range_records', 'range_table_leaked'],
        hint: 'range_hint_sql',
        verify: ['range_blocked', 'range_tests 4/4'],
    },
    {
        name: 'Path Traversal', file: 'app/files.py', xp: 120,
        code: ['from pathlib import Path', '', 'BASE = Path("/srv/files").resolve()', '', '@router.get("/files")',
            'def download(name: str):', '    path = BASE / name', '    return path.read_bytes()'],
        bad: [6],
        fix: ['    path = (BASE / name).resolve()', '    if not path.is_relative_to(BASE):', '        abort(403)'],
        recon: ['grep "GET /files" access.log | tail -1', '203.0.113.45 "GET /files?name=report.pdf" 200'],
        attack: 'curl "shop.lab.test/files?name=../../etc/passwd"',
        leak: ['HTTP 200 · root:x:0:0:root:/root:/bin/bash', 'range_file_leaked'],
        hint: 'range_hint_path',
        verify: ['✓ HTTP 403 Forbidden', 'range_tests 3/3'],
    },
    {
        name: 'RCE', file: 'app/ping.py', xp: 180,
        code: ['import subprocess', '', '@router.get("/ping")', 'def ping(host: str):', '    cmd = f"ping -c 1 {host}"',
            '    return subprocess.run(cmd, shell=True)'],
        bad: [4, 5],
        fix: ['    if not HOSTNAME.fullmatch(host):', '        abort(400)',
            '    return subprocess.run(["ping", "-c", "1", host])'],
        recon: ['curl -s shop.lab.test/openapi.json | jq -c ".paths|keys"', '["/files","/ping","/search"]'],
        attack: 'curl "shop.lab.test/ping?host=127.0.0.1;id"',
        leak: ['uid=0(root) gid=0(root)', 'range_command_ran'],
        hint: 'range_hint_command',
        verify: ['✓ HTTP 400 Bad Request', 'range_tests 3/3'],
    },
];

const TOKENS = /(f?"[^"]*"?|f?'[^']*'?)|\b(def|return|from|import|if|not|True)\b|\b(\d+)\b|\b([A-Za-z_]\w*)(?=\()/g;

/** Splits a line of Python into [kind, text] pieces: a string, keyword, number, call or plain text. */
export function highlight(line) {
    const pieces = [];
    let done = 0;
    for (const match of line.matchAll(TOKENS)) {
        const [text, string, keyword, number] = match;
        if (match.index > done) pieces.push(['', line.slice(done, match.index)]);
        pieces.push([string ? 's' : keyword ? 'k' : number ? 'n' : 'f', text]);
        done = match.index + text.length;
    }
    if (done < line.length) pieces.push(['', line.slice(done)]);
    return pieces;
}

/**
 * The card that covers the demonstration, or null. `page` says what the visitor is doing, and the
 * first thing that applies wins. `title` and `text` name catalog entries; `message` is already words.
 */
export function cardFor(page) {
    // Said first: the button that asked is still waiting while the page says it.
    if (page.granted || page.view === 'done') {
        const text = page.view === 'done' || page.view === 'google' ? 'range_account_text' : 'range_granted_text';
        return { kind: 'ok', title: 'range_granted', text };
    }
    if (page.busy === 'passkey') return { kind: 'device', icon: 'finger', title: 'range_device', text: 'range_device_text' };
    if (page.busy) return { kind: 'wait', icon: 'spin', title: 'range_wait', text: 'range_wait_text' };
    if (page.refused) {
        const signingIn = page.view === 'login' || page.view === 'mfa';
        return { kind: 'no', icon: 'cross', title: signingIn ? 'range_denied' : 'range_failed', message: page.refused };
    }
    if (page.passwordShown) return { kind: 'peek', icon: 'unlock', title: 'range_peek', text: 'range_peek_text' };
    if (page.focused === 'new') {
        const rules = Object.values(PASSWORD_RULES).map(rule => rule(page.password));
        return { kind: 'strength', icon: 'gauge', title: 'range_strength', text: 'range_strength_text', rules };
    }
    if (page.focused === 'current') {
        return { kind: 'password', icon: 'lock', title: 'range_password', text: 'range_password_text', length: page.password.length };
    }
    if (page.hover === 'google') return { kind: 'google', icon: 'globe', title: 'range_google', text: 'range_google_text' };
    if (page.hover === 'passkey') return { kind: 'passkey', icon: 'finger', title: 'range_passkey', text: 'range_passkey_text' };
    if (page.hover === 'forgot' || page.view === 'recover') {
        return { kind: 'forgot', icon: 'mail', title: 'range_forgot', text: 'range_forgot_text' };
    }
    if (page.view === 'confirm' || page.view === 'reset') {
        return { kind: 'code', icon: 'mail', title: 'range_code', text: 'range_code_text', code: page.code };
    }
    if (page.view === 'mfa') {
        return { kind: 'code', icon: 'lock', title: 'two_factor_verification', message: page.hint, code: page.code };
    }
    return null;
}

const byId = id => document.getElementById(id);
const element = (tag, className = '', text = '') => Object.assign(document.createElement(tag), { className, textContent: text });
const shown = node => Boolean(node) && !node.closest('[hidden]');
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
// Lines from the catalog are named; the rest are shown as they are.
const say = line => line.replace(/^range_\w+/, key => ui[key]);

function icon(name, className = '') {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    if (className) svg.setAttribute('class', className);
    const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
    use.setAttribute('href', `#ri-${name}`);
    svg.append(use);
    return svg;
}

/** The access pass: the brand, "access granted" and whom it was granted to. It is only ever on the panel. */
function pass(title, fields) {
    const card = element('div', 'range-pass');
    const head = element('div', 'range-pass-head');
    const brand = element('span', 'range-pass-brand');
    const name = element('span', '', 'SECURITHON ');
    name.append(element('b', '', 'LAB'));
    brand.append(icon('brand'), name);
    head.append(brand, element('span', 'range-pass-status', ui.active));
    const list = element('dl', 'range-pass-fields');
    list.append(...fields.map(([label, value]) => {
        const field = element('div');
        field.append(element('dt', '', label), element('dd', '', value));
        return field;
    }));
    card.append(icon('emblem', 'range-pass-emblem'), head, element('i', 'range-pass-chip'),
        element('p', 'range-granted', title), list);
    return card;
}

/** A thin line that fills while the dashboard is on its way. */
function rule() {
    const node = element('div', 'range-rule');
    node.append(element('i'));
    return node;
}

/** What a card shows under its words, if anything. */
function details(card) {
    if (card.rules) {
        const meter = element('div', 'range-meter');
        const met = card.rules.filter(Boolean).length;
        meter.append(...card.rules.map((_, i) => element('i', i < met ? 'is-on' : '')));
        return meter;
    }
    if (card.length !== undefined) {
        const hash = element('div', 'range-hash');
        hash.append(element('span', '', '•'.repeat(Math.min(card.length, 12)) || '……'), element('em', '', '→ bcrypt →'),
            element('span', '', '$bcrypt-sha256$…'));
        return hash;
    }
    if (card.code !== undefined) {
        const slots = element('div', 'range-slots');
        // A snowflake for each character typed: the code itself is not repeated in large print.
        const typed = Math.min(card.code.length, CODE_LENGTH);
        for (let i = 0; i < CODE_LENGTH; i += 1) {
            const state = i < typed ? 'is-filled' : i === typed ? 'is-next' : '';
            slots.append(element('span', state, i < typed ? SNOWFLAKE : ''));
        }
        return slots;
    }
    return null;
}

/** The code window, the terminal and their loop. */
function demonstration(motionless) {
    let run = 0;
    let looping = false;
    let current = 0;
    let score = 2340;
    let paused = false;
    const STOP = Symbol('stop');

    const source = byId('rangeSource');
    const lines = byId('rangeLines');
    const tabs = byId('rangeTabs');

    function badge(key, tone = '') {
        byId('rangeBadge').textContent = ui[key];
        byId('rangeBadge').className = `range-badge ${tone}`;
    }

    function mentor(key) {
        if (key) byId('rangeHint').textContent = ui[key];
        byId('rangeMentor').classList.toggle('is-on', Boolean(key));
    }

    function chain(step) {
        const list = byId('rangeChain');
        [...list.children].forEach((item, i) => { item.className = i < step ? 'is-done' : i === step ? 'is-active' : ''; });
        list.style.setProperty('--range-done', Math.min(step, 3) / 3);
    }

    function paint(target, text) {
        target.replaceChildren(...highlight(text).map(([kind, piece]) => (kind ? element('span', `range-${kind}`, piece) : piece)));
    }

    function row(mark, text, kind = '') {
        const line = element('div', `range-row ${kind}`);
        const code = element('code');
        paint(code, text);
        line.append(element('i', '', String(mark)), code);
        return line;
    }

    function print(kind, text = '') {
        const line = element('div', kind, text);
        lines.append(line);
        while (lines.children.length > 8) lines.firstChild.remove();
        return line;
    }

    /** Plays one scenario. With `instant` it only shows how it ends, for a viewer who wants no motion. */
    async function play(index, instant = motionless || paused) {
        const id = ++run;
        const scene = SCENARIOS[index];
        current = index;
        looping = !instant;
        const sleep = async ms => {
            if (!instant) {
                await wait(ms);
                while (paused && id === run) await wait(150);
            }
            if (id !== run) throw STOP;
        };
        const type = async (text, speed, write) => {
            for (let length = 1; length <= text.length; length += 1) {
                write(text.slice(0, length));
                await sleep(speed);
            }
        };
        const command = async text => {
            const line = print('is-command');
            await type(text, 20, part => { line.textContent = part; });
        };
        const output = async (texts, kind) => {
            for (const text of texts) {
                print(kind, say(text));
                await sleep(260);
            }
        };

        [...tabs.children].forEach((tab, i) => tab.setAttribute('aria-pressed', String(i === index)));
        try {
            byId('rangeFile').textContent = scene.file;
            source.replaceChildren(...scene.code.map((text, i) => row(i + 1, text)));
            lines.replaceChildren();
            byId('rangeReward').classList.remove('is-popping');
            badge('range_scanning');
            mentor('');
            chain(0);
            await sleep(350);
            await command(scene.recon[0]);
            await output(scene.recon.slice(1), 'is-output');

            chain(1);
            await sleep(450);
            await command(scene.attack);
            await sleep(300);
            await output(scene.leak, 'is-bad');
            const rows = [...source.children];
            for (const i of scene.bad) rows[i].classList.add('is-hit');
            badge('range_vulnerable', 'is-bad');
            mentor(scene.hint);
            await sleep(1800);

            chain(2);
            badge('range_patching', 'is-warn');
            for (const i of scene.bad) {
                rows[i].className = 'range-row is-removed';
                rows[i].firstChild.textContent = '−';
            }
            await sleep(450);
            let after = rows[scene.bad.at(-1)];
            for (const text of scene.fix) {
                const added = row('+', '', 'is-added');
                after.after(added);
                after = added;
                await type(text, 14, part => paint(added.lastChild, part));
            }
            await sleep(450);

            chain(3);
            mentor('');
            await command('./verify.sh');
            await output(scene.verify, 'is-good');
            chain(4);
            badge('range_secure', 'is-good');
            if (!instant) {
                score += scene.xp;
                byId('rangeScore').textContent = score.toLocaleString('en-US').replace(',', ' ');
                byId('rangeReward').textContent = `+${scene.xp} XP`;
                byId('rangeReward').classList.add('is-popping');
            }
            await sleep(3200);
        } catch (error) {
            if (error !== STOP) throw error;
            return;
        }
        if (!instant) play((index + 1) % SCENARIOS.length, false);
    }

    tabs.replaceChildren(...SCENARIOS.map((scene, i) => {
        const tab = element('button', '', scene.name);
        tab.type = 'button';
        tab.addEventListener('click', () => play(i));
        return tab;
    }));

    return {
        start: () => play(0),
        stop: () => { run += 1; looping = false; },
        pause(value) {
            paused = value;
            // A scene that was only shown, not played, goes on with the next one.
            if (!paused && !looping && !motionless) play((current + 1) % SCENARIOS.length, false);
        },
    };
}

function panel(root) {
    const form = document.querySelector('.auth-card');
    const veil = byId('rangeVeil');
    const pauseButton = byId('rangePause');
    const wide = window.matchMedia(WIDE);
    const motionless = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const demo = demonstration(motionless);
    let paused = false;
    let running = false;
    let granted = false;
    let refused = '';
    let wasBusy = false;
    let lastView = '';
    let lastName = '';
    let hovered = null;
    let head = '';
    let extra = '';

    function view() {
        if (shown(byId('successBox'))) return 'done';
        if (shown(byId('confirmStep'))) return 'confirm';
        if (shown(byId('googleStep'))) return 'google';
        if (shown(byId('registerBox'))) return 'register';
        if (shown(byId('resetView'))) return shown(byId('resetStep2')) ? 'reset' : 'recover';
        if (shown(byId('mfa-group'))) return 'mfa';
        return 'login';
    }

    function read() {
        const name = view();
        const busy = form.querySelector('[aria-busy="true"]');
        const passwords = [...form.querySelectorAll('.password-field input')].filter(shown);
        const active = document.activeElement;
        // The eye beside a password counts as the field: pressing it must not take the card away.
        const focused = passwords.find(input => input.parentElement.contains(active));
        const codeField = byId({ confirm: 'confirmCode', reset: 'resetOtpInput', mfa: 'mfa_code' }[name]);
        const hover = shown(hovered) && (hovered.matches('.btn-google') ? 'google'
            : hovered.id === 'passkey-login' ? 'passkey' : 'forgot');
        return {
            view: name,
            busy: busy && (busy.id === 'passkey-login' ? 'passkey' : 'form'),
            passwordShown: passwords.some(input => input.type === 'text' && input.value),
            focused: focused ? (focused.autocomplete === 'new-password' ? 'new' : 'current') : null,
            password: focused?.value ?? '',
            code: codeField?.value ?? '',
            hint: byId('loginSubtitle')?.textContent,
            hover,
        };
    }

    function operator() {
        const name = ['username', 'googleUsername'].map(byId).find(input => shown(input) && input.value.trim());
        if (name) lastName = name.value.trim(); // still wanted once the form has gone
        const text = name ? lastName.slice(0, 14) : 'guest';
        byId('rangeOperator').textContent = text;
        byId('rangeShell').textContent = `${text}@range: ~`;
    }

    /** What the pass says about its holder. A field with nothing true to say is left out. */
    function holder() {
        // The sign-in has just stored these; until then the store may speak of somebody else.
        const saved = key => {
            try { return granted ? localStorage.getItem(key) : null; } catch { return null; }
        };
        const xp = saved('user_xp');
        return [
            [root.dataset.operator, saved('username') || lastName],
            ['XP', xp && Number(xp).toLocaleString('en-US').replace(/,/g, ' ')],
            [root.dataset.time, new Date().toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })],
        ].filter(([, value]) => value);
    }

    function show(card) {
        root.classList.toggle('is-veiled', Boolean(card));
        if (!card) return;
        const title = ui[card.title] + (card.rules ? `: ${card.rules.filter(Boolean).length}/3` : '');
        const text = card.message ?? ui[card.text];
        const nextHead = JSON.stringify([card.kind, card.icon, title, text, granted]);
        const nextExtra = JSON.stringify([card.rules, card.length, card.code]);
        if (nextHead === head && nextExtra === extra) return;
        const below = details(card);
        if (nextHead === head) {
            veil.lastChild.replaceChildren(...(below ? [below] : []));
        } else if (card.kind === 'ok') {
            veil.dataset.kind = card.kind;
            // The line fills only when the dashboard is on its way.
            veil.replaceChildren(pass(title, holder()), element('p', 'range-card-text', text), ...(granted ? [rule()] : []));
        } else {
            const medal = element('div', card.kind === 'wait' ? 'range-medal is-spinning' : 'range-medal');
            medal.append(icon(card.icon));
            const box = element('div');
            if (below) box.append(below);
            veil.dataset.kind = card.kind;
            veil.replaceChildren(medal, element('p', 'range-card-title', title), element('p', 'range-card-text', text), box);
        }
        head = nextHead;
        extra = nextExtra;
    }

    function update() {
        const page = read();
        if (page.view !== lastView) {
            lastView = page.view;
            refused = '';
        }
        // The server's refusal is what stands on the form at the moment a button stops waiting.
        if (wasBusy && !page.busy) {
            refused = [...form.querySelectorAll('.form-alert:not(.is-success), .field-error')]
                .find(node => shown(node) && node.textContent.trim())?.textContent.trim() || '';
        }
        wasBusy = Boolean(page.busy);
        operator();
        show(cardFor({ ...page, refused, granted }));
    }

    function setPaused(value) {
        paused = value;
        root.classList.toggle('is-paused', paused);
        document.documentElement.classList.toggle('is-still', paused);
        pauseButton.setAttribute('aria-label', paused ? ui.play_animation : ui.pause_animation);
        pauseButton.querySelector('i').className = paused ? 'fas fa-play' : 'fas fa-pause';
        demo.pause(paused);
    }

    // The demonstration runs only where it can be seen.
    function follow() {
        if (wide.matches === running) return;
        running = wide.matches;
        if (running) demo.start();
        else demo.stop();
    }

    form.addEventListener('input', () => { refused = ''; update(); });
    form.addEventListener('focusin', event => {
        if (event.target.matches('input')) refused = '';
        const target = event.target.closest(HOVERS);
        if (target) hovered = target;
        update();
    });
    // Focus is between two elements while it moves; look once it has arrived.
    form.addEventListener('focusout', event => {
        if (event.target.closest(HOVERS)) hovered = null;
        setTimeout(update);
    });
    form.addEventListener('pointerover', event => {
        const target = event.target.closest(HOVERS);
        if (target && target !== hovered) {
            hovered = target;
            update();
        }
    });
    form.addEventListener('pointerout', event => {
        if (hovered && hovered.contains(event.target) && !hovered.contains(event.relatedTarget)) {
            hovered = null;
            update();
        }
    });
    // Steps, waiting buttons, shown passwords and messages are all the page's own changes.
    new MutationObserver(update).observe(form, {
        subtree: true, childList: true, characterData: true, attributes: true,
        attributeFilter: ['hidden', 'aria-busy', 'type', 'class'],
    });

    new ResizeObserver(([entry]) => {
        const { width, height } = entry.contentRect;
        if (width && height) root.style.setProperty('--range-scale', Math.min(width / SCENE.width, height / SCENE.height));
    }).observe(root);

    window.addEventListener('pointermove', event => {
        if (motionless || paused || !running) return;
        const box = root.getBoundingClientRect();
        const clamp = value => Math.max(-1, Math.min(1, value));
        root.style.setProperty('--range-ry', `${clamp((event.clientX - box.left - box.width / 2) / box.width) * 5}deg`);
        root.style.setProperty('--range-rx', `${clamp((event.clientY - box.top - box.height / 2) / box.height) * -4}deg`);
    });

    pauseButton.hidden = motionless;
    pauseButton.addEventListener('click', () => {
        setPaused(!paused);
        try { localStorage.setItem(STORAGE_KEY, paused ? 'paused' : 'running'); } catch { /* storage is off */ }
    });
    try { if (localStorage.getItem(STORAGE_KEY) === 'paused' && !motionless) setPaused(true); } catch { /* storage is off */ }

    wide.addEventListener('change', follow);
    follow();
    update();

    // Going back to this page from the dashboard must not leave it covered.
    window.addEventListener('pageshow', event => {
        if (!event.persisted) return;
        granted = false;
        update();
    });

    return {
        /** Issues the pass on the panel. Resolves when it has been seen and it is time to leave. */
        celebrate() {
            if (!wide.matches || motionless) return Promise.resolve();
            granted = true;
            update();
            return wait(1500);
        },
    };
}

const root = globalThis.document?.getElementById('range');
const live = root ? panel(root) : null;

/** Waits for the panel's "access granted", where there is a panel to show it. */
export const celebrate = () => live?.celebrate() ?? Promise.resolve();
