import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any

import httpx2
from fastapi import Depends
from pydantic import BaseModel

from app.config import Settings, get_settings


class MoodleError(Exception):
    def __init__(self, errorcode: str, message: str) -> None:
        super().__init__(message)
        self.errorcode = errorcode
        self.message = message


class SiteFunction(BaseModel):
    name: str
    version: str


class SiteInfo(BaseModel):
    userid: int
    username: str
    fullname: str
    sitename: str
    siteurl: str
    release: str
    downloadfiles: int = 0
    functions: list[SiteFunction] = []

    def has_function(self, name: str) -> bool:
        return any(f.name == name for f in self.functions)


class Course(BaseModel):
    id: int
    shortname: str
    fullname: str
    categoryid: int = 0
    summary: str = ""
    visible: int = 1
    startdate: int = 0
    enddate: int = 0


class ModuleContent(BaseModel):
    type: str
    filename: str
    fileurl: str = ""
    filesize: int = 0
    mimetype: str = ""
    timemodified: int = 0


class Module(BaseModel):
    id: int
    name: str
    modname: str
    url: str = ""
    visible: int = 1
    contents: list[ModuleContent] = []


class Section(BaseModel):
    id: int
    section: int
    name: str
    summary: str = ""
    visible: int = 1
    modules: list[Module] = []


class MoodleClient:
    def __init__(self, base_url: str, http: httpx2.AsyncClient) -> None:
        self.endpoint = f"{base_url.rstrip('/')}/webservice/rest/server.php"
        self.http = http

    async def call(self, token: str, wsfunction: str, **params: Any) -> Any:
        response = await self.http.post(
            self.endpoint,
            data={
                "wstoken": token,
                "wsfunction": wsfunction,
                "moodlewsrestformat": "json",
                **params,
            },
        )
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, dict) and "exception" in payload:
            raise MoodleError(payload.get("errorcode", "unknown"), payload.get("message", ""))
        return payload

    async def get_site_info(self, token: str) -> SiteInfo:
        return SiteInfo.model_validate(await self.call(token, "core_webservice_get_site_info"))

    async def get_courses(self, token: str, ids: list[int] | None = None) -> list[Course]:
        params = {f"options[ids][{i}]": course_id for i, course_id in enumerate(ids or [])}
        payload = await self.call(token, "core_course_get_courses", **params)
        return [Course.model_validate(item) for item in payload]

    async def get_courses_by_field(
        self, token: str, field: str = "", value: str | int = ""
    ) -> list[Course]:
        payload = await self.call(
            token, "core_course_get_courses_by_field", field=field, value=value
        )
        return [Course.model_validate(item) for item in payload["courses"]]

    async def get_course_contents(self, token: str, courseid: int) -> list[Section]:
        payload = await self.call(token, "core_course_get_contents", courseid=courseid)
        return [Section.model_validate(item) for item in payload]

    async def find_user_id(self, token: str, email: str) -> int | None:
        """The Moodle user id of an email address, or None (the KSE Courses MCP's enrolment
        check). Needs `core_user_get_users_by_field` in the bot's web service."""
        payload = await self.call(
            token, "core_user_get_users_by_field", field="email", **{"values[0]": email}
        )
        users = [u for u in payload or [] if str(u.get("email", "")).lower() == email.lower()]
        return int(users[0]["id"]) if len(users) == 1 else None

    async def user_course_ids(self, token: str, userid: int) -> list[int]:
        """The ids of the courses a user is enrolled in. Needs `core_enrol_get_users_courses`."""
        payload = await self.call(token, "core_enrol_get_users_courses", userid=userid)
        return [int(c["id"]) for c in payload or [] if c.get("visible", 1)]

    async def download(self, token: str, fileurl: str, dest: Path) -> int:
        url = httpx2.URL(fileurl).copy_merge_params({"token": token})
        async with self.http.stream("GET", url) as response:
            response.raise_for_status()
            if "application/json" in response.headers.get("content-type", ""):
                payload = json.loads(await response.aread())
                raise MoodleError(payload.get("errorcode", "unknown"), payload.get("message", ""))
            size = 0
            with dest.open("wb") as out:
                async for chunk in response.aiter_bytes():
                    out.write(chunk)
                    size += len(chunk)
            return size

    async def read_text(self, token: str, fileurl: str) -> str:
        """A small Moodle file as text: the HTML of a page or a book chapter."""
        url = httpx2.URL(fileurl).copy_merge_params({"token": token})
        response = await self.http.get(url)
        response.raise_for_status()
        if "application/json" in response.headers.get("content-type", ""):
            payload = response.json()
            raise MoodleError(payload.get("errorcode", "unknown"), payload.get("message", ""))
        return response.content.decode("utf-8", errors="replace")


async def get_moodle_client(
    settings: Annotated[Settings, Depends(get_settings)],
) -> AsyncIterator[MoodleClient]:
    async with httpx2.AsyncClient(timeout=15) as http:
        yield MoodleClient(settings.moodle_url, http)
