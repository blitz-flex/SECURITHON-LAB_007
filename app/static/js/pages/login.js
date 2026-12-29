import { getPasskey } from '../utils/passkeys.js';
import { completeSignIn } from '../utils/signIn.js?v=2';
import { celebrate } from '../utils/liveRange.js?v=6';
import { isValidPassword } from '../utils/passwordPolicy.js';
import {
    busy, byId, clearErrorsOnInput, fieldError, formAlert, passwordRules, passwordToggles, resendTimer,
    revealPassword, validate,
} from '../utils/authForm.js?v=1';

/* ═══════════════════════════════════════════════════════════
   SECURITHON LAB — LOGIN MODULE v3.0
   Password, second factor, passkey, Google and the forgotten password.
   ═══════════════════════════════════════════════════════════ */

// The server answers with a code or a sentence; the catalog has the words for both.
const errorText = (detail, fallback) => ui.errors[detail] || (typeof detail === 'string' && detail) || fallback;

function post(path, body) {
    return fetch('/api/v1/auth' + path, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
}

document.addEventListener('DOMContentLoaded', () => {
    const loginForm = byId('loginForm');
    if (!loginForm) return;

    const errorDiv = byId('errorMessage');
    const usernameInput = byId('username');
    const passwordInput = byId('password');
    const mfaGroup = byId('mfa-group');
    const mfaInput = byId('mfa_code');
    const mfaActions = byId('mfaActions');
    const submitBtn = byId('submitBtn');
    const title = byId('loginTitle');
    const subtitle = byId('loginSubtitle');
    const google = byId('google-login');
    const passkey = byId('passkey-login');
    const alternatives = byId('authAlternatives');
    const firstStepOnly = [
        byId('credentials-username-group'), byId('credentials-password-group'), byId('forgotRow'), byId('loginFooter'),
    ];
    const firstStep = { title: title.textContent, subtitle: subtitle.textContent, button: submitBtn.textContent.trim() };
    const mfaTimer = resendTimer(byId('mfaResend'));

    let isMfaStep = false;
    let googleMfa = false; // Google has signed the person in; only the second factor is left

    clearErrorsOnInput(document);
    passwordToggles();

    const showError = text => formAlert(errorDiv, text);

    // The "or" line goes away when there is nothing under it.
    function syncAlternatives() {
        alternatives.hidden = !alternatives.querySelector('a:not([hidden]), button:not([hidden])');
    }

    function requestSignIn(code) {
        const formData = new FormData();
        formData.append('username', usernameInput.value);
        formData.append('password', passwordInput.value);
        return fetch('/api/v1/auth/login/access-token', {
            method: 'POST', headers: code ? { 'X-MFA-Code': code } : {}, body: formData,
        });
    }

    async function completeLogin(data) {
        if (!await completeSignIn(data.expires_in, celebrate)) showError(ui.errors.SESSION_COOKIE_REFUSED);
    }

    function startMfaStep(detail) {
        isMfaStep = true;
        for (const element of firstStepOnly) element.hidden = true;
        if (google) google.hidden = true;
        mfaGroup.hidden = false;
        mfaActions.hidden = false;
        title.textContent = ui.two_factor_verification;
        subtitle.textContent = detail === 'MFA_REQUIRED_TOTP' ? ui.security_mfa_app_hint
            : detail === 'MFA_REQUIRED_EMAIL_UNAVAILABLE' ? ui.security_mfa_recovery_hint : ui.security_mfa_email_hint;
        submitBtn.textContent = ui.otp;
        // Only a mailed code can be sent again: an app sends nothing, and Google's sign-in would have to be repeated.
        const mailed = !googleMfa && detail !== 'MFA_REQUIRED_TOTP';
        byId('mfaResendRow').hidden = !mailed;
        if (mailed) mfaTimer.start();
        else mfaTimer.stop();
        syncAlternatives();
        mfaInput.value = '';
        fieldError(mfaInput);
        mfaInput.focus();
    }

    loginForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (submitBtn.disabled) return;
        showError('');
        const filled = isMfaStep
            ? validate([[mfaInput, mfaInput.value.trim() ? '' : ui.enter_the_code]])
            : validate([
                [usernameInput, usernameInput.value.trim() ? '' : ui.enter_your_username],
                [passwordInput, passwordInput.value ? '' : ui.enter_your_password],
            ]);
        if (!filled) return;

        busy(submitBtn, true);
        try {
            const response = googleMfa
                ? await post('/google/mfa', { code: mfaInput.value.trim() })
                : await requestSignIn(isMfaStep ? mfaInput.value.trim() : '');
            const data = await response.json();
            if (response.ok) {
                await completeLogin(data);
                return;
            }
            busy(submitBtn, false);
            const detail = typeof data.detail === 'string' ? data.detail : '';
            if (googleMfa && detail === 'GOOGLE_SIGN_IN_EXPIRED') {
                window.location.replace('/login?google=' + detail);
            } else if (detail.startsWith('MFA_REQUIRED')) {
                startMfaStep(detail);
            } else if (detail.startsWith('INVALID_MFA_CODE')) {
                mfaInput.value = '';
                fieldError(mfaInput, ui.errors.INVALID_MFA_CODE || ui.invalid_otp_code_please_check_your);
                mfaInput.focus();
            } else {
                showError(errorText(detail, ui.access_denied_check_credentials));
            }
        } catch (err) {
            showError(ui.telemetry_link_failure_try_again);
        } finally {
            busy(submitBtn, false);
        }
    });

    byId('mfaResend').addEventListener('click', async () => {
        showError('');
        mfaTimer.start();
        mfaInput.focus();
        try {
            const response = await requestSignIn('');
            const data = await response.json();
            if (response.ok) await completeLogin(data); // the second factor has been switched off meanwhile
            else if (data.detail === 'MFA_REQUIRED') formAlert(errorDiv, ui.code_sent_again, true);
            else if (String(data.detail).startsWith('MFA_REQUIRED')) startMfaStep(data.detail);
            else showError(errorText(data.detail, ui.access_denied_check_credentials));
        } catch {
            showError(ui.telemetry_link_failure_try_again);
        }
    });

    byId('mfaBack').addEventListener('click', () => {
        if (googleMfa) {
            window.location.assign('/login'); // Google's sign-in starts over
            return;
        }
        isMfaStep = false;
        mfaTimer.stop();
        mfaGroup.hidden = true;
        mfaActions.hidden = true;
        for (const element of firstStepOnly) element.hidden = false;
        if (google) google.hidden = false;
        title.textContent = firstStep.title;
        subtitle.textContent = firstStep.subtitle;
        submitBtn.textContent = firstStep.button;
        showError('');
        syncAlternatives();
        passwordInput.focus();
    });

    // Back from Google: the address says what happened, and the cookie carries the rest.
    async function finishGoogleSignIn(result) {
        history.replaceState(null, '', '/login');
        if (result === 'ok') {
            busy(submitBtn, true);
            try {
                const response = await fetch('/api/v1/auth/refresh', { method: 'POST' });
                if (response.ok) await completeLogin(await response.json());
                else showError(ui.errors.SESSION_COOKIE_REFUSED);
            } catch {
                showError(ui.telemetry_link_failure_try_again);
            } finally {
                busy(submitBtn, false);
            }
        } else if (result.startsWith('MFA_REQUIRED')) {
            googleMfa = true;
            startMfaStep(result);
        } else {
            showError(ui.errors[result] || ui.errors.GOOGLE_SIGN_IN_FAILED);
        }
    }

    // Leaving for Google takes a moment; a second press must not start over.
    google?.addEventListener('click', () => google.setAttribute('aria-disabled', 'true'));
    window.addEventListener('pageshow', () => google?.removeAttribute('aria-disabled'));

    if (window.PublicKeyCredential && window.isSecureContext) {
        passkey.hidden = false;
        passkey.addEventListener('click', async () => {
            busy(passkey, true);
            showError('');
            try {
                const request = async (step, body) => {
                    const response = await post('/passkey/' + step, body);
                    if (!response.ok) throw new Error('PASSKEY_INVALID');
                    return response.json();
                };
                const start = await request('options', {});
                const credential = await getPasskey(start.options);
                await completeLogin(await request('confirm', { challenge_id: start.challenge_id, credential }));
            } catch {
                showError(ui.security_passkey_error);
            } finally {
                busy(passkey, false);
            }
        });
    }
    syncAlternatives();

    // ── Forgotten password: two steps on the same card ──
    const loginView = byId('loginView');
    const resetView = byId('resetView');
    const resetStep1 = byId('resetStep1');
    const resetStep2 = byId('resetStep2');
    const accountInput = byId('resetAccountInput');
    const otpInput = byId('resetOtpInput');
    const factorInput = byId('reset-factor');
    const newPasswordInput = byId('newPasswordInput');
    const sendButton = byId('sendResetOtpBtn');
    const confirmButton = byId('confirmResetBtn');
    const sendAlert = byId('resetAlert');
    const resetMsg = byId('resetMsg');
    const resetTimer = resendTimer(byId('resetResend'));
    const updateRules = passwordRules(newPasswordInput, byId('newPasswordRules'));

    function showReset(open) {
        loginView.hidden = open;
        resetView.hidden = !open;
        resetTimer.stop();
        if (!open) return;
        for (const form of [resetStep1, resetStep2]) {
            form.reset();
            for (const input of form.querySelectorAll('input')) fieldError(input);
        }
        revealPassword(newPasswordInput, false);
        updateRules();
        formAlert(sendAlert);
        formAlert(resetMsg);
        resetStep1.hidden = false;
        resetStep2.hidden = true;
        accountInput.focus();
    }

    byId('forgotPasswordBtn').addEventListener('click', () => showReset(true));
    byId('resetBack').addEventListener('click', () => {
        showReset(false);
        byId('forgotPasswordBtn').focus();
    });

    /** True when the server took the request; otherwise the reason is written into `box`. */
    async function requestResetCode(box) {
        formAlert(box);
        try {
            const response = await post('/password-reset/request', { account: accountInput.value.trim() });
            if (response.ok) return true;
            formAlert(box, errorText((await response.json()).detail, ui.could_not_send_reset_otp));
        } catch {
            formAlert(box, ui.network_error_try_again);
        }
        return false;
    }

    resetStep1.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (sendButton.disabled) return;
        if (!validate([[accountInput, accountInput.value.trim() ? '' : ui.please_enter_your_username_or_email]])) return;
        busy(sendButton, true, ui.sending);
        const sent = await requestResetCode(sendAlert);
        busy(sendButton, false);
        if (!sent) return;
        resetStep1.hidden = true;
        resetStep2.hidden = false;
        resetTimer.start();
        otpInput.focus();
    });

    byId('resetResend').addEventListener('click', async () => {
        resetTimer.start();
        otpInput.focus();
        if (await requestResetCode(resetMsg)) formAlert(resetMsg, ui.code_requested_again, true);
    });

    resetStep2.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (confirmButton.disabled) return;
        formAlert(resetMsg);
        const code = otpInput.value.trim();
        const newPassword = newPasswordInput.value;
        if (!validate([
            [otpInput, code.length === 6 ? '' : ui.enter_a_valid_6_digit_otp],
            [factorInput, ''],
            [newPasswordInput, isValidPassword(newPassword) ? '' : ui.password_must_be_at_least_8],
        ])) return;

        busy(confirmButton, true, ui.resetting);
        try {
            const response = await post('/password-reset/confirm', {
                account: accountInput.value.trim(), code, new_password: newPassword,
                factor_code: factorInput.value.trim(),
            });
            const data = await response.json();
            if (response.ok) {
                showReset(false);
                passwordInput.value = newPassword;
                fieldError(passwordInput);
                formAlert(errorDiv, ui.password_reset_done, true);
                (usernameInput.value ? submitBtn : usernameInput).focus();
                return;
            }
            const field = {
                INVALID_OTP_CODE: otpInput, AUTHENTICATOR_CODE_REQUIRED: factorInput,
                PASSWORD_REQUIREMENTS: newPasswordInput,
            }[data.detail];
            const text = errorText(data.detail, ui.failed_to_reset_password);
            if (field) {
                fieldError(field, text);
                field.focus();
            } else {
                formAlert(resetMsg, text);
            }
        } catch {
            formAlert(resetMsg, ui.network_error_try_again);
        } finally {
            busy(confirmButton, false);
        }
    });

    const googleResult = new URLSearchParams(location.search).get('google');
    if (googleResult) finishGoogleSignIn(googleResult);
});
