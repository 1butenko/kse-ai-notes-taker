"""Scheduled generation: planning (app/schedule.py), reading Hub's timetable (app/kse_hub.py)
and the clock's tick (app/routers/schedule.py), with Aurora replaced by the router's seams."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import auth, kse_hub
from app.main import app
from app.routers import schedule as router
from app.schedule import Lecture, ScheduleSettings, match_lectures, plan_generations

KYIV = ZoneInfo("Europe/Kyiv")


def at(day: str, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(date.fromisoformat(day), time(hour, minute), tzinfo=KYIV)


def lecture(day: str, session: str | None) -> Lecture:
    start = at(day, 10)
    return Lecture(start, start + timedelta(minutes=80), "Lecture", "", session)


# --- Planning ------------------------------------------------------------------------------------


def test_lectures_pair_in_order_and_extras_stay_unmatched() -> None:
    found = [lecture("2026-12-09", None), lecture("2026-12-02", None), lecture("2026-12-16", None)]
    matched = match_lectures(["a", "b"], found)
    assert [(m.starts_at.day, m.session_id) for m in matched] == [(2, "a"), (9, "b"), (16, None)]


def test_weekly_writes_next_weeks_lectures_on_the_weekday_before() -> None:
    lectures = [lecture("2026-12-02", "a"), lecture("2026-12-10", "b")]  # Wed, Thu
    plans = plan_generations(ScheduleSettings(enabled=True), lectures, at("2026-11-20", 9))
    # Friday 18:00 Kyiv of the week before each lecture.
    assert [(p.session_id, p.due_at) for p in plans] == [
        ("a", at("2026-11-27", 18).astimezone(UTC)),
        ("b", at("2026-12-04", 18).astimezone(UTC)),
    ]


def test_after_lecture_writes_the_next_lecture_when_one_ends() -> None:
    lectures = [lecture("2026-12-02", "a"), lecture("2026-12-09", "b")]
    settings = ScheduleSettings(enabled=True, mode="after_lecture")
    plans = plan_generations(settings, lectures, at("2026-11-20", 9))
    assert plans[0].due_at == at("2026-11-25", 10).astimezone(UTC)  # a week before the first
    assert plans[1].due_at == at("2026-12-02", 11, 20).astimezone(UTC)  # when "a" ends


def test_daily_writes_each_lecture_the_day_before() -> None:
    settings = ScheduleSettings(enabled=True, mode="daily", run_at=time(20, 0))
    plans = plan_generations(settings, [lecture("2026-12-07", "a")], at("2026-11-20", 9))
    assert plans[0].due_at == at("2026-12-06", 20).astimezone(UTC)


def test_past_lectures_are_skipped_and_late_due_times_become_now() -> None:
    now = at("2026-12-03", 9)
    lectures = [lecture("2026-12-02", "a"), lecture("2026-12-04", "b")]
    plans = plan_generations(ScheduleSettings(enabled=True), lectures, now)
    assert [(p.session_id, p.due_at) for p in plans] == [("b", now.astimezone(UTC))]


def test_unmatched_lectures_are_not_planned() -> None:
    plans = plan_generations(
        ScheduleSettings(enabled=True), [lecture("2026-12-02", None)], at("2026-11-20", 9)
    )
    assert plans == []


def test_weekly_due_time_follows_daylight_saving() -> None:
    # Kyiv leaves summer time on 25 Oct 2026: 18:00 local is 15:00 UTC before, 16:00 after.
    plans = plan_generations(
        ScheduleSettings(enabled=True),
        [lecture("2026-11-04", "a"), lecture("2026-10-21", "b")],
        at("2026-10-01", 9),
    )
    due = {p.session_id: p.due_at for p in plans}
    assert due["b"].hour == 15 and due["a"].hour == 16


# --- Reading Hub's timetable --------------------------------------------------------------------


def test_hub_ranges_are_at_most_seven_days() -> None:
    ranges = kse_hub.weeks(date(2026, 11, 30), 17)
    assert ranges == [
        (date(2026, 11, 30), date(2026, 12, 6)),
        (date(2026, 12, 7), date(2026, 12, 13)),
        (date(2026, 12, 14), date(2026, 12, 16)),
    ]
    assert all((end - begin).days < 7 for begin, end in kse_hub.weeks(date(2026, 11, 30)))


# Hub's get_my_schedule / get_schedule reply, as served (trimmed).
HUB_REPLY = [
    {
        "date": "2026-12-01",
        "events": [
            {
                "eventId": 1,
                "period": 4,
                "type": "Lecture",
                "courseCode": "MATH252",
                "courseTitleEn": "Applied Linear Algebra",
                "courseTitleUa": "Прикладна лінійна алгебра",
                "roomShortName": "1.08",
            },
            {
                "eventId": 2,
                "period": 2,
                "type": "Practice",
                "courseCode": "MATH252",
                "courseTitleEn": "Applied Linear Algebra",
                "courseTitleUa": "Прикладна лінійна алгебра",
            },
        ],
    },
    {"date": "2026-12-08", "events": [{"period": 4, "type": "Lecture", "courseCode": "MATH252"}]},
    {"date": "2026-12-09", "events": [{"period": 9, "type": "Lecture", "courseCode": "MATH252"}]},
]


def test_hub_events_become_classes_at_their_periods_time() -> None:
    classes = kse_hub.classes_from(HUB_REPLY, "Europe/Kyiv")
    assert len(classes) == 3  # period 9 does not exist
    assert classes[0]["course"] == "Applied Linear Algebra"
    assert classes[0]["starts_at"] == at("2026-12-01", 13, 30)
    assert classes[0]["ends_at"] == at("2026-12-01", 14, 50)
    assert classes[1]["starts_at"] == at("2026-12-01", 10)


@pytest.mark.parametrize("name", ["Applied Linear Algebra", "прикладна лінійна алгебра", "math252"])
def test_lectures_are_found_by_title_or_code(name: str) -> None:
    lectures = kse_hub.lectures_from(kse_hub.classes_from(HUB_REPLY, "Europe/Kyiv"), name)
    assert [(lec.starts_at, lec.room) for lec in lectures] == [
        (at("2026-12-01", 13, 30), "1.08"),
        (at("2026-12-08", 13, 30), ""),
    ]


def test_all_classes_count_when_hub_does_not_name_lectures() -> None:
    reply = [{"date": "2026-12-02", "events": [{"period": 1, "courseTitleEn": "X"}]}]
    assert len(kse_hub.lectures_from(kse_hub.classes_from(reply, "Europe/Kyiv"), "X")) == 1


def test_course_is_guessed_by_shared_words() -> None:
    names = ["Microeconomics", "Linear Algebra and Geometry", "Calculus"]
    assert kse_hub.guess_course(names, "Linear algebra") == "Linear Algebra and Geometry"
    assert kse_hub.guess_course(names, "History") is None
    assert kse_hub.guess_course(names, "LAG") == "Linear Algebra and Geometry"


def test_redirects_must_be_the_webs_callback() -> None:
    assert kse_hub.allowed_redirect("http://localhost:3000/hub/callback")
    assert not kse_hub.allowed_redirect("https://evil.example/hub/callback")
    assert not kse_hub.allowed_redirect("http://localhost:3000/other")


def test_mcp_replies_are_read_from_event_streams() -> None:
    reply = httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        text='event: message\ndata: {"jsonrpc":"2.0","id":2,"result":{"ok":true}}\n\n',
    )
    assert kse_hub._message(reply, 2)["result"] == {"ok": True}


# --- The tick ------------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_uploads: Any) -> TestClient:
    return TestClient(app)


@pytest.fixture
def service() -> Any:
    app.dependency_overrides[auth.current_principal] = lambda: auth.Principal(
        kind="service", id="worker"
    )
    yield
    app.dependency_overrides.pop(auth.current_principal, None)


def due(**extra: Any) -> dict[str, Any]:
    return {
        "id": uuid4(),
        "course_id": uuid4(),
        "session_id": "s1",
        "attempts": 0,
        "course_key": "1",
        "updated_by": uuid4(),
        "notify": True,
        **extra,
    }


@pytest.fixture
def seams(monkeypatch: pytest.MonkeyPatch) -> dict[str, list]:
    marks: list = []
    starts: list = []
    monkeypatch.setattr(router, "settle_finished", lambda: None)
    monkeypatch.setattr(router, "stale_schedules", lambda: [])
    monkeypatch.setattr(router, "skip_reason", lambda settings, d: None)
    monkeypatch.setattr(
        router, "mark", lambda d, s, reason=None, run_id=None: marks.append((s, reason, run_id))
    )

    async def start(settings, worker, course, session_id, *, user_id=None, trigger="manual"):
        starts.append((course, session_id, user_id, trigger))
        return {"id": "run-1"}

    monkeypatch.setattr(router, "start_notes_run", start)
    return {"marks": marks, "starts": starts}


def test_tick_is_for_services_only(client: TestClient) -> None:
    assert client.post("/schedule/tick").status_code == 403


def test_tick_starts_due_generations_as_the_teacher(
    client: TestClient, service: None, seams: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = due()
    monkeypatch.setattr(router, "due_generations", lambda: [row])
    reply = client.post("/schedule/tick")
    assert reply.status_code == 200 and reply.json()["started"] == 1
    assert seams["starts"] == [("1", "s1", str(row["updated_by"]), "schedule")]
    assert seams["marks"] == [("started", None, "run-1")]


def test_tick_skips_with_a_reason(
    client: TestClient, service: None, seams: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(router, "due_generations", lambda: [due()])
    monkeypatch.setattr(router, "skip_reason", lambda settings, d: "Not approved")
    assert client.post("/schedule/tick").json()["skipped"] == 1
    assert seams["marks"] == [("skipped", "Not approved", None)] and not seams["starts"]


@pytest.mark.parametrize(("attempts", "outcome"), [(0, "pending"), (5, "failed")])
def test_a_busy_worker_is_retried_then_given_up(
    client: TestClient,
    service: None,
    seams: dict,
    monkeypatch: pytest.MonkeyPatch,
    attempts: int,
    outcome: str,
) -> None:
    monkeypatch.setattr(router, "due_generations", lambda: [due(attempts=attempts)])

    async def busy(*args: Any, **kwargs: Any) -> None:
        raise HTTPException(429, "The worker is busy")

    monkeypatch.setattr(router, "start_notes_run", busy)
    client.post("/schedule/tick")
    assert seams["marks"] == [(outcome, "The worker is busy", None)]
