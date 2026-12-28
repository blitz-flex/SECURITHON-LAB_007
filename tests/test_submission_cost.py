"""Grading runs inside the web server, so a submission must never be able to stall it."""
import time

import pytest

from app.api.v1.endpoints import arena, infrasec
from app.services.arena import appsec, documents, infra_rules, live
from app.services.arena.types import MAX_CODE_LENGTH
from app.services.challenge_metadata_service import local_labs
from test_infra_labs import LABS

APPSEC = {lab["id"]: "\n".join(line["t"] for line in lab["vulnCode"]) for lab in local_labs("appsec")}
LIVE = {scenario["file"]: "\n".join(scenario["code"]) for scenario in infrasec._TRACK_SCENARIOS.values()}
LIVE |= {scenario["file"]: "\n".join(scenario["code"]) for scenario in infrasec._KEYWORD_SCENARIOS}
ALIAS_BOMB = "a0: &a0 [x, x]\n" + "".join(f"a{n}: &a{n} [*a{n - 1}, *a{n - 1}]\n" for n in range(1, 30))
SECONDS = 2.0  # An honest submission takes milliseconds; the attacks below used to take from 5 s to forever.


def filled(fragment: str, start: str = "") -> str:
    return (start + fragment * MAX_CODE_LENGTH)[:MAX_CODE_LENGTH]


def assert_rejected_quickly(grade, code: str):
    started = time.process_time()
    try:
        passed = grade(code)
    except Exception as error:
        assert isinstance(error, infra_rules._PARSE_ERRORS), error
        passed = False
    assert not passed
    assert time.process_time() - started < SECONDS


@pytest.mark.parametrize("grade", [
    lambda code: appsec._kubernetes_check(4, code, APPSEC["APPSEC_CNCF_004"]),
    lambda code: live._check_scenario("K8sHardenedPod.yaml", code, "kind: Pod"),
    lambda code: infra_rules.grade("K8S_1", code, LABS["K8S_1"][0]),
], ids=["appsec", "live", "infra"])
@pytest.mark.parametrize("code", [
    ALIAS_BOMB, LABS["K8S_1"][0] + "\n" + ALIAS_BOMB, filled("- "), filled("["), filled("- a\n"),
], ids=["aliases", "aliases after the starter", "nesting", "brackets", "items"])
def test_yaml_cannot_expand(grade, code):
    assert_rejected_quickly(grade, code)


def test_yaml_aliases_are_refused_but_plain_documents_load():
    assert documents.load_documents("a: 1\n---\nb: [2, 3]") == [{"a": 1}, {"b": [2, 3]}]
    with pytest.raises(documents.yaml.YAMLError):
        documents.load_documents("a: &x 1\nb: *x")


@pytest.mark.parametrize("grade, code", [
    (lambda code: appsec._template_check(code, APPSEC["APPSEC_NVD_002"]), filled("{#")),
    (lambda code: appsec._template_check(code, APPSEC["APPSEC_NVD_002"]), filled("<!--")),
    (lambda code: appsec._supply_check(2, code, APPSEC["APPSEC_GHSA_002"]), filled("\n")),
    (lambda code: appsec._supply_check(6, code, APPSEC["APPSEC_GHSA_006"]), filled(" \n")),
    (lambda code: live._check_scenario("Log4jLookupHandler.java", code, LIVE["Log4jLookupHandler.java"]), filled("public a,")),
    (lambda code: live._check_scenario("Log4jLookupHandler.java", code, LIVE["Log4jLookupHandler.java"]), filled('"\\')),
    (lambda code: live._check_scenario("Log4jLookupHandler.java", code, LIVE["Log4jLookupHandler.java"]), filled("/* ")),
    (lambda code: infra_rules.grade("CONT_1", code, LABS["CONT_1"][0]), filled("\n", LABS["CONT_1"][0])),
    (lambda code: infra_rules.grade("IAC_1", code, LABS["IAC_1"][0]), filled('"\\', LABS["IAC_1"][0])),
    (lambda code: infra_rules.grade("ID_1", code, LABS["ID_1"][0]), filled("a.", LABS["ID_1"][0])),
    (lambda code: infra_rules.grade("SLS_1", code, LABS["SLS_1"][0]), filled(" ", LABS["SLS_1"][0] + "\nif")),
])
def test_patterns_stay_linear(grade, code):
    assert_rejected_quickly(grade, code)


def test_template_comments_are_removed_and_text_around_them_stays():
    assert appsec._without_comments("a<!-- x -->b{# y #}c") == "abc"
    assert appsec._without_comments("a<!-- {# -->b") == "ab"
    assert appsec._without_comments("a{# never closed") == "a"


def test_xml_entities_cannot_expand():
    entities = '<!ENTITY a "aaaaaaaaaa">' + "".join(
        f'<!ENTITY {chr(98 + n)} "{f"&{chr(97 + n)};" * 10}">' for n in range(9))
    assert_rejected_quickly(lambda code: appsec._supply_check(3, code, APPSEC["APPSEC_GHSA_003"]),
                            f"<!DOCTYPE x [{entities}]><project>&j;</project>")


def test_oversized_submissions_are_refused(client, normal_user):
    response = client.post("/api/v1/arena/verify", headers=normal_user["headers"], json={
        "challenge_id": "APPSEC_NVD_001", "code": "a" * (MAX_CODE_LENGTH + 1)})
    assert response.status_code == 422


def test_checks_are_limited_per_user(client, normal_user, monkeypatch):
    monkeypatch.setattr(arena, "VERIFICATIONS_PER_WINDOW", 2)
    submission = {"challenge_id": "APPSEC_NVD_001", "code": "pass"}
    statuses = [client.post("/api/v1/arena/verify", headers=normal_user["headers"], json=submission).status_code
                for _ in range(3)]
    assert statuses == [200, 200, 429]
