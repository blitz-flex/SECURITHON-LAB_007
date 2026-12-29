/* ═══════════════════════════════════════════════════════════
   SECURITHON LAB — REGISTER MODULE v1.0
   ═══════════════════════════════════════════════════════════ */

import { isValidPassword } from '../utils/passwordPolicy.js';
import { completeSignIn } from '../utils/signIn.js';

document.addEventListener('DOMContentLoaded', () => {
    const registerForm = document.getElementById('registerForm');
    const registerBox = document.getElementById('registerBox');
    const successBox = document.getElementById('successBox');
    const errorDiv = document.getElementById('errorMessage');
    const confirmForm = document.getElementById('confirmForm');
    const codeInput = document.getElementById('confirmCode');
    let registrationId = '';

    if (!registerForm) return;

    function showError(text) {
        errorDiv.textContent = text;
        errorDiv.style.display = 'block';
    }

    function showFailure(data) {
        showError(ui.errors[data.detail] || (typeof data.detail === 'string' ? data.detail : ui.registration_failure));
    }

    function showStep(confirming) {
        errorDiv.style.display = 'none';
        registerForm.hidden = confirming;
        confirmForm.hidden = !confirming;
    }

    function showSuccess() {
        registerBox.style.display = 'none';
        successBox.style.display = 'block';
    }

    function post(path, body) {
        return fetch('/api/v1/auth' + path, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
    }

    // Google has confirmed the address; all that is left is to choose a name.
    const googleForm = document.getElementById('googleForm');
    const googleUsername = document.getElementById('googleUsername');

    async function showGoogleStep() {
        registerForm.hidden = true;
        try {
            const response = await fetch('/api/v1/auth/google/signup');
            const data = await response.json();
            if (!response.ok) {
                registerForm.hidden = false;
                showFailure(data);
                return;
            }
            document.getElementById('googleNote').textContent =
                ui.google_signup_note.replace('{email}', () => data.email);
            googleUsername.value = data.username;
            document.getElementById('googleFullname').value = data.full_name;
            googleForm.hidden = false;
            googleUsername.focus();
        } catch (err) {
            registerForm.hidden = false;
            showError(ui.telemetry_link_failure);
        }
    }

    googleForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        errorDiv.style.display = 'none';
        const submit = googleForm.querySelector('button[type="submit"]');
        if (submit.disabled) return;
        const username = googleUsername.value.trim();
        if (!/^[a-zA-Z0-9_-]+$/.test(username)) {
            showError(ui.operator_id_cannot_contain_spaces_or);
            return;
        }
        if (username.length < 3) {
            showError(ui.operator_id_must_be_between_3);
            return;
        }
        submit.disabled = true;
        try {
            const response = await post('/google/register', {
                username, full_name: document.getElementById('googleFullname').value.trim()
            });
            const data = await response.json();
            if (!response.ok) showFailure(data);
            else if (!await completeSignIn(data.expires_in)) showError(ui.errors.SESSION_COOKIE_REFUSED);
        } catch (err) {
            showError(ui.telemetry_link_failure);
        } finally {
            submit.disabled = false;
        }
    });

    if (new URLSearchParams(location.search).has('google')) showGoogleStep();

    confirmForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        errorDiv.style.display = 'none';
        const submit = confirmForm.querySelector('button[type="submit"]');
        if (submit.disabled) return;
        submit.disabled = true;
        try {
            const response = await post('/register/confirm', {
                registration_id: registrationId,
                code: codeInput.value.trim()
            });
            if (response.ok) showSuccess();
            else showFailure(await response.json());
        } catch (err) {
            showError(ui.telemetry_link_failure);
        } finally {
            submit.disabled = false;
        }
    });
    document.getElementById('confirmBack').addEventListener('click', () => showStep(false));

    registerForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        errorDiv.style.display = 'none';

        const fullName = document.getElementById('fullname').value.trim();
        const username = document.getElementById('username').value.trim();
        const email = document.getElementById('email').value.trim().toLowerCase();
        const password = document.getElementById('password').value;

        if (!username) {
            errorDiv.textContent = ui.operator_id_username_is_required;
            errorDiv.style.display = 'block';
            return;
        }
        if (!/^[a-zA-Z0-9_-]+$/.test(username)) {
            errorDiv.textContent = ui.operator_id_cannot_contain_spaces_or;
            errorDiv.style.display = 'block';
            return;
        }
        if (username.length < 3 || username.length > 30) {
            errorDiv.textContent = ui.operator_id_must_be_between_3;
            errorDiv.style.display = 'block';
            return;
        }
        if (!email || email.includes(' ')) {
            errorDiv.textContent = ui.a_valid_email_address_without_spaces;
            errorDiv.style.display = 'block';
            return;
        }
        if (!isValidPassword(password)) {
            errorDiv.textContent = ui.password_must_be_at_least_8;
            errorDiv.style.display = 'block';
            return;
        }

        const payload = {
            full_name: fullName,
            username: username,
            email: email,
            password: password
        };

        const submit = registerForm.querySelector('button[type="submit"]');
        if (submit.disabled) return;
        submit.disabled = true; // a second click would send a second letter
        try {
            const response = await post('/register', payload);
            const data = await response.json();

            if (response.status === 202) {
                registrationId = data.registration_id;
                document.getElementById('confirmNote').textContent =
                    ui.security_confirm_email_note.replace('{email}', () => email);
                codeInput.value = '';
                showStep(true);
                codeInput.focus();
            } else if (response.ok) {
                showSuccess();
            } else {
                showFailure(data);
            }
        } catch (err) {
            showError(ui.telemetry_link_failure);
        } finally {
            submit.disabled = false;
        }
    });
});
