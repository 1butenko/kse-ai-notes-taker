"""NotebookLM import (app/notebooklm.py, app/routers/notebooklm.py), without Google or Aurora."""

import base64
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app import notebooklm
from app.config import Settings, get_settings
from app.main import app
from app.routers import notebooklm as router

ENABLED = {
    "notebooklm_enabled": True,
    "google_notebook_client_id": "client",
    "google_notebook_client_secret": "secret",
    "api_auth_secret": "test-secret",
}


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    value = Settings(uploads_dir=tmp_path, **ENABLED)
    app.dependency_overrides[get_settings] = lambda: value
    monkeypatch.setattr(notebooklm, "get_settings", lambda: value)
    yield value
    app.dependency_overrides.pop(get_settings, None)


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_everything_is_off_without_the_flag(tmp_path: Path, client: TestClient) -> None:
    off = Settings(uploads_dir=tmp_path, notebooklm_enabled=False)
    app.dependency_overrides[get_settings] = lambda: off
    assert client.get("/notebooklm/status").json() == {
        "enabled": False,
        "connected": False,
        "email": None,
    }
    reply = client.post("/notebooklm/authorize", json={"redirect_uri": "x"})
    assert reply.status_code == 404
    assert client.post("/notebooklm/1/import").status_code == 404
    app.dependency_overrides.pop(get_settings, None)


def test_only_the_web_callback_may_receive_the_code(settings: Settings) -> None:
    assert notebooklm.allowed_redirect("http://localhost:3000/notebooklm/callback")
    assert not notebooklm.allowed_redirect("https://evil.example/notebooklm/callback")
    assert not notebooklm.allowed_redirect("http://localhost:3000/hub/callback")


def test_authorize_refuses_a_foreign_redirect(settings: Settings, client: TestClient) -> None:
    reply = client.post(
        "/notebooklm/authorize", json={"redirect_uri": "https://evil.example/notebooklm/callback"}
    )
    assert reply.status_code == 400


def test_id_token_names_the_account_and_its_workspace() -> None:
    claims = {"email": "a@kse.org.ua", "hd": "kse.org.ua"}
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    assert notebooklm.id_claims(f"header.{payload}.signature") == claims
    assert notebooklm.id_claims("not a token") == {}


def test_course_files_are_the_syllabus_and_readings(tmp_path: Path) -> None:
    (tmp_path / "syllabus").mkdir()
    (tmp_path / "reading").mkdir()
    (tmp_path / "lecture").mkdir()
    (tmp_path / "syllabus" / "syllabus.pdf").write_bytes(b"%PDF")
    (tmp_path / "syllabus" / "syllabus.pdf.transcript.json").write_text("{}")
    (tmp_path / "reading" / "book.epub").write_bytes(b"x")
    (tmp_path / "reading" / "page.html").write_text("<p>")
    (tmp_path / "lecture" / "slides.pdf").write_bytes(b"%PDF")
    files = notebooklm.course_files(tmp_path)
    assert [f.name for f in files] == ["syllabus.pdf", "book.epub", "page.html"]
    assert [notebooklm.skip_reason(f) for f in files][:2] == [None, None]
    assert "doesn't take .html" in (notebooklm.skip_reason(files[2]) or "")


def test_upload_sends_metadata_and_bytes_as_multipart(settings: Settings) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, json={"source": {"name": "notebooks/n1/sources/s1", "state": "PROCESSING"}}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        name = notebooklm.upload_source(
            http, "token", "notebooks/n1", "Reading 1.pdf", b"%PDF-1.7 body", "application/pdf"
        )

    assert name == "notebooks/n1/sources/s1"
    request = seen[0]
    assert request.url.path == "/upload/v1/notebooks/n1/sources:upload"
    assert request.url.params["uploadType"] == "multipart"
    assert request.headers["authorization"] == "Bearer token"
    assert "x-goog-user-project" not in request.headers
    boundary = request.headers["content-type"].split("boundary=")[1]
    body = request.content
    assert body.startswith(f"--{boundary}\r\n".encode())
    assert b'{"source": {"displayName": "Reading 1.pdf"}}' in body
    assert b"Content-Type: application/pdf\r\n\r\n%PDF-1.7 body" in body
    assert body.endswith(f"--{boundary}--\r\n".encode())


def test_google_errors_become_messages_to_act_on() -> None:
    workspace = httpx.Response(
        403, json={"error": {"message": "WORKSPACE_ACCOUNT_NOT_SUPPORTED", "status": "X"}}
    )
    assert isinstance(notebooklm.api_error(workspace), notebooklm.NotebookNotConnected)
    missing = httpx.Response(404, json={"error": {"message": "Account not found for user."}})
    assert str(notebooklm.api_error(missing)).startswith("Open notebook.google.com once")


def import_row(**fields: Any) -> dict[str, Any]:
    return {
        "id": uuid4(),
        "status": "running",
        "total": 0,
        "added": 0,
        "unchanged": 0,
        "skipped": [],
        "error": None,
        "started_at": datetime.now(UTC),
        "finished_at": None,
        **fields,
    }


@pytest.fixture
def course(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    row = {"id": uuid4(), "title": "Microeconomics"}
    monkeypatch.setattr(router, "course_row", lambda settings, course: row)
    monkeypatch.setattr(router.team, "record", lambda *args, **kwargs: None)
    return row


def test_import_needs_a_connected_account(
    course: dict, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(notebooklm, "connection", lambda user_id: None)
    assert client.post("/notebooklm/1/import").status_code == 409


def test_import_starts_in_the_background(
    course: dict, settings: Settings, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = import_row()
    runs: list[tuple] = []
    monkeypatch.setattr(notebooklm, "connection", lambda user_id: "me@gmail.com")
    monkeypatch.setattr(notebooklm, "start_import", lambda course_id, key, user_id: started)
    monkeypatch.setattr(notebooklm, "run_import", lambda *args: runs.append(args))

    reply = client.post("/notebooklm/1/import")

    assert reply.status_code == 202 and reply.json()["status"] == "running"
    assert runs == [(started["id"], "1", settings.uploads_dir / "1", "Microeconomics")]


def test_one_import_at_a_time(
    course: dict, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(notebooklm, "connection", lambda user_id: "me@gmail.com")
    monkeypatch.setattr(notebooklm, "start_import", lambda course_id, key, user_id: None)
    assert client.post("/notebooklm/1/import").status_code == 409


def test_the_summary_names_what_was_left_out() -> None:
    skipped = [{"path": f"reading/{n}.html", "reason": "type"} for n in "abcd"]
    assert notebooklm.summary(1, 0, []) == "1 file added"
    assert notebooklm.summary(2, 3, skipped) == (
        "2 files added, 3 already there, not imported: a.html, b.html, c.html and 1 more"
    )


def test_lecture_notes_go_as_markdown(monkeypatch: pytest.MonkeyPatch) -> None:
    class Body:
        def read(self) -> bytes:
            return b"# Supply and demand"

    keys: list[str] = []
    monkeypatch.setattr(
        notebooklm.storage, "get_object", lambda key: keys.append(key) or {"Body": Body()}
    )
    item = notebooklm.notes_item(
        {"session_id": "s3", "session_label": "Lecture 3", "s3_prefix": "courses/c/notes/s3/r/"}
    )
    assert (item.path, item.name, item.mime_type) == (
        "notes/s3",
        "Lecture notes - Lecture 3.md",
        "text/markdown",
    )
    assert item.read() == b"# Supply and demand"
    assert keys == ["courses/c/notes/s3/r/index.qmd"]


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> None:
    from contextlib import nullcontext

    monkeypatch.setattr(notebooklm.db, "transaction", lambda: nullcontext(None))


def test_autosync_runs_only_when_something_is_new(
    fake_db: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "reading").mkdir()
    book = tmp_path / "reading" / "book.pdf"
    book.write_bytes(b"%PDF")
    (tmp_path / "reading" / "page.html").write_text("<p>")  # never sendable: never a reason
    version = notebooklm.file_item(book).version
    notes = {"session_id": "s1", "session_label": "L1", "s3_prefix": "p/run-1/"}
    monkeypatch.setattr(notebooklm, "published_notes", lambda conn, course_id: [notes])
    present = {"reading/book.pdf": {"version": version}, "notes/s1": {"version": "p/run-1/"}}
    monkeypatch.setattr(notebooklm, "_sources", lambda conn, notebook: present)
    assert not notebooklm.needs_sync(uuid4(), "notebooks/n", tmp_path)

    # Regenerated notes are a new run: a new version.
    notes["s3_prefix"] = "p/run-2/"
    assert notebooklm.needs_sync(uuid4(), "notebooks/n", tmp_path)
    notes["s3_prefix"] = "p/run-1/"

    (tmp_path / "reading" / "new.pdf").write_bytes(b"%PDF new")
    assert notebooklm.needs_sync(uuid4(), "notebooks/n", tmp_path)


def test_autosync_starts_an_auto_import_where_due(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    course_id, user_id = uuid4(), uuid4()
    rows = [
        {
            "course_id": course_id,
            "user_id": user_id,
            "notebook": "notebooks/n",
            "course_key": "7",
            "title": "Macro",
        },
        {
            "course_id": uuid4(),
            "user_id": user_id,
            "notebook": "notebooks/m",
            "course_key": "8",
            "title": "Micro",
        },
    ]
    monkeypatch.setattr(notebooklm, "sync_candidates", lambda: rows)
    monkeypatch.setattr(
        notebooklm, "needs_sync", lambda cid, notebook, course_dir: cid == course_id
    )
    calls: list[tuple] = []

    def start(cid, key, uid, trigger="manual"):
        calls.append((cid, key, uid, trigger))
        return {"id": "import-1"}

    monkeypatch.setattr(notebooklm, "start_import", start)
    assert notebooklm.start_syncs(tmp_path) == [("import-1", "7", tmp_path / "7", "Macro")]
    assert calls == [(course_id, "7", user_id, "auto")]
