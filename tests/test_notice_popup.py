"""The pop-up's own script, with a stand-in page and a clock the test moves by hand."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

_SCRIPT = """
const timers = [], posted = [], states = [], listeners = {};
let hovered = false, unread = [{ id: 7, title: 't', message: 'm', href: '/x' }];
globalThis.setTimeout = (run, ms) => timers.push({ run, ms });
globalThis.clearTimeout = id => { if (id) timers[id - 1] = null; };
globalThis.setInterval = () => 0;
const element = name => ({
    hidden: true, addEventListener(type, run) { (listeners[name + ':' + type] ||= []).push(run); },
});
const box = { ...element('box'), matches: () => hovered, contains: node => node === 'inside the notice' };
const parts = { 'account-notice': box };
globalThis.document = {
    hidden: false, activeElement: null,
    getElementById: id => parts[id] ||= element(id),
    addEventListener(type, run) { (listeners['document:' + type] ||= []).push(run); },
};
globalThis.window = { addEventListener() {} };
globalThis.localStorage = { getItem: () => 'session' };
globalThis.fetch = async (url, options) => {
    if (options.method === 'POST') { posted.push(url); unread = []; }
    return { ok: true, json: async () => unread };
};

const settle = () => new Promise(done => setImmediate(done));
const fire = async (name) => { for (const run of listeners[name] || []) await run(); await settle(); };
const note = () => states.push([box.hidden, timers.filter(Boolean).map(timer => timer.ms)]);

await import(MODULE);
await settle(); note();                                            // shown, counting
hovered = true; await fire('box:pointerenter'); note();            // being read
hovered = false; await fire('box:pointerleave'); note();
document.activeElement = 'inside the notice'; await fire('box:focusin'); note();   // reached by keyboard
document.activeElement = null; await fire('box:focusout'); note();
document.hidden = true; await fire('document:visibilitychange'); note();           // another tab
document.hidden = false; await fire('document:visibilitychange'); note();
await timers.filter(Boolean)[0].run(); await settle();             // the time is up
console.log(JSON.stringify({ states, posted, hidden: box.hidden }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_notice_leaves_by_itself_unless_someone_is_reading_it():
    module = Path(__file__).resolve().parents[1] / "app/static/js/utils/notices.js"
    script = _SCRIPT.replace("MODULE", json.dumps(module.as_uri()))
    output = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True,
                            timeout=30)
    counting, waiting = [False, [10_000]], [False, []]
    assert json.loads(output.stdout) == {
        "states": [counting, waiting, counting, waiting, counting, waiting, counting],
        "posted": ["/api/v1/users/me/notices/7/read"], "hidden": True,
    }
