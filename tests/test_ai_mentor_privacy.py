import pytest
from sqlalchemy import select

from app.api.v1.endpoints import ai
from app.models.user import AIMentorQuota


@pytest.mark.asyncio
async def test_history_preference_and_deletion_preserve_quota(db, normal_user, admin_user, monkeypatch):
    student = normal_user["user"]
    other = admin_user["user"]
    monkeypatch.setattr(ai.settings, "GEMINI_API_KEY", "local-test")

    async def reply(*args, **kwargs):
        return "A test reply."

    monkeypatch.setattr(ai, "_call_gemini", reply)

    async def ask(who, text, revision=0):
        request = ai.ChatRequest(
            challenge_id="APPSEC_NVD_001", user_code="", history_revision=revision,
            messages=[{"role": "user", "content": text}],
        )
        return await ai.chat_with_mentor(request, db, who)

    def history(who):
        return db.scalar(select(AIMentorQuota.chat_history).where(AIMentorQuota.user_id == who.id))

    assert ai.read_history_privacy(student).enabled
    assert (await ask(student, "First question")).history_saved
    assert (await ask(other, "Other account")).history_saved

    ai.update_history_privacy(ai.HistoryPreference(enabled=False), db, student)
    result = await ask(student, "Private question")
    assert result.answered and not result.history_saved
    assert result.quota.used == 2
    assert "First question" in history(student)
    assert "Private question" not in history(student)

    assert ai.clear_history(db, student).revision == 1
    assert history(student) is None
    assert "Other account" in history(other)

    ai.update_history_privacy(ai.HistoryPreference(enabled=True), db, student)
    assert not (await ask(student, "Stale question")).history_saved
    assert history(student) is None
    assert (await ask(student, "Fresh question", 1)).history_saved

    async def reply_after_deletion(*args, **kwargs):
        ai.clear_history(db, student)
        return "A reply after deletion."

    monkeypatch.setattr(ai, "_call_gemini", reply_after_deletion)
    result = await ask(student, "Pending question", 1)
    assert result.answered and not result.history_saved
    assert result.history_privacy.revision == 2
    assert result.quota.used == 5
    assert history(student) is None
