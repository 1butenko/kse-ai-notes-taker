"""NotebookLM: import a course's syllabus and readings into a notebook in the teacher's own
Google account, with Google's Notebook API (https://developers.google.com/notebook/docs).

Behind `NOTEBOOKLM_ENABLED` (`Settings.notebooklm_ready`). The API is a Public Preview for
personal Google accounts only: Workspace accounts such as @kse.org.ua get 403
WORKSPACE_ACCOUNT_NOT_SUPPORTED, so teachers connect a personal Google account here, separately
from signing in to the app. The web sends them to `authorize_url` (Google's OAuth, authorization
code with PKCE and offline access); Google returns them to the web's `/notebooklm/callback`,
which posts the code here (`finish_authorization`). Tokens are kept in `notebook_tokens`,
encrypted with a key derived from `API_AUTH_SECRET`.

An import (`run_import`) creates the course's notebook on first use and uploads each file the
API takes; later imports reuse the notebook and add only new or changed files. NotebookLM
processes sources on its side after the upload. The API has no link to a notebook in the UI.
"""

import base64
import hashlib
import json
import mimetypes
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx
from cryptography.fernet import Fernet, InvalidToken
from psycopg.types.json import Jsonb

from app import db, storage
from app.config import get_settings
from app.schedule import notify

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPES = "openid email https://www.googleapis.com/auth/notebook"
CALLBACK_PATH = "/notebooklm/callback"
STATE_TTL = timedelta(minutes=15)
TIMEOUT = httpx.Timeout(120, connect=10)
# An import that outlives this was cut off (the API restarted); a new one may start.
STALE_IMPORT = timedelta(hours=2)

# What sources:upload takes (https://developers.google.com/notebook/docs/sources), by extension.
MIME_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".epub": "application/epub+zip",
    ".rtf": "application/rtf",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".md": "text/markdown",
}
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
# 20 uploads a minute per user.
UPLOAD_INTERVAL_SECONDS = 3.1
CATEGORIES = ("syllabus", "reading")


class NotebookError(Exception):
    """Google refused or could not be reached; the message is safe to show the teacher."""


class NotebookNotConnected(NotebookError):
    pass


# --- Tokens -------------------------------------------------------------------------------------


def _fernet() -> Fernet:
    secret = get_settings().api_auth_secret
    if not secret:
        raise NotebookError("API_AUTH_SECRET is not set")
    key = hashlib.sha256(b"notebooklm-tokens:" + secret.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _seal(text: str | None) -> str | None:
    return None if text is None else _fernet().encrypt(text.encode()).decode()


def _open(text: str | None) -> str | None:
    if text is None:
        return None
    try:
        return _fernet().decrypt(text.encode()).decode()
    except InvalidToken as error:
        raise NotebookNotConnected("Connect your Google account again") from error


def allowed_redirect(redirect_uri: str) -> bool:
    """Only the web app's own callback, on an origin the API already trusts."""
    settings = get_settings()
    if not redirect_uri.endswith(CALLBACK_PATH):
        return False
    origin = redirect_uri[: -len(CALLBACK_PATH)]
    if origin in settings.cors_origins:
        return True
    return bool(settings.cors_origin_regex and re.fullmatch(settings.cors_origin_regex, origin))


def authorize_url(user_id: UUID, redirect_uri: str) -> str:
    settings = get_settings()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    state = secrets.token_urlsafe(24)
    with db.transaction() as conn:
        conn.execute(
            "DELETE FROM notebook_oauth_states WHERE created_at < now() - %s", (STATE_TTL,)
        )
        conn.execute(
            "INSERT INTO notebook_oauth_states (state, user_id, verifier, redirect_uri)"
            " VALUES (%s, %s, %s, %s)",
            (state, user_id, verifier, redirect_uri),
        )
    query = urlencode(
        {
            "response_type": "code",
            "client_id": settings.google_notebook_client_id,
            "redirect_uri": redirect_uri,
            "scope": SCOPES,
            "state": state,
            "code_challenge": challenge.rstrip(b"=").decode(),
            "code_challenge_method": "S256",
            # A refresh token, so an import can run after the access token expires.
            "access_type": "offline",
            "prompt": "consent select_account",
        }
    )
    return f"{AUTHORIZE_URL}?{query}"


def id_claims(id_token: str | None) -> dict[str, Any]:
    """The ID token's claims. Not verified: it came straight from Google's token endpoint over
    TLS, and only names the account."""
    if not id_token or id_token.count(".") != 2:
        return {}
    payload = id_token.split(".")[1]
    try:
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:
        return {}


def _store(
    conn: Any, user_id: UUID, email: str, tokens: dict[str, Any], keep_refresh: str | None
) -> str:
    access = tokens["access_token"]
    expires = tokens.get("expires_in")
    conn.execute(
        "INSERT INTO notebook_tokens (user_id, email, access_token, refresh_token, expires_at)"
        " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (user_id) DO UPDATE"
        " SET email = EXCLUDED.email, access_token = EXCLUDED.access_token,"
        " refresh_token = EXCLUDED.refresh_token, expires_at = EXCLUDED.expires_at",
        (
            user_id,
            email,
            _seal(access),
            _seal(tokens.get("refresh_token") or keep_refresh),
            datetime.now(UTC) + timedelta(seconds=int(expires)) if expires else None,
        ),
    )
    return access


def finish_authorization(user_id: UUID, code: str, state: str, course_key: str = "") -> str:
    """Trade the code for tokens and keep them; returns the connected account's email. The
    notification links to `course_key`, the course the teacher connected from."""
    settings = get_settings()
    with httpx.Client(timeout=TIMEOUT) as http, db.transaction() as conn:
        row = conn.execute(
            "DELETE FROM notebook_oauth_states WHERE state = %s AND user_id = %s"
            " AND created_at > now() - %s RETURNING verifier, redirect_uri",
            (state, user_id, STATE_TTL),
        ).fetchone()
        if row is None:
            raise NotebookError("This Google sign-in expired; try again")
        reply = http.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": row["redirect_uri"],
                "client_id": settings.google_notebook_client_id,
                "client_secret": settings.google_notebook_client_secret,
                "code_verifier": row["verifier"],
            },
        )
        if reply.is_error:
            raise NotebookError("Google did not accept the sign-in; try again")
        tokens = reply.json()
        if "https://www.googleapis.com/auth/notebook" not in tokens.get("scope", "").split():
            raise NotebookError("Allow access to your notebooks to import materials")
        claims = id_claims(tokens.get("id_token"))
        if claims.get("hd") and not settings.notebooklm_workspace_accounts:
            raise NotebookError(
                f"NotebookLM's API doesn't support Google Workspace accounts like "
                f"@{claims['hd']} yet. Connect a personal Google account."
            )
        email = str(claims.get("email") or "")
        _store(conn, user_id, email, tokens, None)
        notify(
            conn,
            user_id,
            course_key,
            "notebook_connected",
            "NotebookLM connected",
            f"Imports go to {email}" if email else "",
        )
        return email


def connection(user_id: UUID) -> str | None:
    """The connected Google account's email ('' if unknown), or None."""
    with db.transaction() as conn:
        row = conn.execute(
            "SELECT email FROM notebook_tokens WHERE user_id = %s", (user_id,)
        ).fetchone()
    return None if row is None else row["email"]


def disconnect(user_id: UUID) -> None:
    with db.transaction() as conn:
        conn.execute("DELETE FROM notebook_tokens WHERE user_id = %s", (user_id,))


def access_token(user_id: UUID, http: httpx.Client) -> str:
    """A live access token, refreshed when it is about to expire."""
    settings = get_settings()
    with db.transaction() as conn:
        row = conn.execute(
            "SELECT email, access_token, refresh_token, expires_at FROM notebook_tokens"
            " WHERE user_id = %s",
            (user_id,),
        ).fetchone()
        if row is None:
            raise NotebookNotConnected("Connect a Google account to import into NotebookLM")
        expires = row["expires_at"]
        if expires is None or expires > datetime.now(UTC) + timedelta(minutes=5):
            return _open(row["access_token"]) or ""
        refresh = _open(row["refresh_token"])
        if not refresh:
            raise NotebookNotConnected("Your Google sign-in expired; connect again")
        reply = http.post(
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh,
                "client_id": settings.google_notebook_client_id,
                "client_secret": settings.google_notebook_client_secret,
            },
        )
        if reply.is_error:
            conn.execute("DELETE FROM notebook_tokens WHERE user_id = %s", (user_id,))
            raise NotebookNotConnected("Your Google sign-in expired; connect again")
        return _store(conn, user_id, row["email"], reply.json(), refresh)


# --- Notebook API -------------------------------------------------------------------------------


def _headers(token: str) -> dict[str, str]:
    project = get_settings().google_notebook_project
    return {"Authorization": f"Bearer {token}"} | (
        {"x-goog-user-project": project} if project else {}
    )


def api_error(reply: httpx.Response) -> NotebookError:
    """Google's error as a message the teacher can act on."""
    try:
        message = str(reply.json().get("error", {}).get("message", ""))
    except ValueError:
        message = ""
    text = f"{message} {reply.text}"
    if "WORKSPACE_ACCOUNT_NOT_SUPPORTED" in text:
        return NotebookNotConnected(
            "NotebookLM's API doesn't support Google Workspace accounts yet. "
            "Connect a personal Google account."
        )
    if reply.status_code == 404 and "Account not found" in text:
        return NotebookError(
            "Open notebook.google.com once with your Google account, then import again."
        )
    if reply.status_code == 401:
        return NotebookNotConnected("Your Google sign-in expired; connect again")
    if reply.status_code == 429:
        return NotebookError("NotebookLM is busy; try again in a minute")
    return NotebookError(message or f"NotebookLM answered {reply.status_code}")


def _send(send: Callable[[], httpx.Response], attempts: int = 4) -> httpx.Response:
    """Send, waiting out rate limits (429) and brief outages (503)."""
    for attempt in range(attempts):
        reply = send()
        if reply.status_code not in (429, 503) or attempt == attempts - 1:
            return reply
        time.sleep(min(float(reply.headers.get("retry-after", 0) or 0) or 15 * (attempt + 1), 60))
    return reply


def create_notebook(http: httpx.Client, token: str, title: str) -> str:
    base = get_settings().notebook_api_url.rstrip("/")
    reply = _send(
        lambda: http.post(
            f"{base}/v1/notebooks", headers=_headers(token), json={"display_name": title[:500]}
        )
    )
    if reply.is_error:
        raise api_error(reply)
    return reply.json()["name"]


def notebook_exists(http: httpx.Client, token: str, notebook: str) -> bool:
    base = get_settings().notebook_api_url.rstrip("/")
    reply = _send(lambda: http.get(f"{base}/v1/{notebook}", headers=_headers(token)))
    if reply.status_code in (403, 404) and "Account not found" not in reply.text:
        return False
    if reply.is_error:
        raise api_error(reply)
    return True


def upload_source(
    http: httpx.Client, token: str, notebook: str, name: str, content: bytes, mime_type: str
) -> str:
    """Upload one file as a source (multipart upload); returns the source's name."""
    base = get_settings().notebook_api_url.rstrip("/")
    boundary = f"notebook_upload_{secrets.token_hex(12)}"
    metadata = json.dumps({"source": {"displayName": name[:500]}}).encode()
    body = b"".join(
        [
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode(),
            metadata,
            f"\r\n--{boundary}\r\nContent-Type: {mime_type}\r\n\r\n".encode(),
            content,
            f"\r\n--{boundary}--\r\n".encode(),
        ]
    )
    reply = _send(
        lambda: http.post(
            f"{base}/upload/v1/{notebook}/sources:upload",
            params={"uploadType": "multipart"},
            headers={
                **_headers(token),
                "Content-Type": f"multipart/related; boundary={boundary}",
            },
            content=body,
        )
    )
    if reply.is_error:
        raise api_error(reply)
    return reply.json()["source"]["name"]


# --- Imports ------------------------------------------------------------------------------------


def course_files(course_dir: Path) -> list[Path]:
    """The course's syllabus and reading files, in a stable order."""
    files: list[Path] = []
    for category in CATEGORIES:
        directory = course_dir / category
        if directory.is_dir():
            files.extend(
                f
                for f in sorted(directory.iterdir())
                if f.is_file() and not f.name.endswith(".json") and not f.name.startswith(".")
            )
    return files


def mime_type(file: Path) -> str | None:
    """The type sources:upload takes for this file, or None."""
    known = MIME_TYPES.get(file.suffix.lower())
    if known:
        return known
    guessed, _ = mimetypes.guess_type(file.name)
    return guessed if guessed and guessed.startswith(("image/", "audio/")) else None


def skip_reason(file: Path) -> str | None:
    if mime_type(file) is None:
        return f"NotebookLM doesn't take {file.suffix or 'this'} files"
    if file.stat().st_size > MAX_UPLOAD_BYTES:
        return "Larger than NotebookLM's 200 MB limit"
    return None


@dataclass
class Item:
    """One source to send: a course file, or a lecture's published notes."""

    # Its key in notebook_sources and the import's `skipped`: `<category>/<file>` or
    # `notes/<session>`.
    path: str
    name: str
    mime_type: str | None
    read: Callable[[], bytes]
    # Changes whenever the content may have: a file's size and mtime, the notes' run. Autosync
    # compares it without reading the content.
    version: str
    skip: str | None = None

    @property
    def sendable(self) -> bool:
        return not self.skip and self.mime_type is not None


def file_item(file: Path) -> Item:
    stat = file.stat()
    return Item(
        path=f"{file.parent.name}/{file.name}",
        name=file.name,
        mime_type=mime_type(file),
        read=file.read_bytes,
        version=f"{stat.st_size}:{stat.st_mtime_ns}",
        skip=skip_reason(file),
    )


def published_notes(conn: Any, course_id: UUID) -> list[dict[str, Any]]:
    """Each lecture's newest published notes."""
    return conn.execute(
        "SELECT DISTINCT ON (session_id) session_id, session_label, s3_prefix"
        " FROM lecture_note_runs WHERE course_id = %s AND status = 'succeeded'"
        " AND s3_prefix IS NOT NULL ORDER BY session_id, started_at DESC",
        (course_id,),
    ).fetchall()


def notes_item(run: dict[str, Any]) -> Item:
    """A lecture's notes as Markdown: the published page's Quarto source."""
    label = run["session_label"] or run["session_id"]
    return Item(
        path=f"notes/{run['session_id']}",
        name=f"Lecture notes - {label}.md",
        mime_type="text/markdown",
        read=lambda: storage.get_object(run["s3_prefix"] + "index.qmd")["Body"].read(),
        version=run["s3_prefix"],
    )


def course_items(conn: Any, course_id: UUID, course_dir: Path) -> list[Item]:
    """What an import sends: the syllabus and readings, then each lecture's notes."""
    files = [file_item(f) for f in course_files(course_dir)]
    return files + [notes_item(n) for n in published_notes(conn, course_id)]


def _sources(conn: Any, notebook: str) -> dict[str, dict[str, Any]]:
    """What the notebook already has (or refused), by path."""
    rows = conn.execute(
        "SELECT path, sha256, version, source FROM notebook_sources WHERE notebook = %s",
        (notebook,),
    ).fetchall()
    return {r["path"]: r for r in rows}


def start_import(
    course_id: UUID, course_key: str, user_id: UUID, trigger: str = "manual"
) -> dict[str, Any] | None:
    """A new import row, or None while one is still running for this course and teacher.
    `trigger` is `manual` or `auto` (autosync, which tells the teacher only what it added)."""
    with db.transaction() as conn:
        conn.execute(
            "UPDATE notebook_imports SET status = 'failed', error = 'The import was interrupted',"
            " finished_at = now() WHERE status = 'running' AND started_at < now() - %s",
            (STALE_IMPORT,),
        )
        running = conn.execute(
            "SELECT 1 FROM notebook_imports WHERE course_id = %s AND user_id = %s"
            " AND status = 'running'",
            (course_id, user_id),
        ).fetchone()
        if running:
            return None
        started = conn.execute(
            "INSERT INTO notebook_imports (course_id, user_id, trigger) VALUES (%s, %s, %s)"
            " RETURNING *",
            (course_id, user_id, trigger),
        ).fetchone()
        if trigger == "manual":
            notify(
                conn, user_id, course_key, "notebook_import_started", "NotebookLM import started"
            )
        return started


# --- Autosync -----------------------------------------------------------------------------------


def sync_candidates() -> list[dict[str, Any]]:
    """Each course and teacher whose latest import made a notebook and succeeded, while they are
    connected. A failed import pauses autosync until the teacher imports again."""
    with db.transaction() as conn:
        rows = conn.execute(
            "SELECT DISTINCT ON (i.course_id, i.user_id) i.course_id, i.user_id, i.notebook,"
            " i.status, c.course_key, c.title FROM notebook_imports i"
            " JOIN courses c ON c.id = i.course_id"
            " JOIN notebook_tokens t ON t.user_id = i.user_id"
            " ORDER BY i.course_id, i.user_id, i.started_at DESC"
        ).fetchall()
    return [r for r in rows if r["status"] == "succeeded" and r["notebook"]]


def needs_sync(course_id: UUID, notebook: str, course_dir: Path) -> bool:
    """Whether the course has a file or notes the notebook lacks, by version alone."""
    with db.transaction() as conn:
        items = course_items(conn, course_id, course_dir)
        present = _sources(conn, notebook)
    return any(
        item.sendable and present.get(item.path, {}).get("version") != item.version
        for item in items
    )


def start_syncs(uploads_dir: Path) -> list[tuple[UUID, str, Path, str]]:
    """Start an autosync import where one is due; returns what `run_imports` should run."""
    started: list[tuple[UUID, str, Path, str]] = []
    for row in sync_candidates():
        course_dir = uploads_dir / row["course_key"]
        try:
            due = needs_sync(row["course_id"], row["notebook"], course_dir)
        except Exception as error:  # noqa: BLE001 - one course must not stop the others
            print(f"NotebookLM autosync check failed for {row['course_key']}: {error!r}")
            continue
        if not due:
            continue
        new = start_import(row["course_id"], row["course_key"], row["user_id"], "auto")
        if new is not None:
            started.append((new["id"], row["course_key"], course_dir, row["title"]))
    return started


def run_imports(imports: list[tuple[UUID, str, Path, str]]) -> None:
    """Run autosync imports one after another (a background task)."""
    for import_id, course_key, course_dir, title in imports:
        run_import(import_id, course_key, course_dir, title)


def interrupt_running() -> None:
    """At startup: imports still running were cut off with the previous process."""
    with db.transaction() as conn:
        conn.execute(
            "UPDATE notebook_imports SET status = 'failed', error = 'The import was interrupted;"
            " import again', finished_at = now() WHERE status = 'running'"
        )


def latest_import(course_id: UUID, user_id: UUID) -> dict[str, Any] | None:
    with db.transaction() as conn:
        return conn.execute(
            "SELECT * FROM notebook_imports WHERE course_id = %s AND user_id = %s"
            " ORDER BY started_at DESC LIMIT 1",
            (course_id, user_id),
        ).fetchone()


def _previous_notebook(conn: Any, course_id: UUID, user_id: UUID) -> str | None:
    row = conn.execute(
        "SELECT notebook FROM notebook_imports WHERE course_id = %s AND user_id = %s"
        " AND notebook IS NOT NULL ORDER BY started_at DESC LIMIT 1",
        (course_id, user_id),
    ).fetchone()
    return row["notebook"] if row else None


def _update(import_id: UUID, **fields: Any) -> None:
    columns = ", ".join(f"{name} = %s" for name in fields)
    values = [Jsonb(v) if isinstance(v, list) else v for v in fields.values()]
    with db.transaction() as conn:
        conn.execute(
            f"UPDATE notebook_imports SET {columns} WHERE id = %s",  # noqa: S608 - names are ours
            (*values, import_id),
        )


def summary(added: int, unchanged: int, skipped: list[dict[str, str]]) -> str:
    """What an import did, for its notification."""
    parts = [f"{added} {'file' if added == 1 else 'files'} added"]
    if unchanged:
        parts.append(f"{unchanged} already there")
    if skipped:
        names = ", ".join(item["path"].rsplit("/", 1)[-1] for item in skipped[:3])
        more = f" and {len(skipped) - 3} more" if len(skipped) > 3 else ""
        parts.append(f"not imported: {names}{more}")
    return ", ".join(parts)


def _finish(import_id: UUID, course_key: str, error: str | None) -> None:
    """Mark the import finished and tell the teacher (the bell)."""
    with db.transaction() as conn:
        row = conn.execute(
            "UPDATE notebook_imports SET status = %s, error = %s, finished_at = now()"
            " WHERE id = %s RETURNING user_id, added, unchanged, skipped, trigger",
            ("failed" if error else "succeeded", error, import_id),
        ).fetchone()
        if row is None:
            return
        auto = row["trigger"] == "auto"
        if auto and not error and not row["added"]:
            return
        if error:
            notify(
                conn,
                row["user_id"],
                course_key,
                "notebook_import_failed",
                "NotebookLM sync failed" if auto else "NotebookLM import failed",
                f"{error} Autosync is paused until you import again." if auto else error,
            )
        else:
            notify(
                conn,
                row["user_id"],
                course_key,
                "notebook_imported",
                "NotebookLM updated" if auto else "Imported into NotebookLM",
                summary(row["added"], row["unchanged"], row["skipped"]),
            )


def run_import(import_id: UUID, course_key: str, course_dir: Path, title: str) -> None:
    """Upload the course's files to its notebook (a background task); never raises."""
    try:
        _run_import(import_id, course_dir, title)
    except NotebookError as error:
        _finish(import_id, course_key, str(error))
        return
    except Exception as error:  # noqa: BLE001 - the row must not stay running
        print(f"NotebookLM import {import_id} failed: {error!r}")
        _finish(import_id, course_key, "The import failed; try again")
        return
    _finish(import_id, course_key, None)


def _run_import(import_id: UUID, course_dir: Path, title: str) -> None:
    with db.transaction() as conn:
        row = conn.execute(
            "SELECT course_id, user_id, trigger FROM notebook_imports WHERE id = %s", (import_id,)
        ).fetchone()
        assert row is not None
        notebook = _previous_notebook(conn, row["course_id"], row["user_id"])
        items = course_items(conn, row["course_id"], course_dir)
    auto = row["trigger"] == "auto"
    skipped: list[dict[str, str]] = []
    added = unchanged = 0
    _update(import_id, total=len(items))
    with httpx.Client(timeout=TIMEOUT) as http:
        token = access_token(row["user_id"], http)
        if notebook is None or not notebook_exists(http, token, notebook):
            notebook = create_notebook(http, token, title)
        _update(import_id, notebook=notebook)
        with db.transaction() as conn:
            present = _sources(conn, notebook)
        last_upload = 0.0
        for item in items:
            if not item.sendable:
                skipped.append({"path": item.path, "reason": item.skip or "Unsupported type"})
                _update(import_id, skipped=skipped)
                continue
            known = present.get(item.path)
            # Same version: no need to read it. A file Google refused (no source) is tried
            # again only by a manual import.
            if known and known["version"] == item.version and (known["source"] or auto):
                if not known["source"]:
                    skipped.append({"path": item.path, "reason": "NotebookLM refused it before"})
                    _update(import_id, skipped=skipped)
                    continue
                unchanged += 1
                _update(import_id, unchanged=unchanged)
                continue
            try:
                content = item.read()
            except Exception as error:  # noqa: BLE001 - a missing file skips, not fails
                print(f"NotebookLM import: can't read {item.path}: {error!r}")
                skipped.append({"path": item.path, "reason": "Couldn't read it"})
                _update(import_id, skipped=skipped)
                continue
            digest = hashlib.sha256(content).hexdigest()
            if known and known["source"] and known["sha256"] == digest:
                _record(notebook, item, digest, known["source"])
                unchanged += 1
                _update(import_id, unchanged=unchanged)
                continue
            time.sleep(max(0.0, last_upload + UPLOAD_INTERVAL_SECONDS - time.monotonic()))
            last_upload = time.monotonic()
            token = access_token(row["user_id"], http)
            try:
                source = upload_source(http, token, notebook, item.name, content, item.mime_type)
            except NotebookNotConnected:
                raise
            except NotebookError as error:
                # Kept with no source, so autosync doesn't send it again until it changes.
                _record(notebook, item, digest, "")
                skipped.append({"path": item.path, "reason": str(error)})
                _update(import_id, skipped=skipped)
                continue
            _record(notebook, item, digest, source)
            added += 1
            _update(import_id, added=added)


def _record(notebook: str, item: Item, digest: str, source: str) -> None:
    """Remember what the notebook holds for this path ('' source: Google refused it)."""
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO notebook_sources (notebook, path, sha256, version, source)"
            " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (notebook, path) DO UPDATE"
            " SET sha256 = EXCLUDED.sha256, version = EXCLUDED.version,"
            " source = EXCLUDED.source, added_at = now()",
            (notebook, item.path, digest, item.version, source),
        )
