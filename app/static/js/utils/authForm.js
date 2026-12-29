/**
 * What the sign-in and registration forms share: messages under fields, buttons that wait,
 * passwords that can be shown, and "send again".
 */
import { PASSWORD_RULES } from './passwordPolicy.js';

export const byId = id => document.getElementById(id);

/** Writes what is wrong under a field, or takes it away. */
export function fieldError(input, message = '') {
    input.closest('.field').querySelector('.field-error').textContent = message;
    if (message) input.setAttribute('aria-invalid', 'true');
    else input.removeAttribute('aria-invalid');
}

/** Marks every field that fails and moves to the first of them. True when none does. */
export function validate(checks) {
    for (const [input, message] of checks) fieldError(input, message);
    const failed = checks.find(([, message]) => message);
    failed?.[0].focus();
    return !failed;
}

/** Typing again takes a field's complaint away. */
export function clearErrorsOnInput(root) {
    root.addEventListener('input', event => {
        if (event.target.matches('[aria-invalid]')) fieldError(event.target);
    });
}

/** The line above a form's button: what went wrong with the request as a whole, or what went right. */
export function formAlert(box, message = '', success = false) {
    box.classList.toggle('is-success', success);
    box.textContent = message;
}

const waitingButtons = new WeakMap();

/** A button that waits for the server cannot be pressed again, and shows that it is working. */
export function busy(button, waiting, label) {
    if (waiting === waitingButtons.has(button)) return;
    if (waiting) {
        waitingButtons.set(button, { content: [...button.childNodes], focused: document.activeElement === button });
        const spinner = document.createElement('i');
        spinner.className = 'fas fa-circle-notch fa-spin';
        spinner.setAttribute('aria-hidden', 'true');
        button.replaceChildren(spinner, ' ' + (label || button.textContent.trim()));
        button.disabled = true;
        button.setAttribute('aria-busy', 'true');
    } else {
        const { content, focused } = waitingButtons.get(button);
        waitingButtons.delete(button);
        button.replaceChildren(...content);
        button.disabled = false;
        button.removeAttribute('aria-busy');
        // Disabling a button drops the keyboard's place; give it back.
        if (focused && document.activeElement === document.body) button.focus();
    }
}

export function revealPassword(input, shown) {
    const button = input.parentElement.querySelector('.password-toggle-btn');
    input.type = shown ? 'text' : 'password';
    button.setAttribute('aria-label', shown ? ui.hide_password : ui.show_password);
    button.querySelector('i').className = shown ? 'fas fa-eye-slash' : 'fas fa-eye';
}

export function passwordToggles() {
    for (const button of document.querySelectorAll('.password-toggle-btn')) {
        const input = byId(button.getAttribute('aria-controls'));
        button.addEventListener('click', () => revealPassword(input, input.type === 'password'));
    }
}

/** Ticks off the password rules while the password is typed. Returns the function that does it. */
export function passwordRules(input, list) {
    const update = () => {
        for (const item of list.querySelectorAll('[data-rule]')) {
            const met = PASSWORD_RULES[item.dataset.rule](input.value);
            item.classList.toggle('met', met);
            item.querySelector('.sr-only').textContent = met ? ` (${ui.password_rule_met})` : '';
        }
    };
    input.addEventListener('input', update);
    update();
    return update;
}

/** "Send again" stays off for half a minute after a letter, so that the limit is not spent by accident. */
export function resendTimer(button, seconds = 30) {
    const label = button.textContent.trim();
    let left = 0;
    let timer;
    function show() {
        button.disabled = left > 0;
        button.textContent = left > 0 ? `${label} (0:${String(left).padStart(2, '0')})` : label;
        if (left > 0) timer = setTimeout(() => { left -= 1; show(); }, 1000);
    }
    const set = value => {
        clearTimeout(timer);
        left = value;
        show();
    };
    return { start: () => set(seconds), stop: () => set(0) };
}
