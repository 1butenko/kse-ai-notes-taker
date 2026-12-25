# API (FastAPI)

The API (`api/app/`) serves the web app. It checks who is calling, keeps course files in the uploads directory, and keeps the AI Note Taker's data in Aurora PostgreSQL and S3. Model calls are not made here: the API asks the [worker](worker.md) over HTTP (`worker_client.py`). It runs as the `api` service in Docker Compose (port 8000).

## Layout

| File or folder | What it holds |
|---|---|
| [main.py](../../api/app/main.py) | App setup: CORS, router wiring, `/health` |
| [config.py](../../api/app/config.py) | `Settings` (env vars: Moodle, S3, DB, worker URL, auth secret, `PLATFORM_ADMINS`, `OPEN_COURSE_ACCESS`, `MEMBER_EMAIL_DOMAINS`) |
| [auth.py](../../api/app/auth.py) | Token check, `course_role` and the course/run access dependencies |
| [team.py](../../api/app/team.py) | Course members (SQL) and the activity log (`add_event`, best-effort `record`) |
| [db.py](../../api/app/db.py), [schema.sql](../../api/app/schema.sql) | Aurora connection (IAM auth) and the schema |
| [storage.py](../../api/app/storage.py) | S3 key layout and helpers |
| [moodle.py](../../api/app/moodle.py) | Moodle web-service client |
| [plan.py](../../api/app/plan.py), [course.py](../../api/app/course.py), [syllabus.py](../../api/app/syllabus.py), [books.py](../../api/app/books.py), [links.py](../../api/app/links.py) | Course plan, course info, syllabus, books and web links |
| [worker_client.py](../../api/app/worker_client.py), [worker_contract.py](../../api/app/worker_contract.py) | Calls to the worker and their request/response models |
| [routers/](../../api/app/routers/) | One module per route group (below) |
| [note_taker/](../../api/app/note_taker/) | The AI Note Taker; see [docs/note-taker/](../note-taker/overview.md) |
| [notebooklm.py](../../api/app/notebooklm.py) | NotebookLM import: Google OAuth for a personal account, Notebook API uploads |
| [schedule.py](../../api/app/schedule.py), [kse_hub.py](../../api/app/kse_hub.py) | Scheduled generation: planning and its tables; the KSE Hub client (OAuth with PKCE, MCP over Streamable HTTP) |
| [mcp_server/](../../api/app/mcp_server/) | KSE Courses MCP, a separate process (compose `mcp`); see [mcp.md](mcp.md) |
| [manage.py](../../api/app/manage.py) | `init-db`, `list`, `set-lecturer <key> <email>` |

## How it works

- **Auth.** The web's `/api/*` route handler forwards each call with a 60-second HS256 token signed with `API_AUTH_SECRET`. `sub` is `users.id`, or `worker`/`web` for services. `main.py` puts `current_principal` on every router; `plans` and `agent` also check `owned_course`.
- **Roles.** `auth.course_role` gives a caller `lecturer` or `ta` (a `course_members` row matching their `users.email`), `admin` (email in `PLATFORM_ADMINS`, or everyone when `OPEN_COURSE_ACCESS`), or none. Services count as admin. `authorize_course` answers 404 without a role, and 403 for a TA where `require="lecturer"` (dependency `lectured_course`): managing members, handing over the lecturer role and Start over. Everything else on a course is open to TAs.
- **Course setup.** `PUT /course-info/{course}` (`claim`) makes the caller the lecturer of a course with none. Members and admins may rename it; anyone else gets 409 naming the lecturer. Start over (`release`) logs the event and clears the members.
- **Activity log.** Routes call `team.record(course, actor(principal), kind, details)` after the action (uploads, syllabus deletes, Moodle syncs, notes runs, readings approval and revoke, start over). It never fails the request. Member changes log inside their own transaction (`team.add_event`).
- **Public routes.** Only `lecture_notes.site_router` (the published page files) is open without sign-in. The run id in the URL is unguessable, and the HTML is served in a sandbox.
- **Long jobs.** Routes that start a model job insert a row (`sync_runs`, `lecture_note_runs`), call the worker, and return 202. The web polls the row.
- **Lecture notes.** See [lecture-notes.md](../note-taker/lecture-notes.md) for runs. Editing: `POST /lecture-notes/runs/{run}/edits` checks that the version is published and the lecture's readings are unchanged (409 otherwise), validates the body with `validate_body` (422 with `[{line, message}]`), inserts an `edit` run (`runs.start_edit`) and asks the worker to render it (`WorkerClient.edit_lecture_notes`). A worker failure marks the run failed.
- **Scheduled generation** (`routers/schedule.py`, issue #73). `PUT /schedule/{course}` saves the settings; when on, it reads the teacher's KSE Hub timetable (`kse_hub.timetable`: `get_my_schedule` week by week, since Hub allows at most 7 days per call, for 17 weeks; without a student account, `find_teacher` by email and then `get_schedule` with `teacherId`). Hub gives each class a `period` (1–8), mapped to Kyiv times in `PERIODS` (1 = 08:30, 2 = 10:00, 8 = 19:30 are documented by Hub; the others assume 80-minute classes and a long break after period 3). It keeps the picked course's lectures, matched by English or Ukrainian title or course code (all its classes when Hub doesn't say which are lectures); an unset course is guessed from the app's course name by shared words or initials, pairs them in order with the plan's lectures and re-plans (`schedule.replan`). `after_lecture`: lecture N+1 is written when lecture N ends, the first a week before it. `weekly`: a week's lectures are written the week before on `weekday` at `run_at`. `daily`: each lecture is written the day before it at `run_at`. `POST /schedule/tick` (services only; the worker's clock) settles finished runs, re-reads lectures a day old, and starts due generations through `lecture_notes.start_notes_run(..., trigger="schedule")`, traced as the teacher who turned it on. It skips (and notifies) when readings aren't approved, the lecture has no readings, or it already has notes for its current readings; a busy worker (429) or live run is retried up to 6 ticks. `runs.finish_run` calls `schedule.record_outcome`, which marks the generation and adds a notification when `notify` is on.
- **KSE Hub.** `api.kse.today/mcp` accepts only per-user OAuth (authorization code + PKCE, dynamic client registration, no client credentials). `POST /hub/authorize {redirect_uri}` registers a client per redirect URI (must be `<CORS origin>/hub/callback`) and returns the authorize URL; the web's `/hub/callback` page posts `{code, state}` to `POST /hub/callback`. `GET /hub/status`, `GET /hub/courses`, `DELETE /hub/connection`.
- **NotebookLM** (`routers/notebooklm.py`, behind `NOTEBOOKLM_ENABLED`). Google's Notebook API (Public Preview) works only for personal Google accounts, so a teacher connects one with Google OAuth (PKCE, offline access): `POST /notebooklm/authorize {redirect_uri}` (must be `<CORS origin>/notebooklm/callback`), then the web's callback posts `{code, state}` to `POST /notebooklm/callback`. Accounts with an `hd` claim (Workspace) are refused unless `NOTEBOOKLM_WORKSPACE_ACCOUNTS`. `POST /notebooklm/{course}/import` (202) starts a background task (`notebooklm.run_import`): it creates the course's notebook on first use (reused later), uploads each syllabus and reading file the API takes, then each lecture's newest published notes (its `index.qmd`, as `text/markdown`, path `notes/<session>`). Sendable files are PDF, DOCX, PPTX, EPUB, ODT, RTF, CSV, TXT, MD, images and audio, at most 200 MB; each goes by multipart upload, one every 3.1 s (20 a minute per user), and skips files already uploaded with the same SHA-256. A changed file is uploaded again as a new source (the API can't delete sources). `GET /notebooklm/{course}/import` polls the latest import (with its `notebook`, which the web links to as `notebooklm.google.com/notebook/<id>`, an address the API does not document); on startup the API marks imports still `running` as interrupted (`interrupt_running`); `GET /notebooklm/status` says `enabled` (false: every other route is 404 and the web's button only opens NotebookLM); `DELETE /notebooklm/connection`. Imports are logged as `notebook_imported`. **Autosync:** each `POST /schedule/tick` (every 5 min) calls `notebooklm.start_syncs`: for each course and teacher whose latest import succeeded and who is still connected, it compares every sendable item's `version` (a file's size and mtime, the notes run's S3 prefix) with `notebook_sources` and, if any differs, starts an `auto` import (`trigger`), run in the background after the tick (the tick's result counts them as `notebook_syncs`). An auto import notifies only when it added something ("NotebookLM updated") or failed (which pauses autosync until a manual import). A file Google refused is kept with an empty `source` and not resent until it changes. Old versions stay in the notebook: the API cannot delete sources yet. Each step adds a notification for the bell: `notebook_connected` (linked to the course in the callback's `course`), `notebook_import_started`, then `notebook_imported` (with a summary) or `notebook_import_failed`; the web calls `refreshNotifications()` so the bell toasts them at once.
- **Notifications.** `GET /notifications` (latest 30), `POST /notifications/read {ids | null}`.
- **Current version.** `current_run(run_id)` returns the newest succeeded run of the same lecture. `site/{path}` serves that run's files whichever run the link names.

## Interfaces

| Prefix | Router | Purpose |
|---|---|---|
| (none) `/auth/sync`, `/me` | [auth.py](../../api/app/routers/auth.py) | Record a signed-in teacher; read and update their profile |
| `/courses` | [courses.py](../../api/app/routers/courses.py) | Connect a Moodle course, read it and its contents |
| `/course-info` | [course_info.py](../../api/app/routers/course_info.py) | Course list (each with the caller's `role`), info, readings approval, start over |
| `/uploads` | [uploads.py](../../api/app/routers/uploads.py) | Upload files, add Moodle files and links |
| `/syllabus` | [syllabus.py](../../api/app/routers/syllabus.py) | Syllabus transcription and transcript |
| `/plans` | [plans.py](../../api/app/routers/plans.py) | Course plan: sessions, files, mapping, proposals |
| `/files` | [files.py](../../api/app/routers/files.py) | Read an uploaded file |
| `/agent/courses` | [agent.py](../../api/app/routers/agent.py) | The Moodle Note Taker agent: course state, `POST /{course}/sync` |
| `/team` | [team.py](../../api/app/routers/team.py) | Course members, lecturer hand-over, activity |
| `/schedule`, `/hub`, `/notifications` | [schedule.py](../../api/app/routers/schedule.py) | Scheduled generation settings and `POST /schedule/tick`, KSE Hub connection, in-app notifications |
| `/student-ai` | [student_ai.py](../../api/app/routers/student_ai.py) | Whether students' Claude may read the course (the MCP), pause, hidden items |
| `/lecture-notes` | [lecture_notes.py](../../api/app/routers/lecture_notes.py) | Lecture-notes runs, edits and the published page |

Team routes (any member reads; the lecturer or an admin writes):

| Route | Purpose |
|---|---|
| `GET /team/{course}` | `{my_role, members[{email, role, name, signed_in, avatar_url, added_at}]}`, lecturer first |
| `POST /team/{course}/members` | Body `{email}`: add a TA. 201 with the team; 422 unless the domain is in `MEMBER_EMAIL_DOMAINS`; 409 if already on the course |
| `DELETE /team/{course}/members?email=` | Remove a TA. 409 for the lecturer |
| `PUT /team/{course}/lecturer` | Body `{email}`: hand over the lecturer role (adds them if needed); the old lecturer stays a TA. Also how an admin gives a lecturer-less course one |
| `GET /team/{course}/activity?limit=` | `[{id, kind, details, at, actor_email, actor_name}]`, newest first, `limit` 1-500 (default 100). No actor: the worker, or before the log |

Lecture-notes routes:

| Route | Purpose |
|---|---|
| `POST /lecture-notes/{course}/{session}/runs` | Start an agent run |
| `GET /lecture-notes/{course}/{session}/runs` | The lecture's runs, newest first |
| `GET /lecture-notes/runs/{run}` | One run, to poll |
| `POST /lecture-notes/runs/{run}/cancel` | Cancel |
| `GET /lecture-notes/runs/{run}/source` | The editor's input: `{run_id, body, assets[], references[{id, title}]}`. 409 unless the run is published |
| `POST /lecture-notes/runs/{run}/edits` | Body `{body, assets: {name: svg}}`. 202 with the new `edit` run; 409 (not published, or readings changed); 422 with the problems |
| `GET /lecture-notes/runs/{run}/site/{path}` | Public. The lecture's newest published file; `index_files/` is immutable, the rest `no-cache` |

A run in the API (`LectureNotesRun`) has `kind` (`agent` or `edit`), `edited_from` and `edited_by`.

## Conventions and gotchas

- Errors from S3 or the database go through `storage_errors()` (in `routers/agent.py`) so they become 503s, not 500s.
- Blocking code (DB, S3) in `async` routes runs through `asyncio.to_thread`.
- New course routes need an access check: `owned_course`, `owned_path` or `owned_run` (any member); `lectured_course` for what TAs may not do. They also take `Settings`, since admins come from config.
- Log new user actions with `team.record`; add the kind to `team.EventKind` and the web's `CourseEvent`.
- Tests stub the seam `auth.course_access`. `tests/test_team_db.py` (marker `database`) runs the SQL against `TEST_DATABASE_URL` and is skipped without it.
- Changing a worker request means changing `worker_contract.py`, `worker_client.py` and `worker/main.py` together.
- The schema is `CREATE ... IF NOT EXISTS` plus `ALTER ... ADD COLUMN IF NOT EXISTS`; run `make db-init` after changing it.
