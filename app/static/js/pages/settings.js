/**
 * Settings Page Entry Point
 */
import { $ } from '../utils/dom.js';
import { requestMentorPrivacy } from '../utils/mentorPrivacy.js';
import { initAccountSecurity, loadAccountSecurity, requestSecurityFactor } from './accountSecurity.js';

const sections = {
    'profile': { title: ui.public_profile, desc: ui.manage_how_you_appear_in_the },
    'security': { title: ui.security_access, desc: ui.password_and_multi_factor_authentication },
    'notifications': { title: ui.notifications_alerts, desc: ui.manage_your_email_and_in_app },
};
const tabRoutes = {
    profile: '/settings/profile',
    security: '/settings/security',
    notifications: '/settings/notifications',
};
const routeTabs = Object.fromEntries(Object.entries(tabRoutes).map(([tab, route]) => [route, tab]));

let openCustomSelect = null;
let settingsBaseline = null;
let suppressDirtyCheck = false;
const profileDetailFields = {
    profile_bio: '#profile-bio-input',
    github_url: '#github-url-input',
    portfolio_url: '#portfolio-url-input',
};
const savedProfileDetails = {};

function readProfileDetails() {
    return Object.fromEntries(Object.entries(profileDetailFields).map(([key, selector]) => [key, $(selector).value.trim()]));
}

function collectFormState() {
    return {
        displayName: $('#display-name-input')?.value?.trim() || '',
        email: $('#email-input')?.value?.trim() || '',
        specialization: $('#specialization-input')?.value || 'Red Team / Pentesting',
        ...readProfileDetails(),
    };
}

function captureSettingsBaseline() {
    settingsBaseline = { ...collectFormState(), ...savedProfileDetails };
    updateDirtyState();
}

function updateDirtyState() {
    const bar = document.getElementById('settings-action-bar');
    if (!bar || suppressDirtyCheck || !settingsBaseline) return;
    const current = collectFormState();
    const dirty = JSON.stringify(current) !== JSON.stringify(settingsBaseline);
    const emailPassword = $('#email-confirm-password');
    if (emailPassword) {
        emailPassword.hidden = current.email === settingsBaseline.email;
        if (emailPassword.hidden) emailPassword.value = '';
    }
    bar.classList.toggle('is-visible', dirty);
    bar.setAttribute('aria-hidden', dirty ? 'false' : 'true');
    if (openCustomSelect?.trigger && openCustomSelect?.options) {
        positionCustomSelect(openCustomSelect.trigger, openCustomSelect.options);
    }
}

function markSettingsDirty() {
    if (!suppressDirtyCheck) updateDirtyState();
}

function runWithoutDirtyTracking(fn) {
    suppressDirtyCheck = true;
    try {
        fn();
    } finally {
        suppressDirtyCheck = false;
        captureSettingsBaseline();
    }
}

function initSettingsDirtyTracking() {
    ['#display-name-input', '#email-input', ...Object.values(profileDetailFields)].forEach((sel) => {
        const el = document.querySelector(sel);
        el?.addEventListener('input', () => {
            markSettingsDirty();
        });
        el?.addEventListener('change', markSettingsDirty);
    });
}



const PASSWORD_RULES = {
    length: (v) => v.length >= 8,
    letter: (v) => /[a-zA-Z]/.test(v),
    digit: (v) => /\d/.test(v),
};

function evaluatePassword(password) {
    const checks = {
        length: PASSWORD_RULES.length(password),
        letter: PASSWORD_RULES.letter(password),
        digit: PASSWORD_RULES.digit(password),
    };
    const met = Object.values(checks).filter(Boolean).length;
    let level = 'weak';
    if (met === 3 && password.length >= 12) level = 'strong';
    else if (met === 3) level = 'good';
    else if (met >= 2) level = 'fair';

    return { checks, met, level, valid: met === 3 };
}

function updatePasswordStrengthUI() {
    const pass1 = $('#new-password-input');
    const pass2 = $('#verify-password-input');
    const wrap = $('#password-strength-wrap');
    const fill = $('#password-strength-fill');
    const hint = $('#password-match-hint');
    const requirements = document.querySelectorAll('#password-requirements li');

    if (!pass1) return;

    const value = pass1.value;
    const hasInput = value.length > 0;

    if (wrap) wrap.hidden = !hasInput;
    if (hasInput && fill) {
        const { level, met } = evaluatePassword(value);
        fill.dataset.level = level;
        fill.style.width = `${(met / 3) * 100}%`;
    }

    requirements.forEach((li) => {
        const rule = li.getAttribute('data-rule');
        if (rule && PASSWORD_RULES[rule]) {
            li.classList.toggle('met', PASSWORD_RULES[rule](value));
        }
    });

    if (hint) {
        if (!hasInput && !pass2?.value) {
            hint.textContent = '';
            hint.className = 'form-hint';
        } else if (!pass2?.value) {
            hint.textContent = ui.re_enter_your_new_password_below;
            hint.className = 'form-hint';
        } else if (value === pass2.value) {
            hint.textContent = ui.passwords_match;
            hint.className = 'form-hint is-match';
        } else {
            hint.textContent = ui.passwords_do_not_match;
            hint.className = 'form-hint is-mismatch';
        }
    }

    pass1.classList.toggle('is-invalid', hasInput && !evaluatePassword(value).valid);
    if (pass2) {
        const confirmInvalid = pass2.value.length > 0 && value !== pass2.value;
        pass2.classList.toggle('is-invalid', confirmInvalid);
    }
}

function showPasswordFormError(message) {
    const el = $('#password-form-error');
    if (!el) return;
    el.textContent = message;
    el.hidden = !message;
}

function clearPasswordFormError() {
    showPasswordFormError('');
}

function validatePasswordForm() {
    const curr = $('#current-password-input');
    const pass1 = $('#new-password-input');
    const pass2 = $('#verify-password-input');
    const a = pass1.value;
    const b = pass2.value;
    if (!curr.value) {
        return { ok: false, message: ui.current_password_is_required };
    }
    if (!a || !b) {
        return { ok: false, message: ui.enter_and_confirm_your_new_password };
    }
    if (a !== b) {
        return { ok: false, message: ui.passwords_do_not_match };
    }
    if (!evaluatePassword(a).valid) {
        return { ok: false, message: ui.password_must_be_at_least_8 };
    }
    return { ok: true };
}

function resetPasswordFields() {
    const form = $('#security-password-form');
    if (!form) return;
    form.reset();
    delete form.dataset.dirty;
    clearPasswordFormError();
    updatePasswordStrengthUI();
}

async function submitSecurityPassword(event) {
    event.preventDefault();
    const button = $('#security-password-submit');
    if (button.disabled) return;
    const validation = validatePasswordForm();
    if (!validation.ok) {
        showPasswordFormError(validation.message);
        return;
    }

    button.disabled = true;
    clearPasswordFormError();
    try {
        const factor = await requestSecurityFactor($('#current-password-input').value);
        if (factor === null) return;
        const response = await fetch('/api/v1/users/me', {
            method: 'PUT',
            headers: authHeaders(),
            body: JSON.stringify({
                password: $('#new-password-input').value,
                current_password: $('#current-password-input').value,
                security_code: factor,
            }),
        });
        if (!response.ok) {
            showPasswordFormError(parseApiDetail(await response.json(), ui.settings_password_change_error));
            return;
        }
        resetPasswordFields();
        localStorage.clear();
        window.location.replace('/login');
    } catch {
        showPasswordFormError(ui.settings_password_change_error);
    } finally {
        button.disabled = false;
    }
}

async function signOutAllSessions(event) {
    const button = event.currentTarget;
    if (button.disabled || !window.confirm(ui.settings_sign_out_all_confirm)) return;
    const error = $('#security-sessions-error');
    error.hidden = true;
    button.disabled = true;
    try {
        const response = await fetch('/api/v1/auth/logout/all', { method: 'POST', headers: authHeaders() });
        if (!response.ok) throw new Error('Session revocation failed');
        localStorage.clear();
        window.location.replace('/login');
    } catch {
        error.textContent = ui.settings_sign_out_all_error;
        error.hidden = false;
        button.disabled = false;
    }
}

function bindPasswordVisibility(inputId, buttonId) {
    const input = document.getElementById(inputId);
    const btn = document.getElementById(buttonId);
    if (!input || !btn || btn.dataset.bound === '1') return;
    btn.dataset.bound = '1';

    btn.addEventListener('click', () => {
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        btn.setAttribute('aria-label', show ? ui.hide_password : ui.show_password);
        const icon = btn.querySelector('i');
        if (icon) icon.className = show ? 'fas fa-eye-slash' : 'fas fa-eye';
    });
}

let mfaFocusRestore = null;
let mfaSetupInProgress = false;

function getMfaCodeValue() {
    return (document.getElementById('mfa-code-input')?.value || '').replace(/\D/g, '').slice(0, 6);
}

function tryAutoVerifyMfaCode() {
    if (getMfaCodeValue().length === 6) verifyMfaCode();
}

function trapMfaFocus() {
    const modal = document.getElementById('mfa-setup-modal');
    const panel = modal?.querySelector('.mfa-modal-panel');
    if (!modal || !panel) return;

    mfaFocusRestore = document.activeElement;
    const focusable = panel.querySelectorAll(
        'button:not([disabled]), input:not([disabled]), summary, [tabindex]:not([tabindex="-1"])'
    );
    if (focusable.length) focusable[0].focus();

    modal._mfaFocusTrap = (e) => {
        if (e.key !== 'Tab' || !modal.classList.contains('show')) return;
        const items = [...panel.querySelectorAll(
            'button:not([disabled]), input:not([disabled]), summary'
        )];
        if (!items.length) return;
        const first = items[0];
        const last = items[items.length - 1];
        if (e.shiftKey && document.activeElement === first) {
            e.preventDefault();
            last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault();
            first.focus();
        }
    };
    modal.addEventListener('keydown', modal._mfaFocusTrap);
}

function releaseMfaFocus() {
    const modal = document.getElementById('mfa-setup-modal');
    if (modal?._mfaFocusTrap) {
        modal.removeEventListener('keydown', modal._mfaFocusTrap);
        delete modal._mfaFocusTrap;
    }
    if (mfaFocusRestore?.focus) {
        try { mfaFocusRestore.focus(); } catch { /* ignore */ }
    }
    mfaFocusRestore = null;
}

function setMfaModalOpen(isOpen) {
    mountMfaModalPortal();
    const modal = document.getElementById('mfa-setup-modal');
    if (!modal) return;
    modal.classList.toggle('show', isOpen);
    modal.setAttribute('aria-hidden', isOpen ? 'false' : 'true');
    document.body.classList.toggle('settings-modal-open', isOpen);
    if (isOpen) trapMfaFocus();
    else releaseMfaFocus();
}

function showMfaModalError(message) {
    const el = document.getElementById('mfa-modal-error');
    if (!el) return;
    el.textContent = message || '';
    el.hidden = !message;
}

function parseApiDetail(data, fallback = ui.request_failed) {
    if (!data?.detail) return fallback;
    const d = data.detail;
    if (typeof d === 'string') return ui.errors[d] || d;
    if (Array.isArray(d)) return d.map((x) => x.msg || String(x)).join(', ');
    return fallback;
}

function authHeaders() {
    const token = localStorage.getItem('token');
    return token
        ? { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }
        : { 'Content-Type': 'application/json' };
}

let securityActivityRequest;
let mentorPrivacyRequest;

function loadMentorPrivacy() {
    const toggle = $('#mentor-history-enabled');
    const remove = $('#mentor-history-delete');
    const status = $('#mentor-privacy-status');
    if (!toggle || !remove || !status) return;

    async function update(method = 'GET') {
        if (mentorPrivacyRequest) return;
        const previous = method === 'PUT' ? !toggle.checked : toggle.checked;
        toggle.disabled = remove.disabled = true;
        status.textContent = ui.mentor_privacy_loading;
        mentorPrivacyRequest = requestMentorPrivacy(method, toggle.checked);
        try {
            const privacy = await mentorPrivacyRequest;
            toggle.checked = privacy.enabled;
            status.textContent = method === 'DELETE' ? ui.mentor_privacy_deleted
                : privacy.enabled ? ui.mentor_privacy_on : ui.mentor_privacy_off;
            toggle.disabled = remove.disabled = false;
        } catch {
            toggle.checked = previous;
            status.textContent = ui.mentor_privacy_error;
            toggle.disabled = method === 'GET';
            remove.disabled = false;
        } finally {
            mentorPrivacyRequest = null;
        }
    }

    toggle.onchange = () => update('PUT');
    remove.onclick = () => {
        if (window.confirm(ui.mentor_privacy_confirm)) update('DELETE');
    };
    update();
}

async function loadSecurityActivity() {
    const list = $('#security-activity-list');
    const status = $('#security-activity-status');
    if (!list || !status) return;
    securityActivityRequest?.abort();
    const request = new AbortController();
    securityActivityRequest = request;
    if (list.hidden) status.textContent = ui.security_activity_loading;
    try {
        const response = await fetch('/api/v1/users/me/security-events', {
            headers: authHeaders(), signal: request.signal,
        });
        if (!response.ok) throw new Error('Security history unavailable');
        const events = await response.json();
        if (request.signal.aborted) return;
        const lang = document.documentElement.lang;
        const dates = new Intl.DateTimeFormat(lang, { dateStyle: 'medium', timeStyle: 'short' });
        const formatDate = (date) => lang === 'ka' && !dates.resolvedOptions().locale.startsWith('ka')
            ? `${date.getDate()} ${ui.months[date.getMonth()]} ${date.getFullYear()}, ${date.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`
            : dates.format(date);
        const rows = [];
        for (const event of events) {
            if (!Object.hasOwn(ui.security_activity_events, event.action)) continue;
            const date = new Date(event.occurred_at + 'Z');
            if (!Number.isFinite(date.getTime())) continue;
            const row = document.createElement('li');
            const label = document.createElement('strong');
            const time = document.createElement('time');
            label.textContent = ui.security_activity_events[event.action];
            time.dateTime = date.toISOString();
            time.textContent = formatDate(date);
            row.append(label, time);
            rows.push(row);
        }
        list.replaceChildren(...rows);
        list.hidden = rows.length === 0;
        status.textContent = list.hidden ? ui.security_activity_empty : '';
    } catch {
        if (!request.signal.aborted) status.textContent = ui.security_activity_error;
    }
}

async function refreshMfaStatusFromServer() {
    const token = localStorage.getItem('token');
    if (!token) return;
    try {
        const res = await fetch('/api/v1/users/me', { headers: { Authorization: `Bearer ${token}` } });
        if (!res.ok) return;
        const user = await res.json();
        const saved = JSON.parse(localStorage.getItem('seclab_settings') || '{}');
        saved.twoFactorEnabled = !!user.is_mfa_enabled;
        localStorage.setItem('seclab_settings', JSON.stringify(saved));
        updateMfaUI(!!user.is_mfa_enabled);
        document.dispatchEvent(new CustomEvent('userLoaded', { detail: user }));
    } catch (e) {
        console.error('Failed to refresh MFA status:', e);
    }
}

function setMfaToggleLoading(loading) {
    const btn = document.getElementById('mfa-toggle-btn');
    if (!btn) return;
    btn.disabled = !!loading;
    if (loading) btn.setAttribute('aria-busy', 'true');
    else btn.removeAttribute('aria-busy');
}

function initSecurityPage() {
    const form = $('#security-password-form');
    form?.addEventListener('input', () => {
        clearPasswordFormError();
        updatePasswordStrengthUI();
        if (Array.from(form.querySelectorAll('input')).some(input => input.value)) form.dataset.dirty = 'true';
        else delete form.dataset.dirty;
    });
    form?.addEventListener('submit', submitSecurityPassword);
    $('#security-sign-out-all')?.addEventListener('click', signOutAllSessions);

    bindPasswordVisibility('current-password-input', 'toggle-current-password');
    bindPasswordVisibility('new-password-input', 'toggle-new-password');
    bindPasswordVisibility('verify-password-input', 'toggle-verify-password');
    bindPasswordVisibility('mfa-disable-password', 'toggle-mfa-disable-password');

    initMfaFlow();
    initAccountSecurity();
    window.addEventListener('security:activity-updated', loadSecurityActivity);
}

function mountMfaModalPortal() {
    const modal = document.getElementById('mfa-setup-modal');
    if (modal && modal.parentElement !== document.body) {
        document.body.appendChild(modal);
    }
}

function setMfaSetupPhase(phase) {
    const loading = document.getElementById('mfa-setup-loading');
    const body = document.getElementById('mfa-setup-body');
    const success = document.getElementById('mfa-setup-success');
    const header = document.querySelector('#mfa-setup-modal .mfa-modal-header');

    if (loading) loading.hidden = phase !== 'loading';
    if (body) body.hidden = phase !== 'ready';
    if (success) success.hidden = phase !== 'success';
    if (header) header.hidden = phase === 'success';

    mfaSetupInProgress = phase === 'ready';
}

function initMfaFlow() {
    if (document.body.dataset.mfaBound === '1') return;
    document.body.dataset.mfaBound = '1';

    mountMfaModalPortal();

    document.getElementById('mfa-toggle-btn')?.addEventListener('click', toggleMfa);
    $('#mfa-disable-form')?.addEventListener('submit', disableMfa);
    $('#mfa-disable-cancel')?.addEventListener('click', () => {
        closeMfaDisableForm();
        $('#mfa-toggle-btn')?.focus();
    });
    document.getElementById('mfa-modal-close')?.addEventListener('click', () => closeMfaModal());
    document.getElementById('mfa-modal-cancel')?.addEventListener('click', () => closeMfaModal());
    document.getElementById('mfa-modal-verify')?.addEventListener('click', () => verifyMfaCode());

    const modal = document.getElementById('mfa-setup-modal');

    modal?.addEventListener('click', (e) => {
        if (e.target === modal) closeMfaModal();
    });
    modal?.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') closeMfaModal();
    });

    const codeInput = document.getElementById('mfa-code-input');
    codeInput?.addEventListener('input', (e) => {
        e.target.value = e.target.value.replace(/\D/g, '').slice(0, 6);
        showMfaModalError('');
    });
    codeInput?.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && getMfaCodeValue().length === 6) {
            e.preventDefault();
            verifyMfaCode();
        }
    });
    codeInput?.addEventListener('paste', (e) => {
        e.preventDefault();
        const pasted = (e.clipboardData || window.clipboardData).getData('text').replace(/\D/g, '').slice(0, 6);
        e.target.value = pasted;
        showMfaModalError('');
    });

}

function setCustomSelectValue(wrapper, value) {
    if (!wrapper || value == null || value === '') return;

    const hidden = wrapper.querySelector('input[type="hidden"]');
    const display = wrapper.querySelector('.custom-select-value');
    if (!hidden) return;

    const esc = (v) => (window.CSS?.escape ? CSS.escape(v) : v);
    const match = wrapper.querySelector(`.custom-option[data-value="${esc(value)}"]`);

    hidden.value = value;
    if (display) {
        if (match) {
            display.innerHTML = match.innerHTML;
        } else {
            display.textContent = value;
        }
    }
    wrapper.querySelectorAll('.custom-option').forEach(opt => {
        opt.classList.toggle('selected', opt.getAttribute('data-value') === value);
    });
}


function setSpecialization(value) {
    setCustomSelectValue($('#specialization-wrapper'), value);
}

function actionBarVisibleInset() {
    const bar = document.getElementById('settings-action-bar');
    if (!bar?.classList.contains('is-visible')) return 0;
    const rect = bar.getBoundingClientRect();
    return rect.height > 0 ? rect.height + 12 : 0;
}

function positionCustomSelect(trigger, options) {
    if (!trigger || !options) return;

    options.classList.remove('open-up');
    const menuHeight = options.scrollHeight || 240;
    const rect = trigger.getBoundingClientRect();
    const scrollRoot = $('.settings-scroll') || document.documentElement;
    const scrollRect = scrollRoot.getBoundingClientRect();
    const bottomLimit = scrollRect.bottom - actionBarVisibleInset();
    const spaceBelow = bottomLimit - rect.bottom;
    const spaceAbove = rect.top - scrollRect.top;

    if (spaceBelow < menuHeight + 12 && spaceAbove > spaceBelow) {
        options.classList.add('open-up');
    }
}

function closeCustomSelect(trigger, options, wrapper) {
    options?.classList.remove('show', 'open-up');
    trigger?.classList.remove('open');
    trigger?.setAttribute('aria-expanded', 'false');
    wrapper?.classList.remove('is-open');
    if (openCustomSelect?.wrapper === wrapper) openCustomSelect = null;
}

function closeAllCustomSelects() {
    document.querySelectorAll('.custom-select-wrapper.is-open').forEach(wrapper => {
        closeCustomSelect(
            wrapper.querySelector('.custom-select-trigger'),
            wrapper.querySelector('.custom-options'),
            wrapper
        );
    });
}

function initCustomSelects() {
    document.querySelectorAll('.custom-select-wrapper').forEach(wrapper => {
        if (wrapper.dataset.bound === '1') return;
        wrapper.dataset.bound = '1';

        const trigger = wrapper.querySelector('.custom-select-trigger');
        const options = wrapper.querySelector('.custom-options');
        if (!trigger || !options) return;

        trigger.addEventListener('click', (e) => {
            e.stopPropagation();
            const willOpen = !options.classList.contains('show');
            closeAllCustomSelects();
            if (willOpen) {
                options.classList.add('show');
                trigger.classList.add('open');
                trigger.setAttribute('aria-expanded', 'true');
                wrapper.classList.add('is-open');
                positionCustomSelect(trigger, options);
                openCustomSelect = { trigger, options, wrapper };
            }
        });

        trigger.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                trigger.click();
            } else if (e.key === 'Escape') {
                closeCustomSelect(trigger, options, wrapper);
            }
        });

        options.querySelectorAll('.custom-option').forEach(option => {
            option.addEventListener('click', (e) => {
                e.stopPropagation();
                setCustomSelectValue(wrapper, option.getAttribute('data-value'));
                closeCustomSelect(trigger, options, wrapper);
                markSettingsDirty();
            });
        });
    });

    if (document.body.dataset.customSelectGlobal === '1') return;
    document.body.dataset.customSelectGlobal = '1';

    document.addEventListener('click', closeAllCustomSelects);

    const scrollEl = $('.settings-scroll');
    const repositionOpen = () => {
        if (openCustomSelect?.options?.classList.contains('show')) {
            positionCustomSelect(openCustomSelect.trigger, openCustomSelect.options);
        }
    };
    scrollEl?.addEventListener('scroll', repositionOpen, { passive: true });
    window.addEventListener('resize', repositionOpen, { passive: true });
}

export function switchTab(tabId, element, options = {}) {
    if (!sections[tabId]) return;
    document.querySelectorAll('.settings-nav-item').forEach(item => {
        const active = item === element;
        item.classList.toggle('active', active);
        if (active) item.setAttribute('aria-current', 'page');
        else item.removeAttribute('aria-current');
    });
    if (element) {
        if (typeof element.scrollIntoView === 'function') {
            element.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' });
        }
    }

    // Toggle Section
    document.querySelectorAll('.settings-section').forEach(el => el.classList.remove('active'));
    const target = document.getElementById(tabId);
    if (target) target.classList.add('active');
    if (tabId === 'security') {
        loadSecurityActivity();
        loadMentorPrivacy();
        loadAccountSecurity();
    }

    // Update Header
    const titleEl = $('#current-section-title');
    const descEl = $('#current-section-desc');
    if (titleEl) titleEl.innerText = sections[tabId].title;
    if (descEl) descEl.innerText = sections[tabId].desc;

    // Reset Scroll
    const scrollEl = $('.settings-scroll');
    if (scrollEl) scrollEl.scrollTo({ top: 0, behavior: 'smooth' });

    if (!options.skipHistory) {
        const route = tabRoutes[tabId];
        if (route) window.history.pushState({ tab: tabId }, '', route);
    }
}

export async function saveSettings(event) {
    const btn = event.target;
    const originalText = btn.innerText;
    btn.innerText = ui.saving;
    btn.disabled = true;
    
    // Gather all settings
    const settings = {
        displayName: $('#display-name-input')?.value?.trim() || '',
        email: $('#email-input')?.value?.trim() || '',
        specialization: $('#specialization-input')?.value || 'Red Team / Pentesting',
    };

    
    // Backend API Sync
    const token = localStorage.getItem('token');
    if (token) {
        try {
            const payload = {
                full_name: settings.displayName
            };
            const details = readProfileDetails();
            for (const [key, value] of Object.entries(details)) {
                if (value !== (savedProfileDetails[key] || '')) payload[key] = value;
            }
            if (settings.email) {
                payload.email = settings.email;
                payload.current_password = $('#email-confirm-password')?.value || '';
                if (settings.email !== localStorage.getItem('user_email') && payload.current_password) {
                    const factor = await requestSecurityFactor(payload.current_password);
                    if (factor === null) {
                        btn.innerText = originalText;
                        btn.disabled = false;
                        return;
                    }
                    payload.security_code = factor;
                }
            }
            const res = await fetch('/api/v1/users/me', {
                method: 'PUT',
                headers: {
                    'Authorization': `Bearer ${token}`,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify(payload)
            });
            if (res.ok) {
                const data = await res.json();
                localStorage.setItem('full_name', data.full_name || data.username);
                if (data.email) {
                    localStorage.setItem('user_email', data.email);
                    const eInput = $('#email-input');
                    if (eInput) eInput.value = data.email;
                }
                if ($('#email-confirm-password')) $('#email-confirm-password').value = '';
                for (const [key, selector] of Object.entries(profileDetailFields)) {
                    const input = $(selector);
                    if (input.value.trim() === details[key]) input.value = data[key] || '';
                }
                window.updateUI(data);
                showToast(ui.profile_updated_successfully, 'success');
            } else {

                let detail = ui.could_not_save_profile_changes;
                try {
                    const err = await res.json();
                    detail = parseApiDetail(err, detail);
                } catch { /* ignore */ }
                showToast(detail, 'error');
                btn.innerText = ui.update_failed;
                btn.style.background = 'var(--error)';
                setTimeout(() => {
                    btn.innerText = originalText;
                    btn.style.background = '';
                    btn.disabled = false;
                }, 2000);
                return;
            }

        } catch (e) {
            console.error("Failed to sync settings with backend:", e);
            showToast(ui.could_not_save_profile_changes, 'error');
            btn.innerText = originalText;
            btn.disabled = false;
            return;
        }
    }

    const saved = JSON.parse(localStorage.getItem('seclab_settings') || '{}');
    localStorage.setItem('seclab_settings', JSON.stringify({ ...saved, ...settings }));

    // Update topbar initials immediately
    const userMenuInitials = document.getElementById('userMenuInitials');
    const isSuper = localStorage.getItem('is_admin') === 'true';
    if (userMenuInitials && settings.displayName && !isSuper) {
        userMenuInitials.textContent = Array.from(settings.displayName).slice(0, 2).join('').toUpperCase();
    }
    
    // Update local profile name
    const profileName = document.getElementById('user-fullname');
    if (profileName && settings.displayName) {
        profileName.innerText = settings.displayName;
    }
    
    captureSettingsBaseline();

    setTimeout(() => {
        btn.innerText = ui.changes_applied;
        btn.style.background = 'linear-gradient(135deg, #58a6ff, #388bfd)';
        setTimeout(() => {
            btn.innerText = originalText;
            btn.style.background = '';
            btn.disabled = false;
        }, 2000);
    }, 600);
}

export function discardChanges(event) {
    const btn = event.target;
    const originalText = btn.innerText;
    btn.innerText = ui.discarding;
    btn.disabled = true;

    const saved = JSON.parse(localStorage.getItem('seclab_settings') || '{}');
    const defaultName = localStorage.getItem('full_name') || localStorage.getItem('username') || '';

    runWithoutDirtyTracking(() => {
        const dInput = $('#display-name-input');
        if (dInput) {
            dInput.value = saved.displayName || defaultName;
        }
        for (const [key, selector] of Object.entries(profileDetailFields)) {
            $(selector).value = savedProfileDetails[key] || '';
        }

        const eInput = $('#email-input');
        if (eInput) eInput.value = localStorage.getItem('user_email') || saved.email || '';

        const pName = $('#user-fullname');
        if (pName) pName.innerText = saved.displayName || defaultName;

        setSpecialization(saved.specialization || 'Red Team / Pentesting');
        closeAllCustomSelects();

    });

    setTimeout(() => {
        btn.innerText = ui.discarded;
        btn.style.background = 'var(--border-dim)';
        setTimeout(() => {
            btn.innerText = originalText;
            btn.style.background = 'transparent';
            btn.disabled = false;
        }, 1500);
    }, 500);
}

let isMfaEnabled = false;

export function updateMfaUI(enabled) {
    isMfaEnabled = !!enabled;
    const profileStatus = $('#profile-account-mfa');
    if (profileStatus) {
        profileStatus.textContent = isMfaEnabled ? ui.active : ui.inactive;
        profileStatus.dataset.state = isMfaEnabled ? 'active' : 'inactive';
    }
    const badge = $('#mfa-status-badge');
    if (badge) {
        badge.textContent = enabled ? ui.settings_mfa_enabled : ui.settings_mfa_disabled;
        badge.dataset.state = enabled ? 'active' : 'inactive';
    }
    const button = $('#mfa-toggle-btn');
    if (button) {
        button.disabled = false;
        button.textContent = enabled ? ui.settings_confirm_disable_mfa : ui.enable_email;
        if (!enabled) closeMfaDisableForm();
    }
}

export async function openMfaSetup() {
    const token = localStorage.getItem('token');

    if (!document.getElementById('mfa-setup-modal') || !token) {
        showMfaModalError(ui.you_must_be_logged_in_to);
        return;
    }

    showMfaModalError('');
    const codeInput = document.getElementById('mfa-code-input');
    if (codeInput) {
        codeInput.value = '';
        codeInput.disabled = false;
        codeInput.removeAttribute('aria-busy');
    }
    setMfaSetupPhase('loading');
    setMfaModalOpen(true);
    setMfaToggleLoading(true);

    try {
        const res = await fetch('/api/v1/users/me/mfa-setup', {
            headers: { Authorization: `Bearer ${token}` },
        });
        const data = await res.json();
        if (!res.ok) {
            throw new Error(parseApiDetail(data, ui.could_not_start_mfa_setup));
        }

        setMfaSetupPhase('ready');
        if (codeInput) setTimeout(() => codeInput.focus(), 150);
    } catch (err) {
        console.error('Error setting up MFA:', err);
        showMfaModalError(err.message || ui.could_not_start_mfa_setup_try);
        setMfaSetupPhase('idle');
    } finally {
        setMfaToggleLoading(false);
    }
}


export function closeMfaModal(force = false) {
    if (!force && mfaSetupInProgress) {
        if (!confirm(ui.close_without_finishing_setup)) return;
    }
    setMfaModalOpen(false);
    showMfaModalError('');
    const codeInput = document.getElementById('mfa-code-input');
    if (codeInput) {
        codeInput.value = '';
        codeInput.disabled = false;
        codeInput.removeAttribute('aria-busy');
    }
    mfaSetupInProgress = false;
    setMfaSetupPhase('loading');
}

let mfaVerifyInFlight = false;

export async function verifyMfaCode() {
    const token = localStorage.getItem('token');
    if (!token || mfaVerifyInFlight) return;

    const code = getMfaCodeValue();

    if (code.length !== 6) {
        showMfaModalError(ui.enter_the_6_digit_code_from);
        return;
    }

    const codeInput = document.getElementById('mfa-code-input');
    mfaVerifyInFlight = true;
    if (codeInput) {
        codeInput.disabled = true;
        codeInput.setAttribute('aria-busy', 'true');
    }
    showMfaModalError('');

    try {
        const res = await fetch('/api/v1/users/me/mfa-verify', {
            method: 'POST',
            headers: authHeaders(),
            body: JSON.stringify({ code }),
        });
        const data = await res.json();

        if (res.ok) {
            await refreshMfaStatusFromServer();
            loadSecurityActivity();
            loadAccountSecurity();
            setMfaSetupPhase('success');
            setTimeout(() => closeMfaModal(true), 2000);
        } else {
            showMfaModalError(parseApiDetail(data, ui.invalid_code_check_the_app_and));
            if (codeInput) {
                codeInput.value = '';
                codeInput.disabled = false;
                codeInput.removeAttribute('aria-busy');
                codeInput.focus();
            }
        }
    } catch (e) {
        console.error('Error verifying MFA:', e);
        showMfaModalError(ui.network_error_please_try_again);
        if (codeInput) {
            codeInput.disabled = false;
            codeInput.removeAttribute('aria-busy');
        }
    } finally {
        mfaVerifyInFlight = false;
        if (codeInput && !codeInput.value) {
            codeInput.disabled = false;
            codeInput.removeAttribute('aria-busy');
        }
    }
}

function closeMfaDisableForm() {
    const form = $('#mfa-disable-form');
    if (!form) return;
    form.reset();
    form.hidden = true;
    $('#mfa-disable-error').hidden = true;
    $('#mfa-toggle-btn').setAttribute('aria-expanded', 'false');
}

async function disableMfa(event) {
    event.preventDefault();
    const button = $('#mfa-disable-submit');
    if (button.disabled) return;
    const input = $('#mfa-disable-password');
    const error = $('#mfa-disable-error');
    if (!input.value) {
        error.textContent = ui.current_password_is_required;
        error.hidden = false;
        input.focus();
        return;
    }

    error.hidden = true;
    button.disabled = true;
    try {
        const factor = await requestSecurityFactor(input.value);
        if (factor === null) return;
        const response = await fetch('/api/v1/users/me/mfa-email', {
            method: 'PUT',
            headers: authHeaders(),
            body: JSON.stringify({ enabled: false, current_password: input.value, security_code: factor }),
        });
        if (!response.ok) {
            error.textContent = parseApiDetail(await response.json(), ui.could_not_disable_mfa);
            error.hidden = false;
            return;
        }
        updateMfaUI(false);
        await refreshMfaStatusFromServer();
        loadAccountSecurity();
        loadSecurityActivity();
        $('#mfa-toggle-btn').focus();
    } catch {
        error.textContent = ui.network_error_while_disabling_mfa;
        error.hidden = false;
    } finally {
        button.disabled = false;
    }
}

export function toggleMfa() {
    if (!isMfaEnabled) {
        openMfaSetup();
        return;
    }
    const form = $('#mfa-disable-form');
    if (!form.hidden) {
        closeMfaDisableForm();
        return;
    }
    form.hidden = false;
    $('#mfa-toggle-btn').setAttribute('aria-expanded', 'true');
    $('#mfa-disable-password').focus();
}

function initNotificationsPage() {
    const section = $('#notifications');
    if (!section) return;
    const toggles = [...section.querySelectorAll('.notification-toggle[data-key]')];
    const status = section.querySelector('#notification-save-status');
    const retry = section.querySelector('#notification-retry');
    let saved;

    function setStatus(state, message) {
        status.dataset.state = state;
        status.textContent = message;
    }

    async function request(method, preferences) {
        const response = await fetch('/api/v1/users/me/notifications', {
            method,
            headers: authHeaders(),
            cache: 'no-store',
            body: preferences ? JSON.stringify(preferences) : undefined,
        });
        if (!response.ok) throw new Error('Notification preferences unavailable');
        return response.json();
    }

    function render(preferences) {
        for (const toggle of toggles) toggle.checked = preferences[toggle.dataset.key];
    }

    async function load() {
        retry.hidden = true;
        setStatus('loading', ui.notification_preferences_loading);
        try {
            saved = await request('GET');
            render(saved);
            for (const toggle of toggles) toggle.disabled = false;
            setStatus('ready', ui.settings_notifications_autosave);
        } catch {
            setStatus('error', ui.notification_preferences_load_error);
            retry.hidden = false;
        }
    }

    for (const toggle of toggles) {
        toggle.addEventListener('change', async () => {
            const restoreFocus = document.activeElement === toggle;
            for (const input of toggles) input.disabled = true;
            setStatus('loading', ui.notification_preferences_saving);
            try {
                saved = await request('PATCH', { ...saved, [toggle.dataset.key]: toggle.checked });
                setStatus('saved', ui.notification_preferences_updated);
            } catch {
                setStatus('error', ui.failed_to_update_preferences);
            } finally {
                render(saved);
                for (const input of toggles) input.disabled = false;
                if (restoreFocus && document.activeElement === document.body && section.classList.contains('active')) {
                    toggle.focus();
                }
            }
        });
    }

    retry.addEventListener('click', load);
    load();
}

function initProfileAvatar() {
    const fileInput = $('#profile-avatar-file');
    if (!fileInput) return;
    const upload = $('#profile-avatar-upload');
    const uploadLabel = $('#profile-avatar-upload-label');
    const photo = $('#profile-avatar-photo');
    const placeholder = $('#profile-avatar-placeholder');
    const status = $('#profile-avatar-status');
    let photoUrl;

    const showPhoto = (blob) => {
        if (photoUrl) URL.revokeObjectURL(photoUrl);
        photoUrl = blob ? URL.createObjectURL(blob) : null;
        if (photoUrl) photo.src = photoUrl;
        else photo.removeAttribute('src');
        photo.hidden = !photoUrl;
        placeholder.hidden = !!photoUrl;
        uploadLabel.textContent = photoUrl ? ui.avatar_replace : ui.avatar_upload;
    };

    const request = async (method, file) => {
        upload.disabled = true;
        status.dataset.error = 'false';
        status.textContent = method === 'GET' ? '' : ui.avatar_uploading;
        try {
            const response = await fetch('/api/v1/users/me/avatar', {
                method,
                headers: { Authorization: `Bearer ${localStorage.getItem('token')}` },
                body: file,
            });
            if (!response.ok) {
                status.dataset.error = 'true';
                status.textContent = response.status === 413 ? ui.avatar_too_large
                    : response.status === 415 ? ui.avatar_invalid_image : ui.avatar_request_failed;
                return;
            }
            const photo = response.status === 204 ? null : await response.blob();
            showPhoto(photo);
            if (method !== 'GET') {
                document.dispatchEvent(new CustomEvent('profileAvatarChanged', { detail: photo }));
                status.textContent = ui.avatar_saved;
            }
        } catch {
            status.dataset.error = 'true';
            status.textContent = ui.avatar_request_failed;
        } finally {
            upload.disabled = false;
        }
    };

    upload.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', () => {
        const file = fileInput.files[0];
        fileInput.value = '';
        if (!file) return;
        if (file.size > 4 * 1024 * 1024) {
            status.dataset.error = 'true';
            status.textContent = ui.avatar_too_large;
            return;
        }
        request('PUT', file);
    });
    request('GET');
}



document.addEventListener('DOMContentLoaded', () => {
    // Load Settings
    const saved = JSON.parse(localStorage.getItem('seclab_settings') || '{}');

    // Sync User Data
    const sync = (user) => {
        const points = user.points || 0;
        localStorage.setItem('user_xp', String(points));
        const username = $('#profile-account-username');
        if (username && user.username) username.textContent = user.username;
        const memberSince = $('#profile-account-created');
        if (memberSince && user.created_at) {
            const date = user.created_at.slice(0, 10);
            const joined = new Date(date);
            const lang = document.documentElement.lang;
            memberSince.dateTime = date;
            memberSince.textContent = lang === 'ka'
                ? `${joined.getUTCDate()} ${ui.months[joined.getUTCMonth()]} ${joined.getUTCFullYear()}`
                : new Intl.DateTimeFormat(lang, { dateStyle: 'medium', timeZone: 'UTC' }).format(joined);
        }

        if (user.email) {
            const securityEmail = $('#security-recovery-email');
            if (securityEmail) securityEmail.textContent = user.email;
            const emailInput = $('#email-input');
            if (emailInput) emailInput.value = user.email;
            localStorage.setItem('user_email', user.email);
            const currentSaved = JSON.parse(localStorage.getItem('seclab_settings') || '{}');
            if (currentSaved.email) {
                delete currentSaved.email;
                localStorage.setItem('seclab_settings', JSON.stringify(currentSaved));
            }
        }

        if (!saved.displayName) {
            const input = $('#display-name-input');
            const name = user.full_name || user.username;
            if (input) input.value = name;
            const profileName = $('#user-fullname');
            if (profileName) profileName.innerText = name;
        }
        for (const [key, selector] of Object.entries(profileDetailFields)) {
            if (!Object.hasOwn(user, key)) continue;
            const input = $(selector);
            const value = user[key] || '';
            if (input.value.trim() === (savedProfileDetails[key] || '')) input.value = value;
            savedProfileDetails[key] = value;
        }
        captureSettingsBaseline();

        // Sync MFA UI state with user database record
        if (user.hasOwnProperty('is_mfa_enabled')) {
            const mfaEnabled = !!user.is_mfa_enabled;
            const currentSettings = JSON.parse(localStorage.getItem('seclab_settings') || '{}');
            if (currentSettings.twoFactorEnabled !== mfaEnabled) {
                currentSettings.twoFactorEnabled = mfaEnabled;
                localStorage.setItem('seclab_settings', JSON.stringify(currentSettings));
            }
            updateMfaUI(mfaEnabled);
        }
    };

    document.addEventListener('userLoaded', (e) => sync(e.detail));

    // Populate form with saved settings
    if (saved.displayName) {
        const dInput = $('#display-name-input');
        if (dInput) dInput.value = saved.displayName;
        const pName = $('#user-fullname');
        if (pName) pName.innerText = saved.displayName;
    }
    const eInput = $('#email-input');
    if (eInput) eInput.value = localStorage.getItem('user_email') || saved.email || '';


    const defaultName = localStorage.getItem('full_name') || localStorage.getItem('username') || '';
    const dInput = $('#display-name-input');
    if (dInput && !dInput.value) dInput.value = saved.displayName || defaultName;

    if (saved.specialization) {
        setSpecialization(saved.specialization);
    }

    initCustomSelects();
    initSecurityPage();
    initNotificationsPage();
    initSettingsDirtyTracking();
    captureSettingsBaseline();

    if (window.currentUser) sync(window.currentUser);
    initProfileAvatar();

    refreshMfaStatusFromServer();


    const getTabFromPath = () => {
        const path = window.location.pathname.replace(/\/+$/, '') || '/';
        if (routeTabs[path]) return routeTabs[path];
        if (path === '/settings') return 'profile';
        return null;
    };

    const findNavElement = (tabId) => document.querySelector(`.settings-nav-item[data-tab="${tabId}"]`);

    document.querySelectorAll('.settings-nav-item').forEach((item) => {
        item.addEventListener('click', (e) => {
            const tab = item.getAttribute('data-tab');
            if (!tab || !sections[tab]) return;
            e.preventDefault();
            switchTab(tab, item);
        });
    });

    const initialTab = getTabFromPath();
    if (initialTab) {
        switchTab(initialTab, findNavElement(initialTab), { skipHistory: true });
    }

    window.addEventListener('popstate', () => {
        const tab = getTabFromPath();
        if (tab) {
            switchTab(tab, findNavElement(tab), { skipHistory: true });
        }
    });

    // Expose functions to global scope for inline handlers
    window.switchTab = switchTab;
    window.saveSettings = saveSettings;
    window.discardChanges = discardChanges;
    window.toggleMfa = toggleMfa;
    window.closeMfaModal = closeMfaModal;
    window.verifyMfaCode = verifyMfaCode;

    // Backward compatibility for hash navigation.
    if (window.location.hash) {
        const hash = window.location.hash.substring(1);
        const btn = findNavElement(hash);
        if (btn) switchTab(hash, btn);
    }
});

function showToast(message, type = 'success') {
    let container = document.getElementById('toastContainer');
    if (!container) {
        container = document.createElement('div');
        container.id = 'toastContainer';
        container.style.cssText = 'position:fixed;bottom:20px;right:20px;z-index:9999;display:flex;flex-direction:column;gap:10px;';
        document.body.appendChild(container);
    }
    const toast = document.createElement('div');
    toast.className = 'glass-panel';
    toast.style.cssText = `padding:12px 20px;font-family:var(--font-mono);font-size:0.8rem;border-left:4px solid ${type === 'success' ? '#3fb950' : '#f85149'};background:rgba(15,15,17,0.85);backdrop-filter:blur(8px);border-radius:4px;box-shadow:0 4px 12px rgba(0,0,0,0.5);color:#fff;`;
    toast.innerHTML = `<span style="color:${type === 'success' ? '#3fb950' : '#f85149'}">[${type.toUpperCase()}]</span> ${message}`;
    container.appendChild(toast);
    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transition = 'opacity 0.5s ease';
        setTimeout(() => toast.remove(), 500);
    }, 4000);
}
