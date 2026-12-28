/* ═══════════════════════════════════════════════════════════
   SECURITHON LAB — REGISTER MODULE v1.0
   ═══════════════════════════════════════════════════════════ */

import { isValidPassword } from '../utils/passwordPolicy.js';

document.addEventListener('DOMContentLoaded', () => {
    const registerForm = document.getElementById('registerForm');
    const registerBox = document.getElementById('registerBox');
    const successBox = document.getElementById('successBox');
    const errorDiv = document.getElementById('errorMessage');

    if (!registerForm) return;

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

        try {
            const response = await fetch('/api/v1/auth/register', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });

            const data = await response.json();

            if (response.ok) {
                registerBox.style.display = 'none';
                successBox.style.display = 'block';
            } else {
                errorDiv.textContent = ui.errors[data.detail] || (typeof data.detail === 'string' ? data.detail : ui.registration_failure);
                errorDiv.style.display = 'block';
            }
        } catch (err) {
            errorDiv.textContent = ui.telemetry_link_failure;
            errorDiv.style.display = 'block';
        }
    });
});
