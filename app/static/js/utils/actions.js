/**
 * Connect clicks on `data-action="name"` elements to `handlers.name(dataset, event)`.
 * The Content Security Policy refuses handlers written into the markup.
 */
export function handleActions(handlers) {
    document.addEventListener('click', event => {
        const element = event.target.closest('[data-action]');
        const name = element?.dataset.action;
        if (name && Object.hasOwn(handlers, name)) handlers[name](element.dataset, event);
    });
}
