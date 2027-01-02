/* Admin: who is asking. The server wants to know it once more before a copy of the database leaves it, replaces the data or is deleted. */
import { handleActions } from '../../utils/actions.js';
import { api, attempt, html, showToast, t } from './shared.js?v=6';

const OWN = '/users/me/security';

/** What this account has to fill in: its password or a confirmation by Google, and its second factor. */
export async function identityFields() {
    const { has_password: password, method } = await api(OWN);
    const google = !password && await api(`${OWN}/google/reauth`);
    return html`
        ${password ? html`<label><span>${t('your_password')}</span><input type="password" name="password" autocomplete="current-password" maxlength="100" required></label>`
            : html`<div class="prompt-proof"><span>${t('no_own_password')}</span>
                <button type="button" class="key" data-action="confirmByGoogle">${t('confirm_by_google')}</button>
                <output id="googleProof">${google.confirmed && ui.security_google_confirmed}</output></div>`}
        ${method && html`<div class="prompt-proof"><label><span>${t(`code_${method}`)}</span>
            <input type="text" name="code" class="code" inputmode="numeric" autocomplete="one-time-code" maxlength="60" spellcheck="false" required></label>
            ${method === 'email' && html`<button type="button" class="key" data-action="mailCode">${ui.security_send_code}</button>`}</div>`}`;
}

export const identity = answers => ({ password: answers.get('password') ?? '', code: (answers.get('code') ?? '').trim() });

const mailCode = () => attempt('code', async () => {
    await api(`${OWN}/email-code`, 'POST', { password: document.querySelector('.prompt [name=password]')?.value ?? '' });
    showToast(ui.security_code_sent);
});

let channel;

/** Google asks in a window of its own; its answer arrives on a channel. */
function confirmByGoogle() {
    const tell = text => { if (document.getElementById('googleProof')) document.getElementById('googleProof').textContent = text; };
    // Opened by the click itself, or the browser blocks it.
    const popup = window.open('', 'securithon-google', 'popup,width=480,height=640');
    if (!popup) return tell(ui.security_google_popup_blocked);
    if (!channel) {
        channel = new BroadcastChannel('securithon-google');
        channel.addEventListener('message', ({ data }) => tell(
            data === 'ok' ? ui.security_google_confirmed : ui.errors[data] ?? ui.errors.GOOGLE_SIGN_IN_FAILED));
    }
    tell(ui.security_google_waiting);
    return attempt('google', async () => {
        try {
            popup.location.replace((await api(`${OWN}/google/reauth`, 'POST')).url);
        } catch (error) {
            popup.close();
            tell('');
            throw error;
        }
    });
}

handleActions({
    mailCode,
    confirmByGoogle,
});
