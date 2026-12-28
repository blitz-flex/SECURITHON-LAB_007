"""Text written by students, visitors or outside feeds must never become markup."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "app" / "static" / "js"
PAYLOAD = "<img src=x onerror=alert(1)>\"'"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

BROWSER = """
const elements = {};
const element = () => ({
    innerHTML: '', innerText: '', textContent: '', dataset: {}, style: {}, children: [], attributes: {},
    classList: { add() {}, remove() {}, contains: () => false, toggle() {} },
    querySelectorAll: () => [], querySelector: () => null, addEventListener() {}, remove() {}, setAttribute() {},
    append(...items) { this.children.push(...items); }, appendChild(item) { this.children.push(item); },
});
globalThis.document = {
    documentElement: { lang: 'en' }, addEventListener() {}, createElement: element,
    getElementById: id => elements[id] ??= element(), querySelectorAll: () => [], querySelector: () => null,
};
globalThis.window = globalThis;
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.sessionStorage = globalThis.localStorage;
globalThis.ui = { categories: {} };
"""


def run(script: str):
    done = subprocess.run(["node", "--input-type=module", "-e", BROWSER + script],
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def assert_inert(html: str):
    assert "&lt;img" in html
    assert "<img" not in html


def rendered(module: str, function: str, response, element_id: str) -> str:
    return run(f"""
        globalThis.fetch = async () => ({{ ok: true, json: async () => ({json.dumps(response)}) }});
        const page = await import('file://{JS}/pages/admin/{module}.js');
        await page.{function}();
        console.log(JSON.stringify(elements[{json.dumps(element_id)}].innerHTML));
        process.exit(0);
    """)


def test_mentor_questions_are_text_in_the_admin_feed():
    query = {"id": 1, "student": "eve", "category": PAYLOAD, "prompt": PAYLOAD, "used_count": 1, "chat_history": []}
    assert_inert(rendered("analytics", "loadAiMentorAnalytics", {"queries": [query]}, "aiQueryFeedBody"))


def test_client_address_is_text_in_the_session_list():
    session = {"id": 1, "username": "eve", "has_avatar": False, "ip": PAYLOAD, "activity": "Idle", "last_active": "1"}
    assert_inert(rendered("sessions", "loadSessions", [session], "sessionList"))


def test_audit_details_are_text():
    entry = {"time": "10:00:00", "user_id": 1, "action": "ANNOUNCE_SET", "detail": PAYLOAD}
    assert_inert(rendered("system", "loadAuditLogs", [entry], "auditLogList"))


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
