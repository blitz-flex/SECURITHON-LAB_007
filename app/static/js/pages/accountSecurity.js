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

function render(data) {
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

function configureDialog({ password = true, factor = overview?.method, knownPassword = '', codeLabel = '' } = {}) {
    const form = $('account-security-dialog-form');
    form.reset();
    const label = form.querySelector('label[for="account-security-dialog-code"]');
    label.dataset.default ||= label.textContent;
    label.textContent = codeLabel || label.dataset.default;
    $('account-security-dialog-status').textContent = '';
    $('account-security-dialog-instructions').hidden = true;
    $('account-security-dialog-password-field').hidden = !password;
    const passwordInput = $('account-security-dialog-password');
    passwordInput.required = password;
    passwordInput.value = knownPassword;
    $('account-security-dialog-code-field').hidden = !factor;
    $('account-security-dialog-code').required = !!factor;
    $('account-security-dialog-send').hidden = factor !== 'email';
    const submit = $('account-security-dialog-submit');
    submit.hidden = false;
    submit.disabled = false;
    submit.classList.remove('btn-danger');
    submit.classList.add('settings-security-cta');
    submit.textContent = ui.security_continue;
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
}

export async function requestSecurityFactor(password) {
    const current = await api();
    if (!current.method) return '';
    return new Promise(resolve => {
        pendingFactor = resolve;
        openDialog(ui.security_confirm_identity, ({ code }) => {
            pendingFactor = null;
            resolve(code);
        }, { password: false, factor: current.method, knownPassword: password });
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
            $('account-security-dialog-status').textContent = errorMessage(error);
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
            $('account-security-dialog-status').textContent = errorMessage(error);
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
