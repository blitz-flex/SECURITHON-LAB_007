import json

import pytest

from app.api.deps import get_current_user, limited_reader
from app.api.v1.endpoints import appsec, infrasec
from app.models.user import User
from app.services import lab_translation as tr


@pytest.fixture(autouse=True)
def translations(monkeypatch):
    monkeypatch.setattr(tr, "_cache", {})
    monkeypatch.setattr(tr, "_retry_after", {})
    monkeypatch.setattr(tr.settings, "GEMINI_API_KEY", "test")


@pytest.mark.asyncio
async def test_new_labs_in_both_catalogs(client, monkeypatch):
    # A test account would keep SQLite locked while the translator saves its work.
    client.app.dependency_overrides[limited_reader] = lambda: None
    client.app.dependency_overrides[get_current_user] = lambda: User(is_superuser=True)
    labs = [
        dict(id="APPSEC_NEW", title="Access", task="Review access", briefing="See CWE-287",
             hint="Read the policy", history_case_study="Example from 2024", vulnCode=["private"]),
        dict(id="NET_999", title="Network", task="Check policy", description="Check version 2.1",
             level=901, starter="private"),
    ]
    monkeypatch.setattr(tr, "local_labs", lambda: labs)
    monkeypatch.setattr("app.services.challenge_metadata_service.local_labs", lambda track: labs[1:])
    monkeypatch.setattr(appsec, "load_appsec_curriculum", lambda: labs[:1])
    monkeypatch.setattr(infrasec, "_cisa_kev_cache", {"items": []})
    monkeypatch.setattr(infrasec, "_cached_cisa_kev_is_fresh", lambda: True)
    calls = []

    async def translate(key, payload, *, models):
        assert models == tr.TRANSLATION_MODELS
        source = json.loads(payload["contents"][0]["parts"][0]["text"])
        assert "private" not in str(source) and "id" not in source
        calls.append(source)
        return json.dumps({k: "ტესტი " + v for k, v in source.items()})

    monkeypatch.setattr(tr, "generate_text", translate)
    client.cookies.set("language", "ka")
    url = "/api/v1/appsec/curriculum"
    pending = client.get(url)
    assert pending.json()[0]["translation_pending"]
    assert pending.headers["X-Translation-Revision"] == tr.translation_revision()
    before = tr.translation_revision()
    await tr.refresh_translations([])
    assert before != tr.translation_revision()
    status = client.get("/api/v1/infrasec/live-feed-status")
    assert status.headers["X-Translation-Revision"] == tr.translation_revision()
    for path in (url, "/api/v1/infrasec/curriculum"):
        row = client.get(path).json()[0]
        assert row["situation_report"].startswith("ტესტი ")
        assert row["translation_ka"]["task"] == "ტესტი " + row["task"]
    assert calls[0]["history_case_study"] == "Example from 2024"
    assert calls[1]["briefing"] == "Check version 2.1"
    assert len(calls) == 2

    client.cookies.set("language", "en")
    original = client.get(url).json()[0]
    assert original["situation_report"] == "See CWE-287" and "translation_ka" not in original
    labs[0]["briefing"] = "Corrected CWE-287"
    assert tr.localized_labs(labs, "ka")[0]["translation_pending"]
    await tr.refresh_translations([])
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_kev_revision_persistence_and_curated_priority(monkeypatch):
    item = {"cveID": "CVE-2026-45498", "shortDescription":
            "Microsoft Defender contains an unspecified vulnerability that allows for denial of service."}
    changed = {**item, "shortDescription": "New report for version 3.2"}
    calls = []

    async def translate(key, payload, *, models):
        assert models == tr.TRANSLATION_MODELS
        calls.append(payload)
        return json.dumps({"overview": "ახალი აღწერა 3.2 ვერსიისთვის"})

    monkeypatch.setattr(tr, "generate_text", translate)
    monkeypatch.setattr(infrasec, "_cisa_kev_cache", {"items": [changed]})
    await tr.refresh_translations([item, changed, changed])
    assert len(calls) == 1
    assert "Microsoft Defender" in tr.kev_overview(item)
    assert "ახალი აღწერა" in infrasec.live_labs("ka")[0]["situation_report"]
    assert changed["shortDescription"] in infrasec.live_labs()[0]["situation_report"]
    tr._cache.clear()
    monkeypatch.setattr(tr.settings, "GEMINI_API_KEY", None)
    await tr.refresh_translations([changed, {"shortDescription": "Uncached"}])
    assert tr.kev_overview(changed) == "ახალი აღწერა 3.2 ვერსიისთვის"
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["{}", "bad json", '{"overview":"English 18"}', '{"overview":"ტესტი 17"}'])
async def test_invalid_translations_keep_original(monkeypatch, bad):
    async def invalid(key, payload, *, models):
        assert models == tr.TRANSLATION_MODELS
        return bad

    monkeypatch.setattr(tr, "generate_text", invalid)
    item = {"cveID": "CVE-2026-12345", "shortDescription": "Original report 18"}
    monkeypatch.setattr(infrasec, "_cisa_kev_cache", {"items": [item]})
    await tr.refresh_translations([item])
    assert not tr._cache
    assert "Original report 18" in infrasec.live_labs("ka")[0]["situation_report"]


@pytest.mark.asyncio
async def test_worker_skips_incomplete_response_and_continues(monkeypatch):
    import httpx

    from app.services import gemini

    def respond(request):
        assert request.headers["x-goog-api-key"] == "test"
        assert "key=" not in str(request.url)
        payload = json.loads(request.content)
        assert payload["generationConfig"]["responseMimeType"] == "application/json"
        source = json.loads(payload["contents"][0]["parts"][0]["text"])
        if source["overview"] == "Unavailable":
            return httpx.Response(200, json={"candidates": []})
        return httpx.Response(200, json={"candidates": [{
            "finishReason": "STOP", "content": {"parts": [{"text": '{"overview":"სრული აღწერა"}'}]},
        }]})

    client = httpx.AsyncClient
    monkeypatch.setattr(gemini.httpx, "AsyncClient",
                        lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    items = [{"shortDescription": "Unavailable"}, {"shortDescription": "Available"}]
    await tr.refresh_translations(items)
    assert tr.kev_overview(items[0]) is None
    assert tr.kev_overview(items[1]) == "სრული აღწერა"
