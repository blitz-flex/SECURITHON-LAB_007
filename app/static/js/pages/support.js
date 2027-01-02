const endpoint = '/api/v1/support';
const element = id => document.getElementById('support-' + id);
let initialized = false;
let staff = false;
let archived = false;
let busy = false;
let refreshing = false;
let revision = 0;
let ticket;
let tickets = [];
let next;
let loadedPages = 1;
let openStaff = false;
let openTicket = 0;  // the conversation that a notice leads to

async function request(path = '', method = 'GET', data) {
    const url = new URL(endpoint + path, window.location.origin);
    if (staff) url.searchParams.set('staff', 'true');
    if (staff && archived) url.searchParams.set('archived', 'true');
    const response = await fetch(url, {
        method, cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: data === undefined ? undefined : JSON.stringify(data),
    });
    if (!response.ok) throw new Error(String(response.status));
    return response.json();
}

function badge(status) {
    const span = document.createElement('span');
    span.className = 'support-status';
    span.dataset.state = status;
    span.textContent = ui['support_' + status];
    return span;
}

function renderList() {
    const list = element('tickets');
    list.replaceChildren();
    element('more').hidden = !next;
    if (!tickets.length) {
        const empty = document.createElement('p');
        empty.className = 'support-empty';
        empty.textContent = ui.support_empty;
        list.append(empty);
    }
    const dates = new Intl.DateTimeFormat(document.documentElement.lang || 'en', { dateStyle: 'medium' });
    for (const item of tickets) {
        const button = document.createElement('button');
        const title = document.createElement('strong');
        const details = document.createElement('span');
        const updated = document.createElement('time');
        button.type = 'button';
        button.className = 'btn btn-secondary';
        button.setAttribute('aria-current', String(item.id === ticket?.id));
        title.textContent = item.subject;
        details.className = 'support-ticket-details';
        updated.dateTime = item.updated_at;
        updated.textContent = dates.format(new Date(item.updated_at));
        details.append(badge(item.status), updated);
        button.append(title, details);
        button.addEventListener('click', () => run(async () => {
            const selected = await request('/' + item.id);
            if (selected.id !== ticket?.id) element('compose').reset();
            renderThread(selected);
        }));
        list.append(button);
    }
}

function renderThread(selected) {
    ticket = selected;
    const resolved = selected?.status === 'resolved';
    const isArchived = selected?.status === 'archived';
    const subjectField = element('subject-field');
    const status = element('status');
    const thread = element('messages');
    element('subject').textContent = selected?.subject || (staff ? ui.support_staff : ui.support_new);
    status.hidden = !selected;
    status.textContent = selected ? ui['support_' + selected.status] : '';
    status.dataset.state = selected?.status || '';
    element('resolve').hidden = !(staff && selected && !isArchived);
    element('resolve').textContent = resolved ? ui.support_reopen : ui.support_resolve;
    element('archive').hidden = !(staff && selected && !isArchived);
    element('compose').hidden = resolved || isArchived || (staff && !selected);
    subjectField.hidden = !!selected;
    element('subject-input').required = !selected;
    thread.hidden = !selected;
    thread.replaceChildren();
    const date = new Intl.DateTimeFormat(document.documentElement.lang || 'en', {
        dateStyle: 'short', timeStyle: 'short',
    });
    const expiry = element('expiry');
    expiry.hidden = !selected?.expires_at;
    expiry.textContent = selected?.expires_at
        ? ui.support_expires.replace('{date}', date.format(new Date(selected.expires_at)))
        : '';
    for (const message of selected?.messages || []) {
        const bubble = document.createElement('article');
        const meta = document.createElement('header');
        const author = document.createElement('strong');
        const timestamp = document.createElement('time');
        const body = document.createElement('p');
        bubble.className = 'support-message';
        bubble.dataset.staff = message.from_support;
        author.textContent = message.from_support ? ui.support_team : ui.support_requester;
        timestamp.dateTime = message.created_at;
        timestamp.textContent = date.format(new Date(message.created_at));
        meta.append(author, timestamp);
        body.textContent = message.body;
        bubble.append(meta, body);
        thread.append(bubble);
    }
    thread.scrollTop = thread.scrollHeight;
    document.dispatchEvent(new Event('supportUpdated'));
    renderList();
}

async function loadList(version = revision) {
    const first = await request();
    const updated = first.tickets;
    let cursor = first.next;
    for (let page = 1; page < loadedPages && cursor; page++) {
        const older = await request('?before=' + cursor);
        updated.push(...older.tickets);
        cursor = older.next;
    }
    if (version === revision && (JSON.stringify(updated) !== JSON.stringify(tickets) || next !== cursor)) {
        tickets = updated;
        next = cursor;
        renderList();
    }
}

async function run(action) {
    if (busy) return;
    busy = true;
    revision++;
    element('feedback').textContent = '';
    try {
        await action();
    } catch (error) {
        element('feedback').textContent = error.message === '409' ? ui.support_closed_error : ui.support_error;
    } finally {
        busy = false;
    }
}

function updateThread(selected) {
    const index = tickets.findIndex(item => item.id === selected.id);
    if (staff && !archived && selected.status === 'archived') {
        tickets = tickets.filter(item => item.id !== selected.id);
        renderThread(selected);
        return;
    }
    if (index === -1) tickets.unshift(selected);
    else tickets[index] = selected;
    renderThread(selected);
}

function showInbox(useStaff, useArchives = false) {
    return run(async () => {
        staff = useStaff;
        archived = useArchives;
        tickets = [];
        next = null;
        loadedPages = 1;
        element('staff').textContent = staff ? ui.support_requests : ui.support_staff;
        element('inbox-title').textContent = staff ? (archived ? ui.support_archives : ui.support_staff) : ui.support_requests;
        element('archives').hidden = !staff;
        element('archives').textContent = archived ? ui.support_staff : ui.support_archives;
        element('new').hidden = staff;
        element('compose').reset();
        renderThread();
        await loadList();
    });
}

async function refreshSupport() {
    if (document.hidden || busy || refreshing || !document.getElementById('support').classList.contains('active')) return;
    if (openStaff && window.currentUser?.is_superuser) {
        openStaff = false;
        return showInbox(true);
    }
    if (openTicket) {
        const id = openTicket;
        openTicket = 0;
        return run(async () => {
            await loadList();
            renderThread(await request('/' + id));
        });
    }
    const version = revision;
    refreshing = true;
    try {
        await loadList(version);
        if (!ticket || version !== revision) return;
        const summary = tickets.find(item => item.id === ticket.id);
        if (summary?.updated_at === ticket.updated_at) return;
        const latest = await request('/' + ticket.id);
        if (version === revision && latest.updated_at !== ticket.updated_at) renderThread(latest);
    } catch (error) {
        if (version !== revision) return;
        if (error.message === '404' && ticket) {
            element('compose').reset();
            renderThread();
        } else if (next === undefined) {
            element('feedback').textContent = ui.support_error;
        }
    } finally {
        refreshing = false;
    }
}

export function loadSupport() {
    if (!initialized) {
        initialized = true;
        const params = new URLSearchParams(location.search);
        openStaff = params.get('inbox') === '1';
        openTicket = Number(params.get('ticket')) || 0;
        const showStaff = user => { element('staff').hidden = !user?.is_superuser; };
        showStaff(window.currentUser);
        document.addEventListener('userLoaded', event => {
            showStaff(event.detail);
            if (openStaff) refreshSupport();
        });
        element('staff').addEventListener('click', () => {
            openStaff = false;
            showInbox(!staff);
        });
        element('archives').addEventListener('click', () => showInbox(true, !archived));
        document.addEventListener('visibilitychange', refreshSupport);
        setInterval(refreshSupport, 5000);
        element('new').addEventListener('click', () => {
            if (busy) return;
            revision++;
            element('compose').reset();
            renderThread();
            element('subject-input').focus();
        });
        element('more').addEventListener('click', () => run(async () => {
            const older = await request('?before=' + next);
            tickets.push(...older.tickets);
            next = older.next;
            loadedPages++;
            renderList();
        }));
        element('resolve').addEventListener('click', () => run(async () => {
            const status = ticket.status === 'resolved' ? 'open' : 'resolved';
            updateThread(await request('/' + ticket.id, 'PATCH', { status }));
        }));
        element('archive').addEventListener('click', () => {
            if (!busy && window.confirm(ui.support_archive_confirm)) {
                run(async () => updateThread(await request('/' + ticket.id + '/archive', 'POST')));
            }
        });
        element('compose').addEventListener('submit', event => {
            event.preventDefault();
            run(async () => {
                const body = element('message').value.trim();
                const subject = element('subject-input').value.trim();
                if (!body || (!ticket && !subject)) {
                    element('feedback').textContent = ui.support_required;
                    return;
                }
                const submit = event.submitter;
                const messageInput = element('message');
                if (submit) submit.disabled = true;
                messageInput.readOnly = true;
                try {
                    const result = ticket
                        ? await request('/' + ticket.id + '/messages', 'POST', { body })
                        : await request('', 'POST', { subject, body });
                    element('compose').reset();
                    updateThread(result);
                    element('feedback').textContent = ui.support_sent;
                } finally {
                    messageInput.readOnly = false;
                    if (submit) submit.disabled = false;
                }
            });
        });
    }
    return refreshSupport();
}
