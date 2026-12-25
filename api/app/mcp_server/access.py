"""Who may read which course through the MCP, and as what.

- **Teacher**: a course member (lecturer or TA), or a platform admin. Sees their courses
  whether or not students may, and items students may not get, marked as such.
- **Student**: enrolled in the course in Moodle (read by the bot, cached), and the course is
  open to students: a teacher turned it on and it is not paused. Excluded items are hidden.

Anything else is "not found", so a course's existence is not revealed. When Moodle cannot be
asked, a cached enrolment up to a day old is used; with none, the student sees no courses.
"""

import asyncio
import logging
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import httpx2

from app.config import Settings
from app.mcp_server.store import Store, now
from app.moodle import MoodleClient

log = logging.getLogger(__name__)

Role = Literal["teacher", "student"]
COURSE_KEY = re.compile(r"^(local|\d+)$")

# How long an enrolment read from Moodle is trusted, and how long it is used when Moodle fails.
ENROLMENT_FRESH = timedelta(minutes=15)
ENROLMENT_STALE = timedelta(days=1)

# (email) -> Moodle course ids the user is enrolled in, or None when Moodle has no such user.
EnrolmentLookup = Callable[[str], Awaitable[list[int] | None]]


class NotFound(Exception):
    """No such course or item for this caller."""


class RateLimited(Exception):
    pass


@dataclass
class Viewer:
    user_id: UUID
    email: str
    client_id: str
    is_admin: bool = False


@dataclass
class CourseAccess:
    course: str
    role: Role
    # Whether students can read it now (on and not paused).
    open_to_students: bool
    paused_until: datetime | None = None
    excluded: set[str] = field(default_factory=set)

    @property
    def teacher(self) -> bool:
        return self.role == "teacher"


def moodle_lookup(settings: Settings) -> EnrolmentLookup:
    """Asks Moodle with the bot token. Needs `core_user_get_users_by_field` and
    `core_enrol_get_users_courses` in the bot's web service."""

    async def lookup(email: str) -> list[int] | None:
        async with httpx2.AsyncClient(timeout=15) as http:
            client = MoodleClient(settings.moodle_url, http)
            user_id = await client.find_user_id(settings.moodle_token, email)
            if user_id is None:
                return None
            return await client.user_course_ids(settings.moodle_token, user_id)

    return lookup


def is_open(row: dict[str, Any] | None) -> bool:
    if not row or not row["enabled"]:
        return False
    return row["paused_until"] is None or row["paused_until"] <= now()


class Access:
    def __init__(self, settings: Settings, store: Store, lookup: EnrolmentLookup | None = None):
        self.settings = settings
        self.store = store
        self.lookup = lookup or moodle_lookup(settings)
        self._calls: dict[UUID, deque[float]] = {}

    async def viewer(self, user_id: UUID, client_id: str) -> Viewer:
        email = await asyncio.to_thread(self.store.user_email, user_id)
        if not email:
            raise NotFound("Unknown user")
        return Viewer(user_id, email, client_id, self.settings.is_admin(email))

    def check_rate(self, viewer: Viewer) -> None:
        """At most `mcp_calls_per_minute` calls per user per minute (in this process)."""
        window = self._calls.setdefault(viewer.user_id, deque())
        moment = time.monotonic()
        while window and window[0] < moment - 60:
            window.popleft()
        if len(window) >= self.settings.mcp_calls_per_minute:
            raise RateLimited("Too many requests; wait a minute and try again.")
        window.append(moment)

    def existing_courses(self) -> set[str]:
        root = self.settings.uploads_dir
        if not root.is_dir():
            return set()
        return {
            d.name
            for d in root.iterdir()
            if d.is_dir() and COURSE_KEY.match(d.name) and (d / "course.json").is_file()
        }

    async def enrolled(self, viewer: Viewer) -> set[str]:
        """Course keys the viewer is enrolled in, as Moodle says (cached)."""
        cached = await asyncio.to_thread(self.store.enrolment, viewer.user_id)
        if cached and now() - cached["refreshed_at"] < ENROLMENT_FRESH:
            return set(cached["course_keys"])
        try:
            ids = await self.lookup(viewer.email)
        except Exception as error:  # Moodle down, Cloudflare, a missing function...
            log.warning("MCP enrolment lookup failed for a user: %s", error)
            if cached and now() - cached["refreshed_at"] < ENROLMENT_STALE:
                return set(cached["course_keys"])
            return set()
        keys = sorted({str(i) for i in ids or []})
        await asyncio.to_thread(self.store.save_enrolment, viewer.user_id, keys)
        return set(keys)

    async def course_access(self, course: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(self.store.course_access, course)

    async def courses(self, viewer: Viewer) -> dict[str, CourseAccess]:
        """Every course this viewer may read, with their role."""
        existing = await asyncio.to_thread(self.existing_courses)
        member = await asyncio.to_thread(self.store.member_courses, viewer.email)
        teaching = existing if viewer.is_admin else existing & set(member)
        found: dict[str, CourseAccess] = {}
        for course in sorted(teaching):
            row = await self.course_access(course)
            found[course] = CourseAccess(
                course,
                "teacher",
                is_open(row),
                row["paused_until"] if row else None,
                set(row["excluded"]) if row else set(),
            )
        for course in sorted((await self.enrolled(viewer)) & existing - teaching):
            row = await self.course_access(course)
            if is_open(row):
                assert row is not None
                found[course] = CourseAccess(course, "student", True, None, set(row["excluded"]))
        return found

    async def course(self, viewer: Viewer, course: str) -> CourseAccess:
        """This viewer's access to one course; NotFound without it."""
        if not COURSE_KEY.match(course):
            raise NotFound("Course not found")
        access = (await self.courses(viewer)).get(course)
        if access is None:
            raise NotFound("Course not found")
        return access

    async def log(
        self,
        viewer: Viewer | None,
        course: str | None,
        tool: str,
        item: str | None,
        role: str | None,
        ok: bool,
    ) -> None:
        """Best effort: a failed write never fails the call."""
        try:
            await asyncio.to_thread(
                self.store.log_call,
                viewer.user_id if viewer else None,
                viewer.client_id if viewer else None,
                course,
                tool,
                item,
                role,
                ok,
            )
        except Exception as error:
            log.warning("MCP call log failed: %s", error)
