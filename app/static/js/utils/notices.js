const box = document.getElementById('account-notice');
const title = document.getElementById('account-notice-title');
const message = document.getElementById('account-notice-message');
const link = document.getElementById('account-notice-link');
const close = document.getElementById('account-notice-close');
let active;
let pending;
let generation = 0;

async function refreshNotices() {
    const token = localStorage.getItem('token');
    if (!token || document.hidden || pending) return;
    const version = generation;
    const request = new AbortController();
    pending = request;
    try {
        const response = await fetch('/api/v1/users/me/notices', {
            headers: { Authorization: 'Bearer ' + token }, cache: 'no-store', signal: request.signal,
        });
        if (!response.ok) return;
        const items = await response.json();
        if (version !== generation || localStorage.getItem('token') !== token) return;
        const next = items[0];
        if (active?.id === next?.id) return;
        active = next;
        box.hidden = !next;
        if (!next) return;
        title.textContent = next.title;
        message.textContent = next.message;
        link.href = next.href;
    } catch {
        // Keep the current notice available until the next refresh.
    } finally {
        if (pending === request) pending = null;
    }
}

async function markRead() {
    const token = localStorage.getItem('token');
    if (!token || !active) return;
    const { id } = active;
    generation++;
    pending?.abort();
    pending = null;
    const response = await fetch('/api/v1/users/me/notices/' + id + '/read', {
        method: 'POST', headers: { Authorization: 'Bearer ' + token }, keepalive: true,
    }).catch(() => null);
    if (response?.ok && active?.id === id) {
        active = undefined;
        box.hidden = true;
        refreshNotices();
    }
}

close.addEventListener('click', markRead);
link.addEventListener('click', markRead);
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
