"""An in-memory `Store` for the KSE Courses MCP tests (app/mcp_server/store.py)."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from app.mcp_server.store import digest, now


class MemoryStore:
    def __init__(self) -> None:
        self.clients: dict[str, dict[str, Any]] = {}
        self.pending: dict[str, dict[str, Any]] = {}
        self.codes: dict[str, dict[str, Any]] = {}
        self.tokens: dict[str, dict[str, Any]] = {}
        self.users: dict[UUID, dict[str, Any]] = {}
        self.members: dict[str, dict[str, str]] = {}  # email -> {course: role}
        self.access: dict[str, dict[str, Any]] = {}
        self.enrolments: dict[UUID, dict[str, Any]] = {}
        self.notes: dict[str, dict[str, dict[str, Any]]] = {}
        self.calls: list[dict[str, Any]] = []

    def add_user(self, email: str) -> UUID:
        user_id = uuid4()
        self.users[user_id] = {"email": email, "sub": f"sub-{email}"}
        return user_id

    def get_client(self, client_id: str) -> dict[str, Any] | None:
        return self.clients.get(client_id)

    def save_client(self, client_id: str, info: dict[str, Any]) -> None:
        self.clients[client_id] = info

    def create_pending(self, pending_id, client_id, params, verifier, nonce) -> None:
        self.pending[digest(pending_id)] = {
            "client_id": client_id,
            "params": params,
            "google_verifier": verifier,
            "nonce": nonce,
            "user_id": None,
        }

    def get_pending(self, pending_id: str) -> dict[str, Any] | None:
        return self.pending.get(digest(pending_id))

    def set_pending_user(self, pending_id: str, user_id: UUID) -> None:
        self.pending[digest(pending_id)]["user_id"] = user_id

    def take_pending(self, pending_id: str) -> dict[str, Any] | None:
        return self.pending.pop(digest(pending_id), None)

    def save_code(self, code, client_id, user_id, data, expires_at) -> None:
        self.codes[digest(code)] = {"data": data, "expires_at": expires_at}

    def get_code(self, code: str) -> dict[str, Any] | None:
        row = self.codes.get(digest(code))
        return row["data"] if row and row["expires_at"] > now() else None

    def take_code(self, code: str) -> bool:
        return self.codes.pop(digest(code), None) is not None

    def save_token(self, token, kind, grant_id, client_id, user_id, scopes, resource, expires_at):
        self.tokens[digest(token)] = {
            "kind": kind,
            "grant_id": grant_id,
            "client_id": client_id,
            "user_id": user_id,
            "scopes": scopes,
            "resource": resource,
            "expires_at": expires_at,
        }

    def get_token(self, token: str, kind: str) -> dict[str, Any] | None:
        row = self.tokens.get(digest(token))
        if row and row["kind"] == kind and row["expires_at"] > now():
            return row
        return None

    def take_token(self, token: str, kind: str) -> bool:
        if self.get_token(token, kind) is None:
            return False
        del self.tokens[digest(token)]
        return True

    def revoke_grant(self, grant_id: UUID) -> None:
        self.tokens = {k: v for k, v in self.tokens.items() if v["grant_id"] != grant_id}

    def upsert_user(self, google_sub, email, first, last, avatar) -> UUID:
        for user_id, user in self.users.items():
            if user["sub"] == google_sub:
                user["email"] = email
                return user_id
        user_id = uuid4()
        self.users[user_id] = {"email": email, "sub": google_sub}
        return user_id

    def user_email(self, user_id: UUID) -> str | None:
        user = self.users.get(user_id)
        return user["email"] if user else None

    def member_courses(self, email: str) -> dict[str, str]:
        return dict(self.members.get(email, {}))

    def course_access(self, course: str) -> dict[str, Any] | None:
        return self.access.get(course)

    def set_course_access(self, course, enabled, paused_until, excluded, by) -> dict[str, Any]:
        self.access[course] = {
            "course_key": course,
            "enabled": enabled,
            "paused_until": paused_until,
            "excluded": list(excluded),
            "updated_at": now(),
        }
        return self.access[course]

    def enrolment(self, user_id: UUID) -> dict[str, Any] | None:
        return self.enrolments.get(user_id)

    def save_enrolment(self, user_id: UUID, course_keys: list[str], at: datetime | None = None):
        self.enrolments[user_id] = {"course_keys": course_keys, "refreshed_at": at or now()}

    def published_notes(self, course: str) -> dict[str, dict[str, Any]]:
        return self.notes.get(course, {})

    def usage(self, course: str, days: int) -> dict[str, int]:
        mine = [c for c in self.calls if c["course"] == course and c["role"] == "student"]
        return {"calls": len(mine), "students": len({c["user_id"] for c in mine})}

    def log_call(self, user_id, client_id, course, tool, item, role, ok) -> None:
        self.calls.append(
            {
                "user_id": user_id,
                "course": course,
                "tool": tool,
                "item": item,
                "role": role,
                "ok": ok,
            }
        )
