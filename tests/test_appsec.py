from collections import Counter

import pytest

from appsec_fixes import CHEATS, PASSING_FIXES

from app.api.v1.endpoints.appsec import load_appsec_curriculum
from app.services.arena.registry import verify_patch
from app.services.challenge_metadata_service import get_challenge_metadata


REQUIRED_FIELDS = {
    "id",
    "level",
    "title",
    "category",
    "difficulty",
    "standard",
    "cwe",
    "cvss",
    "file_context",
    "task",
    "briefing",
    "hint",
    "vulnCode",
}


def _vulnerable_code(lab: dict) -> str:
    return "\n".join(line["t"] for line in lab["vulnCode"])


def test_appsec_curriculum_shape():
    labs = load_appsec_curriculum()

    assert len(labs) == 24
    assert len({lab["id"] for lab in labs}) == 24
    assert {lab["difficulty"] for lab in labs} == {"Easy", "Medium", "Hard", "Critical"}

    categories = Counter(lab["category"] for lab in labs)
    assert sum(categories.values()) == 24


def test_appsec_curriculum_endpoint_registered(client, normal_user):
    response = client.get("/api/v1/appsec/curriculum", headers=normal_user["headers"])

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 24
    assert data[0]["id"].startswith("APPSEC_")


def test_appsec_metadata_is_server_authoritative():
    metadata = get_challenge_metadata("APPSEC_NVD_001")

    assert metadata is not None
    assert metadata.difficulty in ("easy", "medium", "hard", "critical")


def test_all_appsec_validators_reject_vulnerable_snippets_and_accept_remediations():
    labs = load_appsec_curriculum()

    for lab in labs:
        challenge_id = lab["id"]
        vulnerable = verify_patch(challenge_id, _vulnerable_code(lab))
        fixed = verify_patch(challenge_id, PASSING_FIXES[challenge_id])

        assert vulnerable.success is False, challenge_id
        assert fixed.success is True, challenge_id
        assert not verify_patch(challenge_id, "unrelated").success, challenge_id
        assert all("\n" not in line["t"] and line["n"] == i for i, line in enumerate(lab["vulnCode"], 1))


def test_appsec_validator_rejects_unknown_and_comment_only_submissions():
    assert verify_patch("APPSEC_SAST_999", "secure = true").success is False

    for challenge_id in ("APPSEC_NVD_001", "APPSEC_GHSA_001", "APPSEC_CNCF_001"):
        assert verify_patch(challenge_id, "fixed").success is False
        assert verify_patch(challenge_id, "# vulnerability fixed").success is False


def test_arena_verify_accepts_appsec_challenge(client, normal_user):
    response = client.post(
        "/api/v1/arena/verify",
        json={"challenge_id": "APPSEC_NVD_001", "code": PASSING_FIXES["APPSEC_NVD_001"]},
        headers=normal_user["headers"],
    )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["reward"] > 0


def test_full_student_progression_and_mentor_context(client, normal_user):
    from app.api.v1.endpoints.ai import _load_challenge_context

    tracks = {
        "NVD": (1, 2, 6, 3, 4, 5, 7, 8),
        "GHSA": (6, 1, 2, 4, 7, 8, 5, 3),
        "CNCF": (4, 1, 3, 2, 5, 7, 8, 6),
    }
    labs = {lab["id"]: lab for lab in load_appsec_curriculum()}
    headers = normal_user["headers"]
    total = 0
    for group, order in tracks.items():
        for index in order:
            cid = f"APPSEC_{group}_{index:03}"
            assert _load_challenge_context(cid)["task"] == labs[cid]["task"]
            opened = client.post("/api/v1/arena/open", json={"challenge_id": cid}, headers=headers)
            assert opened.status_code == 200, cid
            result = client.post("/api/v1/arena/verify", headers=headers, json={
                "challenge_id": cid, "code": PASSING_FIXES[cid],
            })
            assert result.status_code == 200 and result.json()["success"], cid
            total += result.json()["reward"]
            assert result.json()["points"] == total
    assert total == 3450
    stats = client.get("/api/v1/users/me/tactical-stats", headers=headers).json()
    assert stats["labs_solved"] == stats["labs_total"] == 24
    assert stats["security_node"] == 80
    assert all(stats["skills"][key] == 100 for key in ("analysis", "cloud_security", "exploitation", "defense"))


def test_mismatched_and_partial_patches_are_rejected():
    for challenge, wrong in [
        ("NVD_007", "NVD_002"), ("NVD_008", "NVD_005"),
        ("GHSA_007", "GHSA_005"), ("GHSA_008", "GHSA_006"),
        ("CNCF_007", "CNCF_002"), ("CNCF_008", "CNCF_006"),
    ]:
        assert not verify_patch("APPSEC_" + challenge, PASSING_FIXES["APPSEC_" + wrong]).success
    for cid, code in {
        "GHSA_001": '{"dependencies":{"lodash":"4.17.2"}}',
        "GHSA_002": "# PyYAML==6.0.1",
        "GHSA_008": '{"dependencies":{"axios":"1.5.99"}}',
        "NVD_001": 'cursor.execute("SELECT * FROM logs WHERE id = ?")',
        "NVD_006": 'STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY")',
        "CNCF_004": "resources: {requests: {cpu: 0, memory: 1Mi}}",
        "CNCF_007": "securityContext: {seccompProfile: {type: Unconfined}}",
    }.items():
        assert not verify_patch("APPSEC_" + cid, code).success, cid


@pytest.mark.parametrize("challenge_id,code", [(cid, code) for cid, codes in CHEATS.items() for code in codes])
def test_naming_a_defence_is_not_enough(challenge_id, code):
    assert verify_patch(challenge_id, code).success is False
