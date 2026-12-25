"""The teacher's switch for the KSE Courses MCP: /student-ai/{course}."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import auth, team
from app.main import app
from app.routers import student_ai
from tests.mcp_fakes import MemoryStore


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[MemoryStore]:
    fake = MemoryStore()
    app.dependency_overrides[student_ai.get_store] = lambda: fake
    events: list[tuple] = []
    monkeypatch.setattr(team, "record", lambda *args: events.append(args))
    fake.events = events  # type: ignore[attr-defined]
    yield fake
    app.dependency_overrides.pop(student_ai.get_store, None)


def test_off_by_default(store: MemoryStore) -> None:
    reply = TestClient(app).get("/student-ai/4510")
    assert reply.status_code == 200
    body = reply.json()
    assert body["enabled"] is False and body["excluded"] == []
    assert body["mcp_url"].endswith("/mcp")
    assert body["usage"] == {"days": 7, "calls": 0, "students": 0}


def test_turn_on_with_exclusions_and_a_pause(store: MemoryStore) -> None:
    until = (datetime.now(UTC) + timedelta(hours=3)).isoformat()
    reply = TestClient(app).put(
        "/student-ai/4510",
        json={
            "enabled": True,
            "paused_until": until,
            "excluded": ["4510/reading/answers.pdf", "lecture:s2", "lecture:s2"],
        },
    )
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["enabled"] is True and body["paused_until"]
    assert body["excluded"] == ["4510/reading/answers.pdf", "lecture:s2"]
    assert store.access["4510"]["enabled"] is True
    assert store.events[0][2] == "student_ai_access_changed"  # type: ignore[attr-defined]


def test_refuses_other_courses_items_and_long_pauses(store: MemoryStore) -> None:
    client = TestClient(app)
    reply = client.put("/student-ai/4510", json={"enabled": True, "excluded": ["9999/reading/x"]})
    assert reply.status_code == 422
    far = (datetime.now(UTC) + timedelta(days=90)).isoformat()
    reply = client.put("/student-ai/4510", json={"enabled": True, "paused_until": far})
    assert reply.status_code == 422
    assert store.access == {}


def test_only_course_members(store: MemoryStore, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "course_access", lambda course, user_id: ("x@kse.org.ua", None))
    client = TestClient(app)
    assert client.get("/student-ai/4510").status_code == 404
    assert client.put("/student-ai/4510", json={"enabled": True}).status_code == 404
