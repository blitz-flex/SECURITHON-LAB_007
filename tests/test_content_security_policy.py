"""Injected markup must not be able to run code, so pages carry no handlers and every script is vouched for."""
import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
PAGES = ["/", "/login", "/register", "/dashboard", "/arena", "/appsec", "/leaderboard", "/archive", "/tracks",
         "/settings/profile", "/settings/security", "/admin/overview"]
SCRIPT = re.compile(r"<script\b([^>]*)>")


@pytest.mark.parametrize("path", PAGES)
def test_every_script_is_allowed_by_the_policy(client, admin_user, path):
    response = client.get(path, headers=admin_user["headers"])
    assert response.status_code == 200
    policy = dict(rule.split(" ", 1) for rule in response.headers["content-security-policy"].split("; "))
    nonce = re.search(r"'nonce-([\w-]{20,})'", policy["script-src"])[1]
    assert "unsafe" not in policy["script-src"]
    assert policy["object-src"] == policy["base-uri"] == policy["frame-ancestors"] == "'none'"
    scripts = SCRIPT.findall(response.text)
    assert scripts
    for attributes in scripts:
        assert f'nonce="{nonce}"' in attributes
    assert nonce not in client.get(path, headers=admin_user["headers"]).text


def test_policy_never_repeats_a_strange_host(client):
    policy = client.get("/login", headers={"Host": "x; script-src *"}).headers["content-security-policy"]
    assert "script-src *" not in policy


def test_markup_has_no_inline_handlers():
    handler = re.compile(r"\son[a-z]+\s*=\s*[\"']")
    for source in [*APP.glob("templates/**/*.html"), *APP.glob("static/js/**/*.js")]:
        if source.name != "qrcode.min.js":
            assert not handler.search(source.read_text(encoding="utf-8")), source


def test_outside_files_are_pinned_and_checked():
    tag = re.compile(r"<(?:script|link)\b[^>]*https://(?:cdnjs\.cloudflare\.com|cdn\.jsdelivr\.net)/[^>]*>")
    tags = [tag_ for source in APP.glob("templates/**/*.html") for tag_ in tag.findall(source.read_text(encoding="utf-8"))]
    assert len(tags) > 20
    for item in tags:
        assert re.search(r"\d+\.\d+\.\d+/", item) and 'integrity="sha384-' in item and "crossorigin=" in item, item


def test_every_action_in_the_markup_has_a_handler():
    scripts = "\n".join(path.read_text(encoding="utf-8") for path in APP.glob("static/js/pages/**/*.js"))
    registered = set()
    for block in re.findall(r"handleActions\(\{(.*?)\n\s*\}\);", scripts, re.S):
        registered |= set(re.findall(r"(?m)^\s*(\w+)(?=[:,])", block))
    used = set()
    for source in [*APP.glob("templates/**/*.html"), *APP.glob("static/js/pages/**/*.js")]:
        used |= set(re.findall(r'data-action="(\w+)"', source.read_text(encoding="utf-8")))
    assert used and used == registered


def test_editor_loads_what_the_dockerfile_mode_is_built_on(client):
    page = client.get("/arena").text
    assert -1 < page.find("addon/mode/simple.min.js") < page.find("mode/dockerfile/dockerfile.min.js")
