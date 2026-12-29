const $ = id => document.getElementById(id);
const prefix = '/api/v1/users/me/security';
let overview;
let operation;
let pendingFactor;

async function api(path = '', method = 'GET', body) {
    const response = await fetch(prefix + path, {
        method, cache: 'no-store', headers: {
            'Content-Type': 'application/json',
        },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!response.ok) {
        const detail = (await response.json().catch(() => ({}))).detail;
        throw new Error(typeof detail === 'string' ? detail : 'SECURITY_REQUEST_FAILED');
    }
    return response.json();
}

function errorMessage(error) {
    return ui.errors[error.message] || ui.security_request_failed;
}

function showDialogError(error) {
    // The Google confirmation may have run out while the dialog was open.
    if (error.message === 'GOOGLE_REAUTH_REQUIRED') $('account-security-dialog-google').hidden = false;
    $('account-security-dialog-status').textContent = errorMessage(error);
}

function setStatus(message = '') {
    $('security-overview-status').textContent = message;
}

function button(text, run, danger = false) {
    const node = document.createElement('button');
    node.type = 'button';
    node.className = danger ? 'btn btn-danger' : 'btn btn-secondary';
    node.textContent = text;
    node.addEventListener('click', run);
    return node;
}

function sessionRow(title, detail, actions) {
    const item = document.createElement('li');
    const icon = document.createElement('span');
    icon.className = 'security-session-icon';
    icon.setAttribute('aria-hidden', 'true');
    const glyph = document.createElement('i');
    glyph.className = 'fas fa-laptop';
    icon.append(glyph);
    const identity = document.createElement('div');
    identity.className = 'security-session-identity';
    const heading = document.createElement('strong');
    const note = document.createElement('p');
    heading.textContent = title;
    note.className = 'settings-security-copy';
    note.textContent = detail;
    identity.append(heading, note);
    item.append(icon, identity, actions);
    return item;
}

function date(value) {
    return new Intl.DateTimeFormat(document.documentElement.lang, { dateStyle: 'medium', timeStyle: 'short' })
        .format(new Date(value));
}

function deviceName(agent) {
    const browser = [
        [/Edg\//, 'Edge'], [/Firefox\//, 'Firefox'], [/Chrome\//, 'Chrome'],
        [/Safari\//, 'Safari'],
    ].find(([pattern]) => pattern.test(agent))?.[1] || ui.security_device;
    const platform = [
        [/Android/, 'Android'], [/iPhone|iPad/, 'iOS'], [/Windows/, 'Windows'],
        [/Macintosh/, 'macOS'], [/Linux/, 'Linux'],
    ].find(([pattern]) => pattern.test(agent))?.[1];
    return [browser, platform].filter(Boolean).join(' · ');
}

function signOut() {
    localStorage.clear();
    window.location.replace('/login');
}

const profileFields = ['avatar', 'bio', 'links'];

function updateProfileVisibility() {
    $('security-profile-fields').hidden = !$('security-profile-visible').checked || $('security-use-alias').checked;
    $('security-alias-field').hidden = !$('security-use-alias').checked;
}

function showGoogleMessage(text, state) {
    const message = $('security-google-message');
    message.dataset.state = state;
    message.textContent = text;
}

function renderGoogle(data) {
    const { available, linked } = data.google;
    $('security-google-card').hidden = !available && !linked;
    const status = $('security-google-status');
    status.textContent = linked ? ui.security_google_connected : ui.security_google_not_connected;
    status.dataset.state = linked ? 'active' : 'inactive';
    $('security-google-description').textContent = !linked ? ui.security_google_intro
        : data.has_password ? ui.security_google_linked_note : ui.security_google_only;
    $('security-google-connect').hidden = linked || !available;
    $('security-google-disconnect').hidden = !linked;
}

function showGoogleConfirmed() {
    $('account-security-dialog-google').hidden = true;
    $('account-security-dialog-status').textContent = ui.security_google_confirmed;
}

// Sign in to Google again in a pop-up; the result arrives on the channel below.
function confirmWithGoogle() {
    const status = $('account-security-dialog-status');
    // Opened by the click itself, or the browser blocks it.
    const popup = window.open('', 'securithon-google', 'popup,width=480,height=640');
    if (!popup) {
        status.textContent = ui.security_google_popup_blocked;
        return;
    }
    status.textContent = ui.security_google_waiting;
    api('/google/reauth', 'POST').then(({ url }) => popup.location.replace(url)).catch(error => {
        popup.close();
        status.textContent = errorMessage(error);
    });
}

function render(data) {
    renderGoogle(data);
    const sessionList = $('security-session-list');
    sessionList.replaceChildren(...data.sessions.map(session => {
        const title = deviceName(session.device) + (session.current ? ' · ' + ui.security_current_session : '');
        const revoke = button(ui.security_end_session, async () => {
            revoke.disabled = true;
            try {
                const result = await api('/sessions/' + encodeURIComponent(session.id), 'DELETE');
                if (result.signed_out) signOut();
                else window.dispatchEvent(new Event('security:reload'));
            } catch (error) {
                setStatus(errorMessage(error));
                revoke.disabled = false;
            }
        });
        return sessionRow(title, ui.security_last_active.replace('{time}', date(session.last_active)), revoke);
    }));
    sessionList.hidden = !data.sessions.length;
    $('security-sessions-empty').hidden = !!data.sessions.length;
    $('security-session-summary').textContent = ui.security_session_summary.replace('{count}', data.sessions.length);
    $('security-profile-summary').textContent = data.privacy.profile_visible && !data.privacy.alias
        ? ui.security_profile_shown : ui.security_profile_hidden;
    $('security-profile-visible').checked = data.privacy.profile_visible;
    $('security-use-alias').checked = !!data.privacy.alias;
    $('security-alias').value = data.privacy.alias || '';
    for (const field of profileFields) {
        $('security-show-' + field).checked = data.privacy[field + '_visible'];
    }
    updateProfileVisibility();
    for (const id of ['security-profile-visible', 'security-use-alias',
        'security-privacy-save', 'security-export', 'security-delete-account']) {
        $(id).disabled = id === 'security-delete-account' && data.account_deletion_disabled;
    }
}

export async function loadAccountSecurity() {
    if (!$('security-overview-status')) return;
    try {
        overview = await api();
        render(overview);
        setStatus();
    } catch (error) {
        setStatus(errorMessage(error));
    }
}

// An account without a password shows the Google step wherever a password would be asked.
function configureDialog({ password = true, google = password, factor = overview?.method, knownPassword = '',
    codeLabel = '', submitLabel = '' } = {}) {
    const passwordless = overview?.has_password === false;
    const form = $('account-security-dialog-form');
    form.reset();
    const label = form.querySelector('label[for="account-security-dialog-code"]');
    label.dataset.default ||= label.textContent;
    label.textContent = codeLabel || label.dataset.default;
    $('account-security-dialog-status').textContent = '';
    $('account-security-dialog-instructions').hidden = true;
    $('account-security-dialog-password-field').hidden = !password || passwordless;
    $('account-security-dialog-google').hidden = !google || !passwordless;
    const passwordInput = $('account-security-dialog-password');
    passwordInput.required = password && !passwordless;
    passwordInput.value = knownPassword;
    $('account-security-dialog-code-field').hidden = !factor;
    $('account-security-dialog-code').required = !!factor;
    $('account-security-dialog-send').hidden = factor !== 'email';
    const submit = $('account-security-dialog-submit');
    submit.hidden = false;
    submit.disabled = false;
    submit.classList.remove('btn-danger');
    submit.classList.add('settings-security-cta');
    submit.textContent = submitLabel || ui.security_continue;
}

function openDialog(title, run, options = {}) {
    operation = run;
    configureDialog(options);
    $('account-security-dialog-title').textContent = title;
    if (options.danger) {
        const submit = $('account-security-dialog-submit');
        submit.classList.replace('settings-security-cta', 'btn-danger');
        submit.textContent = title;
    }
    if (options.instructions) {
        const instructions = $('account-security-dialog-instructions');
        instructions.textContent = options.instructions;
        instructions.hidden = false;
    }
    $('account-security-dialog').showModal();
    if (!$('account-security-dialog-google').hidden) {
        api('/google/reauth').then(({ confirmed }) => { if (confirmed) showGoogleConfirmed(); }).catch(() => {});
    }
}

// Takes the person to the password form once the dialog has closed and handed the focus back.
function showPasswordForm() {
    $('account-security-dialog').addEventListener('close', () => {
        const field = $('new-password-input');
        field.focus({ preventScroll: true });
        field.scrollIntoView({ block: 'center' });
    }, { once: true });
}

// Without a password Google is the only way in, so disconnecting it starts with setting one.
function disconnectGoogle() {
    if (overview?.has_password === false) {
        openDialog(ui.security_google_disconnect, showPasswordForm, {
            password: false, factor: '', instructions: ui.security_google_only, submitLabel: ui.security_set_password,
        });
        return;
    }
    openDialog(ui.security_google_disconnect, async data => {
        await api('/google/unlink', 'POST', data);
        showGoogleMessage(ui.security_google_unlinked_done, 'saved');
    }, { danger: true });
}

// Resolves to the second-factor code ('' if none is needed), or null if the person closes the dialog.
export async function requestSecurityFactor(password) {
    const current = overview = await api();
    const google = !current.has_password && !(await api('/google/reauth')).confirmed;
    if (!current.method && !google) return '';
    return new Promise(resolve => {
        pendingFactor = resolve;
        openDialog(ui.security_confirm_identity, async ({ code }) => {
            if (google && !(await api('/google/reauth')).confirmed) throw new Error('GOOGLE_REAUTH_REQUIRED');
            pendingFactor = null;
            resolve(code);
        }, { password: false, google, factor: current.method, knownPassword: password });
    });
}

// Resolves to the updated profile once the code from the new address is accepted, or to null.
export function requestEmailCode(address) {
    return new Promise(resolve => {
        let profile = null;
        openDialog(ui.security_confirm_email, async ({ code }) => {
            profile = await api('/email/confirm', 'POST', { email: address, code });
        }, {
            password: false, factor: 'new-address', codeLabel: ui.security_email_code,
            instructions: ui.security_confirm_email_note.replace('{email}', () => address),
        });
        $('account-security-dialog').addEventListener('close', () => resolve(profile), { once: true });
    });
}

export function initAccountSecurity() {
    const dialog = $('account-security-dialog');
    if (!dialog) return;
    window.addEventListener('security:reload', loadAccountSecurity);
    $('account-security-dialog-google-button').addEventListener('click', confirmWithGoogle);
    new BroadcastChannel('securithon-google').addEventListener('message', ({ data }) => {
        if (!dialog.open) return;
        if (data === 'ok') showGoogleConfirmed();
        else $('account-security-dialog-status').textContent = ui.errors[data] || ui.errors.GOOGLE_SIGN_IN_FAILED;
    });
    $('security-google-connect').addEventListener('click', () => openDialog(ui.security_google_connect, async data => {
        const { url } = await api('/google/link', 'POST', data);
        window.location.assign(url);
        return true; // stay open until the browser leaves
    }));
    $('security-google-disconnect').addEventListener('click', disconnectGoogle);
    // Back from connecting an account: the address says how it went.
    const result = new URLSearchParams(location.search).get('google');
    if (result) {
        history.replaceState(null, '', location.pathname);
        showGoogleMessage(result === 'ok' ? ui.security_google_linked_done
            : ui.errors[result] || ui.errors.GOOGLE_SIGN_IN_FAILED, result === 'ok' ? 'saved' : 'error');
    }
    $('account-security-dialog-close').addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => {
        operation = null;
        pendingFactor?.(null);
        pendingFactor = null;
        configureDialog();
    });
    $('account-security-dialog-send').addEventListener('click', async event => {
        const target = event.currentTarget;
        target.disabled = true;
        try {
            await api('/email-code', 'POST', { password: $('account-security-dialog-password').value });
            $('account-security-dialog-status').textContent = ui.security_code_sent;
        } catch (error) {
            showDialogError(error);
        } finally {
            target.disabled = false;
        }
    });
    $('account-security-dialog-form').addEventListener('submit', async event => {
        event.preventDefault();
        const submit = $('account-security-dialog-submit');
        if (!operation || submit.disabled) return;
        submit.disabled = true;
        try {
            const keep = await operation({
                password: $('account-security-dialog-password').value,
                code: $('account-security-dialog-code').value.trim(),
            });
            if (!keep) {
                dialog.close();
                await loadAccountSecurity();
            }
        } catch (error) {
            showDialogError(error);
        } finally {
            submit.disabled = false;
        }
    });

    $('security-use-alias').addEventListener('change', updateProfileVisibility);
    $('security-profile-visible').addEventListener('change', updateProfileVisibility);
    const privacyStatus = $('security-privacy-status');
    $('security-privacy-form').addEventListener('input', () => {
        privacyStatus.textContent = '';
    });
    $('security-privacy-form').addEventListener('submit', async event => {
        event.preventDefault();
        const save = $('security-privacy-save');
        save.disabled = true;
        privacyStatus.textContent = '';
        try {
            await api('/privacy', 'PUT', {
                profile_visible: $('security-profile-visible').checked,
                ...Object.fromEntries(profileFields.map(field => [field + '_visible', $('security-show-' + field).checked])),
                use_alias: $('security-use-alias').checked,
                alias: $('security-alias').value.trim(),
            });
            await loadAccountSecurity();
            privacyStatus.dataset.state = 'saved';
            privacyStatus.textContent = ui.security_privacy_saved;
        } catch (error) {
            privacyStatus.dataset.state = 'error';
            privacyStatus.textContent = errorMessage(error);
        } finally {
            save.disabled = false;
        }
    });

    $('security-export').addEventListener('click', () => openDialog(ui.security_export, async data => {
        const account = await api('/export', 'POST', data);
        const file = new Blob([JSON.stringify(account, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(file);
        const link = document.createElement('a');
        link.href = url;
        link.download = 'securithon-account.json';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }));
    $('security-delete-account').addEventListener('click', () => openDialog(ui.security_delete_account, async data => {
        await api('/delete', 'POST', data);
        signOut();
        return true;
    }, { instructions: ui.security_delete_confirmation, danger: true }));
}
