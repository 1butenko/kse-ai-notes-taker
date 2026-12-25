"""Scheduled generation of lecture notes (issue #73).

A teacher turns it on per course. The course's lectures come from their KSE Hub schedule
(app/kse_hub.py), are paired in order with the plan's lectures, and each lecture gets one planned
generation:

- `after_lecture`: lecture N+1's notes are written when lecture N ends (the first lecture's a
  week before it starts);
- `weekly`: a week's lectures are written the week before, on `weekday` at `run_at`;
- `daily`: each lecture is written the day before it, at `run_at`.

The worker's clock calls `POST /schedule/tick` (app/routers/schedule.py) every few minutes; due
generations start ordinary lecture-notes runs with `trigger = 'schedule'`. When such a run ends,
`record_outcome` (called from `runs.finish_run`) marks the generation and notifies the teacher.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

Mode = Literal["after_lecture", "weekly", "daily"]

FIRST_LECTURE_LEAD = timedelta(days=7)
MAX_ATTEMPTS = 6


class ScheduleSettings(BaseModel):
    enabled: bool = False
    mode: Mode = "weekly"
    weekday: int = Field(4, ge=0, le=6)  # 0 = Monday
    run_at: time = time(18, 0)
    timezone: str = "Europe/Kyiv"
    hub_course: str | None = None
    notify: bool = True


@dataclass(frozen=True)
class Lecture:
    starts_at: datetime
    ends_at: datetime
    kind: str = ""
    room: str = ""
    session_id: str | None = None


@dataclass(frozen=True)
class Generation:
    session_id: str
    due_at: datetime


def match_lectures(session_ids: list[str], lectures: list[Lecture]) -> list[Lecture]:
    """Pair the n-th lecture in time with the n-th plan lecture. Extra lectures stay unmatched."""
    ordered = sorted(lectures, key=lambda lecture: lecture.starts_at)
    return [
        Lecture(
            lecture.starts_at,
            lecture.ends_at,
            lecture.kind,
            lecture.room,
            session_ids[index] if index < len(session_ids) else None,
        )
        for index, lecture in enumerate(ordered)
    ]


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def plan_generations(
    settings: ScheduleSettings, lectures: list[Lecture], now: datetime
) -> list[Generation]:
    """One generation per matched lecture that has not started yet. A due time already past
    (the schedule was turned on late) becomes `now`."""
    zone = ZoneInfo(settings.timezone)
    matched = sorted(
        (lecture for lecture in lectures if lecture.session_id),
        key=lambda lecture: lecture.starts_at,
    )
    plans: list[Generation] = []
    for index, lecture in enumerate(matched):
        if lecture.starts_at <= now:
            continue
        if settings.mode == "after_lecture":
            due = (
                matched[index - 1].ends_at if index > 0 else lecture.starts_at - FIRST_LECTURE_LEAD
            )
        else:
            local_day = lecture.starts_at.astimezone(zone).date()
            if settings.mode == "daily":
                day = local_day - timedelta(days=1)
            else:
                day = week_start(local_day) - timedelta(days=7) + timedelta(days=settings.weekday)
            due = datetime.combine(day, settings.run_at, tzinfo=zone)
        assert lecture.session_id is not None
        plans.append(Generation(lecture.session_id, max(due, now).astimezone(UTC)))
    return plans


# --- Aurora -------------------------------------------------------------------------------------

SETTINGS_COLUMNS = "enabled, mode, weekday, run_at, timezone, hub_course, notify"


def load_settings(conn: Any, course_id: UUID) -> dict[str, Any] | None:
    return conn.execute(
        f"SELECT {SETTINGS_COLUMNS}, updated_by, lectures_refreshed_at, lectures_error"
        " FROM course_schedules WHERE course_id = %s",
        (course_id,),
    ).fetchone()


def save_settings(conn: Any, course_id: UUID, settings: ScheduleSettings, user_id: UUID) -> None:
    values = settings.model_dump()
    conn.execute(
        f"INSERT INTO course_schedules (course_id, {SETTINGS_COLUMNS}, updated_by)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (course_id) DO UPDATE SET enabled = EXCLUDED.enabled,"
        " mode = EXCLUDED.mode, weekday = EXCLUDED.weekday, run_at = EXCLUDED.run_at,"
        " timezone = EXCLUDED.timezone, hub_course = EXCLUDED.hub_course,"
        " notify = EXCLUDED.notify, updated_by = EXCLUDED.updated_by, updated_at = now()",
        (course_id, *(values[key] for key in SETTINGS_COLUMNS.split(", ")), user_id),
    )


def load_lectures(conn: Any, course_id: UUID) -> list[Lecture]:
    rows = conn.execute(
        "SELECT starts_at, ends_at, kind, room, session_id FROM course_lectures"
        " WHERE course_id = %s ORDER BY starts_at",
        (course_id,),
    ).fetchall()
    return [Lecture(**row) for row in rows]


def save_lectures(
    conn: Any, course_id: UUID, lectures: list[Lecture], error: str | None = None
) -> None:
    """Replace the course's lectures (unless the refresh failed) and stamp the refresh."""
    if error is None:
        conn.execute("DELETE FROM course_lectures WHERE course_id = %s", (course_id,))
        for lecture in lectures:
            conn.execute(
                "INSERT INTO course_lectures (course_id, starts_at, ends_at, kind, room,"
                " session_id) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (
                    course_id,
                    lecture.starts_at,
                    lecture.ends_at,
                    lecture.kind,
                    lecture.room,
                    lecture.session_id,
                ),
            )
    conn.execute(
        "UPDATE course_schedules SET lectures_refreshed_at = now(), lectures_error = %s"
        " WHERE course_id = %s",
        (error, course_id),
    )


def replan(conn: Any, course_id: UUID, now: datetime | None = None) -> None:
    """Bring the pending generations in line with the settings and lectures. Generations that
    started or finished are kept as they are."""
    row = load_settings(conn, course_id)
    plans: list[Generation] = []
    if row and row["enabled"]:
        settings = ScheduleSettings(**{k: row[k] for k in SETTINGS_COLUMNS.split(", ")})
        plans = plan_generations(settings, load_lectures(conn, course_id), now or datetime.now(UTC))
    keep = [plan.session_id for plan in plans]
    conn.execute(
        "DELETE FROM scheduled_generations WHERE course_id = %s AND status = 'pending'"
        " AND NOT (session_id = ANY(%s))",
        (course_id, keep),
    )
    for plan in plans:
        conn.execute(
            "INSERT INTO scheduled_generations (course_id, session_id, due_at)"
            " VALUES (%s, %s, %s) ON CONFLICT (course_id, session_id) DO UPDATE"
            " SET due_at = EXCLUDED.due_at, attempts = 0, reason = NULL"
            " WHERE scheduled_generations.status = 'pending'",
            (course_id, plan.session_id, plan.due_at),
        )


def list_generations(conn: Any, course_id: UUID) -> list[dict[str, Any]]:
    return conn.execute(
        "SELECT id, session_id, due_at, status, run_id, reason, attempts"
        " FROM scheduled_generations WHERE course_id = %s ORDER BY due_at",
        (course_id,),
    ).fetchall()


def notify(
    conn: Any,
    user_id: UUID | None,
    course_key: str,
    kind: str,
    title: str,
    detail: str = "",
    session_id: str | None = None,
    run_id: UUID | None = None,
) -> None:
    if user_id is None:
        return
    conn.execute(
        "INSERT INTO notifications (user_id, course_key, session_id, run_id, kind, title, detail)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (user_id, course_key, session_id, run_id, kind, title, detail),
    )


def record_outcome(conn: Any, run_id: UUID, status: str, error: str | None = None) -> None:
    """A scheduled run ended: mark its generation and tell the teacher, if they asked to be."""
    row = conn.execute(
        "UPDATE scheduled_generations g SET status = %s, reason = %s"
        " FROM lecture_note_runs r, courses c"
        " WHERE g.run_id = %s AND g.status = 'started' AND r.id = g.run_id"
        " AND c.id = g.course_id"
        " RETURNING g.course_id, g.session_id, r.session_label, c.course_key",
        ("done" if status == "succeeded" else "failed", error, run_id),
    ).fetchone()
    if row is None:
        return
    schedule = load_settings(conn, row["course_id"])
    if not schedule or not schedule["notify"]:
        return
    ready = status == "succeeded"
    notify(
        conn,
        schedule["updated_by"],
        row["course_key"],
        "notes_ready" if ready else "notes_failed",
        f"Notes {'ready' if ready else 'failed'}: {row['session_label']}",
        "" if ready else (error or status),
        row["session_id"],
        run_id,
    )
