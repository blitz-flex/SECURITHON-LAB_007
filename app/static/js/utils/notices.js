const box = document.getElementById('account-notice');
const title = document.getElementById('account-notice-title');
const message = document.getElementById('account-notice-message');
const link = document.getElementById('account-notice-link');
const close = document.getElementById('account-notice-close');
let active;
let pending;
let generation = 0;
let timer;
const SHOWN_FOR_MS = 10_000;

// The notice leaves by itself, but not while someone is reading it or the tab is out of sight.
function countDown() {
    clearTimeout(timer);
    if (box.hidden || document.hidden || box.matches(':hover') || box.contains(document.activeElement)) return;
    timer = setTimeout(markRead, SHOWN_FOR_MS);
}

async function refreshNotices() {
    const session = localStorage.getItem('session');
    if (!session || document.hidden || pending) return;
    const version = generation;
    const request = new AbortController();
    pending = request;
    try {
        const response = await fetch('/api/v1/users/me/notices', {
            cache: 'no-store', signal: request.signal,
        });
        if (!response.ok) return;
        const items = await response.json();
        if (version !== generation || localStorage.getItem('session') !== session) return;
        const next = items[0];
        if (active?.id === next?.id) return;
        active = next;
        box.hidden = !next;
        if (!next) return;
        title.textContent = next.title;
        message.textContent = next.message;
        link.href = next.href;
        countDown();
    } catch {
        // Keep the current notice available until the next refresh.
    } finally {
        if (pending === request) pending = null;
    }
}

async function markRead() {
    const session = localStorage.getItem('session');
    if (!session || !active) return;
    const { id } = active;
    generation++;
    pending?.abort();
    pending = null;
    const response = await fetch('/api/v1/users/me/notices/' + id + '/read', {
        method: 'POST', keepalive: true,
    }).catch(() => null);
    if (response?.ok && active?.id === id) {
        active = undefined;
        box.hidden = true;
        refreshNotices();
    }
}

close.addEventListener('click', markRead);
link.addEventListener('click', markRead);
for (const type of ['pointerenter', 'pointerleave', 'focusin', 'focusout']) box.addEventListener(type, countDown);
document.addEventListener('visibilitychange', countDown);
window.addEventListener('in-app-alerts-changed', event => {
    generation++;
    pending?.abort();
    pending = null;
    if (event.detail) refreshNotices();
    else {
        active = undefined;
        box.hidden = true;
    }
});
document.addEventListener('visibilitychange', refreshNotices);
setInterval(refreshNotices, 20_000);
refreshNotices();
