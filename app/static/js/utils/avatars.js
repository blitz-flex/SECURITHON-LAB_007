const loading = new Map();
const avatarState = new WeakMap();
const pendingPaint = new WeakMap();

function fetchAvatar(username) {
    const pending = loading.get(username);
    if (pending) return pending;

    const token = localStorage.getItem('token');
    if (!token) return Promise.resolve(null);
    const request = fetch('/api/v1/users/avatars/' + encodeURIComponent(username), {
        headers: { Authorization: 'Bearer ' + token },
    }).then(response => response.status === 200 ? response.blob() : null)
        .catch(() => null)
        .finally(() => loading.delete(username));
    loading.set(username, request);
    return request;
}

function cacheNavbarAvatar(username, photo, state) {
    const store = value => {
        const avatar = document.getElementById('userMenuBtn');
        if (avatarState.get(avatar) !== state || localStorage.getItem('username') !== username) return;
        try {
            sessionStorage.setItem('navbar-avatar', JSON.stringify({ username, photo: value }));
        } catch {}
    };
    if (!photo) {
        store(null);
        return;
    }
    const reader = new FileReader();
    reader.addEventListener('load', () => store(reader.result), { once: true });
    reader.readAsDataURL(photo);
}

function paintAvatar(avatar, photo, onLoad) {
    pendingPaint.get(avatar)?.();
    const previous = avatar.querySelector(':scope > .account-avatar-photo');
    if (!photo) {
        previous?.remove();
        avatar.removeAttribute('aria-busy');
        return;
    }

    const photoUrl = URL.createObjectURL(photo);
    const image = document.createElement('img');
    image.className = 'account-avatar-photo';
    image.alt = '';
    image.hidden = true;
    const cancel = () => {
        image.remove();
        URL.revokeObjectURL(photoUrl);
        pendingPaint.delete(avatar);
    };
    pendingPaint.set(avatar, cancel);
    image.addEventListener('load', () => {
        if (pendingPaint.get(avatar) !== cancel) return;
        previous?.remove();
        image.hidden = false;
        avatar.removeAttribute('aria-busy');
        pendingPaint.delete(avatar);
        URL.revokeObjectURL(photoUrl);
        onLoad?.();
    }, { once: true });
    image.addEventListener('error', () => {
        if (pendingPaint.get(avatar) !== cancel) return;
        cancel();
        if (!previous?.isConnected) avatar.removeAttribute('aria-busy');
    }, { once: true });
    avatar.classList.add('has-account-avatar');
    avatar.append(image);
    image.src = photoUrl;
}

export function loadAccountAvatar(avatar, username) {
    if (!avatar || avatarState.get(avatar)?.username === username) return;
    const state = { username };
    avatarState.set(avatar, state);
    const navbar = avatar.id === 'userMenuBtn';
    if (!navbar || !username) paintAvatar(avatar, null);
    if (!username) return;
    if (navbar) avatar.setAttribute('aria-busy', 'true');
    fetchAvatar(username).then(photo => {
        if (!avatar.isConnected || avatarState.get(avatar) !== state) return;
        if (!photo && navbar && avatar.querySelector('.account-avatar-photo')) return;
        paintAvatar(avatar, photo, navbar ? () => cacheNavbarAvatar(username, photo, state) : undefined);
    });
}

export function loadAccountAvatars(container) {
    container.querySelectorAll('[data-avatar-username]').forEach(avatar => {
        loadAccountAvatar(avatar, avatar.dataset.avatarUsername);
    });
}

document.addEventListener('userLoaded', ({ detail: user }) => {
    if (!user || !Object.hasOwn(user, 'has_avatar')) return;
    const avatar = document.getElementById('userMenuBtn');
    if (!avatar) return;
    loadAccountAvatar(avatar, user.has_avatar ? user.username : null);
    if (!user.has_avatar) cacheNavbarAvatar(user.username, null, avatarState.get(avatar));
});

document.addEventListener('profileAvatarChanged', ({ detail: photo }) => {
    const avatar = document.getElementById('userMenuBtn');
    if (!avatar) return;
    if (window.currentUser) window.currentUser.has_avatar = Boolean(photo);
    const username = localStorage.getItem('username');
    const state = { username: photo ? username : null };
    avatarState.set(avatar, state);
    if (!photo) cacheNavbarAvatar(username, null, state);
    paintAvatar(avatar, photo, () => cacheNavbarAvatar(username, photo, state));
});
