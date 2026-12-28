import { getPasskey } from '../utils/passkeys.js';
import { isValidPassword } from '../utils/passwordPolicy.js';

/* ═══════════════════════════════════════════════════════════
   SECURITHON LAB — LOGIN MODULE v2.0 (Email OTP + TOTP)
   ═══════════════════════════════════════════════════════════ */

document.addEventListener('DOMContentLoaded', () => {
    const loginForm = document.getElementById('loginForm');
    const errorDiv = document.getElementById('errorMessage');
    const usernameInput = document.getElementById('username');
    const passwordInput = document.getElementById('password');
    const mfaGroup = document.getElementById('mfa-group');
    const mfaInput = document.getElementById('mfa_code');
    const submitBtn = document.getElementById('submitBtn');
    const usernameGroup = document.getElementById('credentials-username-group');
    const passwordGroup = document.getElementById('credentials-password-group');

    if (!loginForm) return;

    let isMfaStep = false;

    loginForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (submitBtn.disabled) return;
        errorDiv.style.display = 'none';

        submitBtn.disabled = true;
        const formData = new FormData();
        formData.append('username', usernameInput.value);
        formData.append('password', passwordInput.value);

        const headers = {};
        if (isMfaStep && mfaInput) {
            headers['X-MFA-Code'] = mfaInput.value.trim();
        }

        try {
            const response = await fetch('/api/v1/auth/login/access-token', {
                method: 'POST',
                headers: headers,
                body: formData
            });

            const data = await response.json();

            if (response.ok) {
                await completeLogin(data);

            } else {
                const detail = typeof data.detail === 'string' ? data.detail : '';

                // Email OTP required
                if (detail.startsWith('MFA_REQUIRED')) {
                    isMfaStep = true;
                    showMfaStep();

                    const mfaLabel = mfaGroup ? mfaGroup.querySelector('label') : null;
                    if (mfaLabel) mfaLabel.textContent = ui.email_otp_2fa_code;
                    if (mfaInput) {
                        mfaInput.placeholder = ui.n_6_digit_otp_code_sent_to;
                        mfaInput.value = '';
                        mfaInput.focus();
                    }
                    if (submitBtn) submitBtn.innerHTML = ui.otp + ' <i class="fas fa-shield-cat"></i>';

                    const hint = detail === 'MFA_REQUIRED_TOTP' ? ui.security_mfa_app_hint
                        : detail === 'MFA_REQUIRED_EMAIL_UNAVAILABLE' ? ui.security_mfa_recovery_hint : ui.security_mfa_email_hint;
                    showInfoHint(hint);

                // Email OTP Code Invalid
                } else if (detail.startsWith('INVALID_MFA_CODE')) {
                    errorDiv.textContent = ui.errors.INVALID_MFA_CODE || ui.invalid_otp_code_please_check_your;
                    errorDiv.style.display = 'block';
                    if (mfaInput) { mfaInput.value = ''; mfaInput.focus(); }

                }
 else {
                    errorDiv.textContent = ui.errors[detail] || detail || ui.access_denied_check_credentials;
                    errorDiv.style.display = 'block';
                }
            }
        } catch (err) {
            errorDiv.textContent = ui.telemetry_link_failure_try_again;
            errorDiv.style.display = 'block';
        } finally {
            submitBtn.disabled = false;
        }
    });

    async function completeLogin(data) {
    localStorage.clear();
    // Only markers: the credential itself stays in an HttpOnly cookie.
    localStorage.setItem('session', String(Date.now()));
    localStorage.setItem('session_expires_at', String(Date.now() + data.expires_in * 1000));

    const userRes = await fetch('/api/v1/users/me');
    if (userRes.status === 401) {
        // The browser dropped the cookie: a Secure one is refused over plain HTTP.
        localStorage.clear();
        errorDiv.textContent = ui.errors.SESSION_COOKIE_REFUSED;
        errorDiv.style.display = 'block';
        return;
    }
    if (userRes.ok) {
        const userData = await userRes.json();
        const isAdmin = !!userData.is_superuser;
        localStorage.setItem('username', userData.username);
        localStorage.setItem('full_name', userData.full_name || userData.username);
        localStorage.setItem('user_xp', String(userData.points || 0));
        localStorage.setItem('is_admin', isAdmin ? 'true' : 'false');
        if (userData.solved_labs) {
            try {
                const solved = JSON.parse(userData.solved_labs);
                if (Array.isArray(solved)) {
                    localStorage.setItem('solved_challenges', JSON.stringify(solved));
                }
            } catch (e) {}
        } else {
            localStorage.removeItem('solved_challenges');
        }
    }

    window.location.href = '/dashboard';
    }

    const passkey = document.getElementById('passkey-login');
    if (window.PublicKeyCredential && window.isSecureContext) {
        passkey.hidden = false;
        passkey.addEventListener('click', async () => {
            passkey.disabled = true;
            errorDiv.style.display = 'none';
            try {
                const request = async (step, body) => {
                    const response = await fetch('/api/v1/auth/passkey/' + step, {
                        method: 'POST', headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(body),
                    });
                    if (!response.ok) throw new Error('PASSKEY_INVALID');
                    return response.json();
                };
                const start = await request('options', {});
                const credential = await getPasskey(start.options);
                await completeLogin(await request('confirm', { challenge_id: start.challenge_id, credential }));
            } catch {
                errorDiv.textContent = ui.security_passkey_error;
                errorDiv.style.display = 'block';
            } finally {
                passkey.disabled = false;
            }
        });
    }

    function showMfaStep() {
        if (usernameGroup) usernameGroup.style.display = 'none';
        if (passwordGroup) passwordGroup.style.display = 'none';
        if (mfaGroup) mfaGroup.style.display = 'block';
        if (mfaInput) mfaInput.required = true;
        if (usernameInput) usernameInput.required = false;
        if (passwordInput) passwordInput.required = false;
    }

    function showInfoHint(text) {
        removeHint();
        const hintEl = document.createElement('p');
        hintEl.id = 'mfa-hint';
        hintEl.style.cssText = 'font-size:0.85rem;color:#388bfd;margin-top:8px;text-align:center;';
        hintEl.textContent = text;
        if (mfaGroup) mfaGroup.appendChild(hintEl);
    }

    function removeHint() {
        const old = document.getElementById('mfa-hint');
        if (old) old.remove();
    }

    // ── Password Eye Toggle ──
    const togglePassword = document.getElementById('togglePassword');
    if (togglePassword && passwordInput) {
        togglePassword.addEventListener('click', () => {
            const isPassword = passwordInput.type === 'password';
            passwordInput.type = isPassword ? 'text' : 'password';
            togglePassword.querySelector('i').className = isPassword ? 'fas fa-eye-slash' : 'fas fa-eye';
        });
    }

    const toggleNewPassword = document.getElementById('toggleNewPassword');
    const newPasswordInput = document.getElementById('newPasswordInput');
    if (toggleNewPassword && newPasswordInput) {
        toggleNewPassword.addEventListener('click', () => {
            const isPassword = newPasswordInput.type === 'password';
            newPasswordInput.type = isPassword ? 'text' : 'password';
            toggleNewPassword.querySelector('i').className = isPassword ? 'fas fa-eye-slash' : 'fas fa-eye';
        });
    }

    // ── Forgot Password Modal Handler ──
    const resetModal = document.getElementById('resetModal');
    const forgotPasswordBtn = document.getElementById('forgotPasswordBtn');
    const closeResetModal = document.getElementById('closeResetModal');
    const sendResetOtpBtn = document.getElementById('sendResetOtpBtn');
    const confirmResetBtn = document.getElementById('confirmResetBtn');
    const resetAccountInput = document.getElementById('resetAccountInput');
    const resetOtpInput = document.getElementById('resetOtpInput');
    const resetStep1 = document.getElementById('resetStep1');
    const resetStep2 = document.getElementById('resetStep2');
    const resetMsg = document.getElementById('resetMsg');

    function showResetMsg(text, type = 'error') {
        if (!resetMsg) return;
        resetMsg.style.display = 'block';
        resetMsg.style.color = type === 'success' ? '#3fb950' : '#f85149';
        resetMsg.textContent = text;
    }

    if (forgotPasswordBtn && resetModal) {
        forgotPasswordBtn.addEventListener('click', () => {
            resetModal.hidden = false;
            if (resetStep1) resetStep1.hidden = false;
            if (resetStep2) resetStep2.hidden = true;
            if (resetMsg) resetMsg.style.display = 'none';
            if (resetAccountInput) resetAccountInput.value = '';
            if (resetOtpInput) resetOtpInput.value = '';
            if (newPasswordInput) newPasswordInput.value = '';
        });
    }

    if (closeResetModal && resetModal) {
        closeResetModal.addEventListener('click', () => {
            resetModal.hidden = true;
        });
    }

    resetModal?.addEventListener('click', (e) => {
        if (e.target === resetModal) resetModal.hidden = true;
    });

    sendResetOtpBtn?.addEventListener('click', async () => {
        const account = resetAccountInput?.value?.trim();
        if (!account) {
            showResetMsg(ui.please_enter_your_username_or_email);
            return;
        }
        sendResetOtpBtn.disabled = true;
        sendResetOtpBtn.innerText = ui.sending;

        try {
            const res = await fetch('/api/v1/auth/password-reset/request', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ account }),
            });
            const data = await res.json();
            if (res.ok) {
                showResetMsg(ui.reset_sent, 'success');
                if (resetStep1) resetStep1.hidden = true;
                if (resetStep2) resetStep2.hidden = false;
            } else {
                showResetMsg(ui.errors[data.detail] || data.detail || ui.could_not_send_reset_otp);
            }
        } catch {
            showResetMsg(ui.network_error_try_again);
        } finally {
            sendResetOtpBtn.disabled = false;
            sendResetOtpBtn.innerHTML = ui.send_reset_otp + ' <i class="fas fa-paper-plane"></i>';
        }
    });

    confirmResetBtn?.addEventListener('click', async () => {
        const account = resetAccountInput?.value?.trim();
        const code = resetOtpInput?.value?.trim();
        const newPassword = newPasswordInput?.value;

        if (!code || code.length !== 6) {
            showResetMsg(ui.enter_a_valid_6_digit_otp);
            return;
        }
        if (!isValidPassword(newPassword || '')) {
            showResetMsg(ui.password_must_be_at_least_8);
            return;
        }

        confirmResetBtn.disabled = true;
        confirmResetBtn.innerText = ui.resetting;

        try {
            const res = await fetch('/api/v1/auth/password-reset/confirm', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ account, code, new_password: newPassword, factor_code: document.getElementById('reset-factor').value.trim() }),
            });
            const data = await res.json();
            if (res.ok) {
                showResetMsg(ui.password_reset_successfully_closing, 'success');
                setTimeout(() => {
                    resetModal.hidden = true;
                    if (passwordInput) passwordInput.value = newPassword;
                }, 1500);
            } else {
                showResetMsg(ui.errors[data.detail] || data.detail || ui.failed_to_reset_password);
            }
        } catch {
            showResetMsg(ui.network_error_try_again);
        } finally {
            confirmResetBtn.disabled = false;
            confirmResetBtn.innerHTML = ui.confirm_reset + ' <i class="fas fa-check-circle"></i>';
        }
    });
});

