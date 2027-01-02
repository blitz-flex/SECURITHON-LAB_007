/* Admin: a question asked in the page itself, next to what it is about, before anything is changed. */
import { Refusal, html, t } from './shared.js?v=6';

let open = null;

/** While a question waits for its answer nothing around it may be redrawn. */
export const asking = () => open !== null;

/** Close the question without an answer. The focus goes back only if it was in the question. */
export function dismiss() {
    if (!open) return;
    const { form, opener } = open;
    const inside = form.contains(document.activeElement);
    open = null;
    form.remove();
    if (inside && opener?.isConnected) opener.focus({ preventScroll: true });
    setTimeout(() => document.dispatchEvent(new CustomEvent('adminAnswered')));
}

/**
 * Ask inside `host`, then run `act` with the filled-in form if the answer is yes, and `done` once the question is gone.
 * `word` has to be typed first when the step is hard or impossible to take back.
 * A refusal stays on the screen, so the same step can be tried again.
 */
export function ask(host, { question, effect, word, fields, label, risky = true, act, done }) {
    const opener = document.activeElement;
    dismiss();
    const [before, after] = t('type_to_confirm', { word: '\n' }).split('\n');
    const form = document.createElement('form');
    form.className = risky ? 'prompt is-risky' : 'prompt';
    form.setAttribute('role', 'alertdialog');
    form.setAttribute('aria-labelledby', 'promptQuestion');
    form.setAttribute('aria-describedby', 'promptEffect');
    form.tabIndex = -1;
    form.innerHTML = String(html`
        <p class="prompt-question" id="promptQuestion">${question}</p>
        <p class="prompt-effect" id="promptEffect">${effect}</p>
        ${fields && html`<div class="prompt-fields">${fields}</div>`}
        <p class="prompt-refusal" role="alert" hidden></p>
        <div class="prompt-answer">
            ${word && html`<label class="prompt-word"><span>${before}<b>${word}</b>${after}</span>
                <input type="text" name="word" autocomplete="off" autocapitalize="off" spellcheck="false"></label>`}
            <div class="prompt-keys">
                <button type="button" class="key" name="no"><kbd>Esc</kbd>${t('cancel')}</button>
                <button type="submit" class="key ${risky && 'is-risky'}" name="yes" ${word && html`disabled`}><kbd>Enter</kbd>${label}</button>
            </div>
        </div>`);
    const { no, yes, word: typed } = form.elements;
    const refusal = form.querySelector('.prompt-refusal');

    typed?.addEventListener('input', () => { yes.disabled = typed.value.trim() !== word; });
    no.addEventListener('click', dismiss);
    form.addEventListener('keydown', event => {
        event.stopPropagation();
        if (event.key === 'Escape') dismiss();
        // A held key must not answer the question that it has just opened.
        if (event.key === 'Enter' && event.target !== no && event.target.type !== 'textarea') {
            event.preventDefault();
            if (!event.repeat && !yes.disabled) form.requestSubmit(yes);
        }
    });
    form.addEventListener('submit', async event => {
        event.preventDefault();
        const answers = new FormData(form);
        yes.disabled = no.disabled = true;
        form.setAttribute('aria-busy', 'true');
        refusal.hidden = true;
        try {
            await act(answers);
            if (open?.form === form) dismiss();
            done?.();
        } catch (error) {
            if (!(error instanceof Refusal)) throw error;
            refusal.textContent = error.message;
            refusal.hidden = false;
            refusal.scrollIntoView({ block: 'nearest' });
        } finally {
            yes.disabled = no.disabled = false;
            form.removeAttribute('aria-busy');
        }
    });

    open = { form, opener };
    host.replaceChildren(form);
    (form.querySelector('input, select') ?? form).focus({ preventScroll: true });
    form.scrollIntoView({ block: 'nearest' });
}
