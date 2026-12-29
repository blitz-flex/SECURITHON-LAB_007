// The end of the pop-up opened by "Confirm with Google": tell the page that opened it, then close.
const result = new URLSearchParams(location.search).get('google');
new BroadcastChannel('securithon-google').postMessage(result);
document.getElementById('google-done-message').textContent = result === 'ok'
    ? ui.security_google_confirmed : (ui.errors[result] || ui.errors.GOOGLE_SIGN_IN_FAILED);
if (result === 'ok') window.close();
