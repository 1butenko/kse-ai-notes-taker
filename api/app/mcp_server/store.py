"""The KSE Courses MCP's rows in Aurora (schema.sql, `mcp_*`). Tokens and codes are hashed.

`PgStore` is the real store. Tests use an in-memory one with the same methods.
"""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from psycopg.types.json import Jsonb

from app import db, team, users

# How long a sign-in may sit between /authorize and the consent page.
PENDING_SECONDS = 15 * 60


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def now() -> datetime:
    return datetime.now(UTC)


class Store(Protocol):
    def get_client(self, client_id: str) -> dict[str, Any] | None: ...
    def save_client(self, client_id: str, info: dict[str, Any]) -> None: ...

    def create_pending(
        self, pending_id: str, client_id: str, params: dict[str, Any], verifier: str, nonce: str
    ) -> None: ...
    def get_pending(self, pending_id: str) -> dict[str, Any] | None: ...
    def set_pending_user(self, pending_id: str, user_id: UUID) -> None: ...
    def take_pending(self, pending_id: str) -> dict[str, Any] | None: ...

    def save_code(
        self, code: str, client_id: str, user_id: UUID, data: dict[str, Any], expires_at: datetime
    ) -> None: ...
    def get_code(self, code: str) -> dict[str, Any] | None: ...
    def take_code(self, code: str) -> bool: ...

    def save_token(
        self,
        token: str,
        kind: str,
        grant_id: UUID,
        client_id: str,
        user_id: UUID,
        scopes: list[str],
        resource: str | None,
        expires_at: datetime,
    ) -> None: ...
    def get_token(self, token: str, kind: str) -> dict[str, Any] | None: ...
    def take_token(self, token: str, kind: str) -> bool: ...
    def revoke_grant(self, grant_id: UUID) -> None: ...

    def upsert_user(
        self, google_sub: str, email: str, first: str, last: str, avatar: str | None
    ) -> UUID: ...
    def user_email(self, user_id: UUID) -> str | None: ...
    def member_courses(self, email: str) -> dict[str, str]: ...

    def course_access(self, course: str) -> dict[str, Any] | None: ...
    def set_course_access(
        self,
        course: str,
        enabled: bool,
        paused_until: datetime | None,
        excluded: list[str],
        by: UUID | None,
    ) -> dict[str, Any]: ...

    def enrolment(self, user_id: UUID) -> dict[str, Any] | None: ...
    def save_enrolment(self, user_id: UUID, course_keys: list[str]) -> None: ...

    def published_notes(self, course: str) -> dict[str, dict[str, Any]]: ...
    def usage(self, course: str, days: int) -> dict[str, int]: ...

    def log_call(
        self,
        user_id: UUID | None,
        client_id: str | None,
        course: str | None,
        tool: str,
        item: str | None,
        role: str | None,
        ok: bool,
    ) -> None: ...


class PgStore:
    def get_client(self, client_id: str) -> dict[str, Any] | None:
        with db.transaction() as conn:
            row = conn.execute(
                "SELECT info FROM mcp_clients WHERE client_id = %s", (client_id,)
            ).fetchone()
        return row["info"] if row else None

    def save_client(self, client_id: str, info: dict[str, Any]) -> None:
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO mcp_clients (client_id, info) VALUES (%s, %s)"
                " ON CONFLICT (client_id) DO UPDATE SET info = EXCLUDED.info",
                (client_id, Jsonb(info)),
            )

    def create_pending(
        self, pending_id: str, client_id: str, params: dict[str, Any], verifier: str, nonce: str
    ) -> None:
        with db.transaction() as conn:
            conn.execute(
                "DELETE FROM mcp_pending WHERE created_at < now() - make_interval(secs => %s)",
                (PENDING_SECONDS,),
            )
            conn.execute(
                "INSERT INTO mcp_pending (id, client_id, params, google_verifier, nonce)"
                " VALUES (%s, %s, %s, %s, %s)",
                (digest(pending_id), client_id, Jsonb(params), verifier, nonce),
            )

    def get_pending(self, pending_id: str) -> dict[str, Any] | None:
        with db.transaction() as conn:
            return conn.execute(
                "SELECT client_id, params, google_verifier, nonce, user_id FROM mcp_pending"
                " WHERE id = %s AND created_at > now() - make_interval(secs => %s)",
                (digest(pending_id), PENDING_SECONDS),
            ).fetchone()

    def set_pending_user(self, pending_id: str, user_id: UUID) -> None:
        with db.transaction() as conn:
            conn.execute(
                "UPDATE mcp_pending SET user_id = %s WHERE id = %s", (user_id, digest(pending_id))
            )

    def take_pending(self, pending_id: str) -> dict[str, Any] | None:
        with db.transaction() as conn:
            return conn.execute(
                "DELETE FROM mcp_pending WHERE id = %s"
                " AND created_at > now() - make_interval(secs => %s)"
                " RETURNING client_id, params, user_id",
                (digest(pending_id), PENDING_SECONDS),
            ).fetchone()

    def save_code(
        self, code: str, client_id: str, user_id: UUID, data: dict[str, Any], expires_at: datetime
    ) -> None:
        with db.transaction() as conn:
            conn.execute("DELETE FROM mcp_codes WHERE expires_at < now()")
            conn.execute(
                "INSERT INTO mcp_codes (code_hash, client_id, user_id, data, expires_at)"
                " VALUES (%s, %s, %s, %s, %s)",
                (digest(code), client_id, user_id, Jsonb(data), expires_at),
            )

    def get_code(self, code: str) -> dict[str, Any] | None:
        with db.transaction() as conn:
            row = conn.execute(
                "SELECT data FROM mcp_codes WHERE code_hash = %s AND expires_at > now()",
                (digest(code),),
            ).fetchone()
        return row["data"] if row else None

    def take_code(self, code: str) -> bool:
        with db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM mcp_codes WHERE code_hash = %s AND expires_at > now()",
                (digest(code),),
            )
            return cursor.rowcount == 1

    def save_token(
        self,
        token: str,
        kind: str,
        grant_id: UUID,
        client_id: str,
        user_id: UUID,
        scopes: list[str],
        resource: str | None,
        expires_at: datetime,
    ) -> None:
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO mcp_tokens (token_hash, kind, grant_id, client_id, user_id, scopes,"
                " resource, expires_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (digest(token), kind, grant_id, client_id, user_id, scopes, resource, expires_at),
            )

    def get_token(self, token: str, kind: str) -> dict[str, Any] | None:
        with db.transaction() as conn:
            return conn.execute(
                "SELECT grant_id, client_id, user_id, scopes, resource, expires_at"
                " FROM mcp_tokens WHERE token_hash = %s AND kind = %s AND expires_at > now()",
                (digest(token), kind),
            ).fetchone()

    def take_token(self, token: str, kind: str) -> bool:
        with db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM mcp_tokens WHERE token_hash = %s AND kind = %s AND expires_at > now()",
                (digest(token), kind),
            )
            return cursor.rowcount == 1

    def revoke_grant(self, grant_id: UUID) -> None:
        with db.transaction() as conn:
            conn.execute("DELETE FROM mcp_tokens WHERE grant_id = %s", (grant_id,))
            conn.execute("DELETE FROM mcp_tokens WHERE expires_at < now() - interval '1 day'")

    def upsert_user(
        self, google_sub: str, email: str, first: str, last: str, avatar: str | None
    ) -> UUID:
        return users.upsert_from_google(google_sub, email, first, last, avatar)["id"]

    def user_email(self, user_id: UUID) -> str | None:
        user = users.get_user(user_id)
        return user["email"] if user else None

    def member_courses(self, email: str) -> dict[str, str]:
        return dict(team.member_courses(email))

    def course_access(self, course: str) -> dict[str, Any] | None:
        with db.transaction() as conn:
            return conn.execute(
                "SELECT course_key, enabled, paused_until, excluded, updated_at"
                " FROM mcp_course_access WHERE course_key = %s",
                (course,),
            ).fetchone()

    def set_course_access(
        self,
        course: str,
        enabled: bool,
        paused_until: datetime | None,
        excluded: list[str],
        by: UUID | None,
    ) -> dict[str, Any]:
        with db.transaction() as conn:
            row = conn.execute(
                "INSERT INTO mcp_course_access (course_key, enabled, paused_until, excluded,"
                " updated_by, updated_at) VALUES (%s, %s, %s, %s, %s, now())"
                " ON CONFLICT (course_key) DO UPDATE SET enabled = EXCLUDED.enabled,"
                " paused_until = EXCLUDED.paused_until, excluded = EXCLUDED.excluded,"
                " updated_by = EXCLUDED.updated_by, updated_at = now()"
                " RETURNING course_key, enabled, paused_until, excluded, updated_at",
                (course, enabled, paused_until, excluded, by),
            ).fetchone()
        assert row is not None
        return row

    def enrolment(self, user_id: UUID) -> dict[str, Any] | None:
        with db.transaction() as conn:
            return conn.execute(
                "SELECT course_keys, refreshed_at FROM mcp_enrolments WHERE user_id = %s",
                (user_id,),
            ).fetchone()

    def save_enrolment(self, user_id: UUID, course_keys: list[str]) -> None:
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO mcp_enrolments (user_id, course_keys, refreshed_at)"
                " VALUES (%s, %s, now()) ON CONFLICT (user_id) DO UPDATE"
                " SET course_keys = EXCLUDED.course_keys, refreshed_at = now()",
                (user_id, course_keys),
            )

    def published_notes(self, course: str) -> dict[str, dict[str, Any]]:
        """Each lecture's newest published notes: session id -> {id, s3_prefix, label}."""
        with db.transaction() as conn:
            rows = conn.execute(
                "SELECT DISTINCT ON (r.session_id) r.session_id, r.id, r.s3_prefix,"
                " r.session_label FROM lecture_note_runs r JOIN courses c ON c.id = r.course_id"
                " WHERE c.course_key = %s AND r.status = 'succeeded' AND r.s3_prefix IS NOT NULL"
                " ORDER BY r.session_id, r.started_at DESC",
                (course,),
            ).fetchall()
        return {row["session_id"]: row for row in rows}

    def usage(self, course: str, days: int) -> dict[str, int]:
        """Students' calls on the course in the last `days` days, and how many students made
        them."""
        with db.transaction() as conn:
            row = conn.execute(
                "SELECT count(*) AS calls, count(DISTINCT user_id) AS students FROM mcp_calls"
                " WHERE course_key = %s AND role = 'student'"
                " AND created_at > now() - make_interval(days => %s)",
                (course, days),
            ).fetchone()
        return {"calls": row["calls"], "students": row["students"]} if row else {}

    def log_call(
        self,
        user_id: UUID | None,
        client_id: str | None,
        course: str | None,
        tool: str,
        item: str | None,
        role: str | None,
        ok: bool,
    ) -> None:
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO mcp_calls (user_id, client_id, course_key, tool, item, role, ok)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (user_id, client_id, course, tool, item, role, ok),
            )


def expires_in(seconds: int) -> datetime:
    return now() + timedelta(seconds=seconds)
