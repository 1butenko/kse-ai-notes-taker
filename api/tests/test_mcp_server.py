"""The KSE Courses MCP (app/mcp_server): who sees which course, what students never get, and
the OAuth sign-in through Google, end to end over HTTP with Google faked."""

import base64
import hashlib
import json
import secrets
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError
from starlette.testclient import TestClient

from app.config import Settings
from app.mcp_server.access import Access, Viewer
from app.mcp_server.oauth import SignInRefused, allowed_redirect, check_identity
from app.mcp_server.server import Tools, build, transport_security
from app.mcp_server.store import now
from tests.mcp_fakes import MemoryStore

BASE = "http://localhost:8002"
CLAUDE = "https://claude.ai/api/mcp/auth_callback"
TEACHER = "teacher@kse.org.ua"
STUDENT = "student@kse.org.ua"
OUTSIDER = "outsider@kse.org.ua"

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def uploads(tmp_path: Path) -> Path:
    for course, name in (("4510", "Microeconomics"), ("9999", "Secret course")):
        write(
            tmp_path / course / "course.json",
            json.dumps({"course": course, "name": name, "created_at": "2026-09-01"}),
        )
    write(
        tmp_path / "4510" / "plan.json",
        json.dumps(
            {
                "sessions": [
                    {
                        "id": "s1",
                        "label": "Lecture 1",
                        "number": 1,
                        "files": ["4510/reading/elasticity.md"],
                    },
                    {
                        "id": "s2",
                        "label": "Lecture 2",
                        "number": 2,
                        "files": ["4510/reading/answers.md"],
                    },
                ]
            }
        ),
    )
    write(
        tmp_path / "4510/reading/elasticity.md",
        "Price elasticity of demand measures how quantity responds to price.",
    )
    write(tmp_path / "4510/reading/answers.md", "Answer key for the midterm: 1b 2c 3a.")
    write(tmp_path / "4510/reading/extra.txt", "Extra reading on consumer surplus.")
    write(tmp_path / "4510/syllabus/syllabus.md", "Course syllabus: grading and topics.")
    write(tmp_path / "9999/reading/hidden.md", "Material of a course nobody opened.")
    return tmp_path


class Enrolments:
    """Fake Moodle: email -> enrolled course ids. `fail` simulates Moodle being down."""

    def __init__(self) -> None:
        self.by_email = {STUDENT: [4510, 9999], OUTSIDER: []}
        self.fail = False
        self.calls = 0

    async def __call__(self, email: str) -> list[int] | None:
        self.calls += 1
        if self.fail:
            raise RuntimeError("Moodle is unreachable")
        return self.by_email.get(email)


@pytest.fixture
def world(uploads: Path):
    settings = Settings(
        uploads_dir=uploads,
        mcp_public_url=BASE,
        auth_google_id="google-client",
        auth_google_secret="google-secret",
        platform_admins=[],
        open_course_access=False,
    )
    store = MemoryStore()
    enrolments = Enrolments()
    access = Access(settings, store, enrolments)
    tools = Tools(settings, store, access)
    ids = {email: store.add_user(email) for email in (TEACHER, STUDENT, OUTSIDER)}
    store.members[TEACHER] = {"4510": "lecturer"}
    viewers = {email: Viewer(user_id, email, "claude") for email, user_id in ids.items()}
    return settings, store, enrolments, tools, viewers


def open_course(store: MemoryStore, excluded: list[str] | None = None, paused=None) -> None:
    store.set_course_access("4510", True, paused, excluded or [], None)


async def test_closed_course_is_invisible_to_students(world):
    _, store, _, tools, v = world
    assert await tools.list_my_courses(v[STUDENT]) == []
    with pytest.raises(ToolError, match="Course not found"):
        await tools.get_course_outline(v[STUDENT], "4510")
    mine = await tools.list_my_courses(v[TEACHER])
    assert mine == [
        {"course": "4510", "title": "Microeconomics", "role": "teacher", "open_to_students": False}
    ]


async def test_open_course_shows_only_enrolled_and_open(world):
    _, store, _, tools, v = world
    open_course(store)
    courses = await tools.list_my_courses(v[STUDENT])
    # Enrolled in 9999 too, but nobody opened it.
    assert courses == [{"course": "4510", "title": "Microeconomics", "role": "student"}]
    assert await tools.list_my_courses(v[OUTSIDER]) == []
    with pytest.raises(ToolError):
        await tools.get_course_outline(v[STUDENT], "9999")
    with pytest.raises(ToolError):
        await tools.get_course_outline(v[OUTSIDER], "4510")


async def test_outline_lists_lectures_and_other_materials(world):
    _, store, _, tools, v = world
    open_course(store)
    outline = await tools.get_course_outline(v[STUDENT], "4510")
    assert [lecture["id"] for lecture in outline["lectures"]] == ["s1", "s2"]
    assert outline["lectures"][0]["items"] == [
        {"id": "4510/reading/elasticity.md", "title": "elasticity.md", "kind": "reading"}
    ]
    assert {i["id"] for i in outline["other_materials"]} == {
        "4510/syllabus/syllabus.md",
        "4510/reading/extra.txt",
    }


async def test_excluded_items_are_hidden_from_students_and_marked_for_teachers(world):
    _, store, _, tools, v = world
    open_course(store, excluded=["4510/reading/answers.md"])
    student = await tools.get_course_outline(v[STUDENT], "4510")
    assert student["lectures"][1]["items"] == []
    with pytest.raises(ToolError, match="Item not found"):
        await tools.read_material(v[STUDENT], "4510", "4510/reading/answers.md")
    hits = await tools.search_materials(v[STUDENT], "4510", "answer key midterm")
    assert hits == []
    teacher = await tools.get_course_outline(v[TEACHER], "4510")
    assert teacher["lectures"][1]["items"][0]["hidden_from_students"] is True


async def test_a_whole_lecture_can_be_excluded(world):
    _, store, _, tools, v = world
    open_course(store, excluded=["lecture:s2"])
    outline = await tools.get_course_outline(v[STUDENT], "4510")
    assert outline["lectures"][1]["items"] == []


async def test_paths_outside_the_outline_are_refused(world):
    _, store, _, tools, v = world
    open_course(store)
    for crafted in (
        "4510/../9999/reading/hidden.md",
        "9999/reading/hidden.md",
        "4510/plan.json",
        "../etc/passwd",
    ):
        with pytest.raises(ToolError, match="Item not found"):
            await tools.read_material(v[STUDENT], "4510", crafted)


async def test_paused_course_is_closed_to_students_until_the_pause_ends(world):
    _, store, _, tools, v = world
    open_course(store, paused=now() + timedelta(hours=2))
    assert await tools.list_my_courses(v[STUDENT]) == []
    teacher = await tools.list_my_courses(v[TEACHER])
    assert teacher[0]["open_to_students"] is False and "paused_until" in teacher[0]
    open_course(store, paused=now() - timedelta(minutes=1))
    assert len(await tools.list_my_courses(v[STUDENT])) == 1


async def test_read_and_search(world):
    _, store, _, tools, v = world
    open_course(store)
    text = await tools.read_material(v[STUDENT], "4510", "4510/reading/elasticity.md")
    assert "Price elasticity" in text["text"] and text["next_offset"] is None
    hits = await tools.search_materials(v[STUDENT], "4510", "elasticity of demand")
    assert hits[0]["id"] == "4510/reading/elasticity.md"
    assert "elasticity" in hits[0]["snippet"].lower()


async def test_enrolment_is_cached_and_stale_cache_covers_a_moodle_outage(world):
    _, store, enrolments, tools, v = world
    open_course(store)
    await tools.list_my_courses(v[STUDENT])
    await tools.list_my_courses(v[STUDENT])
    assert enrolments.calls == 1
    enrolments.fail = True
    # Older than 15 minutes: asks again, Moodle fails, the day-old cache is used.
    store.save_enrolment(v[STUDENT].user_id, ["4510"], at=now() - timedelta(hours=2))
    assert len(await tools.list_my_courses(v[STUDENT])) == 1
    # Older than a day: nothing.
    store.save_enrolment(v[STUDENT].user_id, ["4510"], at=now() - timedelta(days=2))
    assert await tools.list_my_courses(v[STUDENT]) == []


async def test_calls_are_rate_limited_and_logged_without_content(world):
    settings, store, _, tools, v = world
    open_course(store)
    settings.mcp_calls_per_minute = 3
    for _ in range(3):
        await tools.search_materials(v[STUDENT], "4510", "elasticity")
    with pytest.raises(ToolError, match="Too many requests"):
        await tools.search_materials(v[STUDENT], "4510", "elasticity")
    assert [c["ok"] for c in store.calls] == [True, True, True, False]
    assert store.calls[0] == {
        "user_id": v[STUDENT].user_id,
        "course": "4510",
        "tool": "search_materials",
        "item": "elasticity",
        "role": "student",
        "ok": True,
    }


async def test_lecture_notes_are_served_with_their_page_link(world, monkeypatch):
    _, store, _, tools, v = world
    open_course(store)
    store.notes["4510"] = {"s1": {"id": "run-1", "s3_prefix": "courses/x/lecture-notes/s1/run-1/"}}
    from app.mcp_server import content

    monkeypatch.setattr(content, "_notes_body", lambda prefix: "# Elasticity\n\nNotes body.")
    notes = await tools.get_lecture_notes(v[STUDENT], "4510", "s1")
    assert notes["text"].startswith("# Elasticity")
    assert notes["web_page"].endswith("/lecture-notes/runs/run-1/site/index.html")


# Sign-in.


def test_redirect_uris_are_allowlisted():
    settings = Settings()
    assert allowed_redirect(settings, CLAUDE)
    assert allowed_redirect(settings, "http://localhost:6274/oauth/callback")
    assert allowed_redirect(settings, "http://127.0.0.1:33418/callback")
    assert not allowed_redirect(settings, "https://evil.example/callback")
    assert not allowed_redirect(settings, "https://localhost.evil.example/callback")
    settings.mcp_allow_loopback_redirects = False
    assert not allowed_redirect(settings, "http://localhost:6274/oauth/callback")


def claims(**overrides):
    base = {
        "iss": "https://accounts.google.com",
        "aud": "google-client",
        "exp": time.time() + 600,
        "nonce": "n1",
        "email": STUDENT,
        "email_verified": True,
        "hd": "kse.org.ua",
        "sub": "google-student",
    }
    return {**base, **overrides}


@pytest.mark.parametrize(
    "bad",
    [
        {"hd": "gmail.com"},
        {"hd": None, "email": "someone@gmail.com"},
        {"email": "student@other.org"},
        {"email_verified": False},
        {"nonce": "other"},
        {"aud": "another-client"},
        {"exp": time.time() - 3600},
    ],
)
def test_only_verified_kse_accounts_may_sign_in(bad):
    settings = Settings(auth_google_id="google-client")
    assert check_identity(settings, claims(), "n1")["email"] == STUDENT
    with pytest.raises(SignInRefused):
        check_identity(settings, claims(**bad), "n1")


def fake_id_token(body: dict) -> str:
    def part(value: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'RS256'})}.{part(body)}.sig"


@pytest.fixture
def http_world(world):
    settings, store, enrolments, _, _ = world
    nonces: dict[str, str] = {}

    def google(request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode())
        assert form["client_secret"] == ["google-secret"]
        return httpx.Response(200, json={"id_token": fake_id_token(claims(nonce=nonces["nonce"]))})

    http = httpx.AsyncClient(transport=httpx.MockTransport(google))
    server, _, _ = build(settings, store, enrolments, http)
    app = server.streamable_http_app(
        stateless_http=True, json_response=True, transport_security=transport_security(settings)
    )
    with TestClient(app, base_url=BASE) as client:
        yield client, store, nonces


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge.rstrip(b"=").decode()


def sign_in(client: TestClient, store: MemoryStore, nonces: dict[str, str]) -> dict:
    meta = client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert meta["resource"] == f"{BASE}/mcp"
    registered = client.post(
        "/register",
        json={
            "redirect_uris": [CLAUDE],
            "client_name": "Claude",
            "token_endpoint_auth_method": "none",
        },
    )
    assert registered.status_code == 201, registered.text
    client_id = registered.json()["client_id"]
    verifier, challenge = pkce()
    start = client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": CLAUDE,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "st",
            "resource": f"{BASE}/mcp",
            "scope": "courses",
        },
        follow_redirects=False,
    )
    assert start.status_code == 302, start.text
    to_google = client.get(start.headers["location"], follow_redirects=False)
    google = urlsplit(to_google.headers["location"])
    query = parse_qs(google.query)
    assert google.netloc == "accounts.google.com" and query["hd"] == ["kse.org.ua"]
    nonces["nonce"] = query["nonce"][0]
    state = query["state"][0]
    consent = client.get("/oauth/google/callback", params={"state": state, "code": "g-code"})
    assert consent.status_code == 200 and "Allow" in consent.text and STUDENT in consent.text
    back = client.post(
        "/oauth/consent", data={"p": state, "action": "allow"}, follow_redirects=False
    )
    target = urlsplit(back.headers["location"])
    assert f"{target.scheme}://{target.netloc}{target.path}" == CLAUDE
    code = parse_qs(target.query)["code"][0]
    assert parse_qs(target.query)["state"] == ["st"]
    tokens = client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": CLAUDE,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert tokens.status_code == 200, tokens.text
    # A code works once.
    again = client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": CLAUDE,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert again.status_code == 400
    return {**tokens.json(), "client_id": client_id}


def rpc(client: TestClient, token: str, method: str, params: dict | None = None):
    return client.post(
        "/mcp",
        headers={
            "authorization": f"Bearer {token}",
            "accept": "application/json, text/event-stream",
            "mcp-protocol-version": "2025-11-25",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
    )


def test_registration_refuses_unknown_redirect_uris(http_world):
    client, _, _ = http_world
    reply = client.post("/register", json={"redirect_uris": ["https://evil.example/cb"]})
    assert reply.status_code == 400
    assert reply.json()["error"] == "invalid_redirect_uri"


def test_mcp_needs_a_token(http_world):
    client, _, _ = http_world
    reply = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert reply.status_code == 401
    assert "resource_metadata" in reply.headers["www-authenticate"]


def test_consent_needs_the_browser_that_started_the_sign_in(http_world):
    client, store, nonces = http_world
    client.cookies.clear()
    reply = client.post("/oauth/consent", data={"p": "made-up", "action": "allow"})
    assert reply.status_code == 400 and "another browser" in reply.text


def test_sign_in_then_call_tools(http_world):
    client, store, nonces = http_world
    store.set_course_access("4510", True, None, [], None)
    tokens = sign_in(client, store, nonces)
    student_id = next(uid for uid, u in store.users.items() if u["email"] == STUDENT)
    assert isinstance(student_id, UUID)

    listed = rpc(client, tokens["access_token"], "tools/list")
    assert listed.status_code == 200, listed.text
    names = {tool["name"] for tool in listed.json()["result"]["tools"]}
    assert names == {
        "list_my_courses",
        "get_course_outline",
        "search_materials",
        "read_material",
        "get_lecture_notes",
    }

    called = rpc(
        client, tokens["access_token"], "tools/call", {"name": "list_my_courses", "arguments": {}}
    )
    result = called.json()["result"]
    assert not result.get("isError"), result
    assert "Microeconomics" in result["content"][0]["text"]

    # Refresh rotates: the old refresh token stops working.
    refreshed = client.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": tokens["client_id"],
        },
    )
    assert refreshed.status_code == 200, refreshed.text
    reused = client.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": tokens["client_id"],
        },
    )
    assert reused.status_code == 400

    # Revoking ends the whole grant.
    new = refreshed.json()
    client.post("/revoke", data={"token": new["refresh_token"], "client_id": tokens["client_id"]})
    assert rpc(client, new["access_token"], "tools/list").status_code == 401
