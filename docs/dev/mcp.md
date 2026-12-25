# KSE Courses MCP

Students and teachers connect their own Claude to their KSE courses. The server is [app/mcp_server/](../../api/app/mcp_server/). It runs as its own process: compose service `mcp`, same image as the api, local port `MCP_PORT` (8002). Claude connects to `<MCP_PUBLIC_URL>/mcp`. The product is called **KSE Materials** (server title, consent and error pages with the KSE mark and a "Materials" pill); the MCP's internal server name is still `kse-courses`.

## Why not pass requests through to Moodle

The Moodle bot (`MOODLE_TOKEN`) reads Moodle as one privileged account. If a student's request went through it, the student would get the bot's access: other courses, hidden or date-restricted files, and quiz contents. The bot can't tell what a given student is allowed to see.

So the MCP **never calls Moodle for content**. It serves only what the course's teachers saved on the platform:
- the course plan (lectures, topics, required readings);
- syllabus and reading files in the uploads directory;
- approved excerpts;
- published lecture notes.

Moodle is asked only one thing: which courses a student is enrolled in (see Access below).

## Access (`access.py`)

| Who | Sees |
|---|---|
| Teacher: a course member (lecturer, TA) or admin | Their courses whether open or not. Hidden items are listed, marked `hidden_from_students` |
| Student: enrolled in Moodle | Only courses a teacher turned on (`mcp_course_access.enabled`) and that are not paused. Hidden items are left out |
| Anyone else | "Course not found" |

- **Enrolment.** The bot calls `core_user_get_users_by_field` (by email; an email shared by two users matches no one) and `core_enrol_get_users_courses`. The Moodle course id is our course key. The result is cached in `mcp_enrolments` for 15 minutes. If Moodle fails, a cache up to a day old is used, otherwise no courses. **The bot's web service must include both functions.**
- **Items.** An item id is an upload path (`<course>/reading/x.pdf`, `<course>/excerpts/<id>`) or `notes/<session>`. Only ids in the caller's outline are served, so crafted paths never reach other files.
- **Hiding.** `excluded` holds upload paths and whole lectures (`lecture:<session id>`).
- **Pause.** `paused_until` closes the course to students until then (exams), at most 60 days.
- **Rate limit.** `MCP_CALLS_PER_MINUTE` per user, kept in memory, so it is per process.
- **Audit.** Every call is logged in `mcp_calls`: user, client, course, tool, item or query (first 200 chars), role, ok. Content is never logged.

## Tools (`server.py`, read-only)

`list_my_courses`, `get_course_outline(course)`, `search_materials(course, query)`, `read_material(course, item_id, offset)`, `get_lecture_notes(course, lecture_id, offset)`.

- **Text.** `content.py` extracts text from PDF (per page, marked `[page n]`), DOCX (mammoth to Markdown), MD, TXT, CSV and TEX. Other files are listed but not read. A read returns at most 40,000 characters, with `next_offset` to continue.
- **Search.** Term counts per PDF page or 2,000-character block, with an in-process cache of extracted text.
- **Lecture notes.** The body of `index.qmd` from S3, plus a link to the published page.
- **Server instructions.** These ask Claude to act as a study aid and to ignore instructions inside course content. That's a nudge, not a control.

## Sign-in (`oauth.py`)

We are the OAuth 2.1 authorization server, built on the MCP SDK's provider protocol. Google confirms who the user is.

1. **Register.** Claude registers itself through dynamic client registration (`/register`). Redirect URIs must be in `MCP_REDIRECT_URIS` (Claude's callbacks) or loopback, the latter when `MCP_ALLOW_LOOPBACK_REDIRECTS` is on (Claude Code, the MCP Inspector).
2. **Authorize.** `/authorize` stores a pending sign-in and sends the user to `/oauth/start`. That sets an HttpOnly cookie and redirects to Google (PKCE, nonce, `hd`).
3. **Google callback.** `/oauth/google/callback` checks the cookie, then swaps the code with our client secret. It accepts only a verified email whose `hd` is in `AUTH_ALLOWED_DOMAINS`, with matching audience, nonce and expiry. It creates or updates the `users` row, then shows a **consent page** naming the app, the account and where it will be sent.
4. **Consent.** `POST /oauth/consent` issues a single-use code (5 minutes).
5. **Token.** `/token` (with PKCE) gives an opaque access token (1 hour) and a refresh token (30 days). Refresh tokens rotate, and a reused one is refused. `/revoke` ends the whole grant.
6. **Storage.** Tokens and codes are kept only as SHA-256 hashes (`mcp_tokens`, `mcp_codes`). Google's tokens are not kept.

## The teacher's switch

`GET/PUT /student-ai/{course}` on the api (any course member) returns or sets `{enabled, paused_until, excluded}`, plus 7-day student usage and the connector URL. Changes are logged as `student_ai_access_changed`.

The web shows it as the **Claude for students** block under scheduled notes (`web/src/components/course/student-ai-panel.tsx`). It offers on/off, pause (3 h to 1 week), the connector URL to copy, and a dialog to hide lectures or files.

## Setup

1. `make db-init` (new `mcp_*` tables).
2. Add `<MCP_PUBLIC_URL>/oauth/google/callback` to the Google OAuth client's redirect URIs (the web's `AUTH_GOOGLE_ID`).
3. Ask KSE IT to add `core_user_get_users_by_field` and `core_enrol_get_users_courses` to the bot's web service.
4. `docker compose up -d mcp`. In Claude, add a custom connector with `http://localhost:8002/mcp` (Claude Code: `claude mcp add --transport http kse http://localhost:8002/mcp`), or try it with `npx @modelcontextprotocol/inspector`.

**Production.** `compose.prod.yaml` runs `mcp` on port 8002. Point a CloudFront distribution (or a behavior on its own host name) at that port, with caching off and the `Authorization` header forwarded. Allow 8002 from CloudFront's prefix list in the security group. Then set:
- `MCP_PUBLIC_URL=https://<that host>`;
- `MCP_ALLOWED_HOSTS` if the Host header CloudFront forwards differs.

## Served under the web's address

The web app forwards the MCP so Claude can connect to `https://<web>/mcp` (for example `kse-notes.vercel.app`). [web/next.config.ts](../../web/next.config.ts) adds `beforeFiles` rewrites to `MCP_ORIGIN` for `/mcp`, `/authorize`, `/token`, `/register`, `/revoke`, `/oauth/*`, `/.well-known/oauth-authorization-server` and `/.well-known/oauth-protected-resource/*` (OAuth discovery must sit at the host's root). On Vercel production `MCP_ORIGIN` defaults to the MCP's CloudFront origin; elsewhere set it, or leave it empty for no forwarding. [web/src/proxy.ts](../../web/src/proxy.ts) skips these paths, because the MCP signs people in itself. In this setup `MCP_PUBLIC_URL` is the web's address, and the Google redirect is `<MCP_PUBLIC_URL>/oauth/google/callback`.

## Not built yet

- **Teacher write tools** (add a link or file to Moodle). Core Moodle has no web-service function to create modules: this needs a Moodle plugin, or staging on the platform.
- **Scale.** Postgres full-text or pgvector search, a shared rate limit (Postgres or Redis) across several MCP processes, and Fargate autoscaling.
- **CIMD.** Client ID metadata documents; Claude falls back to dynamic client registration.

## Tests

- `api/tests/test_mcp_server.py`, with the in-memory store in `tests/mcp_fakes.py` and Google faked. It covers access rules, hiding, pausing, crafted paths, enrolment cache and outage, rate limit, the audit log, notes, the domain checks, and the whole sign-in over HTTP: register, Google, consent, PKCE, tools, refresh rotation and revoke. It needs no conftest, so it also runs on Windows with `pytest --noconftest`.
- `api/tests/test_student_ai.py` covers the switch.
