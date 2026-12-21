const loading = new Map();
const avatarState = new WeakMap();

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

function paintAvatar(avatar, photo) {
    const previous = avatar.querySelector(':scope > .account-avatar-photo');
    if (previous) {
        URL.revokeObjectURL(previous.src);
        previous.remove();
    }
    if (!photo) return;

    const photoUrl = URL.createObjectURL(photo);
    const image = document.createElement('img');
    image.className = 'account-avatar-photo';
    image.alt = '';
    image.hidden = true;
    image.addEventListener('load', () => {
        image.hidden = false;
        URL.revokeObjectURL(photoUrl);
    }, { once: true });
    image.addEventListener('error', () => {
        image.remove();
        URL.revokeObjectURL(photoUrl);
    }, { once: true });
    avatar.classList.add('has-account-avatar');
    avatar.append(image);
    image.src = photoUrl;
}

export function loadAccountAvatar(avatar, username) {
    if (!avatar || avatarState.get(avatar)?.username === username) return;
    const state = { username };
    avatarState.set(avatar, state);
    paintAvatar(avatar, null);
    if (!username) return;
    fetchAvatar(username).then(photo => {
        if (avatar.isConnected && avatarState.get(avatar) === state) paintAvatar(avatar, photo);
    });
}

export function loadAccountAvatars(container) {
    container.querySelectorAll('[data-avatar-username]').forEach(avatar => {
        loadAccountAvatar(avatar, avatar.dataset.avatarUsername);
    });
}

document.addEventListener('userLoaded', ({ detail: user }) => {
    if (!user || !Object.hasOwn(user, 'has_avatar')) return;
    loadAccountAvatar(document.getElementById('userMenuBtn'), user.has_avatar ? user.username : null);
});

document.addEventListener('profileAvatarChanged', ({ detail: photo }) => {
    const avatar = document.getElementById('userMenuBtn');
    if (!avatar) return;
    if (window.currentUser) window.currentUser.has_avatar = Boolean(photo);
    avatarState.set(avatar, { username: photo ? localStorage.getItem('username') : null });
    paintAvatar(avatar, photo);
});
