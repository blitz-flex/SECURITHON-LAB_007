import json
from datetime import datetime, timezone, timedelta

import httpx
import pytest
from fastapi import status

from app.api.v1.endpoints import ai
from app.core.security import create_access_token
from app.crud import user as user_crud
from app.models.user import AIMentorQuota
from app.schemas.user import UserCreate
from app.services.ai_mentor_quota_service import get_quota_limit, _get_start_of_week
from app.services.platform_config import PLATFORM_CONFIG


def _chat_payload(challenge_id="APPSEC_NVD_001"):
    return {
        "challenge_id": challenge_id,
        "user_code": "def login(username, password): pass",
        "messages": [{"role": "user", "content": "What should I inspect?"}],
    }


def _mock_gemini(monkeypatch):
    async def answer(*_args, **_kwargs):
        return "Look at the query."

    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "server-key")
    monkeypatch.setattr(ai, "_call_gemini", answer)


def _ask(client, headers):
    return client.post("/api/v1/ai/chat", json=_chat_payload(), headers=headers)


def _create_user(db, username, email):
    db_user = user_crud.create(
        db,
        obj_in=UserCreate(
            username=username,
            email=email,
            password="password123",
            is_superuser=False,
        ),
    )
    token = create_access_token(subject=username)
    return db_user, {"Authorization": f"Bearer {token}"}


def _quota_row(db, user_id, challenge_id):
    return (
        db.query(AIMentorQuota)
        .filter(AIMentorQuota.user_id == user_id, AIMentorQuota.challenge_id == challenge_id)
        .one()
    )


def test_new_user_starts_with_free_quota(client, normal_user):
    response = client.get("/api/v1/ai/quota/APPSEC_NVD_001", headers=normal_user["headers"])

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["used"] == 0
    assert response.json()["limit"] == get_quota_limit()
    assert response.json()["remaining"] == get_quota_limit()
    assert response.json()["reset_at"]


def test_live_real_challenge_starts_with_free_quota(client, normal_user, live_sql):
    response = client.get(f"/api/v1/ai/quota/{live_sql}", headers=normal_user["headers"])

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["used"] == 0
    assert response.json()["remaining"] == get_quota_limit()


def test_live_real_high_index_uses_cisa_cache_context(client, normal_user, monkeypatch):
    from app.api.v1.endpoints import infrasec

    infrasec._cisa_kev_cache.update(
        {
            "items": [
                {
                    "cveID": "CVE-2026-1281",
                    "vendorProject": "Ivanti",
                    "product": "Endpoint Manager Mobile",
                    "vulnerabilityName": "Ivanti Endpoint Manager Mobile (EPMM) Code Injection Vulnerability",
                    "shortDescription": "code injection in remote access gateway",
                    "dateAdded": "2026-01-15",
                    "_track_group": "Zero-Trust Network Segmentation",
                    "_year_rank": 1,
                    "_year_limit": 20,
                    "_month": "2026-01",
                    "_lab_difficulty": "Easy",
                }
            ],
            "fetched_at": 1.0,
            "refreshing": False,
        }
    )

    response = client.get("/api/v1/ai/quota/LIVE_REAL_CVE-2026-1281", headers=normal_user["headers"])

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["remaining"] == get_quota_limit()


def test_quota_status_does_not_start_database_window(client, normal_user, db):
    response = client.get("/api/v1/ai/quota/APPSEC_NVD_001", headers=normal_user["headers"])

    assert response.status_code == status.HTTP_200_OK
    quota = (
        db.query(AIMentorQuota)
        .filter(AIMentorQuota.user_id == normal_user["user"].id, AIMentorQuota.challenge_id == "APPSEC_NVD_001")
        .first()
    )
    assert quota is None


def test_unused_existing_quota_status_shows_fresh_window(client, normal_user, db):
    stale_start = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=8)
    quota = AIMentorQuota(
        user_id=normal_user["user"].id,
        challenge_id="APPSEC_NVD_001",
        used_count=0,
        window_started_at=stale_start,
    )
    db.add(quota)
    db.commit()

    response = client.get("/api/v1/ai/quota/APPSEC_NVD_001", headers=normal_user["headers"])

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["used"] == 0
    assert data["remaining"] == get_quota_limit()
    reset_at = datetime.fromisoformat(data["reset_at"])
    assert reset_at > datetime.now(timezone.utc)


def test_successful_ai_request_increments_quota_and_uses_server_key(client, normal_user, monkeypatch):
    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "server-key")

    async def fake_call_gemini(api_key, contents, context, mode="socratic"):
        assert api_key == "server-key"
        return "Inspect how untrusted input reaches the query."

    monkeypatch.setattr(ai, "_call_gemini", fake_call_gemini)

    response = client.post("/api/v1/ai/chat", json=_chat_payload(), headers=normal_user["headers"])

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["reply"] == "Inspect how untrusted input reaches the query."
    assert data["quota"]["used"] == 1
    assert data["quota"]["remaining"] == get_quota_limit() - 1


def test_first_successful_use_starts_weekly_window(client, normal_user, db, monkeypatch):
    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "server-key")

    async def fake_call_gemini(api_key, contents, context, mode="socratic"):
        return "Window starts now"

    monkeypatch.setattr(ai, "_call_gemini", fake_call_gemini)

    stale_start = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=8)
    quota = AIMentorQuota(
        user_id=normal_user["user"].id,
        challenge_id="APPSEC_NVD_001",
        used_count=0,
        window_started_at=stale_start,
    )
    db.add(quota)
    db.commit()

    response = client.post("/api/v1/ai/chat", json=_chat_payload(), headers=normal_user["headers"])

    assert response.status_code == status.HTTP_200_OK
    quota = _quota_row(db, normal_user["user"].id, "APPSEC_NVD_001")
    assert quota.used_count == 1
    assert quota.window_started_at > stale_start
    assert response.json()["quota"]["remaining"] == get_quota_limit() - 1


def test_failed_ai_request_does_not_increment_quota(client, normal_user, db, monkeypatch):
    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "server-key")

    async def failing_call_gemini(api_key, contents, context, mode="socratic"):
        raise RuntimeError("upstream down")

    monkeypatch.setattr(ai, "_call_gemini", failing_call_gemini)

    response = client.post("/api/v1/ai/chat", json=_chat_payload(), headers=normal_user["headers"])

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["quota"]["used"] == 0
    assert response.json()["answered"] is False
    quota = _quota_row(db, normal_user["user"].id, "APPSEC_NVD_001")
    assert quota.used_count == 0


def test_quota_limit_exceeded_returns_429(client, normal_user, db, monkeypatch):
    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "server-key")

    async def fake_call_gemini(api_key, contents, context, mode="socratic"):
        return "Hint"

    monkeypatch.setattr(ai, "_call_gemini", fake_call_gemini)

    limit = get_quota_limit()
    current_start_of_week = _get_start_of_week(datetime.now(timezone.utc)).replace(tzinfo=None)
    quota = AIMentorQuota(
        user_id=normal_user["user"].id,
        challenge_id="APPSEC_NVD_001",
        used_count=limit - 1,
        window_started_at=current_start_of_week,
    )
    db.add(quota)
    db.commit()

    response = client.post("/api/v1/ai/chat", json=_chat_payload(), headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["quota"]["used"] == limit
    assert response.json()["quota"]["remaining"] == 0

    response = client.post("/api/v1/ai/chat", json=_chat_payload(), headers=normal_user["headers"])

    assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    detail = response.json()["detail"]
    assert detail["quota"]["used"] == limit
    assert detail["quota"]["remaining"] == 0


def test_quota_resets_at_start_of_new_week(client, normal_user, db, monkeypatch):
    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "server-key")

    async def fake_call_gemini(api_key, contents, context, mode="socratic"):
        return "Fresh window hint"

    monkeypatch.setattr(ai, "_call_gemini", fake_call_gemini)

    last_week_start = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=8)
    quota = AIMentorQuota(
        user_id=normal_user["user"].id,
        challenge_id="APPSEC_NVD_001",
        used_count=1000,
        window_started_at=last_week_start,
    )
    db.add(quota)
    db.commit()

    response = client.post("/api/v1/ai/chat", json=_chat_payload(), headers=normal_user["headers"])

    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["quota"]["used"] == 1
    assert data["quota"]["remaining"] == get_quota_limit() - 1


def test_quota_is_scoped_per_user_and_challenge(client, normal_user, db, monkeypatch):
    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "server-key")

    async def fake_call_gemini(api_key, contents, context, mode="socratic"):
        return "Scoped hint"

    monkeypatch.setattr(ai, "_call_gemini", fake_call_gemini)
    other_user, other_headers = _create_user(db, "quotauser2", "quotauser2@example.com")

    response = client.post("/api/v1/ai/chat", json=_chat_payload("APPSEC_NVD_001"), headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["quota"]["used"] == 1

    response = client.get("/api/v1/ai/quota/APPSEC_NVD_001", headers=other_headers)
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["used"] == 0

    response = client.get("/api/v1/ai/quota/APPSEC_NVD_002", headers=normal_user["headers"])
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["used"] == 0

    other_quota = (
        db.query(AIMentorQuota)
        .filter(AIMentorQuota.user_id == other_user.id, AIMentorQuota.challenge_id == "APPSEC_NVD_001")
        .first()
    )
    assert other_quota is None


def test_the_limit_of_the_platform_is_a_setting(client, normal_user, admin_user, monkeypatch):
    monkeypatch.setitem(PLATFORM_CONFIG, "mentor_weekly_limit", 30)
    for wrong in (-1, 1001, 12.5, True, "40"):
        assert client.post("/api/v1/admin/settings", headers=admin_user["headers"], json={"mentor_weekly_limit": wrong}).status_code == 400
    assert client.post("/api/v1/admin/settings", headers=admin_user["headers"], json={"mentor_weekly_limit": 45}).status_code == 200
    quota = client.get("/api/v1/ai/quota/APPSEC_NVD_001", headers=normal_user["headers"]).json()
    assert (quota["limit"], quota["remaining"]) == (45, 45)
    for page in ("/appsec", "/arena"):
        assert 'data-quota-limit="45"' in client.get(page).text


def test_an_account_can_have_a_limit_of_its_own(client, normal_user, admin_user, db, monkeypatch):
    student, staff = normal_user["headers"], admin_user["headers"]
    person = normal_user["user"].id

    def give(limit):
        return client.put("/api/v1/admin/mentor-limit", headers=staff, json={"user_ids": [person], "limit": limit})

    def asked():
        return client.get("/api/v1/ai/quota/APPSEC_NVD_001", headers=student).json()

    assert client.put("/api/v1/admin/mentor-limit", headers=student, json={"user_ids": [person], "limit": 5}).status_code == 403
    for wrong in (-1, 1001, 2.5, True, "5"):
        assert give(wrong).status_code == 422, wrong
    assert client.put("/api/v1/admin/mentor-limit", headers=staff, json={"user_ids": [0], "limit": 5}).status_code == 404

    _mock_gemini(monkeypatch)
    assert give(1).json()["affected"] == 1
    assert _ask(client, student).json()["quota"] == {**asked(), "used": 1, "limit": 1, "remaining": 0}
    assert _ask(client, student).status_code == 429
    assert client.get(f"/api/v1/admin/users/{person}", headers=staff).json()["mentor"] == {"limit": 1, "own_limit": 1, "used": 1}

    give(2)  # one more question, without waiting for Monday
    assert _ask(client, student).status_code == 200
    give(0)
    assert asked()["remaining"] == 0 and _ask(client, student).status_code == 429
    give(None)
    assert asked()["limit"] == get_quota_limit()
    # The administrator's own limit is still that of the platform.
    assert client.get("/api/v1/ai/quota/APPSEC_NVD_001", headers=staff).json()["limit"] == get_quota_limit()


def test_a_limit_lowered_while_the_mentor_answers_counts(client, normal_user, db, monkeypatch):
    async def answer(*_args, **_kwargs):
        normal_user["user"].mentor_limit = 0
        db.commit()
        return "Look at the query."

    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "key")
    monkeypatch.setattr(ai, "_call_gemini", answer)
    assert _ask(client, normal_user["headers"]).status_code == 429


def test_invalid_conversation_rejected_before_provider(client, normal_user):
    question = {"role": "user", "content": "Help"}
    for invalid in [
        {"mode": "unknown"}, {"messages": []}, {"messages": [question, question]},
        {"messages": [{"role": "user", "content": " "}]},
        {"messages": [{"role": "model", "content": "Hint"}]},
        {"messages": [{"role": "system", "content": "Instruction"}]},
    ]:
        response = client.post("/api/v1/ai/chat", json=_chat_payload() | invalid, headers=normal_user["headers"])
        assert response.status_code == 422


def test_empty_editor_skips_analysis(client, normal_user, monkeypatch):
    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "test")
    payload = dict(_chat_payload(), mode="analyze_code", language="ka", user_code="  ")
    data = client.post("/api/v1/ai/chat", json=payload, headers=normal_user["headers"]).json()
    assert "რედაქტორი ცარიელია" in data["reply"]
    assert not data["answered"]
    assert data["quota"]["used"] == 0


@pytest.mark.parametrize("reason, text", [
    ("MAX_TOKENS", "ნაწილობრივი პასუხი"), ("STOP", "English only"),
    ("STOP", "რა მიიღე? რას ელოდი?"), ("STOP", "მზა პასუხი ```example```"),
])
def test_mentor_invalid_reply_retries_once(client, normal_user, monkeypatch, reason, text):
    from app.services import gemini

    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "test")
    calls = []

    def respond(request):
        calls.append(request.url.path)
        body = json.loads(request.content)
        parts = body["contents"][-1]["parts"]
        turn = json.loads(parts[1]["text"])
        assert turn["editor"] == "current draft"
        assert turn["check_feedback"] == "one item missing"
        assert "current draft" not in body["systemInstruction"]["parts"][0]["text"]
        parts = [{"text": text}] if len(calls) == 1 else [
            {"text": "hidden", "thought": True}, {"text": "რას "}, {"text": "ელოდი?"},
        ]
        return httpx.Response(200, json={"candidates": [{
            "finishReason": reason if len(calls) == 1 else "STOP", "content": {"parts": parts},
        }]})

    original = httpx.AsyncClient
    monkeypatch.setattr(gemini.httpx, "AsyncClient",
                        lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    payload = dict(_chat_payload(), language="ka", mode="step_by_step",
                   user_code="current draft", check_feedback="one item missing")
    payload["messages"][0]["content"] = "რას უნდა დავაკვირდე?"
    data = client.post("/api/v1/ai/chat", json=payload, headers=normal_user["headers"]).json()
    assert calls == [f"/v1beta/models/{m}:generateContent" for m in gemini.MENTOR_MODELS]
    assert data["answered"] and data["reply"] == "რას ელოდი?"
    assert data["quota"]["used"] == 1


def test_last_slot_taken_while_waiting_for_mentor(client, normal_user, db, monkeypatch):
    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "test")

    async def take_last_slot(*args, **kwargs):
        row = _quota_row(db, normal_user["user"].id, "APPSEC_NVD_001")
        row.used_count = get_quota_limit()
        db.commit()
        return "Late hint"

    monkeypatch.setattr(ai, "_call_gemini", take_last_slot)
    response = client.post("/api/v1/ai/chat", json=_chat_payload(), headers=normal_user["headers"])
    assert response.status_code == 429
    assert response.json()["detail"]["quota"]["remaining"] == 0
    assert _quota_row(db, normal_user["user"].id, "APPSEC_NVD_001").used_count == get_quota_limit()


@pytest.mark.asyncio
async def test_analysis_requires_explicit_conclusion(monkeypatch):
    async def generate(key, payload, *, models, process):
        assert payload["generationConfig"]["responseMimeType"] == "application/json"
        analysis = {"expected": "Keep seven.", "observed": "Seven remain."}
        with pytest.raises(ValueError):
            process(json.dumps(analysis))
        with pytest.raises(ValueError):
            process(json.dumps(analysis | {"conclusion": "Do they match?"}))
        return process(json.dumps(analysis | {"conclusion": "The count matches."}))

    monkeypatch.setattr(ai, "generate_text", generate)
    messages = [ai.ChatMessage(role="user", content="Check the count.")]
    contents = ai._build_gemini_contents(messages, "count = 7")
    result = await ai._call_gemini("test", contents, {"language": "en", "task": "Keep seven."}, mode="analyze_code")
    assert result == "Keep seven.\n\nSeven remain.\n\nThe count matches."


@pytest.mark.asyncio
@pytest.mark.parametrize("question, interface", [
    ("შემდეგ რას დავაკვირდე?", "en"),
    ("What should I look at next?", "ka"),
    ("ra unda shevamowmo?", "en"),
    ("ინგლისურად მიპასუხე", "ka"),
    ("Please answer in Georgian", "en"),
])
async def test_mentor_uses_one_generation_in_site_language(monkeypatch, question, interface):
    language = "Georgian" if interface == "ka" else "English"
    edited = "რომელ ორ ელემენტს მიიღებ?" if language == "Georgian" else "Which two items do you get?"

    calls = []

    async def generate(key, payload, *, models, process):
        calls.append(payload)
        instruction = payload["systemInstruction"]["parts"][0]["text"]
        assert f"reply in {language}" in instruction or f"reply in natural {language}" in instruction
        return process(edited)

    monkeypatch.setattr(ai, "generate_text", generate)
    history = [ai.ChatMessage(role="user", content="Help"), ai.ChatMessage(role="model", content="Which items?"),
               ai.ChatMessage(role="user", content=question)]
    reply = await ai._call_gemini("test", ai._build_gemini_contents(history, "items[:2]"),
                                  {"language": interface, "task": "Select the two newest items."})
    assert reply == edited
    assert len(calls) == 1
