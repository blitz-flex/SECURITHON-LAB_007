// What a page does once the server has set the session cookie.

// Returns false if the browser did not keep the cookie, as with a Secure one over plain HTTP.
// Once the sign-in has succeeded, `beforeLeaving` is waited for, so that the page can say so.
export async function completeSignIn(expiresIn, beforeLeaving) {
    localStorage.clear();
    // Only markers: the credential itself stays in an HttpOnly cookie.
    localStorage.setItem('session', String(Date.now()));
    localStorage.setItem('session_expires_at', String(Date.now() + expiresIn * 1000));

    const response = await fetch('/api/v1/users/me');
    if (response.status === 401) {
        localStorage.clear();
        return false;
    }
    if (response.ok) {
        const user = await response.json();
        localStorage.setItem('username', user.username);
        localStorage.setItem('full_name', user.full_name || user.username);
        localStorage.setItem('user_xp', String(user.points || 0));
        localStorage.setItem('is_admin', user.is_superuser ? 'true' : 'false');
        if (user.solved_labs) {
            try {
                const solved = JSON.parse(user.solved_labs);
                if (Array.isArray(solved)) localStorage.setItem('solved_challenges', JSON.stringify(solved));
            } catch (e) {}
        }
    }
    try {
        await beforeLeaving?.();
    } catch { /* the way to the dashboard must not depend on it */ }
    window.location.href = '/dashboard';
    return true;
}
