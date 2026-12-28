"""Threat intelligence: only the labs' own questions, and each outside service is asked once."""
import asyncio

import pytest

from app.services import appsec_intel_service as intel

ROOT = "/api/v1/appsec/intel"


@pytest.mark.parametrize("path", ["cwe/CWE-89", "supply/npm/lodash", "k8s/CWE-250"])
def test_questions_from_the_labs_are_answered(client, normal_user, path):
    response = client.get(f"{ROOT}/{path}", headers=normal_user["headers"])
    assert (response.status_code, response.json()) == (200, [])


@pytest.mark.parametrize("path", ["cwe/CWE-1", "cwe/INVALID", "supply/npm/left-pad", "supply/pip/lodash", "k8s/CWE-89"])
def test_other_questions_are_refused(client, normal_user, path):
    assert client.get(f"{ROOT}/{path}", headers=normal_user["headers"]).status_code == 404


@pytest.fixture
def outside(monkeypatch):
    """Stands in for one outside service and counts what it is asked."""
    class Service:
        asked = 0
        answer = [{"id": "CVE-2026-0001"}]

        async def __call__(self):
            self.asked += 1
            await asyncio.sleep(0)
            if self.answer is None:
                raise ConnectionError("down")
            return self.answer

    monkeypatch.setattr(intel, "_cache", {})
    monkeypatch.setattr(intel, "_locks", type(intel._locks)(asyncio.Lock))
    return Service()


async def read(service, readers=1):
    return await asyncio.gather(*(intel._cached("key", 60, service) for _ in range(readers)))


@pytest.mark.asyncio
async def test_many_readers_cost_one_request(outside):
    assert await read(outside, 10) == [outside.answer] * 10
    outside.answer = None
    assert await read(outside, 10) == [[{"id": "CVE-2026-0001"}]] * 10
    assert outside.asked == 1


@pytest.mark.asyncio
async def test_a_service_that_is_down_is_left_alone_for_a_while(outside, monkeypatch):
    outside.answer = None
    assert await read(outside, 10) == [[]] * 10
    assert outside.asked == 1

    intel._cache.clear()
    monkeypatch.setattr(intel, "_RETRY_SECONDS", 0)
    await read(outside, 3)
    assert outside.asked == 4


@pytest.mark.asyncio
async def test_a_slow_service_does_not_hold_the_page(outside, monkeypatch):
    async def never():
        await asyncio.Event().wait()

    monkeypatch.setattr(intel, "_TIMEOUT_SECONDS", 0.01)
    assert await read(never, 5) == [[]] * 5


@pytest.mark.asyncio
async def test_an_earlier_answer_outlives_a_failure(outside):
    [answer] = await read(outside)
    intel._cache["key"] = (0.0, answer)  # its period is over
    outside.answer = None
    assert await read(outside) == [answer]
    assert outside.asked == 2
