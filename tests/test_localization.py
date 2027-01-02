import json
import re
from pathlib import Path

import pytest

from app.api.v1.endpoints import ai, infrasec
from app.api.v1.endpoints.appsec import load_appsec_curriculum
from app.web.i18n import CATALOGS, georgian_situation_report


def _placeholders(table):
    """The names that a text is filled with, for every text of a nested table."""
    return {key: _placeholders(text) if isinstance(text, dict) else set(re.findall(r"\{(\w+)\}", text)) for key, text in table.items()}


def test_admin_console_has_every_text_it_asks_for():
    app = Path(__file__).parents[1] / "app"
    en, ka = [json.loads((app / "locales" / f"{lang}.json").read_text(encoding="utf-8"))["console"] for lang in ("en", "ka")]
    assert _placeholders(en) == _placeholders(ka)
    asked = set()
    for source in [app / "templates/pages/admin.html", *app.glob("templates/components/admin/*.html")]:
        asked |= set(re.findall(r"tr\.console\.(\w+)", source.read_text(encoding="utf-8")))
    for source in app.glob("static/js/pages/admin/*.js"):
        asked |= set(re.findall(r"(?:\bt\(|label: )'(\w+)'", source.read_text(encoding="utf-8")))
    assert len(asked) > 150 and asked <= en.keys()


def test_translation_coverage():
    root = Path(__file__).parents[1] / "app" / "locales"
    en, ka = [json.loads((root / f"{lang}.json").read_text()) for lang in ("en", "ka")]
    assert en.keys() == ka.keys()
    assert en["client"].keys() == ka["client"].keys()
    labs = CATALOGS["ka"]["labs"]
    scenarios = [*infrasec._KEYWORD_SCENARIOS, *infrasec._TRACK_SCENARIOS.values(), infrasec._DEFAULT_SCENARIO]
    reviewed = [lab for lab in load_appsec_curriculum() if lab["id"] in labs]
    assert len(reviewed) >= 24
    for key in [lab["id"] for lab in reviewed] + [s["file"] for s in scenarios]:
        assert all(labs[key][field] for field in ("title", "task", "briefing", "hint"))
    for lab in reviewed:
        copy = labs[lab["id"]]
        assert copy["history_case_study"]
        source, body = copy["briefing"].split("\n", 1)
        assert source and re.search("[ა-ჰ]", body)
        for token in re.findall(r"GHSA-[a-z0-9-]+|[0-9]+|[A-Z]{2,}", lab["briefing"]):
            assert token in copy["briefing"]
    assert len(ka["client"]["months"]) == 12


@pytest.mark.parametrize("lang", ["en", "ka"])
def test_weekly_quota_text(client, monkeypatch, lang):
    monkeypatch.setattr("app.web.pages.get_quota_limit", lambda: 37)
    client.cookies.set("language", lang)
    catalog = CATALOGS[lang]
    assert client.get("/").text.count(f"37 {catalog['ai_mentor_queries_per_challenge_each_week']}") == 3
    assert catalog["email_on_ai_quota_reset"] in client.get("/settings/notifications").text


def test_language_is_per_browser_and_defaults_to_english(client):
    for cookie, lang, label in [("ka", "ka", "რეიტინგი"), ("invalid", "en", "Leaderboard"), ("en", "en", "Leaderboard")]:
        client.cookies.set("language", cookie)
        response = client.get("/leaderboard")
        assert f'<html lang="{lang}">' in response.text
        assert f'<span>{label}</span>' in response.text
        assert "Cookie" in response.headers["vary"]


@pytest.mark.parametrize("mode", ["socratic", "step_by_step", "analyze_code"])
@pytest.mark.parametrize("lang", ["en", "ka"])
def test_mentor_language(client, normal_user, monkeypatch, mode, lang):
    answer = "დახმარება" if lang == "ka" else "Help"

    async def reply(key, messages, context, mode):
        assert context["language"] == lang
        return answer

    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "test")
    monkeypatch.setattr(ai, "_call_gemini", reply)
    response = client.post("/api/v1/ai/chat", headers=normal_user["headers"], json={
        "challenge_id": "APPSEC_NVD_001", "messages": [{"role": "user", "content": "Help"}],
        "user_code": "count = 1", "language": lang, "mode": mode,
    })
    assert response.json()["reply"] == answer


def test_infrasec_reports_preserve_english_and_handle_revisions(client, normal_user, monkeypatch):
    client.headers.update(normal_user["headers"])
    description = "Microsoft Defender contains an unspecified vulnerability that allows for denial of service."
    item = dict(cveID="CVE-2026-45498", vendorProject="Microsoft", product="Defender",
                shortDescription=description, knownRansomwareCampaignUse="Known")
    monkeypatch.setattr(infrasec, "_cisa_kev_cache", {"items": [item]})
    monkeypatch.setattr(infrasec, "_cached_cisa_kev_is_fresh", lambda: True)
    url = "/api/v1/infrasec/level/100"
    english = client.get(url).json()["situation_report"]
    assert description in english
    client.cookies.set("language", "ka")
    response = client.get(url)
    assert "Cookie" in response.headers["vary"]
    report = response.json()["situation_report"]
    assert "სერვისი მიუწვდომელი" in report and "გამოსასყიდის" in report
    assert "სისტემა — Microsoft Defender" in report and item["cveID"] in report
    assert description not in report
    assert infrasec.live_labs()[0]["situation_report"] == english

    revised = "New advisory details."
    infrasec._cisa_kev_cache["items"] = [{**item, "shortDescription": revised}]
    updated = client.get("/api/v1/infrasec/curriculum").json()
    changed = next(lab for lab in updated if lab["level"] == 100)
    assert revised in changed["situation_report"]
    assert "დაუზუსტებელი ტიპის" not in changed["situation_report"]


def test_georgian_report_sections_for_all_scenarios():
    scenarios = [*infrasec._KEYWORD_SCENARIOS, *infrasec._TRACK_SCENARIOS.values(), infrasec._DEFAULT_SCENARIO]
    item = {"cveID": "CVE-2026-0001", "shortDescription": "Example"}
    lab = infrasec._build_live_challenge(item, 100)
    for scenario in scenarios:
        copy = CATALOGS["ka"]["labs"][scenario["file"]]
        report = georgian_situation_report({**lab, "file_context": scenario["file"]}, item)
        parts = ("რა მოხდა", "რას ემუქრება საფრთხე", "ამოცანის მიზანი", "რა უნდა გააკეთოთ",
                 copy["briefing"], copy["task"])
        assert all(part in report for part in parts)

    for track in infrasec._TRACK_GROUPS:
        fallback = infrasec._fallback_track_threat(2025, track, 1)
        report = georgian_situation_report(infrasec._build_live_challenge(fallback, 100), fallback)
        assert "სასწავლო სცენარია" in report and "CISA" not in report
