"""OAuth for the KSE Courses MCP: we are the authorization server, Google says who the user is.

Claude registers itself (dynamic client registration), then sends the user to our /authorize.
We send them on to Google, check the KSE Workspace domain like the web does, and show a
consent page naming the app and where it sends them. Only then does the client get a code,
which it exchanges for our own tokens:

    Claude -> /authorize -> /oauth/start (cookie) -> Google -> /oauth/google/callback
           -> consent page -> POST /oauth/consent -> Claude's redirect URI with ?code
           -> /token (PKCE) -> access token (1 h) + refresh token (30 days, rotated)

Google's tokens are never kept: we only need its answer about who signed in.
"""

import asyncio
import base64
import hashlib
import html
import json
import secrets
import time
from typing import Any
from urllib.parse import urlencode, urlsplit
from uuid import UUID, uuid4

import httpx
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from app.config import Settings
from app.mcp_server.store import Store, expires_in, now

SCOPE = "courses"
ACCESS_SECONDS = 60 * 60
REFRESH_SECONDS = 30 * 24 * 60 * 60
CODE_SECONDS = 5 * 60
COOKIE = "kse_mcp_signin"

GOOGLE_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}


class SignInRefused(Exception):
    """Google's answer is not a KSE account we accept."""


def allowed_redirect(settings: Settings, uri: str) -> bool:
    """Only Claude's callbacks, or a loopback address when allowed (local apps)."""
    if uri in settings.mcp_redirect_uris:
        return True
    parts = urlsplit(uri)
    return (
        settings.mcp_allow_loopback_redirects
        and parts.scheme == "http"
        and (parts.hostname or "") in LOOPBACK_HOSTS
    )


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _claims(id_token: str) -> dict[str, Any]:
    """The ID token's claims. It came straight from Google's token endpoint over TLS, in
    exchange for our client secret, so its signature need not be checked (OIDC Core 3.1.3.7)."""
    payload = id_token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def check_identity(settings: Settings, claims: dict[str, Any], nonce: str) -> dict[str, Any]:
    """The Google account, if it is a verified KSE Workspace account; else SignInRefused."""
    if claims.get("iss") not in GOOGLE_ISSUERS or claims.get("aud") != settings.auth_google_id:
        raise SignInRefused("This sign-in was not issued for this app.")
    if not isinstance(claims.get("exp"), int | float) or claims["exp"] < time.time() - 30:
        raise SignInRefused("The sign-in expired. Try again.")
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise SignInRefused("The sign-in does not match this request. Try again.")
    email = str(claims.get("email", "")).lower()
    domain = str(claims.get("hd", "")).lower()
    if not claims.get("email_verified") or not email:
        raise SignInRefused("Your Google account has no verified email.")
    if domain not in settings.allowed_domains() or not email.endswith("@" + domain):
        raise SignInRefused("Sign in with your KSE Google account.")
    return claims


class Provider:
    """`OAuthAuthorizationServerProvider` for the MCP SDK, backed by `Store`."""

    def __init__(self, settings: Settings, store: Store, http: httpx.AsyncClient | None = None):
        self.settings = settings
        self.store = store
        self.http = http
        self.base = settings.mcp_public_url.rstrip("/")
        self.resource = f"{self.base}/mcp"

    # Clients (Claude, Claude Code, the MCP Inspector) register themselves.

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        info = await asyncio.to_thread(self.store.get_client, client_id)
        return OAuthClientInformationFull.model_validate(info) if info else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(uri) for uri in client_info.redirect_uris or []]
        refused = [uri for uri in uris if not allowed_redirect(self.settings, uri)]
        if not uris or refused:
            raise RegistrationError(
                "invalid_redirect_uri",
                f"Redirect URI not allowed: {', '.join(refused) or 'none given'}",
            )
        client_info.scope = SCOPE
        assert client_info.client_id
        await asyncio.to_thread(
            self.store.save_client, client_info.client_id, client_info.model_dump(mode="json")
        )

    # Sign-in: our /authorize hands over to Google; the consent page finishes it.

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        if not self.settings.auth_google_id or not self.settings.auth_google_secret:
            raise AuthorizeError("server_error", "Google sign-in is not configured")
        if params.resource and params.resource.rstrip("/") != self.resource:
            raise AuthorizeError("invalid_target", "Unknown resource")
        pending = secrets.token_urlsafe(32)
        assert client.client_id
        await asyncio.to_thread(
            self.store.create_pending,
            pending,
            client.client_id,
            params.model_dump(mode="json"),
            secrets.token_urlsafe(48),
            secrets.token_urlsafe(24),
        )
        return f"{self.base}/oauth/start?{urlencode({'p': pending})}"

    def google_url(self, pending: str, row: dict[str, Any]) -> str:
        query = {
            "client_id": self.settings.auth_google_id,
            "redirect_uri": f"{self.base}/oauth/google/callback",
            "response_type": "code",
            "scope": "openid email profile",
            "state": pending,
            "nonce": row["nonce"],
            "code_challenge": _challenge(row["google_verifier"]),
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        domains = sorted(self.settings.allowed_domains())
        if len(domains) == 1:
            query["hd"] = domains[0]
        return f"{GOOGLE_AUTHORIZE}?{urlencode(query)}"

    async def google_identity(self, code: str, row: dict[str, Any]) -> dict[str, Any]:
        data = {
            "code": code,
            "client_id": self.settings.auth_google_id,
            "client_secret": self.settings.auth_google_secret,
            "redirect_uri": f"{self.base}/oauth/google/callback",
            "grant_type": "authorization_code",
            "code_verifier": row["google_verifier"],
        }
        if self.http is not None:
            reply = await self.http.post(GOOGLE_TOKEN, data=data)
        else:
            async with httpx.AsyncClient(timeout=15) as http:
                reply = await http.post(GOOGLE_TOKEN, data=data)
        if reply.status_code != 200 or "id_token" not in reply.json():
            raise SignInRefused("Google did not confirm the sign-in. Try again.")
        return check_identity(self.settings, _claims(reply.json()["id_token"]), row["nonce"])

    async def approve(self, pending: str) -> str:
        """The consent page's Allow: a code for the client, and where to send the user."""
        row = await asyncio.to_thread(self.store.take_pending, pending)
        if row is None or row["user_id"] is None:
            raise SignInRefused("This sign-in expired. Start again from Claude.")
        params = AuthorizationParams.model_validate(row["params"])
        code = secrets.token_urlsafe(32)
        data = AuthorizationCode(
            code="",
            scopes=params.scopes or [SCOPE],
            expires_at=time.time() + CODE_SECONDS,
            client_id=row["client_id"],
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject=str(row["user_id"]),
        ).model_dump(mode="json")
        await asyncio.to_thread(
            self.store.save_code,
            code,
            row["client_id"],
            row["user_id"],
            data,
            expires_in(CODE_SECONDS),
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def deny(self, pending: str) -> str | None:
        row = await asyncio.to_thread(self.store.take_pending, pending)
        if row is None:
            return None
        params = AuthorizationParams.model_validate(row["params"])
        return construct_redirect_uri(
            str(params.redirect_uri), error="access_denied", state=params.state
        )

    # Codes and tokens.

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        data = await asyncio.to_thread(self.store.get_code, authorization_code)
        if data is None or data["client_id"] != client.client_id:
            return None
        return AuthorizationCode.model_validate({**data, "code": authorization_code})

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        if not await asyncio.to_thread(self.store.take_code, authorization_code.code):
            raise TokenError("invalid_grant", "The code was already used or has expired")
        assert authorization_code.subject
        return await self._issue(
            client.client_id or "",
            UUID(authorization_code.subject),
            authorization_code.scopes,
            authorization_code.resource,
            uuid4(),
        )

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        row = await asyncio.to_thread(self.store.get_token, refresh_token, "refresh")
        if row is None or row["client_id"] != client.client_id:
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=row["client_id"],
            scopes=list(row["scopes"]),
            expires_at=int(row["expires_at"].timestamp()),
            resource=row["resource"],
            subject=str(row["user_id"]),
        )

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        row = await asyncio.to_thread(self.store.get_token, refresh_token.token, "refresh")
        if row is None or not await asyncio.to_thread(
            self.store.take_token, refresh_token.token, "refresh"
        ):
            raise TokenError("invalid_grant", "The refresh token was already used or revoked")
        user_id = UUID(str(row["user_id"]))
        email = await asyncio.to_thread(self.store.user_email, user_id)
        domain = (email or "").rpartition("@")[2]
        if domain not in self.settings.allowed_domains():
            await asyncio.to_thread(self.store.revoke_grant, row["grant_id"])
            raise TokenError("invalid_grant", "This account may no longer sign in")
        return await self._issue(
            row["client_id"],
            user_id,
            scopes or list(row["scopes"]),
            row["resource"],
            row["grant_id"],
        )

    async def _issue(
        self,
        client_id: str,
        user_id: UUID,
        scopes: list[str],
        resource: str | None,
        grant_id: UUID,
    ) -> OAuthToken:
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        for token, kind, seconds in (
            (access, "access", ACCESS_SECONDS),
            (refresh, "refresh", REFRESH_SECONDS),
        ):
            await asyncio.to_thread(
                self.store.save_token,
                token,
                kind,
                grant_id,
                client_id,
                user_id,
                scopes,
                resource,
                expires_in(seconds),
            )
        return OAuthToken(
            access_token=access,
            expires_in=ACCESS_SECONDS,
            scope=" ".join(scopes),
            refresh_token=refresh,
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        row = await asyncio.to_thread(self.store.get_token, token, "access")
        if row is None or row["expires_at"] <= now():
            return None
        return AccessToken(
            token=token,
            client_id=row["client_id"],
            scopes=list(row["scopes"]),
            expires_at=int(row["expires_at"].timestamp()),
            resource=row["resource"],
            subject=str(row["user_id"]),
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        for kind in ("access", "refresh"):
            row = await asyncio.to_thread(self.store.get_token, token.token, kind)
            if row is not None:
                await asyncio.to_thread(self.store.revoke_grant, row["grant_id"])
                return


# The sign-in pages. Plain server-rendered HTML: they are part of the OAuth flow, not the web app.

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
 body{{font-family:system-ui,sans-serif;background:#fafafa;color:#18181b;margin:0;
  display:grid;place-items:center;min-height:100vh}}
 main{{background:#fff;border:1px solid #e4e4e7;border-radius:12px;padding:28px;max-width:440px}}
 h1{{font-size:20px;margin:0 0 12px}} p,li{{line-height:1.5;color:#3f3f46}}
 .muted{{color:#71717a;font-size:14px}} code{{background:#f4f4f5;padding:1px 4px;border-radius:4px}}
 form{{display:flex;gap:8px;margin-top:20px}}
 button{{font:inherit;padding:8px 16px;border-radius:8px;border:1px solid #d4d4d8;
  background:#fff;cursor:pointer}}
 button.primary{{background:#18181b;color:#fff;border-color:#18181b}}
</style></head><body><main>{body}</main></body></html>"""


def page(title: str, body: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        PAGE.format(title=html.escape(title), body=body),
        status_code=status_code,
        headers={
            # No form-action: browsers apply it to the redirect after the form, which goes to the
            # client's own redirect URI.
            "content-security-policy": "default-src 'none'; style-src 'unsafe-inline';"
            " frame-ancestors 'none'",
            "cache-control": "no-store",
            "referrer-policy": "no-referrer",
        },
    )


def error_page(message: str, status_code: int = 400) -> HTMLResponse:
    return page(
        "Sign-in failed",
        f"<h1>Sign-in failed</h1><p>{html.escape(message)}</p>"
        "<p class='muted'>Close this window and try connecting again from Claude.</p>",
        status_code,
    )


def consent_page(pending: str, client_name: str, redirect_uri: str, email: str) -> HTMLResponse:
    host = urlsplit(redirect_uri).netloc or redirect_uri
    return page(
        "Connect to KSE Courses",
        f"""<h1>Connect {html.escape(client_name)} to KSE Courses?</h1>
<p>Signed in as <b>{html.escape(email)}</b>.</p>
<p>It will be able to read the course materials and lecture notes of your courses that your
teachers have opened to AI assistants. It cannot see grades, quizzes, assignments or other
students.</p>
<p class="muted">You will be sent back to <code>{html.escape(host)}</code>. Continue only if you
started this from your own Claude just now.</p>
<form method="post" action="/oauth/consent">
<input type="hidden" name="p" value="{html.escape(pending)}">
<button class="primary" name="action" value="allow" type="submit">Allow</button>
<button name="action" value="deny" type="submit">Cancel</button>
</form>""",
    )


def make_routes(provider: Provider) -> dict[str, Any]:
    """The handlers for /oauth/start, /oauth/google/callback and /oauth/consent."""
    secure = provider.base.startswith("https://")

    async def start(request: Request) -> Response:
        pending = request.query_params.get("p", "")
        row = await asyncio.to_thread(provider.store.get_pending, pending) if pending else None
        if row is None:
            return error_page("This sign-in link expired.")
        response = RedirectResponse(provider.google_url(pending, row), status_code=302)
        # Ties the Google callback and the consent to the browser that started the sign-in.
        response.set_cookie(
            COOKIE,
            pending,
            max_age=900,
            httponly=True,
            secure=secure,
            samesite="lax",
            path="/oauth",
        )
        return response

    async def google_callback(request: Request) -> Response:
        pending = request.query_params.get("state", "")
        if not pending or not secrets.compare_digest(request.cookies.get(COOKIE, ""), pending):
            return error_page("This sign-in was started in another browser or has expired.")
        row = await asyncio.to_thread(provider.store.get_pending, pending)
        if row is None:
            return error_page("This sign-in expired.")
        if request.query_params.get("error") or not request.query_params.get("code"):
            return error_page("Google sign-in was cancelled.")
        try:
            claims = await provider.google_identity(request.query_params["code"], row)
        except SignInRefused as error:
            await asyncio.to_thread(provider.store.take_pending, pending)
            return error_page(str(error), 403)
        user_id = await asyncio.to_thread(
            provider.store.upsert_user,
            claims["sub"],
            claims["email"],
            claims.get("given_name", ""),
            claims.get("family_name", ""),
            claims.get("picture"),
        )
        await asyncio.to_thread(provider.store.set_pending_user, pending, user_id)
        client = await provider.get_client(row["client_id"])
        name = (client.client_name if client else None) or "An AI app"
        return consent_page(pending, name, row["params"]["redirect_uri"], claims["email"])

    async def consent(request: Request) -> Response:
        form = await request.form()
        pending = str(form.get("p", ""))
        if not pending or not secrets.compare_digest(request.cookies.get(COOKIE, ""), pending):
            return error_page("This sign-in was started in another browser or has expired.")
        if form.get("action") != "allow":
            target = await provider.deny(pending)
            if target is None:
                return error_page("This sign-in expired.")
        else:
            try:
                target = await provider.approve(pending)
            except SignInRefused as error:
                return error_page(str(error))
        response = RedirectResponse(target, status_code=302)
        response.delete_cookie(COOKIE, path="/oauth")
        return response

    return {"start": start, "google_callback": google_callback, "consent": consent}
