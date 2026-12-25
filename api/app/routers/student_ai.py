"""Whether a course's students may read it from Claude (the KSE Courses MCP, app/mcp_server).

Off until a course member turns it on. A pause hides the course from students until a time
(an exam); `excluded` hides files (`<course>/...` upload paths) or whole lectures
(`lecture:<session id>`). Members and admins read and change it; changes are logged.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app import team
from app.auth import CurrentPrincipal, actor, owned_course, storage_unavailable
from app.config import Settings, get_settings
from app.mcp_server.store import PgStore, Store

router = APIRouter(prefix="/student-ai", tags=["student-ai"])

USAGE_DAYS = 7
# A pause longer than this is refused: turn access off instead.
MAX_PAUSE = timedelta(days=60)


def get_store() -> Store:
    return PgStore()


class Usage(BaseModel):
    days: int
    calls: int
    students: int


class StudentAIAccess(BaseModel):
    enabled: bool
    paused_until: datetime | None
    excluded: list[str]
    # Where students connect Claude: <MCP_PUBLIC_URL>/mcp.
    mcp_url: str
    usage: Usage


class StudentAIAccessUpdate(BaseModel):
    enabled: bool
    paused_until: datetime | None = None
    excluded: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(
        default=[], max_length=500
    )


def view(settings: Settings, row: dict[str, Any] | None, usage: dict[str, int]) -> StudentAIAccess:
    return StudentAIAccess(
        enabled=bool(row and row["enabled"]),
        paused_until=row["paused_until"] if row else None,
        excluded=list(row["excluded"]) if row else [],
        mcp_url=f"{settings.mcp_public_url.rstrip('/')}/mcp",
        usage=Usage(
            days=USAGE_DAYS, calls=usage.get("calls", 0), students=usage.get("students", 0)
        ),
    )


@router.get("/{course}", dependencies=[Depends(owned_course)])
async def get_student_ai(
    course: str,
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[Store, Depends(get_store)],
) -> StudentAIAccess:
    with storage_unavailable():
        row = await asyncio.to_thread(store.course_access, course)
        usage = await asyncio.to_thread(store.usage, course, USAGE_DAYS)
    return view(settings, row, usage)


@router.put("/{course}", dependencies=[Depends(owned_course)])
async def put_student_ai(
    course: str,
    body: StudentAIAccessUpdate,
    principal: CurrentPrincipal,
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[Store, Depends(get_store)],
) -> StudentAIAccess:
    bad = [i for i in body.excluded if not (i.startswith(f"{course}/") or i.startswith("lecture:"))]
    if bad:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Not this course's: {bad[0]}")
    paused = body.paused_until
    if paused is not None:
        if paused.tzinfo is None:
            paused = paused.replace(tzinfo=UTC)
        if paused - datetime.now(UTC) > MAX_PAUSE:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Pause for at most 60 days, or turn it off"
            )
    user = actor(principal)
    with storage_unavailable():
        row = await asyncio.to_thread(
            store.set_course_access, course, body.enabled, paused, sorted(set(body.excluded)), user
        )
        usage = await asyncio.to_thread(store.usage, course, USAGE_DAYS)
    team.record(
        course,
        user,
        "student_ai_access_changed",
        {
            "enabled": body.enabled,
            "paused_until": paused.isoformat() if paused else None,
            "excluded": len(row["excluded"]),
        },
    )
    return view(settings, row, usage)
