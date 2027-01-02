"""The admin console finds, counts and asks as it says it does."""
import json
import shutil

import pytest

from test_frontend_escaping import APP, EVE, JOURNAL, JS, PEOPLE, RESULTS, run, server

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

PAGE = f"file://{JS}/pages/admin"
LISTING = f"""
    const {{ Listing }} = await import('{PAGE}/listing.js');
    const list = new Listing('people', {{
        columns: [{{ label: 'user', value: item => item.name, cell: item => item.name }},
                  {{ label: 'xp', value: item => item.xp, cell: item => item.xp, right: true }}],
        words: item => [item.name, item.ip], filters: {{ role: (item, role) => item.role === role }}, sort: 'user', down: false,
        empty: () => 'nobody',
    }});
    const names = () => list.found().map(item => item.name).join(' ');
"""


def test_search_filter_and_order_of_a_table():
    people = [{"name": "ana", "ip": "203.0.113.17", "role": "student", "xp": 9}, {"name": "beka", "ip": "203.0.113.176", "xp": None},
              {"name": "ani", "ip": "198.51.100.4", "role": "student", "xp": 100}]
    assert run(LISTING + f"""
        list.items = {json.dumps(people)};
        const seen = [names()];
        for (const text of ['AN', 'an 198', '203.0.113', '203.0.113.17', 'zzz']) {{ list.search(text); seen.push(names()); }}
        list.reset();
        list.pick('role', 'student'); seen.push(names());
        list.reset();
        list.sortBy('xp'); seen.push(names());
        list.sortBy('xp'); seen.push(names());
        console.log(JSON.stringify(seen));
    """) == ["ana ani beka", "ana ani", "ani", "ana beka", "ana", "", "ana ani", "ani ana beka", "ana ani beka"]


def test_pages_of_a_table_hold_what_fits():
    foot, last, beyond = run(LISTING + """
        list.items = Array.from({ length: 23 }, (_, i) => ({ name: `u${i + 10}` }));
        list.draw();
        const foot = elements.peopleFoot.innerHTML;
        list.turn(2);
        const last = elements.peopleRows.innerHTML;
        list.turn(9);
        console.log(JSON.stringify([foot, last, elements.peopleRows.innerHTML]));
    """)
    assert "1–10 / 23" in foot
    assert last.count("<tr") == 3 and "u32" in last
    assert beyond == last


def test_a_table_waits_while_a_question_is_open():
    before, during, after = run(LISTING + f"""
        const {{ ask, dismiss }} = await import('{PAGE}/prompt.js?v=3');
        const shown = () => elements.peopleRows.innerHTML.includes('new');
        list.items = [{{ name: 'old' }}];
        list.draw();
        const before = shown();
        ask(document.getElementById('place'), {{ question: '?' }});
        list.items = [{{ name: 'new' }}];
        list.refresh();
        const during = shown();
        dismiss();
        list.refresh();
        console.log(JSON.stringify([before, during, shown()]));
    """)
    assert (before, during, after) == (False, False, True)


def test_rows_are_ticked_for_one_step_together():
    """Only rows that may be ticked, only those that the filter leaves, and none that has gone since."""
    chosen, boxes, bulk, left = run(LISTING.replace("empty:", "bulk: chosen => `${chosen.length} chosen`, tickable: item => item.role, key: item => item.name, empty:") + """
        list.items = [{ name: 'ana', role: 'student' }, { name: 'beka', role: 'admin' }, { name: 'own' }];
        const ticked = () => list.chosen().map(item => item.name).join(' ');
        list.pick('role', 'student');
        list.tick();
        const chosen = [ticked()];
        list.reset();
        list.tick('beka'); chosen.push(ticked());
        list.tick(); chosen.push(ticked());
        list.tick();
        const [boxes, bulk] = [elements.peopleRows.innerHTML, elements.peopleBulk.innerHTML];
        await list.load(async () => [{ name: 'beka', role: 'admin' }]);
        console.log(JSON.stringify([chosen, boxes, bulk, ticked()]));
        process.exit(0);
    """)
    assert chosen == ["ana", "ana beka", ""]
    assert boxes.count('aria-checked="true"') == 2 and boxes.count("checkbox") == 2
    assert (bulk, left) == ("2 chosen", "beka")


def test_a_link_to_one_row_opens_it_on_its_page():
    rows, once = run(LISTING.replace("empty:", "detail: item => `about ${item.name}`, key: item => item.name, empty:") + """
        list.items = Array.from({ length: 23 }, (_, i) => ({ name: `user${i}` }));
        list.reset('user1', {}, 'user1');
        const rows = elements.peopleRows.innerHTML;
        list.toggle('user1');
        list.refresh();
        console.log(JSON.stringify([rows, elements.peopleRows.innerHTML]));
    """)
    assert "about user1<" in rows and rows.count("row-detail") == 1
    assert "row-detail" not in once  # what the reader has closed stays closed


def test_a_crowd_behind_one_address_is_noticed():
    ages = {"a": 1, "b": 2, "c": 20, "d": 30, "e": 1, "f": 1, "g": 1, "h": 1, "i": 1}  # hours since the last request
    places = {**dict.fromkeys("abcd", "203.0.113.17"), **dict.fromkeys("ef", "198.51.100.4"), **dict.fromkeys("ghi", "127.0.0.1")}
    assert run(server(PEOPLE) + f"""
        const ages = {json.dumps(ages)}, places = {json.dumps(places)};
        answers.users = Object.keys(ages).map((name, id) => ({{ ...answers.users[0], id, username: name, last_ip: places[name],
            last_active: new Date(Date.now() - ages[name] * 3600e3).toISOString().slice(0, 19) }}));
        const {{ fetchUsers, findCrowds }} = await import('{PAGE}/data.js');
        console.log(JSON.stringify(findCrowds(await fetchUsers())));
    """) == [{"ip": "203.0.113.17", "n": 3}]


@pytest.mark.parametrize("facts, tasks", [
    ({}, []),
    ({"settings": {"enforce_2fa": True, "maintenance_mode": True}, "waiting": 3}, [{"kind": "closed"}, {"kind": "support", "n": 3}]),
    ({"copied": 9}, [{"kind": "copy_old", "n": 9}]),
    ({"copied": None}, [{"kind": "copy_missing"}]),
    ({"copied": "elsewhere"}, []),  # another database is copied with its own tools
    ({"settings": {"enforce_2fa": False}}, [{"kind": "two_factor_optional"}]),
    ({"settings": {"enforce_2fa": False}, "factor": ""}, [{"kind": "own_factor"}]),
    ({"results": {"friction": [{"attempts": 5, "solves": 0}, {"attempts": 4, "solves": 0}, {"attempts": 9, "solves": 1}]}},
     [{"kind": "unsolved", "n": 1, "tries": 5}]),
])
def test_what_waits_for_an_administrator(facts, tasks):
    quiet = {"settings": {"enforce_2fa": True, "maintenance_mode": False}, "waiting": 0, "factor": "totp", "copied": 1, "results": {"friction": []}}
    assert run(f"""
        const {{ findTasks }} = await import('{PAGE}/data.js');
        const {{ copied, ...facts }} = {json.dumps({**quiet, **facts})};
        const date = new Date(Date.now() - copied * 24 * 3600e3 - 1000);
        const copies = {{ supported: copied !== 'elsewhere', copies: typeof copied === 'number' ? [{{ date }}, {{ date: new Date(0) }}] : [] }};
        console.log(JSON.stringify(findTasks({{ ...facts, copies }})));
        process.exit(0);
    """) == tasks


def test_the_overview_works_while_the_site_is_closed():
    """The server refuses support requests then, also those of administrators."""
    answers = {**JOURNAL, "settings": {"enforce_2fa": True, "maintenance_mode": True}, "security": {"method": "totp"}, "intelligence": RESULTS,
               "labstats": {"output": ""}}
    asked, tasks = run(server(answers) + f"""
        const page = await import('{PAGE}/overview.js');
        await page.load();
        console.log(JSON.stringify([asked, elements.overviewTasks.innerHTML]));
        process.exit(0);
    """)
    assert "pending-count" not in asked
    assert "The site is closed for students" in tasks


def test_accounts_are_changed_together_after_a_confirmation():
    people = [{**EVE, "id": n, "username": name, "is_active": name != "nia"} for n, name in enumerate(["ana", "beka", "nia"], 1)]
    body, question = run(server({**PEOPLE, "users": people, "bulk-action": {"affected": 2}}) + f"""
        const sent = [];
        const answer = fetch;
        globalThis.fetch = (url, options) => {{
            if (options.method === 'POST') sent.push([url, JSON.parse(options.body)]);
            return answer(url, url.endsWith('bulk-action') ? {{}} : options);
        }};
        const page = await import('{PAGE}/users.js');
        await page.load();
        const create = document.createElement;
        document.createElement = () => ({{ ...create(), querySelector: () => element() }});
        page.list.tick();
        press('askChosen', {{ step: 'block' }});
        const form = elements.fleetHeadAsk.children[0];
        globalThis.FormData = class {{}};
        if (sent.length) throw new Error('sent before the answer');
        await form.listeners.submit({{ preventDefault() {{}} }});
        console.log(JSON.stringify([sent[0], form.innerHTML]));
        process.exit(0);
    """)
    assert body == ["/api/v1/admin/users/bulk-action", {"user_ids": [1, 2], "action": "deactivate"}]  # nia is blocked already
    assert "ana, beka" in question and "nia" not in question
    assert 'name="word"' in question


def test_the_sections_name_the_same_keys_in_both_languages():
    """A hint holds "key meaning" three spaces apart: the page draws the key and its meaning from that."""
    english, georgian = ({name: [part.split(" ", 1) for part in text.split("   ")]
                          for name, text in json.loads((APP / "locales" / f"{language}.json").read_text(encoding="utf-8"))["console"].items()
                          if name == "hint" or name.startswith("hint_")} for language in ("en", "ka"))
    assert {name: [key for key, _ in parts] for name, parts in english.items()} == {name: [key for key, _ in parts] for name, parts in georgian.items()}
    assert all(meaning.strip() == meaning != "" for hints in (english, georgian) for parts in hints.values() for _, meaning in parts)


@pytest.mark.parametrize("language, heading", [("en", "Keys"), ("ka", "კლავიშები")])
def test_the_console_lists_its_keys_and_has_no_command_line(client, admin_user, language, heading):
    client.cookies.set("language", language)
    page = client.get("/admin/overview", headers=admin_user["headers"]).text
    listed = page[page.index('id="help"'):page.index('class="status"')]
    assert f"<h2>{heading}</h2>" in listed
    assert listed.count("<dt>") == 8 and "<dd></dd>" not in listed
    assert "commandLine" not in page and "built-in method" not in page


def test_an_exported_cell_cannot_start_a_formula():
    person = {**EVE, "full_name": '=HYPERLINK("x")', "email": "eve@example.test"}
    table = run(server({**PEOPLE, "users": [person]}) + f"""
        let file;
        URL.createObjectURL = blob => {{ file = blob; return ''; }};
        const page = await import('{PAGE}/users.js');
        await page.load();
        press('exportUsers', {{ format: 'csv' }});
        console.log(JSON.stringify(await file.text()));
        process.exit(0);
    """)
    assert '"\'=HYPERLINK(""x"")"' in table and '"eve@example.test"' in table


def test_the_table_of_students_has_a_column_for_every_solved_lab():
    people = [{**EVE, "id": 1, "username": "nia", "solved_labs": '["NET_1"]'}, {**EVE, "id": 2, "username": "ana", "solved_labs": '["NET_1", "ID_2"]'},
              {**EVE, "id": 3, "username": "boss", "is_superuser": True, "solved_labs": '["K8S_1"]'}]
    results = {"summary": {"total_events": 0, "total_solved": 0}, "events": [], "friction": [
        {"challenge_id": "NET_1", "title": "Open port", "category": "Network", "attempts": 2, "solves": 2, "friction_score": 0,
         "friction_level": "LOW", "avg_time_mins": None, "difficulty": "Easy"}]}
    table = run(server({**PEOPLE, "users": people, "intelligence": results}) + f"""
        let file;
        URL.createObjectURL = blob => {{ file = blob; return ''; }};
        const page = await import('{PAGE}/analytics.js');
        await page.load();
        press('exportGrades');
        console.log(JSON.stringify(await file.text()));
        process.exit(0);
    """)
    head, *rows = [line.split(",") for line in table.lstrip("\ufeff").split("\r\n")]
    assert head[-2:] == ['"ID_2 ID_2"', '"NET_1 Open port"']
    assert [[row[0], *row[-2:]] for row in rows] == [['"ana"', '"1"', '"1"'], ['"nia"', '"0"', '"1"']]


def test_the_exported_journal_does_not_guess_a_date():
    entries = [{"time": "10:00:00", "user_id": 1, "action": "USER_DELETE", "detail": "Operative mallory (ID: 7) permanently removed."},
               {"time": "09:00:00", "user_id": 1, "action": "USER_RESET_XP", "detail": "Applied 'reset_xp' to eve (ID: 1)"}]
    table = run(server({**JOURNAL, "audit-logs": entries}) + f"""
        let file;
        URL.createObjectURL = blob => {{ file = blob; return ''; }};
        const page = await import('{PAGE}/journal.js');
        await page.load();
        press('exportJournal');
        console.log(JSON.stringify(await file.text()));
        process.exit(0);
    """)
    assert [line.split(",")[:4] for line in table.split("\r\n")[1:]] == [
        ['"2026-01-01T10:00:00.000Z"', '"eve"', '"USER_DELETE"', '"mallory"'], ['"09:00:00 UTC"', '"eve"', '"USER_RESET_XP"', '"eve"']]


SENDING = """
    const sent = [];
    const answer = fetch;
    globalThis.fetch = async (url, options) => {
        if (options.method !== 'GET' && !url.endsWith('/shell')) sent.push([options.method, url, JSON.parse(options.body ?? 'null')]);
        return answer(url, url.endsWith('/shell') ? options : {});
    };
    const create = document.createElement;
    document.createElement = () => ({ ...create(), querySelector: () => element() });
    const fill = async (place, answers) => {
        globalThis.FormData = class { get(name) { return answers[name] ?? null; } };
        await elements[place].children[0].listeners.submit({ preventDefault() {} });
    };
"""


def test_a_message_goes_to_those_who_can_read_it():
    people = [{**EVE, "id": n, "username": name, "is_active": name != "nia"} for n, name in enumerate(["ana", "beka", "nia"], 1)]
    sent, question = run(server({**PEOPLE, "users": people, "messages": {"sent": 2}}) + SENDING + f"""
        const page = await import('{PAGE}/users.js');
        await page.load();
        page.list.tick();
        press('askMessage', {{}});
        const question = elements.fleetHeadAsk.children[0].innerHTML;
        await fill('fleetHeadAsk', {{ subject: ' ', body: 'text' }});
        const empty = sent.length;
        await fill('fleetHeadAsk', {{ subject: ' Exam ', body: 'On Monday' }});
        console.log(JSON.stringify([[empty, sent[0]], question]));
        process.exit(0);
    """)
    assert sent == [0, ["POST", "/api/v1/admin/messages", {"user_ids": [1, 2], "subject": "Exam", "body": "On Monday"}]]
    assert "ana, beka." in question and "nia" not in question and "Blocked accounts do not get it: 1" in question


@pytest.mark.parametrize("typed, limit", [("", None), ("0", 0), ("45", 45)])
def test_an_empty_field_gives_back_the_common_limit(typed, limit):
    about = {"registered_at": None, "failed_sign_ins": 0, "mentor": {"limit": 7, "own_limit": 7, "used": 0}}
    sent, question = run(server({**PEOPLE, "intelligence": RESULTS, "1": about, "attempts?user_id": [], "mentor-limit": {"affected": 1}}) + SENDING + f"""
        const page = await import('{PAGE}/users.js');
        await page.load();
        page.list.toggle('1');
        await new Promise(done => setTimeout(done, 20));
        press('askLimit', {{ key: '1' }});
        const question = elements.usersAsk.children[0].innerHTML;
        await fill('usersAsk', {{ limit: {json.dumps(typed)} }});
        console.log(JSON.stringify([sent, question]));
        process.exit(0);
    """)
    assert sent == [["PUT", "/api/v1/admin/mentor-limit", {"user_ids": [1], "limit": limit}]]
    assert 'value="7"' in question


COPY = {"name": "SEC_LAB_SNAP_20260102_101500.db", "automatic": False, "size": 3 * 2**20, "created_at": "2026-01-02T10:15:00Z"}


@pytest.mark.parametrize("account, fields", [
    ({"has_password": True, "method": None}, {"password"}), ({"has_password": True, "method": "email"}, {"password", "code", "mailCode"}),
    ({"has_password": False, "method": "totp"}, {"confirmByGoogle", "code"})])
def test_restoring_shows_what_changes_and_asks_who_is_asking(account, fields):
    compared = {**COPY, "users": 3, "users_now": 1204, "attempts": 5, "attempts_now": 9, "lost": ["newcomer"], "returned": [], "you_administer": False}
    answers = {**PEOPLE, "backups": {"supported": True, "copies": [COPY]}, "sysinfo": {"output": ""}, "dbstats": {"output": ""}, "labstats": {"output": ""},
               COPY["name"]: compared, "security": account, "reauth": {"confirmed": False}, "restore": {"before": "SEC_LAB_SAFE_20260103_000000.db"}}
    sent, question, afterwards = run(server(answers) + SENDING + f"""
        localStorage.clear = () => {{}};
        const page = await import('{PAGE}/system.js');
        await page.load();
        press('askCopy', {{ name: '{COPY["name"]}', step: 'restore' }});
        await new Promise(done => setTimeout(done, 20));
        const question = elements.infraHeadAsk.children[0].innerHTML;
        await fill('infraHeadAsk', {{ password: 'pw', code: ' 123456 ' }});
        console.log(JSON.stringify([sent, question, elements.infraHeadAsk.innerHTML]));
        process.exit(0);
    """)
    assert sent == [["POST", f"/api/v1/admin/system/backups/{COPY['name']}/restore", {"password": "pw", "code": "123456"}]]
    assert "now 1,204, in the copy 3" in question and "newcomer" in question
    assert "your account is not an active administrator" in question and 'name="word"' in question
    assert {field for field in ("password", "code", "mailCode", "confirmByGoogle") if f'"{field}"' in question} == fields
    assert "SEC_LAB_SAFE_20260103_000000.db" in afterwards and 'href="/login"' in afterwards


def test_guessing_is_among_the_suspicious_events():
    found = [{"address": "192.0.2.7", "user": None, "count": 14, "last": "2026-01-01T10:00:00Z"},
             {"address": None, "user": "eve", "count": 6, "last": "2026-01-01T10:00:00Z"}]
    answers = {**JOURNAL, "audit-logs": [], "failed-sign-ins": {"guessing": found, "entries": []}, "settings": {"enforce_2fa": True},
               "pending-count": {"count": 0}, "security": {"method": "totp"}, "intelligence": RESULTS, "labstats": {"output": ""}}
    number, events = run(server(answers) + f"""
        const page = await import('{PAGE}/overview.js');
        await page.load();
        console.log(JSON.stringify([elements.figureEvents.innerHTML, elements.overviewEvents.innerHTML]));
        process.exit(0);
    """)
    assert 'aria-label="2"' in number
    assert "14 failed sign-ins from one IP" in events and "6 failed sign-ins to one account" in events
    assert 'data-to="failures" data-text="192.0.2.7"' in events


@pytest.mark.parametrize("action, detail, subject", [
    ("MENTOR_LIMIT", "Mentor limit default for eve (ID: 1)", "eve"), ("MESSAGE_SEND", "Message 'to x (ID: 9)' to eve (ID: 1)", "eve"),
    ("MESSAGE_SEND", "Message 'Exam' to 2 operatives: ana, beka", "ana, beka"), ("DB_BACKUP_DOWNLOAD", "Downloaded snapshot A.db", "A.db"),
    ("DB_RESTORE", "Restored snapshot A.db; the state before it is in B.db", "A.db")])
def test_the_journal_says_what_an_entry_is_about(action, detail, subject):
    entries = [{"time": "10:00:00", "user_id": 1, "action": action, "detail": detail}]
    assert run(server({**JOURNAL, "audit-logs": entries}) + f"""
        const {{ fetchAudit }} = await import('{PAGE}/data.js');
        console.log(JSON.stringify((await fetchAudit())[0].subject));
        process.exit(0);
    """) == subject
