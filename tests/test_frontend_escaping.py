"""Text written by students, visitors or outside feeds must never become markup."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
JS = APP / "static" / "js"
ENGLISH = json.loads((APP / "locales" / "en.json").read_text(encoding="utf-8"))
PAYLOAD = "<img src=x onerror=alert(1)>\"'"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

BROWSER = """
const elements = {}, clicks = [];
const element = () => ({
    innerHTML: '', innerText: '', textContent: '', dataset: {}, style: {}, children: [], attributes: {}, listeners: {},
    clientHeight: 341,
    classList: { add() {}, remove() {}, contains: () => false, toggle() {} },
    querySelectorAll: () => [], querySelector: () => null, contains: () => false,
    remove() {}, setAttribute() {}, removeAttribute() {}, focus() {}, click() {}, scrollIntoView() {},
    addEventListener(type, handler) { this.listeners[type] = handler; },
    append(...items) { this.children.push(...items); }, appendChild(item) { this.children.push(item); },
    replaceChildren(...items) { this.children = items; },
});
globalThis.document = {
    documentElement: { lang: 'en' }, activeElement: null, dispatchEvent() {},
    addEventListener(type, handler) { if (type === 'click') clicks.push(handler); },
    createElement: () => Object.assign(element(), { elements: { no: element(), yes: element() } }),
    getElementById: id => elements[id] ??= element(), querySelectorAll: () => [], querySelector: () => null,
};
const press = (action, data) => clicks.forEach(click => click({ target: { closest: () => ({ dataset: { action, ...data } }) } }));
globalThis.window = globalThis;
globalThis.getComputedStyle = () => ({ getPropertyValue: () => '31px' });  // the height of a row: ten of them and the headings
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.sessionStorage = globalThis.localStorage;
globalThis.ui = """ + json.dumps({**ENGLISH["client"], "console": ENGLISH["console"]}) + ";\n"


def run(script: str):
    done = subprocess.run(["node", "--input-type=module", "-"], input=BROWSER + script,
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def assert_inert(html: str):
    assert "&lt;img" in html
    assert "<img" not in html


def server(answers: dict) -> str:
    """A server that answers by the last part of the address, or by the shell command that it is sent."""
    return f"""
        const answers = {json.dumps(answers)}, asked = [];
        globalThis.fetch = async (url, {{ body }}) => {{
            const name = body ? JSON.parse(body).command : url.split('/').pop().replace(/=.*/, '');
            asked.push(name);
            return {{ ok: true, status: 200, json: async () => answers[name] }};
        }};
    """


def section(module: str, answers: dict, *ids: str, opened: str = "") -> list[str]:
    """What a section of the admin console writes into these elements, with one row of its table opened."""
    return run(server(answers) + f"""
        const page = await import('file://{JS}/pages/admin/{module}.js');
        await page.load();
        if ({json.dumps(opened)}) page.list.toggle({json.dumps(opened)});
        await new Promise(done => setTimeout(done, 20));
        console.log(JSON.stringify({json.dumps(ids)}.map(id => elements[id].innerHTML)));
        process.exit(0);
    """)


EVE = {"id": 1, "username": "eve", "email": PAYLOAD, "full_name": PAYLOAD, "is_superuser": False, "is_active": True,
       "is_mfa_enabled": False, "points": 5, "solved_labs": "[]", "last_active": "2026-01-01T10:00:00", "last_ip": PAYLOAD,
       "user_agent": PAYLOAD}
PEOPLE = {"users": [EVE], "sessions": [{"id": 1, "activity": "Idle"}]}
FRICTION = {"challenge_id": PAYLOAD, "title": PAYLOAD, "category": PAYLOAD, "difficulty": "Easy", "attempts": 9, "solves": 0,
            "friction_score": 100, "friction_level": "HIGH", "avg_time_mins": None}
RESULTS = {"summary": {"total_events": 9, "total_solved": 0}, "friction": [FRICTION],
           "events": [{"id": "LAB-1", "user": PAYLOAD, "challenge_id": PAYLOAD, "status": "IN PROGRESS", "date": "2026-01-01 10:00:00"}]}
REFUSED = {"days": 30, "last_day": 1, "guessing": [{"address": PAYLOAD, "user": None, "count": 9, "last": "2026-01-01T10:00:00Z"}],
           "entries": [{"id": 7, "time": "2026-01-01T10:00:00Z", "user": PAYLOAD, "reason": "password", "address": PAYLOAD, "user_agent": PAYLOAD}]}
TRIED = [{"id": 3, "user": PAYLOAD, "challenge_id": PAYLOAD, "title": PAYLOAD, "attempts": 4, "solved": True, "score": 80, "seconds": 90,
          "has_code": True, "opened_at": "2026-01-01T10:00:00Z", "updated_at": "2026-01-01T11:00:00Z"}]
JOURNAL = {**PEOPLE, "failed-sign-ins": REFUSED, "backups": {"supported": True, "copies": []}, "auditlog 50": {"output": "  [2026-01-01 10:00:00] uid=1"},
           "audit-logs": [{"time": "10:00:00", "user_id": 1, "action": "ANNOUNCE_SET", "detail": f"Announcement set: {PAYLOAD}"}]}


def test_mentor_questions_are_text_in_the_admin_feed():
    query = {"id": 1, "student": PAYLOAD, "category": PAYLOAD, "prompt": PAYLOAD, "used_count": 1, "time": "3h ago",
             "challenge_id": PAYLOAD, "chat_history": [{"role": "user", "content": PAYLOAD}]}
    answer = {"queries": [query], "stats": {"total_prompts": 1}, "topics": [{"name": PAYLOAD, "percent": 100}]}
    for html in section("mentor", {**PEOPLE, "intelligence": RESULTS, "ai-analytics": answer, "settings": {"mentor_weekly_limit": 30}}, "chatsRows", "chats-category", "mentorTopics", opened="1"):
        assert_inert(html)


def test_what_an_account_says_about_itself_is_text_in_the_user_list():
    solver = {**EVE, "solved_labs": json.dumps([PAYLOAD])}
    about = {"registered_at": "2025-01-01T10:00:00Z", "failed_sign_ins": 2, "mentor": {"limit": 5, "own_limit": 5, "used": 1}}
    [rows] = section("users", {**PEOPLE, "users": [solver], "intelligence": RESULTS, "1": about, "attempts?user_id": TRIED}, "usersRows", opened="1")
    assert_inert(rows)
    assert rows.count("&lt;img") > 4  # the row and its details
    assert "1 Jan 2025" in rows and "5 a week per lab · own limit. Asked this week: 1" in rows
    assert 'data-action="showCode"' in rows


def test_audit_details_are_text():
    unknown = {"time": "10:00:00", "user_id": 1, "action": PAYLOAD, "detail": PAYLOAD}
    for html in section("journal", {**JOURNAL, "audit-logs": [unknown]}, "auditRows", "audit-kind", opened="0"):
        assert_inert(html)


def test_refused_sign_ins_are_text():
    shown = run(server({**JOURNAL, "audit-logs": []}) + f"""
        const page = await import('file://{JS}/pages/admin/journal.js');
        await page.load();
        page.reveal('failures');
        page.list.toggle('7');
        console.log(JSON.stringify([elements.failuresRows.innerHTML, elements.failuresGuessing.innerHTML]));
        process.exit(0);
    """)
    for html in shown:
        assert_inert(html)


def test_an_accepted_solution_is_text():
    rows = run(server({**PEOPLE, "intelligence": RESULTS, "1": {"mentor": None}, "attempts?user_id": TRIED, "code": {"code": PAYLOAD * 2}}) + f"""
        const page = await import('file://{JS}/pages/admin/users.js');
        await page.load();
        page.list.toggle('1');
        await new Promise(done => setTimeout(done, 20));
        press('showCode', {{ question: 'user_id=1', id: '3' }});
        await new Promise(done => setTimeout(done, 20));
        console.log(JSON.stringify(elements.usersRows.innerHTML));
        process.exit(0);
    """)
    assert_inert(rows)
    assert "<pre" in rows


def test_the_first_admin_page_shows_text():
    answers = {**JOURNAL, "settings": {"enforce_2fa": True}, "audit-logs": [
        {"time": "10:00:00", "user_id": 1, "action": "USER_DELETE", "detail": "Operative <img (ID: 7) permanently removed."}],
        "pending-count": {"count": 1}, "security": {"method": None}, "intelligence": RESULTS,
        "labstats": {"output": f"- Session: 0a1b... | Challenge: {PAYLOAD} | Status: online"}}
    for html in section("overview", answers, "overviewOnline", "overviewEvents", "figureLabs"):
        assert_inert(html)


def test_answers_of_students_are_text_in_the_analysis():
    named = {**EVE, "username": PAYLOAD, "solved_labs": json.dumps([PAYLOAD])}
    for html in section("analytics", {**PEOPLE, "users": [named], "intelligence": RESULTS, "attempts?challenge_id": TRIED}, "hardRows", "attemptsRows", opened=PAYLOAD):
        assert_inert(html)


def test_labs_of_an_outside_feed_are_text_in_the_catalog():
    lab = {**dict.fromkeys(("title", "category", "track_group", "description", "cwe", "file_context", "difficulty"), PAYLOAD),
           "id": "LIVE_1", "cvss": 9.8, "is_live": True}
    for html in section("labs", {**PEOPLE, "intelligence": RESULTS, "curriculum": [lab], "attempts?challenge_id": TRIED}, "labsRows", "labs-category", opened="LIVE_1"):
        assert_inert(html)


def test_a_command_and_its_answer_are_text():
    typed, answer = run(server({f"users {PAYLOAD}": {"output": PAYLOAD}}) + f"""
        await import('file://{JS}/pages/admin/commands.js');
        elements.commandLine.value = {json.dumps(f"users {PAYLOAD}")};
        elements.command.listeners.submit({{ preventDefault() {{}} }});
        await new Promise(done => setTimeout(done));
        console.log(JSON.stringify(elements.outputLines.children));
    """)
    assert_inert(typed["innerHTML"])
    assert (answer["innerHTML"], answer["textContent"]) == ("", PAYLOAD)


def test_a_question_before_a_change_is_text():
    [form] = run(f"""
        const {{ ask }} = await import('file://{JS}/pages/admin/prompt.js');
        const text = {json.dumps(PAYLOAD)};
        ask(document.getElementById('place'), {{ question: text, effect: text, word: text, label: text }});
        console.log(JSON.stringify(elements.place.children));
    """)
    assert_inert(form["innerHTML"])
    assert form["innerHTML"].count("&lt;img") == 4


def test_toast_messages_are_text():
    toast = run(f"""
        const {{ showToast }} = await import('file://{JS}/pages/admin/shared.js');
        showToast({json.dumps(PAYLOAD)}, 'error');
        console.log(JSON.stringify(elements.toastContainer.children[0]));
        process.exit(0);
    """)
    assert toast["innerHTML"] == ""
    assert toast["children"][1] == f" {PAYLOAD}"


@pytest.mark.parametrize("stage", ["commit", "build", "cluster"])
def test_outside_advisories_are_text(stage):
    fields = ("id", "severity", "cvss_score", "published", "description", "ghsa_id", "cve_id", "summary",
              "published_at", "html_url", "name", "version", "repository")
    html = run(f"""
        const {{ intelCardMarkup }} = await import('file://{JS}/utils/intelCard.js');
        console.log(JSON.stringify(intelCardMarkup('{stage}', {json.dumps(dict.fromkeys(fields, PAYLOAD))}, {{}})));
    """)
    assert_inert(html)


def test_advisory_links_only_lead_to_github():
    links = ["https://github.com/advisories/GHSA-1", "javascript:alert(1)", "https://github.com.evil.test/x", "", None]
    markup = run(f"""
        const {{ intelCardMarkup }} = await import('file://{JS}/utils/intelCard.js');
        console.log(JSON.stringify({json.dumps(links)}.map(html_url => intelCardMarkup('build', {{ html_url }}, {{}}))));
    """)
    assert ["href=" in html for html in markup] == [True, False, False, False, False]
