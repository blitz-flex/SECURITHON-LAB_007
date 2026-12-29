"""The admin console finds, counts and asks as it says it does."""
import json
import shutil

import pytest

from test_frontend_escaping import EVE, JS, PEOPLE, run, server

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
        const {{ ask, dismiss }} = await import('{PAGE}/prompt.js?v=1');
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


def test_a_crowd_behind_one_address_is_a_signal():
    ages = {"a": 1, "b": 2, "c": 20, "d": 30, "e": 1, "f": 1, "g": 1, "h": 1, "i": 1}  # hours since the last request
    places = {**dict.fromkeys("abcd", "203.0.113.17"), **dict.fromkeys("ef", "198.51.100.4"), **dict.fromkeys("ghi", "127.0.0.1")}
    signals = run(server(PEOPLE) + f"""
        const ages = {json.dumps(ages)}, places = {json.dumps(places)};
        answers.users = Object.keys(ages).map((name, id) => ({{ ...answers.users[0], id, username: name, last_ip: places[name],
            last_active: new Date(Date.now() - ages[name] * 3600e3).toISOString().slice(0, 19) }}));
        const {{ fetchUsers, findSignals }} = await import('{PAGE}/data.js');
        const users = await fetchUsers();
        console.log(JSON.stringify([findSignals(users, {{ enforce_2fa: true }}), findSignals([], {{ enforce_2fa: false }})]));
    """)
    assert signals == [[{"kind": "shared_address", "ip": "203.0.113.17", "n": 3}], [{"kind": "two_factor_optional"}]]


@pytest.mark.parametrize("command, sent", [
    ("ban eve", False), ("kick eve", False), ("lockdown on", False), ("ban nobody", False), ("lockdown", False), ("rm -rf", False),
    ("unban eve", True), ("lockdown off", True), ("status", True)])
def test_a_command_that_shuts_people_out_is_confirmed_first(command, sent):
    asked, lines = run(server({**PEOPLE, command: {"output": "OCC_CORE: NOMINAL\nDB_CONNECTION: SECURE\nCPU: 5%"}}) + f"""
        await import('{PAGE}/commands.js');
        elements.commandLine.value = {json.dumps(command)};
        elements.command.listeners.submit({{ preventDefault() {{}} }});
        await new Promise(done => setTimeout(done, 20));
        console.log(JSON.stringify([asked, elements.outputLines.children.map(line => line.textContent)]));
    """)
    assert (command in asked) is sent
    if sent:
        assert lines[-1] == "CPU: 5%"  # the server writes the other two without checking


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
