/* ═══════════════════════════════════════════════════════════
   SECURITHON LAB — REGISTER MODULE v2.0
   ═══════════════════════════════════════════════════════════ */

import { isValidPassword } from '../utils/passwordPolicy.js';
import { completeSignIn } from '../utils/signIn.js?v=2';
import { celebrate } from '../utils/liveRange.js?v=6';
import {
    busy, byId, clearErrorsOnInput, fieldError, formAlert, passwordRules, passwordToggles, resendTimer, validate,
} from '../utils/authForm.js?v=1';

// The field each of the server's refusals is about; the others concern the request as a whole.
const FIELD_OF = {
    'Username unavailable': 'username',
    'User with this username or email already exists.': 'username',
    PASSWORD_REQUIREMENTS: 'password',
    INVALID_EMAIL_CODE: 'code',
};

function post(path, body) {
    return fetch('/api/v1/auth' + path, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
}

document.addEventListener('DOMContentLoaded', () => {
    const registerForm = byId('registerForm');
    if (!registerForm) return;

    const views = {
        form: byId('registerBox'), code: byId('confirmStep'), google: byId('googleStep'), done: byId('successBox'),
    };
    const errorDiv = byId('errorMessage');
    const usernameInput = byId('username');
    const emailInput = byId('email');
    const passwordInput = byId('password');
    const confirmForm = byId('confirmForm');
    const codeInput = byId('confirmCode');
    const confirmAlert = byId('confirmAlert');
    const codeTimer = resendTimer(byId('confirmResend'));
    let registrationId = '';
    let requested = null; // what was asked for, to ask again for a new code

    clearErrorsOnInput(document);
    passwordToggles();
    passwordRules(passwordInput, byId('passwordRules'));

    function show(name) {
        for (const [key, view] of Object.entries(views)) view.hidden = key !== name;
    }

    function showSuccess() {
        codeTimer.stop();
        show('done');
        views.done.querySelector('a').focus();
    }

    function usernameProblem(username) {
        if (!username) return ui.operator_id_username_is_required;
        if (!/^[a-zA-Z0-9_-]+$/.test(username)) return ui.operator_id_cannot_contain_spaces_or;
        if (username.length < 3 || username.length > 30) return ui.operator_id_must_be_between_3;
        return '';
    }

    /** Puts a refusal under the field it is about, or else above the button. */
    function showFailure(data, box, fields = {}) {
        let name;
        let text;
        if (Array.isArray(data.detail)) { // the server did not accept what a field holds
            name = data.detail[0]?.loc?.at(-1);
            text = {
                username: ui.operator_id_cannot_contain_spaces_or,
                email: ui.a_valid_email_address_without_spaces,
                password: ui.password_must_be_at_least_8,
            }[name];
        } else {
            name = FIELD_OF[data.detail];
            text = ui.errors[data.detail] || data.detail;
        }
        text ||= ui.registration_failure;
        const field = fields[name];
        if (field) {
            fieldError(field, text);
            field.focus();
        } else {
            formAlert(box, text);
        }
    }

    // Google has confirmed the address; all that is left is to choose a name.
    const googleForm = byId('googleForm');
    const googleUsername = byId('googleUsername');
    const googleAlert = byId('googleAlert');

    async function showGoogleStep() {
        show(''); // nothing to fill in until we know whether Google's step can go on
        try {
            const response = await fetch('/api/v1/auth/google/signup');
            const data = await response.json();
            if (!response.ok) {
                show('form');
                showFailure(data, errorDiv);
                return;
            }
            byId('googleNote').textContent = ui.google_signup_note.replace('{email}', () => data.email);
            googleUsername.value = data.username;
            byId('googleFullname').value = data.full_name;
            show('google');
            googleUsername.focus();
        } catch (err) {
            show('form');
            formAlert(errorDiv, ui.telemetry_link_failure);
        }
    }

    googleForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const submit = googleForm.querySelector('button[type="submit"]');
        if (submit.disabled) return;
        formAlert(googleAlert);
        const username = googleUsername.value.trim();
        if (!validate([[googleUsername, usernameProblem(username)]])) return;
        busy(submit, true);
        try {
            const response = await post('/google/register', {
                username, full_name: byId('googleFullname').value.trim(),
            });
            const data = await response.json();
            if (!response.ok) showFailure(data, googleAlert, { username: googleUsername });
            else if (!await completeSignIn(data.expires_in, celebrate)) {
                formAlert(googleAlert, ui.errors.SESSION_COOKIE_REFUSED);
            }
        } catch (err) {
            formAlert(googleAlert, ui.telemetry_link_failure);
        } finally {
            busy(submit, false);
        }
    });

    if (new URLSearchParams(location.search).has('google')) showGoogleStep();

    registerForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const submit = registerForm.querySelector('button[type="submit"]');
        if (submit.disabled) return; // a second click would send a second letter
        formAlert(errorDiv);

        const username = usernameInput.value.trim();
        const email = emailInput.value.trim().toLowerCase();
        const password = passwordInput.value;
        const badEmail = !email || email.includes(' ') || !emailInput.validity.valid;
        if (!validate([
            [usernameInput, usernameProblem(username)],
            [emailInput, badEmail ? ui.a_valid_email_address_without_spaces : ''],
            [passwordInput, isValidPassword(password) ? '' : ui.password_must_be_at_least_8],
        ])) return;

        const payload = { full_name: byId('fullname').value.trim(), username, email, password };
        busy(submit, true);
        try {
            const response = await post('/register', payload);
            const data = await response.json();
            if (response.status === 202) {
                requested = payload;
                registrationId = data.registration_id;
                byId('confirmNote').textContent = ui.security_confirm_email_note.replace('{email}', () => email);
                codeInput.value = '';
                fieldError(codeInput);
                formAlert(confirmAlert);
                show('code');
                codeTimer.start();
                codeInput.focus();
            } else if (response.ok) {
                showSuccess();
            } else {
                showFailure(data, errorDiv, { username: usernameInput, email: emailInput, password: passwordInput });
            }
        } catch (err) {
            formAlert(errorDiv, ui.telemetry_link_failure);
        } finally {
            busy(submit, false);
        }
    });

    confirmForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const submit = confirmForm.querySelector('button[type="submit"]');
        if (submit.disabled) return;
        formAlert(confirmAlert);
        const code = codeInput.value.trim();
        if (!validate([[codeInput, code ? '' : ui.enter_the_code]])) return;
        busy(submit, true);
        try {
            const response = await post('/register/confirm', { registration_id: registrationId, code });
            if (response.ok) showSuccess();
            else showFailure(await response.json(), confirmAlert, { code: codeInput });
        } catch (err) {
            formAlert(confirmAlert, ui.telemetry_link_failure);
        } finally {
            busy(submit, false);
        }
    });

    byId('confirmResend').addEventListener('click', async () => {
        formAlert(confirmAlert);
        codeTimer.start();
        codeInput.focus();
        try {
            const response = await post('/register', requested);
            const data = await response.json();
            if (response.status === 202) {
                registrationId = data.registration_id; // the newest letter is the one that counts
                codeInput.value = '';
                fieldError(codeInput);
                formAlert(confirmAlert, ui.code_sent_again, true);
            } else if (response.ok) {
                showSuccess();
            } else {
                showFailure(data, confirmAlert);
            }
        } catch (err) {
            formAlert(confirmAlert, ui.telemetry_link_failure);
        }
    });

    byId('confirmBack').addEventListener('click', () => {
        codeTimer.stop();
        show('form');
        emailInput.focus();
    });
});
