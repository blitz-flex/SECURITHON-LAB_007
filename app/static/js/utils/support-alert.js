const alert = document.getElementById('support-inbox-alert');
let pending = false;

async function updateAlert() {
    if (!alert || document.hidden || pending) return;
    const token = localStorage.getItem('token');
    if (!token || !window.currentUser?.is_superuser) {
        alert.hidden = true;
        return;
    }
    pending = true;
    try {
        const response = await fetch('/api/v1/support/pending-count', {
            headers: { Authorization: 'Bearer ' + token }, cache: 'no-store',
        });
        if (localStorage.getItem('token') !== token) return;
        if (response.status === 401 || response.status === 403) alert.hidden = true;
        if (!response.ok) return;
        const { count } = await response.json();
        const label = ui.support_pending_count.replace('{count}', new Intl.NumberFormat(document.documentElement.lang).format(count));
        alert.setAttribute('aria-label', label);
        alert.title = label;
        alert.querySelector('span').textContent = count > 99 ? '99+' : String(count);
        alert.hidden = count === 0;
    } catch {
        // Retry when the page is visible again or at the next interval.
    } finally {
        pending = false;
    }
}

document.addEventListener('userLoaded', updateAlert);
document.addEventListener('visibilitychange', updateAlert);
document.addEventListener('supportUpdated', updateAlert);
setInterval(updateAlert, 15000);
updateAlert();
