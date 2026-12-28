export function mentorHistoryPrefix(username) {
    return 'seclab_chat_history_' + encodeURIComponent(username) + ':';
}

export function mentorPrivacyKey(username) {
    return 'seclab_mentor_privacy_' + encodeURIComponent(username);
}

export function readMentorPrivacy(username) {
    try {
        return JSON.parse(localStorage.getItem(mentorPrivacyKey(username)));
    } catch {
        return null;
    }
}

export function rememberMentorPrivacy(username, privacy) {
    const previous = readMentorPrivacy(username);
    if ((previous?.revision ?? 0) > privacy.revision) return previous;
    if (privacy.revision > (previous?.revision ?? 0)) {
        const prefix = mentorHistoryPrefix(username);
        for (let i = localStorage.length - 1; i >= 0; i--) {
            const key = localStorage.key(i);
            if (key?.startsWith(prefix)) localStorage.removeItem(key);
        }
    }
    localStorage.setItem(mentorPrivacyKey(username), JSON.stringify(privacy));
    return privacy;
}

export async function requestMentorPrivacy(method = 'GET', enabled) {
    const session = localStorage.getItem('session');
    const username = localStorage.getItem('username');
    if (!session || !username) throw new Error('Mentor privacy is unavailable');
    const response = await fetch('/api/v1/ai/history', {
        method,
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: method === 'PUT' ? JSON.stringify({ enabled }) : undefined,
    });
    if (!response.ok || localStorage.getItem('session') !== session) throw new Error('Mentor privacy is unavailable');
    return rememberMentorPrivacy(username, await response.json());
}
