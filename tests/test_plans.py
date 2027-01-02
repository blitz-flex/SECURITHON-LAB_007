"""The free plan opens three labs. Everything else, and the Incident Archive, needs Pro, and the server is what checks it."""
import json

import pytest

from app.api.v1.endpoints import ai, infrasec
from app.models.user import User
from app.services import plans
from app.services.ai_mentor_quota_service import get_or_create_quota, get_quota_limit, increment_quota_after_success
from app.services.challenge_metadata_service import find_lab, local_labs, prerequisite
from app.services.lab_translation import LABS
from app.services.platform_config import PLATFORM_CONFIG

API = "/api/v1"
FREE, PAID = "APPSEC_NVD_001", "APPSEC_NVD_003"
SECRET = ("briefing", "task", "hint", "vulnCode", "situation_report", "history_case_study", "description", "translation_ka")


def _record(number, month, name):
    return {"cveID": f"CVE-2026-{number}", "dateAdded": f"{month}-20", "vulnerabilityName": name, "_lab_difficulty": "Easy"}


FREE_INFRA = ["LIVE_REAL_CVE-2026-9901", "LIVE_REAL_CVE-2026-9904"]
PAID_INFRA = ["LIVE_REAL_CVE-2026-9902", "LIVE_REAL_CVE-2026-9903", "LIVE_REAL_CVE-2026-9905"]


@pytest.fixture
def feed(monkeypatch):
    """A few vulnerabilities, without asking CISA for the others."""
    items = [
        _record(9905, "2026-04", "Hard-Coded Credentials"),  # a third kind of code: two are free
        _record(9904, "2026-03", "Command Injection"),
        _record(9903, "2026-02", "SQL Injection"),  # the same code as in the month before
        _record(9901, "2026-01", "SQL Injection"),
        _record(9902, "2026-01", "SQL Injection"),  # waits for the one before it
    ]

    async def cached(*_args):
        return infrasec._cisa_kev_cache["items"]

    monkeypatch.setitem(infrasec._cisa_kev_cache, "items", items)
    monkeypatch.setattr(infrasec, "get_cached_cisa_kev", cached)


@pytest.fixture
def free_user(db, normal_user):
    normal_user["user"].is_pro = False
    db.commit()
    return normal_user


def _requests(client, headers, lab):
    """Every request that opens a lab or answers something about it."""
    chat = {"challenge_id": lab, "user_code": "x = 1", "messages": [{"role": "user", "content": "What should I inspect?"}]}
    return {
        "open": client.post(f"{API}/arena/open", json={"challenge_id": lab}, headers=headers),
        "verify": client.post(f"{API}/arena/verify", json={"challenge_id": lab, "code": "x = 1"}, headers=headers),
        "chat": client.post(f"{API}/ai/chat", json=chat, headers=headers),
        "quota": client.get(f"{API}/ai/quota/{lab}", headers=headers),
    }


def _refused(response):
    return response.status_code == 403 and response.json()["detail"] == "PRO_REQUIRED"


def test_free_labs_are_the_first_of_each_category():
    labs = {lab["id"]: lab for lab in local_labs("appsec")}
    free = plans.free_lab_ids()
    assert len(free) == plans.FREE_LABS["appsec"] == len({labs[name]["category"] for name in free})
    assert FREE in free and PAID not in free
    assert all(prerequisite(name) is None for name in free)


def test_the_next_lab_is_free_when_the_first_is_disabled(monkeypatch):
    first = plans.free_lab_ids()
    labs = [{**lab, "disabled": lab["id"] == first[0]} for lab in local_labs("appsec")]
    monkeypatch.setattr(plans, "local_labs", lambda track: labs)
    second = plans.free_lab_ids()
    assert len(second) == plans.FREE_LABS["appsec"] and first[0] not in second and second[1:] == first[1:]


def test_free_infrasec_labs_are_old_easy_and_different(feed):
    """A new month must not move them: somebody may be working on one."""
    infra = lambda: [name for name in plans.free_lab_ids() if name.startswith("LIVE_REAL_")]
    assert infra() == FREE_INFRA and len(FREE_INFRA) == plans.FREE_LABS["infrasec"]
    assert all(prerequisite(name) is None for name in infra())
    infrasec._cisa_kev_cache["items"] = [_record(9999, "2026-12", "Path Traversal"), *infrasec._cisa_kev_cache["items"]]
    assert infra() == FREE_INFRA
    infrasec._cisa_kev_cache["items"] = [dict(item, _lab_difficulty="Hard") for item in infrasec._cisa_kev_cache["items"]]
    assert all(find_lab(name)["difficulty"] == "Easy" for name in infra())


def test_free_account_opens_only_free_labs(client, free_user, feed, monkeypatch):
    async def answer(*_args, **_kwargs):
        return "Look at the query."

    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "server-key")
    monkeypatch.setattr(ai, "_call_gemini", answer)
    for lab in plans.free_lab_ids():
        assert {name: response.status_code for name, response in _requests(client, free_user["headers"], lab).items()} == {
            "open": 200, "verify": 200, "chat": 200, "quota": 200}
    for lab in (PAID, *PAID_INFRA):
        answers = _requests(client, free_user["headers"], lab)
        assert all(_refused(response) for response in answers.values()), {name: response.text for name, response in answers.items()}


def test_a_solved_lab_closes_too_but_keeps_its_points(client, db, free_user):
    user = free_user["user"]
    user.solved_labs, user.points = json.dumps([PAID]), 250
    db.commit()
    assert _refused(client.post(f"{API}/arena/open", json={"challenge_id": PAID}, headers=free_user["headers"]))
    me = client.get(f"{API}/users/me", headers=free_user["headers"]).json()
    assert me["points"] == 250 and PAID in me["solved_labs"]


def test_terminal_follows_its_lab(client, free_user, admin_user):
    start = lambda lab, who: client.post(f"{API}/lab/start", json={"challenge_id": lab}, headers=who["headers"])
    names = lambda who: [lab["id"] for lab in client.get(f"{API}/lab/challenges", headers=who["headers"]).json()]
    assert _refused(start("cmdi_basic", free_user)) and not _refused(start("sqli_basic", free_user))
    assert not _refused(start("cmdi_basic", admin_user))
    assert names(free_user) == ["sqli_basic"] and names(admin_user) == ["sqli_basic", "cmdi_basic"]


def test_terminal_opens_with_a_free_infrasec_lab(client, free_user, feed):
    """One of the free labs has the code that the second terminal is made for."""
    start = client.post(f"{API}/lab/start", json={"challenge_id": "cmdi_basic"}, headers=free_user["headers"])
    assert not _refused(start)


@pytest.mark.parametrize("language", ["en", "ka"])
@pytest.mark.parametrize("track", ["appsec", "infrasec"])
def test_catalog_lists_locked_labs_without_their_content(client, db, free_user, feed, track, language):
    client.cookies.set("language", language)
    url = f"{API}/{track}/curriculum"
    listed = client.get(url, headers=free_user["headers"]).json()
    free_user["user"].is_pro = True
    db.commit()
    whole = {lab["id"]: lab for lab in client.get(url, headers=free_user["headers"]).json()}
    assert [lab["id"] for lab in listed] == list(whole) and whole
    assert not any("requires_pro" in lab for lab in whole.values())
    opened = [lab for lab in listed if not lab.get("requires_pro")]
    assert sorted(lab["id"] for lab in opened) == sorted(name for name in plans.free_lab_ids() if (name in FREE_INFRA) == (track == "infrasec"))
    assert len(opened) == plans.FREE_LABS[track]
    assert all(lab == whole[lab["id"]] for lab in opened)
    for lab in listed:
        if lab.get("requires_pro"):
            assert lab["title"] and not lab.keys() & set(SECRET)
            told = json.dumps(lab, ensure_ascii=False)
            for field in SECRET:
                text = whole[lab["id"]].get(field)
                assert not isinstance(text, str) or len(text) < 30 or text not in told, (lab["id"], field)


def test_single_infrasec_lab_is_locked_too(client, db, free_user, feed):
    labs = client.get(f"{API}/infrasec/curriculum", headers=free_user["headers"]).json()
    level = next(lab["level"] for lab in labs if lab["id"] == PAID_INFRA[0])
    url = f"{API}/infrasec/level/{level}"
    locked = client.get(url, headers=free_user["headers"]).json()
    assert locked["requires_pro"] and not locked.keys() & set(SECRET)
    free_user["user"].is_pro = True
    db.commit()
    assert client.get(url, headers=free_user["headers"]).json()["vulnCode"]


def test_archive_needs_pro(client, db, free_user, admin_user, feed):
    for url in (f"{API}/infrasec/archive-feed", f"{API}/infrasec/archive-feed?limit=3"):
        assert _refused(client.get(url, headers=free_user["headers"]))
        assert client.get(url, headers=admin_user["headers"]).status_code == 200
    free_user["user"].is_pro = True
    db.commit()
    assert client.get(f"{API}/infrasec/archive-feed", headers=free_user["headers"]).json()["records"]


@pytest.mark.parametrize("page", ["/appsec", "/arena"])
def test_georgian_pages_do_not_carry_the_texts_of_the_labs(client, page):
    """Anybody can open the page itself, so only the titles may be in it."""
    client.cookies.set("language", "ka")
    response = client.get(page)
    assert response.status_code == 200
    escaped = lambda text: json.dumps(text)[1:-1]
    assert escaped(LABS[PAID]["title"]) in response.text or LABS[PAID]["title"] in response.text
    for copy in LABS.values():
        for field in ("hint", "task", "briefing"):
            assert copy[field] not in response.text and escaped(copy[field]) not in response.text


def test_georgian_texts_come_with_an_open_lab(client, normal_user, feed):
    client.cookies.set("language", "ka")
    for track in ("appsec", "infrasec"):
        labs = client.get(f"{API}/{track}/curriculum", headers=normal_user["headers"]).json()
        assert labs and all(lab["translation_ka"]["task"] and lab["translation_ka"]["title"] for lab in labs)


@pytest.mark.parametrize("platform,own,pro,limit", [
    (30, None, False, 30), (30, None, True, 100), (200, None, True, 200), (0, None, True, 0), (30, 5, True, 5), (30, 0, True, 0), (0, 7, True, 7),
])
def test_mentor_limit_of_the_plan(db, normal_user, monkeypatch, platform, own, pro, limit):
    """The limit that is shown and the one that counts the questions are the same."""
    monkeypatch.setitem(PLATFORM_CONFIG, "mentor_weekly_limit", platform)
    user = normal_user["user"]
    user.is_pro, user.mentor_limit = pro, own
    db.commit()
    assert get_quota_limit(user) == limit
    quota = get_or_create_quota(db, user_id=user.id, challenge_id=FREE)
    quota.used_count = max(limit - 1, 0)
    db.commit()
    for left in ([True, False] if limit else [False]):
        assert bool(increment_quota_after_success(db, quota.id, [])) is left


def test_administrator_gives_and_takes_pro(client, free_user, admin_user, feed, monkeypatch):
    logged = []
    monkeypatch.setattr("app.api.v1.endpoints.admin.users.add_audit_log", lambda *entry: logged.append(entry[1]))
    user = free_user["user"]
    act = lambda action, who=admin_user: client.post(f"{API}/admin/users/{user.id}/action", json={"action": action}, headers=who["headers"])
    assert act("grant_pro", free_user).status_code == 403
    assert act("grant_pro").json()["is_pro"] is True
    assert client.get(f"{API}/infrasec/archive-feed", headers=free_user["headers"]).status_code == 200
    listed = client.get(f"{API}/admin/users", headers=admin_user["headers"]).json()
    assert {row["username"]: row["is_pro"] for row in listed}[user.username] is True
    assert act("revoke_pro").json()["is_pro"] is False
    assert _refused(client.get(f"{API}/infrasec/archive-feed", headers=free_user["headers"]))
    assert logged == ["USER_GRANT_PRO", "USER_REVOKE_PRO"]


def test_administrator_gives_pro_to_several(client, db, free_user, admin_user):
    url, user = f"{API}/admin/users/bulk-action", free_user["user"]
    for action, expected in (("grant_pro", True), ("revoke_pro", False)):
        response = client.post(url, json={"user_ids": [user.id], "action": action}, headers=admin_user["headers"])
        assert response.json()["affected"] == 1
        db.refresh(user)
        assert user.is_pro is expected


def test_nobody_gives_pro_to_themselves(client, db, free_user):
    for method, path in (("PUT", "/users/me"), ("PATCH", "/users/me")):
        client.request(method, f"{API}{path}", json={"is_pro": True, "full_name": "Somebody"}, headers=free_user["headers"])
    client.post(f"{API}/auth/register", json={"username": "newcomer", "email": "newcomer@example.com", "password": "Str0ng-pass-123", "is_pro": True})
    db.expire_all()
    assert not any(row.is_pro for row in db.query(User))
