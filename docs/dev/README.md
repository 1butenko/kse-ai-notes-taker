# Development docs

How the code works now, and what changed recently. Claude keeps these up to date with the [Docs workflow](../../.github/workflows/docs.yml): on every pull request it updates the docs the change affects, writes a change entry (`changes/<date>-pr<number>.md`) and commits to the PR branch, so docs merge together with the code. Every Monday it also audits all docs against `main` and opens a PR with the fixes. Its instructions are in [.github/prompts/docs.md](../../.github/prompts/docs.md).

Read this page, then the area doc for what you are changing.

## Area docs

| Doc | Covers |
|---|---|
| [api.md](api.md) | API (FastAPI): routers, Moodle client, storage, errors |
| [worker.md](worker.md) | Worker: model calls, agents, contract with the API |
| [web.md](web.md) | Web app (Next.js): pages, components, API client, state |
| [data.md](data.md) | Aurora tables, S3 and uploads layout, files on disk |
| [mcp.md](mcp.md) | KSE Courses MCP: students' and teachers' Claude reads their courses (OAuth via Google, access rules) |
| [operations.md](operations.md) | Running locally, env vars, Docker images, deployment, CI |

## Recent changes

<!-- Newest first, at most 20. One line each: - YYYY-MM-DD [#PR title](changes/file.md): summary -->

- 2026-12-17 [#88 NotebookLM: connect button, import and autosync behind a flag](changes/2026-12-17-pr88.md): course page button opens NotebookLM, or with `NOTEBOOKLM_ENABLED` connects a personal Google account and imports the syllabus, readings and notes, with autosync on the schedule tick; new `notebook_*` tables (run `make db-init`).
- 2026-12-25 [#99 KSE Courses MCP: students' and teachers' Claude reads their courses](changes/2026-12-25-pr99.md): separate `mcp` service (OAuth 2.1 server, Google sign-in) with read-only course tools; students see only enrolled, teacher-opened courses; `GET/PUT /student-ai/{course}` and a "Claude for students" block; new `mcp_*` tables (run `make db-init`); served at `https://<web>/mcp` through web rewrites (`MCP_ORIGIN`); product renamed KSE Materials.
- 2026-12-16 [#87 Schedule dialog, interactive lecture notes, course page loading](changes/2026-12-16-pr87.md): schedule opens in a two-column dialog; notes get quizzes, steps, try-it answer checks, graph choices, reading mode and numeric superscript citations linked to course files (new `PUBLIC_WEB_URL`); lecturer in the header; course page loads in separate blocks; app error pages.
- 2026-12-15 [#86 Faster local dev and deploys: web on the host, images from GHCR](changes/2026-12-15-pr86.md): `make web` runs Next.js on the host with Turbopack, compose starts only api and worker; Deploy builds images into GHCR and `deploy.sh` pulls them; make the GHCR packages public after merge.
- 2026-12-15 [#85 Schedule lecture-notes generation from the KSE Hub timetable](changes/2026-12-15-pr85.md): teachers connect KSE Hub and turn on scheduled notes per course (after each lecture, weekly, daily); the worker's clock calls `POST /schedule/tick`; notifications bell; new `course_schedules`, `course_lectures`, `scheduled_generations`, `notifications`, `hub_*` tables (run `make db-init`).
- 2026-11-19 [#62 Multiple users: course members, admins, activity log](changes/2026-11-19-pr62.md): a course has one lecturer and TAs (`course_members`), admins via `PLATFORM_ADMINS`, an activity log (`course_events`), `/team/*` routes and a Team tab; `SHARED_COURSES` removed; run `make db-init` before deploying.
- 2026-11-24 [#70 Show the note taker's progress as a trace of steps and actions](changes/2026-11-24-pr70.md): actions record their `todo`; shared `AgentTrace` (shadcn `trace` + `collapsible`) groups them under steps in the course console and lecture notes page.
- 2026-11-23 [#69 Refuse SVG figures whose labels are crossed by lines](changes/2026-11-23-pr69.md): `render_notes` estimates each `<text>` box and refuses figures where a line, curve, shape edge, moving element or other label crosses it (`svg_layout.py`).
- 2026-11-23 [#68 Open lecture notes with a motivating hook](changes/2026-11-23-pr68.md): a motivation scout subagent (the only one with web tools) drafts an opening `.hook` (checked image, animated SVG or try-it-first); stored in `lecture_note_runs.motivation`; SVG labels stay clear of the data.
- 2026-11-23 [#67 Make the note checker's line checks linear-time (CodeQL ReDoS)](changes/2026-11-23-pr67.md): lecture-notes validator drops backtracking regexes (code spans, fences, images, autolinks, HTML tags); the line cap stays as a second guard.
- 2026-11-20 [#64 Edit lecture notes like a Notion page; one current version per lecture](changes/2026-11-20-pr64.md): Plate notes editor; a save renders without the model as an `edit` run; a lecture's links always show its newest published notes; `api.md`, `data.md`, `web.md` written.
- 2026-11-19 [#61 web: override katex and minimatch to patched versions](changes/2026-11-19-pr61.md): npm `overrides` in `web/package.json` pull `katex` to the root 0.19.1 and `minimatch` to `^11.0.9` under `@ts-morph/common`; closes two Dependabot alerts.
- 2026-11-19 [#57 Fix the deploy: Python 3.12 image, OIDC subject for the deploy role](changes/2026-11-19-pr57.md): API image back to `python:3.12-slim` (Dependabot ignores Python minor/major); deploy role trusts the immutable OIDC subject and the `Production` environment.
- 2026-11-18 [#54 Langfuse: cost, per-user and per-session tracking](changes/2026-11-18-pr54.md): every model call is traced with the teacher as user, the course as session, and usage and OpenRouter cost; PDFs are never sent; `worker.md` written.
- 2026-11-18 [#51 Docs bot: maintain all project docs on every PR](changes/2026-11-18-pr51.md): the Docs workflow replaces Dev docs; it commits doc updates to the PR branch and audits weekly; runs on its own docs commit are skipped; `operations.md` written.
- 2026-11-18 [#50 Check in the project Claude Code skills](changes/2026-11-18-1a9c191.md): `.claude/skills` (`shadcn`, `kse-notes-taker`) is now tracked; `.gitignore` ignores only personal `.claude` files.
- 2026-11-17 [Bump pypdf to 7.1.0](changes/2026-11-17-5bc633c.md): major bump of `pypdf` (6.19.0 to 7.1.0) in `api/uv.lock`; no code changes.
- 2026-11-17 [Bump API dependencies](changes/2026-11-17-a7c1e6a.md): Dependabot group update in `api/uv.lock` (fastapi, langchain, deepagents, ruff and others); no code changes.
- 2026-11-17 [Fix web security advisories in lockfile](changes/2026-11-17-3095b49.md): `npm audit fix` on `web/package-lock.json` only; no code changes.
- 2026-11-17 [Skip Claude review on Dependabot PRs](changes/2026-11-17-2586b7a.md): `claude-review` skips `dependabot[bot]`; `@types/node` kept on Node 24 majors.
- 2026-11-17 [Bump GitHub Actions versions](changes/2026-11-17-1b95a5a.md): checkout and setup-node v7, create-pull-request v8; workflows only.
- 2026-11-17 [Bump API Docker base image to Python 3.15](changes/2026-11-17-1f07f5f.md): `api/Dockerfile` now uses `python:3.15-slim`.
- 2026-11-17 [Add Dependabot version updates](changes/2026-11-17-cea3829.md): `.github/dependabot.yml` for uv, npm, Docker and Actions.
- 2026-11-17 [Add security policy](changes/2026-11-17-6dfe72a.md): adds `SECURITY.md`; docs only.
- 2026-11-16 [Remove remaining Render references](changes/2026-11-16-a197736.md): comment and doc wording only; backend is on AWS EC2.
- 2026-11-16 [Merge of autonomous-course-create into main](changes/2026-11-16-c5e408d.md): merge only; the `deploy.sh` SSM change is in the entry below.
- 2026-11-16 [deploy.sh refreshes .env from SSM](changes/2026-11-16-9d88192.md): `deploy.sh` writes `.env` from SecureString `/kse-notes/env` on every deploy.
- 2026-11-15 [Dev docs workflow merged to main, README logo on white](changes/2026-11-15-126bdf9.md): workflow, prompt and `docs/dev/` landed on `main`; logo background is white.
- 2026-11-15 [Dev docs workflow runs the Claude Code CLI directly](changes/2026-11-15-84bc5d6.md): replaced claude-code-action, which rejects push events, with `claude -p`.

All entries: [changes/](changes/).
