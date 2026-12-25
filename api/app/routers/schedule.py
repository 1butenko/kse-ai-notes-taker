"""Scheduled generation (app/schedule.py), the KSE Hub connection (app/kse_hub.py) and the
teacher's in-app notifications.

The worker's clock calls `POST /schedule/tick` every few minutes (services only): it refreshes
lectures a day old, settles generations whose run ended, and starts the due ones.
"""

import asyncio
from datetime import datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, StringConstraints

from app import db, kse_hub, notebooklm, schedule
from app.auth import CurrentPrincipal, owned_course
from app.config import Settings, get_settings
from app.course import load_info
from app.plan import aligned, session_fingerprint
from app.routers.agent import ensure_course, storage_errors
from app.routers.lecture_notes import start_notes_run
from app.routers.plans import course_dir
from app.schedule import ScheduleSettings
from app.worker_client import WorkerClient, get_worker_client

router = APIRouter(tags=["schedule"])

REFRESH_AFTER = timedelta(days=1)
DUE_PER_TICK = 10


# --- KSE Hub connection -------------------------------------------------------------------------


class HubStatus(BaseModel):
    connected: bool


class HubAuthorize(BaseModel):
    redirect_uri: Annotated[str, StringConstraints(max_length=500)]


class HubCallback(BaseModel):
    code: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    state: Annotated[str, StringConstraints(min_length=1, max_length=200)]


def hub_errors(error: kse_hub.HubError) -> HTTPException:
    code = status.HTTP_409_CONFLICT if isinstance(error, kse_hub.HubNotConnected) else 502
    return HTTPException(code, str(error))


@router.get("/hub/status", response_model=HubStatus)
async def hub_status(principal: CurrentPrincipal) -> HubStatus:
    with storage_errors():
        return HubStatus(connected=await asyncio.to_thread(kse_hub.connected, principal.user_id))


@router.post("/hub/authorize")
async def hub_authorize(body: HubAuthorize, principal: CurrentPrincipal) -> dict[str, str]:
    """Where to send the teacher to connect KSE Hub."""
    if not kse_hub.allowed_redirect(body.redirect_uri):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unknown return address")
    try:
        with storage_errors():
            url = await asyncio.to_thread(
                kse_hub.authorize_url, principal.user_id, body.redirect_uri
            )
    except kse_hub.HubError as error:
        raise hub_errors(error) from error
    return {"url": url}


@router.post("/hub/callback", response_model=HubStatus)
async def hub_callback(body: HubCallback, principal: CurrentPrincipal) -> HubStatus:
    try:
        with storage_errors():
            await asyncio.to_thread(
                kse_hub.finish_authorization, principal.user_id, body.code, body.state
            )
    except kse_hub.HubError as error:
        raise hub_errors(error) from error
    return HubStatus(connected=True)


@router.delete("/hub/connection", response_model=HubStatus)
async def hub_disconnect(principal: CurrentPrincipal) -> HubStatus:
    with storage_errors():
        await asyncio.to_thread(kse_hub.disconnect, principal.user_id)
    return HubStatus(connected=False)


@router.get("/hub/courses")
async def hub_courses(principal: CurrentPrincipal) -> list[str]:
    """The course names in the teacher's Hub timetable, for picking this course's."""
    try:
        classes = await asyncio.to_thread(kse_hub.timetable, principal.user_id, "Europe/Kyiv")
    except kse_hub.HubError as error:
        raise hub_errors(error) from error
    return sorted({c["course"] for c in classes if c["course"]})


# --- Schedule ------------------------------------------------------------------------------------


class LectureView(BaseModel):
    starts_at: datetime
    ends_at: datetime
    kind: str
    room: str
    session_id: str | None


class GenerationView(BaseModel):
    id: UUID
    session_id: str
    due_at: datetime
    status: str
    run_id: UUID | None
    reason: str | None
    attempts: int


class ScheduleView(BaseModel):
    settings: ScheduleSettings
    hub_connected: bool
    lectures: list[LectureView]
    generations: list[GenerationView]
    refreshed_at: datetime | None
    error: str | None
    # Plan lectures with no Hub lecture to pair with.
    unmatched_sessions: list[str]


def session_ids(settings: Settings, course: str) -> list[str]:
    plan, _, _ = aligned(settings.uploads_dir, course)
    return [s.id for s in plan.sessions]


def course_row(settings: Settings, course: str) -> dict[str, Any]:
    info = load_info(course_dir(settings, course))
    if info is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Course not found")
    with db.transaction() as conn:
        return ensure_course(conn, course, info.name, int(course) if course.isdigit() else None)


def view(settings: Settings, course: str, user_id: UUID | None) -> ScheduleView:
    row = course_row(settings, course)
    ids = session_ids(settings, course)
    with db.transaction() as conn:
        saved = schedule.load_settings(conn, row["id"])
        lectures = schedule.load_lectures(conn, row["id"])
        generations = schedule.list_generations(conn, row["id"])
        connected = bool(
            user_id
            and conn.execute("SELECT 1 FROM hub_tokens WHERE user_id = %s", (user_id,)).fetchone()
        )
    fields = schedule.SETTINGS_COLUMNS.split(", ")
    matched = {lecture.session_id for lecture in lectures}
    return ScheduleView(
        settings=ScheduleSettings(**{k: saved[k] for k in fields}) if saved else ScheduleSettings(),
        hub_connected=connected,
        lectures=[LectureView(**vars(lecture)) for lecture in lectures],
        generations=[GenerationView(**g) for g in generations],
        refreshed_at=saved["lectures_refreshed_at"] if saved else None,
        error=saved["lectures_error"] if saved else None,
        unmatched_sessions=[i for i in ids if lectures and i not in matched],
    )


def refresh(settings: Settings, course: str, course_id: UUID, user_id: UUID | None) -> None:
    """Read the course's lectures from the teacher's Hub timetable, pair them with the plan and
    re-plan. A failure is kept on the schedule (shown on the course page); lectures stay."""
    with db.transaction() as conn:
        saved = schedule.load_settings(conn, course_id)
    if saved is None:
        return
    lectures: list[schedule.Lecture] = []
    error = None
    hub_course = saved["hub_course"]
    try:
        if user_id is None:
            raise kse_hub.HubNotConnected("Turn the schedule on again to connect KSE Hub")
        classes = kse_hub.timetable(user_id, saved["timezone"])
        if not hub_course:
            info = load_info(course_dir(settings, course))
            names = sorted({c["course"] for c in classes if c["course"]})
            hub_course = kse_hub.guess_course(names, info.name if info else "")
        if not hub_course:
            error = "Pick this course in your KSE Hub timetable"
        else:
            found = kse_hub.lectures_from(classes, hub_course)
            lectures = schedule.match_lectures(session_ids(settings, course), found)
            if not lectures:
                error = f"No upcoming classes of “{hub_course}” in KSE Hub"
    except kse_hub.HubError as hub_error:
        error = str(hub_error)
    with db.transaction() as conn:
        if hub_course and hub_course != saved["hub_course"]:
            conn.execute(
                "UPDATE course_schedules SET hub_course = %s WHERE course_id = %s",
                (hub_course, course_id),
            )
        schedule.save_lectures(conn, course_id, lectures, error if not lectures else None)
        if error and lectures:
            conn.execute(
                "UPDATE course_schedules SET lectures_error = %s WHERE course_id = %s",
                (error, course_id),
            )
        schedule.replan(conn, course_id)


@router.get("/schedule/{course}", response_model=ScheduleView, dependencies=[Depends(owned_course)])
async def get_schedule(
    course: str,
    settings: Annotated[Settings, Depends(get_settings)],
    principal: CurrentPrincipal,
) -> ScheduleView:
    user_id = principal.user_id if principal.kind == "user" else None
    with storage_errors():
        return await asyncio.to_thread(view, settings, course, user_id)


@router.put("/schedule/{course}", response_model=ScheduleView, dependencies=[Depends(owned_course)])
async def save_schedule(
    course: str,
    body: ScheduleSettings,
    settings: Annotated[Settings, Depends(get_settings)],
    principal: CurrentPrincipal,
) -> ScheduleView:
    """Save the settings; when on, read the lectures from Hub again and re-plan."""
    user_id = principal.user_id

    def save() -> ScheduleView:
        row = course_row(settings, course)
        with db.transaction() as conn:
            schedule.save_settings(conn, row["id"], body, user_id)
            schedule.replan(conn, row["id"])
        if body.enabled:
            refresh(settings, course, row["id"], user_id)
        return view(settings, course, user_id)

    with storage_errors():
        return await asyncio.to_thread(save)


@router.post(
    "/schedule/{course}/refresh",
    response_model=ScheduleView,
    dependencies=[Depends(owned_course)],
)
async def refresh_schedule(
    course: str,
    settings: Annotated[Settings, Depends(get_settings)],
    principal: CurrentPrincipal,
) -> ScheduleView:
    user_id = principal.user_id

    def run() -> ScheduleView:
        row = course_row(settings, course)
        refresh(settings, course, row["id"], user_id)
        return view(settings, course, user_id)

    with storage_errors():
        return await asyncio.to_thread(run)


# --- The clock ----------------------------------------------------------------------------------


class TickResult(BaseModel):
    refreshed: int = 0
    started: int = 0
    skipped: int = 0
    retried: int = 0
    failed: int = 0
    # NotebookLM autosync imports started.
    notebook_syncs: int = 0


def settle_finished() -> None:
    """Generations whose run ended without `record_outcome` (an interrupted worker)."""
    with db.transaction() as conn:
        conn.execute(
            "UPDATE scheduled_generations g SET status = CASE WHEN r.status = 'succeeded'"
            " THEN 'done' ELSE 'failed' END, reason = r.error FROM lecture_note_runs r"
            " WHERE g.run_id = r.id AND g.status = 'started' AND r.status <> 'running'"
        )
        conn.execute(
            "UPDATE scheduled_generations SET status = 'failed', reason = 'The run was removed'"
            " WHERE status = 'started' AND run_id IS NULL"
        )


def stale_schedules() -> list[dict[str, Any]]:
    with db.transaction() as conn:
        return conn.execute(
            "SELECT s.course_id, s.updated_by, c.course_key FROM course_schedules s"
            " JOIN courses c ON c.id = s.course_id WHERE s.enabled"
            " AND (s.lectures_refreshed_at IS NULL OR s.lectures_refreshed_at < now() - %s)",
            (REFRESH_AFTER,),
        ).fetchall()


def due_generations() -> list[dict[str, Any]]:
    with db.transaction() as conn:
        return conn.execute(
            "SELECT g.id, g.course_id, g.session_id, g.attempts, c.course_key, s.updated_by,"
            " s.notify FROM scheduled_generations g"
            " JOIN course_schedules s ON s.course_id = g.course_id"
            " JOIN courses c ON c.id = g.course_id"
            " WHERE g.status = 'pending' AND g.due_at <= now() AND s.enabled"
            " ORDER BY g.due_at LIMIT %s",
            (DUE_PER_TICK,),
        ).fetchall()


def skip_reason(settings: Settings, due: dict[str, Any]) -> str | None:
    """Why this generation should not run, or None."""
    info = load_info(course_dir(settings, due["course_key"]))
    if info is None:
        return "The course was removed"
    if not info.readings_approved_at:
        return "The course's readings are not approved yet"
    plan, _, _ = aligned(settings.uploads_dir, due["course_key"])
    if not any(s.id == due["session_id"] for s in plan.sessions):
        return "The lecture is no longer in the course plan"
    fingerprint = session_fingerprint(plan, due["session_id"])
    with db.transaction() as conn:
        current = conn.execute(
            "SELECT 1 FROM lecture_note_runs WHERE course_id = %s AND session_id = %s"
            " AND status = 'succeeded' AND readings_fingerprint = %s LIMIT 1",
            (due["course_id"], due["session_id"], fingerprint),
        ).fetchone()
    return "The lecture already has notes for its current readings" if current else None


def mark(due: dict[str, Any], status_: str, reason: str | None = None, run_id=None) -> None:
    """Record what happened to a due generation; notify the teacher of a skip or failure."""
    with db.transaction() as conn:
        conn.execute(
            "UPDATE scheduled_generations SET status = %s, reason = %s, run_id = %s,"
            " attempts = attempts + %s WHERE id = %s",
            (status_, reason, run_id, 1 if status_ in ("pending", "failed") else 0, due["id"]),
        )
        if status_ in ("skipped", "failed") and due["notify"]:
            schedule.notify(
                conn,
                due["updated_by"],
                due["course_key"],
                "skipped" if status_ == "skipped" else "notes_failed",
                "Scheduled notes skipped" if status_ == "skipped" else "Scheduled notes failed",
                reason or "",
                due["session_id"],
            )


@router.post("/schedule/tick", response_model=TickResult)
async def tick(
    settings: Annotated[Settings, Depends(get_settings)],
    worker: Annotated[WorkerClient, Depends(get_worker_client)],
    principal: CurrentPrincipal,
    background: BackgroundTasks,
) -> TickResult:
    if principal.kind != "service":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the worker's clock can do this")
    result = TickResult()
    with storage_errors():
        await asyncio.to_thread(settle_finished)
        for stale in await asyncio.to_thread(stale_schedules):
            await asyncio.to_thread(
                refresh, settings, stale["course_key"], stale["course_id"], stale["updated_by"]
            )
            result.refreshed += 1
        for due in await asyncio.to_thread(due_generations):
            reason = await asyncio.to_thread(skip_reason, settings, due)
            if reason:
                await asyncio.to_thread(mark, due, "skipped", reason)
                result.skipped += 1
                continue
            try:
                run = await start_notes_run(
                    settings,
                    worker,
                    due["course_key"],
                    due["session_id"],
                    user_id=str(due["updated_by"]) if due["updated_by"] else None,
                    trigger="schedule",
                )
            except HTTPException as error:
                detail = str(error.detail)
                if error.status_code == 409 and "readings" in detail.lower():
                    await asyncio.to_thread(mark, due, "skipped", detail)
                    result.skipped += 1
                elif due["attempts"] + 1 >= schedule.MAX_ATTEMPTS:
                    await asyncio.to_thread(mark, due, "failed", detail)
                    result.failed += 1
                else:
                    # Busy worker (429) or a live run (409): try again on the next tick.
                    await asyncio.to_thread(mark, due, "pending", detail)
                    result.retried += 1
                continue
            await asyncio.to_thread(mark, due, "started", None, run["id"])
            result.started += 1
    if settings.notebooklm_ready:
        # NotebookLM autosync: new or changed materials and notes go to the teachers' notebooks.
        try:
            syncs = await asyncio.to_thread(notebooklm.start_syncs, settings.uploads_dir)
        except Exception as error:  # noqa: BLE001 - the schedule's work is done; report only
            print(f"NotebookLM autosync failed: {error!r}")
            syncs = []
        if syncs:
            background.add_task(notebooklm.run_imports, syncs)
        result.notebook_syncs = len(syncs)
    return result


# --- Notifications -------------------------------------------------------------------------------


class Notification(BaseModel):
    id: UUID
    course_key: str
    session_id: str | None
    run_id: UUID | None
    kind: str
    title: str
    detail: str
    created_at: datetime
    read_at: datetime | None


class ReadNotifications(BaseModel):
    # None: all of them.
    ids: list[UUID] | None = None


def list_notifications(user_id: UUID) -> list[dict[str, Any]]:
    with db.transaction() as conn:
        return conn.execute(
            "SELECT id, course_key, session_id, run_id, kind, title, detail, created_at, read_at"
            " FROM notifications WHERE user_id = %s ORDER BY created_at DESC LIMIT 30",
            (user_id,),
        ).fetchall()


def read_notifications(user_id: UUID, ids: list[UUID] | None) -> None:
    with db.transaction() as conn:
        conn.execute(
            "UPDATE notifications SET read_at = now() WHERE user_id = %s AND read_at IS NULL"
            " AND (%s::uuid[] IS NULL OR id = ANY(%s::uuid[]))",
            (user_id, ids, ids),
        )


@router.get("/notifications", response_model=list[Notification])
async def get_notifications(principal: CurrentPrincipal) -> list[dict[str, Any]]:
    with storage_errors():
        return await asyncio.to_thread(list_notifications, principal.user_id)


@router.post("/notifications/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_read(body: ReadNotifications, principal: CurrentPrincipal) -> None:
    with storage_errors():
        await asyncio.to_thread(read_notifications, principal.user_id, body.ids)
