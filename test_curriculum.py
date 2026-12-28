import pytest


@pytest.mark.asyncio
async def test_live_curriculum_survives_refresh_failure(monkeypatch):
    from app.api.v1.endpoints import infrasec

    async def failed():
        raise OSError("offline")

    monkeypatch.setattr(infrasec, "_cisa_kev_cache", {
        "items": [{"cveID": "CVE-2026-9901", "dateAdded": "2026-01-20"}],
        "refreshing": False,
    })
    monkeypatch.setattr(infrasec, "_fetch_cisa_kev", failed)
    await infrasec.refresh_cisa_kev_cache(force=True)
    labs = await infrasec._build_infrasec_curriculum()
    assert "LIVE_REAL_CVE-2026-9901" in {lab["id"] for lab in labs}
