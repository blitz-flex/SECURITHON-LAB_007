"""The sign-in and registration pages, and the script their forms share."""
import json
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app.services import google_oidc

GOOGLE_START = "/api/v1/auth/google/start"


class Markup(HTMLParser):
    """Every element of a page with its attributes and the text inside it."""
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self, html):
        super().__init__()
        self.elements, self.open = [], []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        element = {"tag": tag, "attrs": {name: value or "" for name, value in attrs}, "text": ""}
        self.elements.append(element)
        if tag not in self.VOID:
            self.open.append(element)

    def handle_endtag(self, tag):
        while self.open and self.open.pop()["tag"] != tag:
            pass

    def handle_data(self, data):
        for element in self.open:
            element["text"] += data.strip()


def elements(client, path, language="en"):
    client.cookies.set("language", language)
    response = client.get(path)
    assert response.status_code == 200
    return Markup(response.text).elements


@pytest.mark.parametrize("language", ["en", "ka"])
@pytest.mark.parametrize("path", ["/login", "/register"])
def test_every_field_and_control_has_a_name(client, monkeypatch, path, language):
    monkeypatch.setattr(google_oidc, "configured", lambda: True)
    page = elements(client, path, language)
    ids = [element["attrs"]["id"] for element in page if "id" in element["attrs"]]
    assert len(ids) == len(set(ids))
    labelled = {element["attrs"].get("for") for element in page if element["tag"] == "label" and element["text"]}
    for element in page:
        attributes = element["attrs"]
        if element["tag"] == "input":
            assert attributes["id"] in labelled, attributes["id"]
        if element["tag"] in {"a", "button", "h1", "li"}:
            assert element["text"] or attributes.get("aria-label"), attributes
        for reference in ("aria-controls", "aria-describedby", "aria-labelledby", "for"):
            for target in attributes.get(reference, "").split():
                assert target in ids, (attributes, target)


@pytest.mark.parametrize("configured", [True, False])
def test_google_leaves_no_gap_when_it_is_off(client, monkeypatch, configured):
    monkeypatch.setattr(google_oidc, "configured", lambda: configured)
    login, register = elements(client, "/login"), elements(client, "/register")
    for page in (login, register):
        assert any(element["attrs"].get("href") == GOOGLE_START for element in page) == configured
    # On the sign-in page the "or" block stays for the script to show if the browser can do passkeys.
    alternatives = next(element for element in login if element["attrs"].get("id") == "authAlternatives")
    assert ("hidden" in alternatives["attrs"]) != configured
    assert any(element["attrs"].get("class") == "auth-alt" for element in register) == configured


_SCRIPT = """
globalThis.ui = { password_rule_met: 'met' };
const timers = [];
globalThis.setTimeout = run => timers.push(run);
globalThis.clearTimeout = id => { if (id) timers[id - 1] = null; };
const tick = () => { const at = timers.findIndex(Boolean); const run = timers[at]; timers[at] = null; run(); };
globalThis.document = { body: {}, activeElement: null, createElement: () => ({ setAttribute() {} }) };
const { busy, passwordRules, resendTimer } = await import(MODULE);
const seen = [];

const again = { textContent: ' Send again ', disabled: false };
const timer = resendTimer(again, 2);
const note = () => seen.push([again.disabled, again.textContent]);
timer.start(); note(); tick(); note(); tick(); note();
timer.start(); timer.stop(); note();
seen.push(['ticks left', timers.filter(Boolean).length]);

const button = {
    childNodes: ['Sign in'], textContent: 'Sign in', disabled: false, attributes: {},
    replaceChildren(...nodes) { this.childNodes = nodes; },
    setAttribute(name, value) { this.attributes[name] = value; },
    removeAttribute(name) { delete this.attributes[name]; },
    focus() { seen.push(['focused again']); },
};
const state = () => seen.push([button.disabled, button.childNodes.filter(n => typeof n === 'string'), { ...button.attributes }]);
document.activeElement = button;
busy(button, true); busy(button, true); state();
document.activeElement = document.body;                 // a disabled button loses the keyboard's place
busy(button, false); busy(button, false); state();

const item = rule => ({ dataset: { rule }, note: {}, met: false,
    classList: { toggle(_, on) { this.owner.met = on; } }, querySelector() { return this.note; } });
const rules = ['length', 'letter', 'digit'].map(item);
for (const rule of rules) rule.classList.owner = rule;
const input = { value: '', addEventListener(_, run) { this.typed = run; } };
passwordRules(input, { querySelectorAll: () => rules });
input.value = 'abcdefgh'; input.typed();
seen.push(rules.map(rule => [rule.met, rule.note.textContent]));
console.log(JSON.stringify(seen));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_waiting_buttons_send_again_and_password_rules():
    module = Path(__file__).resolve().parents[1] / "app/static/js/utils/authForm.js"
    script = _SCRIPT.replace("MODULE", json.dumps(module.as_uri()))
    output = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True,
                            timeout=30)
    assert json.loads(output.stdout) == [
        [True, "Send again (0:02)"], [True, "Send again (0:01)"], [False, "Send again"], [False, "Send again"],
        ["ticks left", 0],
        [True, [" Sign in"], {"aria-busy": "true"}], ["focused again"], [False, ["Sign in"], {}],
        [[True, " (met)"], [True, " (met)"], [False, ""]],
    ]
