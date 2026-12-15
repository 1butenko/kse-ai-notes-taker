"""KSE Hub (https://api.kse.today/mcp): the teacher's timetable, for scheduled generation.

The Hub is an MCP server behind OAuth 2.1 (authorization code with PKCE, dynamic client
registration, refresh tokens; no client credentials), so each teacher connects their own Hub
account once from the course page. The web sends them to `authorize_url`; Hub returns them to
the web's `/hub/callback`, which posts the code here (`finish_authorization`). Tokens are kept in
`hub_tokens`, encrypted with a key derived from `API_AUTH_SECRET`.

Calls use MCP's Streamable HTTP transport (JSON-RPC over POST; a reply is JSON or an event
stream). Tool arguments are filled from each tool's input schema, and replies are read loosely
(`lectures_from`), as Hub's schemas are not published.
"""

import base64
import hashlib
import json
import re
import secrets
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from cryptography.fernet import Fernet, InvalidToken

from app import db
from app.config import get_settings
from app.schedule import Lecture

PROTOCOL_VERSION = "2025-06-18"
STATE_TTL = timedelta(minutes=15)
TIMEOUT = httpx.Timeout(30, connect=10)
CALLBACK_PATH = "/hub/callback"


class HubError(Exception):
    """Hub refused or could not be reached; the message is safe to show the teacher."""


class HubNotConnected(HubError):
    pass


# --- Tokens -------------------------------------------------------------------------------------


def _fernet() -> Fernet:
    secret = get_settings().api_auth_secret
    if not secret:
        raise HubError("API_AUTH_SECRET is not set")
    key = hashlib.sha256(b"kse-hub-tokens:" + secret.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _seal(text: str | None) -> str | None:
    return None if text is None else _fernet().encrypt(text.encode()).decode()


def _open(text: str | None) -> str | None:
    if text is None:
        return None
    try:
        return _fernet().decrypt(text.encode()).decode()
    except InvalidToken as error:
        raise HubNotConnected("Connect KSE Hub again") from error


def _base() -> str:
    return get_settings().kse_hub_url.rstrip("/")


def _origin() -> str:
    url = httpx.URL(_base())
    return f"{url.scheme}://{url.netloc.decode()}"


def _metadata(http: httpx.Client) -> dict[str, Any]:
    reply = http.get(f"{_origin()}/.well-known/oauth-authorization-server")
    if reply.is_error:
        raise HubError("KSE Hub sign-in is unavailable")
    return reply.json()


def _client_id(conn: Any, http: httpx.Client, meta: dict[str, Any], redirect_uri: str) -> str:
    row = conn.execute(
        "SELECT client_id FROM hub_clients WHERE redirect_uri = %s", (redirect_uri,)
    ).fetchone()
    if row:
        return row["client_id"]
    reply = http.post(
        meta["registration_endpoint"],
        json={
            "client_name": "KSE AI Notes Taker",
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": "openid email profile",
        },
    )
    if reply.is_error:
        raise HubError("KSE Hub refused to register this app")
    client_id = reply.json()["client_id"]
    conn.execute(
        "INSERT INTO hub_clients (redirect_uri, client_id) VALUES (%s, %s)"
        " ON CONFLICT (redirect_uri) DO NOTHING",
        (redirect_uri, client_id),
    )
    return client_id


def allowed_redirect(redirect_uri: str) -> bool:
    """Only the web app's own callback, on an origin the API already trusts."""
    settings = get_settings()
    origins = list(settings.cors_origins)
    if not redirect_uri.endswith(CALLBACK_PATH):
        return False
    origin = redirect_uri[: -len(CALLBACK_PATH)]
    if origin in origins:
        return True
    return bool(settings.cors_origin_regex and re.fullmatch(settings.cors_origin_regex, origin))


def authorize_url(user_id: UUID, redirect_uri: str) -> str:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    state = secrets.token_urlsafe(24)
    with httpx.Client(timeout=TIMEOUT) as http, db.transaction() as conn:
        meta = _metadata(http)
        client_id = _client_id(conn, http, meta, redirect_uri)
        conn.execute("DELETE FROM hub_oauth_states WHERE created_at < now() - %s", (STATE_TTL,))
        conn.execute(
            "INSERT INTO hub_oauth_states (state, user_id, verifier, redirect_uri)"
            " VALUES (%s, %s, %s, %s)",
            (state, user_id, verifier, redirect_uri),
        )
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid email profile",
            "state": state,
            "code_challenge": challenge.rstrip(b"=").decode(),
            "code_challenge_method": "S256",
            "resource": _base(),
        }
    )
    return f"{meta['authorization_endpoint']}?{query}"


def _store(
    conn: Any, user_id: UUID, client_id: str, tokens: dict[str, Any], keep_refresh: str | None
) -> str:
    access = tokens["access_token"]
    expires = tokens.get("expires_in")
    conn.execute(
        "INSERT INTO hub_tokens (user_id, client_id, access_token, refresh_token, expires_at)"
        " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (user_id) DO UPDATE"
        " SET client_id = EXCLUDED.client_id, access_token = EXCLUDED.access_token,"
        " refresh_token = EXCLUDED.refresh_token, expires_at = EXCLUDED.expires_at",
        (
            user_id,
            client_id,
            _seal(access),
            _seal(tokens.get("refresh_token") or keep_refresh),
            datetime.now(UTC) + timedelta(seconds=int(expires)) if expires else None,
        ),
    )
    return access


def finish_authorization(user_id: UUID, code: str, state: str) -> None:
    with httpx.Client(timeout=TIMEOUT) as http, db.transaction() as conn:
        row = conn.execute(
            "DELETE FROM hub_oauth_states WHERE state = %s AND user_id = %s"
            " AND created_at > now() - %s RETURNING verifier, redirect_uri",
            (state, user_id, STATE_TTL),
        ).fetchone()
        if row is None:
            raise HubError("This KSE Hub sign-in expired; try again")
        meta = _metadata(http)
        client_id = _client_id(conn, http, meta, row["redirect_uri"])
        reply = http.post(
            meta["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": row["redirect_uri"],
                "client_id": client_id,
                "code_verifier": row["verifier"],
                "resource": _base(),
            },
        )
        if reply.is_error:
            raise HubError("KSE Hub did not accept the sign-in; try again")
        _store(conn, user_id, client_id, reply.json(), None)


def connected(user_id: UUID) -> bool:
    with db.transaction() as conn:
        return bool(
            conn.execute("SELECT 1 FROM hub_tokens WHERE user_id = %s", (user_id,)).fetchone()
        )


def disconnect(user_id: UUID) -> None:
    with db.transaction() as conn:
        conn.execute("DELETE FROM hub_tokens WHERE user_id = %s", (user_id,))


def access_token(user_id: UUID, http: httpx.Client) -> str:
    """A live access token, refreshed when it is about to expire."""
    with db.transaction() as conn:
        row = conn.execute(
            "SELECT client_id, access_token, refresh_token, expires_at FROM hub_tokens"
            " WHERE user_id = %s",
            (user_id,),
        ).fetchone()
        if row is None:
            raise HubNotConnected("Connect KSE Hub to read your timetable")
        expires = row["expires_at"]
        if expires is None or expires > datetime.now(UTC) + timedelta(minutes=2):
            return _open(row["access_token"]) or ""
        refresh = _open(row["refresh_token"])
        if not refresh:
            raise HubNotConnected("Your KSE Hub sign-in expired; connect again")
        meta = _metadata(http)
        reply = http.post(
            meta["token_endpoint"],
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh,
                "client_id": row["client_id"],
                "resource": _base(),
            },
        )
        if reply.is_error:
            conn.execute("DELETE FROM hub_tokens WHERE user_id = %s", (user_id,))
            raise HubNotConnected("Your KSE Hub sign-in expired; connect again")
        return _store(conn, user_id, row["client_id"], reply.json(), refresh)


# --- MCP over Streamable HTTP --------------------------------------------------------------------


def _message(reply: httpx.Response, request_id: int) -> dict[str, Any]:
    """The JSON-RPC reply to `request_id`, from a JSON body or an event stream."""
    if reply.headers.get("content-type", "").startswith("text/event-stream"):
        for line in reply.text.splitlines():
            if line.startswith("data:"):
                try:
                    message = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if isinstance(message, dict) and message.get("id") == request_id:
                    return message
        raise HubError("KSE Hub sent no answer")
    return reply.json()


class HubSession:
    def __init__(self, http: httpx.Client, token: str) -> None:
        self.http = http
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        self.next_id = 0

    def _post(self, method: str, params: dict[str, Any] | None, notify: bool = False) -> Any:
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if not notify:
            self.next_id += 1
            body["id"] = self.next_id
        try:
            reply = self.http.post(_base(), json=body, headers=self.headers)
        except httpx.HTTPError as error:
            raise HubError("KSE Hub is unreachable") from error
        if reply.status_code == 401:
            raise HubNotConnected("Your KSE Hub sign-in expired; connect again")
        if reply.is_error:
            raise HubError(f"KSE Hub answered {reply.status_code}")
        if session := reply.headers.get("mcp-session-id"):
            self.headers["Mcp-Session-Id"] = session
        if notify:
            return None
        message = _message(reply, self.next_id)
        if "error" in message:
            raise HubError(str(message["error"].get("message", "KSE Hub refused the call")))
        return message.get("result")

    def open(self) -> "HubSession":
        self._post(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "kse-ai-notes-taker", "version": "1"},
            },
        )
        self._post("notifications/initialized", None, notify=True)
        return self

    def tools(self) -> dict[str, dict[str, Any]]:
        result = self._post("tools/list", {}) or {}
        return {tool["name"]: tool for tool in result.get("tools", [])}

    def call(self, name: str, arguments: dict[str, Any]) -> Any:
        result = self._post("tools/call", {"name": name, "arguments": arguments}) or {}
        if result.get("isError"):
            raise HubError(f"KSE Hub: {_text(result)[:200] or name + ' failed'}")
        if result.get("structuredContent") is not None:
            return result["structuredContent"]
        text = _text(result)
        try:
            return json.loads(text)
        except ValueError:
            return text


def _text(result: dict[str, Any]) -> str:
    return "\n".join(
        part.get("text", "") for part in result.get("content", []) if part.get("type") == "text"
    )


# --- Reading the timetable ----------------------------------------------------------------------
#
# `get_my_schedule` (the caller's classes, taught ones included; needs a student account) and
# `get_schedule` (with `teacherId` from `find_teacher`) take `dateFrom`/`dateTo` (yyyy-MM-dd,
# inclusive, at most 7 days apart) and answer [{date, events: [{period, type, courseCode,
# courseTitleEn, courseTitleUa, roomShortName, ...}]}]. A period is a slot of the day, 1-8.

# Period starts in Kyiv. Hub documents 1 = 08:30, 2 = 10:00 and 8 = 19:30 (`find_available_room`);
# the rest assume 80-minute classes, 10-minute breaks and a long break after period 3.
PERIODS = {
    1: time(8, 30),
    2: time(10, 0),
    3: time(11, 30),
    4: time(13, 30),
    5: time(15, 0),
    6: time(16, 30),
    7: time(18, 0),
    8: time(19, 30),
}
CLASS_LENGTH = timedelta(minutes=80)
LECTURE = re.compile(r"lect|лекц", re.I)
WEEK = 7
TERM_DAYS = 119  # 17 weeks: to the end of a term


def classes_from(payload: Any, timezone: str) -> list[dict[str, Any]]:
    """Hub's days and events as {course, names, code, kind, room, starts_at, ends_at}. `course`
    is the English title (shown to the teacher); `names` are every name it may be picked by."""
    zone = ZoneInfo(timezone)
    classes = []
    for day in payload if isinstance(payload, list) else []:
        try:
            on = date.fromisoformat(str(day.get("date", ""))[:10])
        except ValueError:
            continue
        for event in day.get("events") or []:
            start = PERIODS.get(event.get("period"))
            if start is None:
                continue
            title = event.get("courseTitleEn") or event.get("courseTitleUa") or ""
            names = [
                event.get("courseTitleEn"),
                event.get("courseTitleUa"),
                event.get("courseCode"),
            ]
            starts_at = datetime.combine(on, start, tzinfo=zone)
            classes.append(
                {
                    "course": str(title or event.get("courseCode") or "").strip(),
                    "names": [str(name).strip().casefold() for name in names if name],
                    "code": str(event.get("courseCode") or ""),
                    "kind": str(event.get("type") or ""),
                    "room": str(event.get("roomShortName") or ""),
                    "starts_at": starts_at,
                    "ends_at": starts_at + CLASS_LENGTH,
                }
            )
    return classes


def lectures_from(classes: list[dict[str, Any]], course: str) -> list[Lecture]:
    """The named course's lectures (by English or Ukrainian title, or code); all its classes when
    Hub does not say which are lectures."""
    wanted = course.strip().casefold()
    named = [c for c in classes if wanted in c["names"] or c["course"].casefold() == wanted]
    # A course is its code: classes that name it only by code belong to it too.
    codes = {c["code"] for c in named if c["code"]}
    mine = [c for c in classes if c in named or c["code"] in codes]
    lectures = [c for c in mine if LECTURE.search(c["kind"])] or mine
    unique = {c["starts_at"]: c for c in lectures}
    return [
        Lecture(c["starts_at"], c["ends_at"], c["kind"], c["room"])
        for c in sorted(unique.values(), key=lambda c: c["starts_at"])
    ]


# Left out of a course's initials ("LAG": Linear Algebra and Geometry).
LINKING = {"and", "of", "for", "the", "in", "to", "і", "й", "та", "до", "в", "у"}


def guess_course(names: list[str], title: str) -> str | None:
    """The Hub course whose name shares the most words with the app's course title, or whose
    initials it is ("ALA" for "Applied Linear Algebra")."""
    words = set(re.findall(r"\w+", title.casefold()))
    compact = re.sub(r"\W+", "", title.casefold())
    for name in names:
        initials = "".join(
            word[0] for word in re.findall(r"\w+", name.casefold()) if word not in LINKING
        )
        if len(compact) >= 2 and compact == initials:
            return name
    best, score = None, 0
    for name in names:
        overlap = len(words & set(re.findall(r"\w+", name.casefold())))
        if overlap > score:
            best, score = name, overlap
    return best


def weeks(start: date, days: int = TERM_DAYS) -> list[tuple[date, date]]:
    """[start, start + days) in Hub's at-most-7-day ranges (both ends inclusive)."""
    return [
        (start + timedelta(days=offset), start + timedelta(days=min(offset + WEEK, days) - 1))
        for offset in range(0, days, WEEK)
    ]


def _user_email(user_id: UUID) -> str | None:
    with db.transaction() as conn:
        row = conn.execute("SELECT email FROM users WHERE id = %s", (user_id,)).fetchone()
    return row["email"] if row else None


def _teacher_id(session: HubSession, email: str | None) -> int | None:
    if not email:
        return None
    found = session.call("find_teacher", {"search": "", "emails": [email], "activeOnly": True})
    teachers = (
        found
        if isinstance(found, list)
        else (found or {}).get("items") or (found or {}).get("teachers") or []
    )
    for teacher in teachers:
        if isinstance(teacher, dict) and isinstance(teacher.get("id"), int):
            return teacher["id"]
    return None


def timetable(user_id: UUID, timezone: str, today: date | None = None) -> list[dict[str, Any]]:
    """The teacher's classes from today to the end of the term, a week per call. Their own
    timetable (`get_my_schedule`) when Hub has one for them; otherwise the classes they teach,
    found by their email (`find_teacher`, then `get_schedule`)."""
    start = today or datetime.now(ZoneInfo(timezone)).date()
    ranges = weeks(start)
    with httpx.Client(timeout=TIMEOUT) as http:
        session = HubSession(http, access_token(user_id, http)).open()
        call: Any
        try:
            first = session.call(
                "get_my_schedule", {"dateFrom": str(ranges[0][0]), "dateTo": str(ranges[0][1])}
            )
            call = lambda a, b: session.call("get_my_schedule", {"dateFrom": a, "dateTo": b})  # noqa: E731
        except HubError as own_error:
            teacher = _teacher_id(session, _user_email(user_id))
            if teacher is None:
                raise HubError(f"KSE Hub has no timetable for you ({own_error})") from own_error
            call = lambda a, b: session.call(  # noqa: E731
                "get_schedule", {"dateFrom": a, "dateTo": b, "teacherId": teacher}
            )
            first = call(str(ranges[0][0]), str(ranges[0][1]))
        classes = classes_from(first, timezone)
        for begin, end in ranges[1:]:
            classes += classes_from(call(str(begin), str(end)), timezone)
        return classes
