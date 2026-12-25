"""NotebookLM (app/notebooklm.py): connect a personal Google account, import a course's files.

Off unless `NOTEBOOKLM_ENABLED` and the Google client are set: then every route but `status`
answers 404, and `status` says `enabled: false`, so the web keeps a plain link to NotebookLM.
"""

import asyncio
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel

from app import notebooklm, team
from app.auth import CurrentPrincipal, actor, owned_course
from app.config import Settings, get_settings
from app.routers.agent import storage_errors
from app.routers.plans import course_dir
from app.routers.schedule import course_row

router = APIRouter(tags=["notebooklm"])


class NotebookStatus(BaseModel):
    enabled: bool
    connected: bool = False
    # The connected Google account.
    email: str | None = None


class NotebookAuthorize(BaseModel):
    redirect_uri: str


class NotebookCallback(BaseModel):
    code: str
    state: str
    # The course the teacher connected from, for the notification's link.
    course: str = ""


class SkippedFile(BaseModel):
    path: str
    reason: str


class NotebookImport(BaseModel):
    id: UUID
    # notebooks/<id>, once created.
    notebook: str | None = None
    status: str
    total: int
    added: int
    unchanged: int
    skipped: list[SkippedFile]
    error: str | None
    started_at: datetime
    finished_at: datetime | None


def enabled(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if not settings.notebooklm_ready:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "NotebookLM import is turned off")


def notebook_errors(error: notebooklm.NotebookError) -> HTTPException:
    code = (
        status.HTTP_409_CONFLICT
        if isinstance(error, notebooklm.NotebookNotConnected)
        else status.HTTP_502_BAD_GATEWAY
    )
    return HTTPException(code, str(error))


def as_import(row: dict[str, Any] | None) -> NotebookImport | None:
    return None if row is None else NotebookImport.model_validate(row)


@router.get("/notebooklm/status", response_model=NotebookStatus)
async def notebook_status(
    principal: CurrentPrincipal, settings: Annotated[Settings, Depends(get_settings)]
) -> NotebookStatus:
    if not settings.notebooklm_ready:
        return NotebookStatus(enabled=False)
    with storage_errors():
        email = await asyncio.to_thread(notebooklm.connection, principal.user_id)
    return NotebookStatus(enabled=True, connected=email is not None, email=email or None)


@router.post("/notebooklm/authorize", dependencies=[Depends(enabled)])
async def notebook_authorize(
    body: NotebookAuthorize, principal: CurrentPrincipal
) -> dict[str, str]:
    if not notebooklm.allowed_redirect(body.redirect_uri):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unexpected redirect URI")
    with storage_errors():
        url = await asyncio.to_thread(
            notebooklm.authorize_url, principal.user_id, body.redirect_uri
        )
    return {"url": url}


@router.post("/notebooklm/callback", response_model=NotebookStatus, dependencies=[Depends(enabled)])
async def notebook_callback(body: NotebookCallback, principal: CurrentPrincipal) -> NotebookStatus:
    with storage_errors():
        try:
            email = await asyncio.to_thread(
                notebooklm.finish_authorization,
                principal.user_id,
                body.code,
                body.state,
                body.course,
            )
        except notebooklm.NotebookError as error:
            raise notebook_errors(error) from error
    return NotebookStatus(enabled=True, connected=True, email=email or None)


@router.delete(
    "/notebooklm/connection", response_model=NotebookStatus, dependencies=[Depends(enabled)]
)
async def notebook_disconnect(principal: CurrentPrincipal) -> NotebookStatus:
    with storage_errors():
        await asyncio.to_thread(notebooklm.disconnect, principal.user_id)
    return NotebookStatus(enabled=True)


@router.get(
    "/notebooklm/{course}/import",
    response_model=NotebookImport | None,
    dependencies=[Depends(enabled), Depends(owned_course)],
)
async def get_import(
    course: str,
    principal: CurrentPrincipal,
    settings: Annotated[Settings, Depends(get_settings)],
) -> NotebookImport | None:
    """The caller's latest import of this course, to poll."""
    with storage_errors():
        row = await asyncio.to_thread(course_row, settings, course)
        latest = await asyncio.to_thread(notebooklm.latest_import, row["id"], principal.user_id)
    return as_import(latest)


@router.post(
    "/notebooklm/{course}/import",
    response_model=NotebookImport,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(enabled), Depends(owned_course)],
)
async def start_import(
    course: str,
    principal: CurrentPrincipal,
    settings: Annotated[Settings, Depends(get_settings)],
    background: BackgroundTasks,
) -> NotebookImport:
    """Import the course's syllabus, readings and published lecture notes into the caller's
    notebook for it."""
    with storage_errors():
        row = await asyncio.to_thread(course_row, settings, course)
        if await asyncio.to_thread(notebooklm.connection, principal.user_id) is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Connect a Google account to import into NotebookLM"
            )
        started = await asyncio.to_thread(
            notebooklm.start_import, row["id"], course, principal.user_id
        )
    if started is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "An import is already running")
    background.add_task(
        notebooklm.run_import, started["id"], course, course_dir(settings, course), row["title"]
    )
    team.record(course, actor(principal), "notebook_imported")
    imported = as_import(started)
    assert imported is not None
    return imported
