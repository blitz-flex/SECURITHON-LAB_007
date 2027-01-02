"""The landing page may only say what the catalogs and the code say."""
import json
import re
from html import unescape
from pathlib import Path

import pytest

from app.api.v1.endpoints import infrasec
from app.services.arena_service import DIFFICULTY_REWARDS
from app.services.challenge_metadata_service import local_labs
from app.services.plans import FREE_LABS, PRO_FULL_PRICE, PRO_MENTOR_LIMIT, PRO_PRICE, free_lab_ids
from app.web import landing
from app.web.i18n import CATALOGS

APP = Path(__file__).parents[1] / "app"


def _page(client, lang):
    client.cookies.set("language", lang)
    response = client.get("/")
    assert response.status_code == 200
    return unescape(response.text)


@pytest.fixture
def kev(monkeypatch):
    record = {
        "cveID": "CVE-2026-12345", "vendorProject": "Acme", "product": "Gateway", "vulnerabilityName": "Acme Gateway SQL Injection",
        "shortDescription": "Acme Gateway contains a SQL injection vulnerability.", "dateAdded": "2026-05-01",
    }
    monkeypatch.setitem(infrasec._cisa_kev_cache, "items", [record])
    return record


@pytest.mark.parametrize("lang", ["ka", "en"])
def test_numbers_come_from_the_catalog(client, monkeypatch, lang):
    texts = CATALOGS[lang]["landing"]
    labs = [lab for lab in local_labs("appsec") if not lab.get("disabled")]
    page = _page(client, lang)
    assert texts["appsec_text"].format(n=len(labs)) in page
    assert texts["step_4_text"].format(low=min(DIFFICULTY_REWARDS.values()), high=max(DIFFICULTY_REWARDS.values())) in page

    monkeypatch.setattr(landing, "local_labs", lambda track: labs[1:] if track == "appsec" else [])
    assert texts["appsec_text"].format(n=len(labs) - 1) in _page(client, lang)


def test_every_topic_exists_in_the_catalog():
    counts = landing.summary("en")["topics"]
    assert all(counts.values()) and sum(counts.values()) == landing.summary("en")["appsec"]


def test_examples_are_labs_that_can_be_opened(monkeypatch):
    monkeypatch.setitem(infrasec._cisa_kev_cache, "items", [])
    labs = {lab["title"]: lab for lab in local_labs("appsec")}
    examples = landing.summary("en")["examples"]
    assert all(card["free"] == (labs[card["title"]]["id"] in free_lab_ids()) for card in examples) and examples[0]["free"]
    assert len(examples) == 4 and all(card["title"] in labs and card["text"] == labs[card["title"]]["task"] for card in examples)
    assert all(card["xp"] == DIFFICULTY_REWARDS[card["difficulty"]] for card in examples)
    assert [card["title"] for card in landing.summary("ka")["examples"]] != [card["title"] for card in examples]


@pytest.mark.parametrize("lang", ["ka", "en"])
def test_newest_kev_record_is_an_example(client, kev, lang):
    page = _page(client, lang)
    assert kev["cveID"] in page and "Acme · Gateway" in page and "{n}" not in page
    assert CATALOGS[lang]["landing"]["kev_example"].format(year=2026) in page


def test_a_disabled_lab_is_not_advertised(monkeypatch):
    monkeypatch.setitem(infrasec._cisa_kev_cache, "items", [])
    labs = [{**lab, "disabled": lab["id"] == landing.EXAMPLES[0]} for lab in local_labs("appsec")]
    monkeypatch.setattr(landing, "local_labs", lambda track: labs if track == "appsec" else [])
    found = landing.summary("en")
    assert found["first"] is None and len(found["examples"]) == 3 and found["appsec"] == len(labs) - 1


@pytest.mark.parametrize("lang", ["ka", "en"])
def test_paid_plan_is_shown_but_cannot_be_bought_yet(client, monkeypatch, lang):
    monkeypatch.setattr("app.web.pages.get_quota_limit", lambda: 37)
    texts = CATALOGS[lang]["landing"]
    page = _page(client, lang)
    plans = page[page.index('id="plans"'):]
    plans = plans[:plans.index("</section>")]
    free, paid = plans[plans.index("plans-grid"):].split("vs-card winner")
    assert texts["plan_mentor"].format(n=37) in free and "$0" in free and texts["plan_labs"].format(**FREE_LABS) in free
    assert texts["plan_mentor"].format(n=PRO_MENTOR_LIMIT) in paid and PRO_PRICE in paid and texts["plan_all_labs"] in paid
    assert PRO_PRICE == "$4.99" and PRO_FULL_PRICE in paid and texts["plan_promo"] in paid and texts["plan_instead"].format(price=PRO_FULL_PRICE) in paid
    archive = CATALOGS[lang]["incident_archive"]
    assert archive in paid and archive not in free
    assert CATALOGS[lang]["llm_hub_status"] in paid and texts["plan_pay"] in paid
    assert re.search(r"<button[^>]* disabled>", paid) and "href=" not in paid


def test_without_a_promotion_only_the_price_is_shown(client, monkeypatch):
    monkeypatch.setattr("app.web.pages.PRO_FULL_PRICE", None)
    page = _page(client, "en")
    assert PRO_PRICE in page and "<s " not in page and CATALOGS["en"]["landing"]["plan_promo"] not in page


@pytest.mark.parametrize("lang", ["ka", "en"])
def test_page_gives_no_answers_and_makes_no_false_offers(client, lang):
    page = _page(client, lang)
    for lab in local_labs("appsec"):
        assert lab["hint"] not in page
    for claim in ("PostgreSQL", "WAF", "Docker", "WebSocket", "arena launch", "CVE-2024-", "free trial", "Binary Forge"):
        assert claim not in page, claim
    for target in re.findall(r'href="#([\w-]+)"', page):
        assert f'id="{target}"' in page, target


def test_both_languages_have_the_texts_and_all_are_used():
    en, ka = (json.loads((APP / "locales" / f"{lang}.json").read_text(encoding="utf-8"))["landing"] for lang in ("en", "ka"))
    fields = [{key: set(re.findall(r"\{(\w+)\}", text)) for key, text in table.items()} for table in (en, ka)]
    assert fields[0] == fields[1]
    sources = [*APP.glob("templates/components/landing/*.html"), APP / "templates/pages/index.html"]
    used = set(re.findall(r"(?<![.\w])(?:t|tr\.landing)\.(\w+)", "".join(path.read_text(encoding="utf-8") for path in sources)))
    assert used == en.keys()
