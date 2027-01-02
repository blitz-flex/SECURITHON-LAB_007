/* Admin: the options of the platform. Nothing changes before it is saved. */
import { handleActions } from '../../utils/actions.js';
import { fetchAudit, fetchOwnFactor, fetchSettings, known } from './data.js?v=3';
import { ask } from './prompt.js?v=3';
import { Refusal, ago, api, attempt, clock, failure, html, jump, paint, showToast, t, waiting } from './shared.js?v=6';

const NAMES = ['allow_registration', 'enforce_2fa', 'max_login_attempts', 'session_timeout', 'mentor_weekly_limit', 'maintenance_mode', 'global_announcement'];
const form = document.getElementById('settingsForm');
const field = name => form.elements[name];
let saved = null;

const value = ({ type, checked, valueAsNumber, value: text }) =>
    type === 'checkbox' ? checked : type === 'number' ? valueAsNumber : text.trim();

const changes = () => Object.fromEntries(NAMES.map(name => [name, value(field(name))]).filter(([name, now]) => saved && now !== saved[name]));

/** Mark what differs from the saved options and what the server would refuse. */
function check() {
    const changed = changes();
    let valid = true;
    for (const name of NAMES) {
        const input = field(name);
        const row = input.closest('.setting');
        const wrong = !input.validity.valid;
        valid &&= !wrong;
        row.classList.toggle('is-changed', name in changed);
        input.setAttribute('aria-invalid', String(wrong));
        if (input.type === 'number') row.dataset.wrong = wrong ? t('between', { min: input.min, max: input.max }) : '';
    }
    document.getElementById('announcementLength').textContent = `${field('global_announcement').value.length} / 500`;
    document.getElementById('settingsSave').disabled = !valid || !Object.keys(changed).length;
    document.getElementById('settingsRevert').disabled = !Object.keys(changed).length;
}

function show(settings) {
    saved = Object.fromEntries(NAMES.map(name => [name, settings[name]]));
    for (const name of NAMES) {
        if (field(name).type === 'checkbox') field(name).checked = saved[name];
        else field(name).value = saved[name];
    }
    check();
}

/** Who changed the options last, and whether this account may ask the others for a second factor. */
async function explain() {
    try {
        const [entries, factor] = await Promise.all([fetchAudit(), fetchOwnFactor()]);
        const last = entries.find(({ action }) => /^(SETTINGS_UPDATE|LOCKDOWN|ANNOUNCE_)/.test(action));
        paint('settingsLast', last && html`${t('last_change', { name: last.by, when: last.date ? ago(last.date) : clock(last.time).slice(0, 5) })}
            ${jump('audit', 'SETTINGS_UPDATE', t('journal'))}`);
        paint('ownFactorNote', !factor && html`${t('own_factor_first')} <a class="link" href="/settings/security">${t('task_own_factor_do')}</a>`);
    } catch (error) {
        if (!(error instanceof Refusal)) throw error;
    }
}

export async function load() {
    explain();
    if (Object.keys(changes()).length) return;  // what is being written stays
    if (!saved) paint('settingsState', waiting());
    try {
        show(await fetchSettings());
        paint('settingsState', '');
        form.hidden = false;
    } catch (error) {
        if (!(error instanceof Refusal)) throw error;
        if (!saved) paint('settingsState', failure(error));
    }
}

async function send(changed) {
    show((await api('/admin/settings', 'POST', changed)).config);
    showToast(t('done_save'));
    fetchSettings().catch(() => {});  // the menu warns while maintenance is on
    explain();
}

function saveSettings() {
    const changed = changes();
    const people = known.users.filter(user => !user.blocked).length;
    const effects = [
        changed.maintenance_mode && t('ask_maintenance_effect', { n: people }),
        changed.enforce_2fa && t('ask_two_factor_effect'),
    ].filter(Boolean);
    if (!effects.length) return attempt('settings', () => send(changed));
    ask(document.getElementById('settingsHeadAsk'), {
        question: t(changed.maintenance_mode ? 'ask_maintenance' : 'ask_two_factor'), effect: effects.join(' '), label: t('save'),
        act: () => send(changed),
    });
}

form.addEventListener('input', check);
form.addEventListener('submit', event => {
    event.preventDefault();
    document.getElementById('settingsSave').click();
});
// Signing out, also after a time without activity, must not wait for an answer here.
window.addEventListener('beforeunload', event => {
    if (localStorage.getItem('session') && Object.keys(changes()).length) event.preventDefault();
});

handleActions({
    saveSettings,
    revertSettings: () => show(saved),
});
