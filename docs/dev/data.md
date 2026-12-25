# Data

The AI Note Taker's data is in Aurora PostgreSQL (IAM authentication, no password) and S3. The app's own course files (uploads, plans, syllabus) are on disk in the uploads directory. [schema.sql](../../api/app/schema.sql) is applied by `make db-init` (`uv run python -m app.manage init-db`) and is safe to run again.

## Tables

| Table | What it holds |
|---|---|
| `courses` | A course: `title`, `s3_prefix` (generated from `id`), `moodle_course_id`, `course_key` (the uploads folder name), `owner_id` (still written; `course_members` decides access) |
| `materials` | Files fetched from Moodle: section, `s3_key`, `source_url`, `moodle_timemodified`. Unique per course, URL and modified time |
| `course_topics` | A course's Moodle sections: name and summary |
| `sync_runs` | One row per Moodle Note Taker run: `focus`, `status`, `step`, `todos`, `actions`, `report`, `error` |
| `lecture_note_runs` | One row per version of a lecture's notes (below) |
| `users` | Teachers: `google_sub`, `email`, names, `avatar_url`, `last_login_at` |
| `course_members` | Who may work on a course: `course_id`, `email` (lowercase), `role` (`lecturer` or `ta`), `added_by`, `added_at`. By email, so a TA can be added before signing in. A partial unique index allows one lecturer per course |
| `course_events` | The activity log: `course_id`, `actor_id` (null: worker, or before the log), `kind` (`team.EventKind`), `details` jsonb, `created_at` |
| `course_schedules` | Scheduled generation per course (off by default): `enabled`, `mode` (`after_lecture`/`weekly`/`daily`), `weekday` (0 = Mon), `run_at`, `timezone`, `hub_course`, `notify`, `updated_by` (who turned it on; gets the notifications), `lectures_refreshed_at`, `lectures_error` |
| `course_lectures` | The course's lectures read from KSE Hub, `session_id` the plan lecture each was paired with (in order) |
| `scheduled_generations` | One planned generation per lecture: `due_at`, `status` (`pending`, `started`, `skipped`, `failed`, `done`), `run_id`, `reason`, `attempts` |
| `notifications` | In-app notifications: `user_id`, `course_key`, `session_id`, `run_id`, `kind` (`notes_ready`, `notes_failed`, `skipped`; NotebookLM: `notebook_connected`, `notebook_import_started`, `notebook_imported`, `notebook_import_failed`; the check is dropped and re-added by `init-db`), `title`, `detail`, `read_at` |
| `hub_clients`, `hub_oauth_states`, `hub_tokens` | KSE Hub OAuth: the registered client per redirect URI, pending sign-ins (15 min), and each teacher's tokens (encrypted with a key derived from `API_AUTH_SECRET`) |
| `notebook_oauth_states`, `notebook_tokens`, `notebook_imports`, `notebook_sources` | NotebookLM import: pending Google sign-ins (15 min), each teacher's Google tokens and account email (encrypted like Hub's), each import of a course (notebook, counts, skipped files; a `running` row older than 2 h counts as interrupted), and the files uploaded to each notebook with their SHA-256 and `version` (size and mtime, or the notes run's prefix; `source` '' when Google refused it). `notebook_imports.trigger` is `manual` or `auto` (autosync) |
| `mcp_clients`, `mcp_pending`, `mcp_codes`, `mcp_tokens` | KSE Courses MCP sign-in (OAuth server): registered Claude clients, sign-ins in progress (single use), authorization codes, access and refresh tokens. Codes and tokens are SHA-256 hashes; `mcp_tokens.grant_id` ties a refresh token to its access tokens |
| `mcp_course_access` | Per course (`course_key`): `enabled` (off by default), `paused_until`, `excluded` (upload paths and `lecture:<session id>`), `updated_by` |
| `mcp_enrolments` | A user's Moodle course keys as the bot last read them (`course_keys`, `refreshed_at`; 15-minute cache) |
| `mcp_calls` | Audit log, one row per MCP tool call: user, client, course, tool, item or query, role, `ok`. Never content |

`make db-init` fills the new tables once: each `owner_id` becomes the course's lecturer (courses that already have members are skipped), and earlier `sync_runs` and `lecture_note_runs` become `moodle_synced` / `notes_generated` events with no actor. Start over deletes the course's members (`team.clear_members`); its events stay.

### `lecture_note_runs`

- `status`: `running`, `succeeded`, `failed` or `cancelled`. `step`, `todos`, `actions`, `report` and `error` show progress.
- `actions` (here and in `sync_runs`) is a JSON list of `{text, status, detail, todo}`, at most the latest 100 (`MAX_ACTIONS` in `note_taker/progress.py`). `todo` is the todo in progress when the action started; it is missing on older runs.
- `s3_prefix` and `files`: where the published page is and which files it has.
- `readings_fingerprint`: the lecture's readings when the run started (`app.plan.session_fingerprint`).
- `model`, `prompt_versions`, `langfuse_trace_id`, `renders`.
- `kind`: `agent` (written by the model, the default) or `edit` (a teacher's save, rendered without the model).
- `edited_from`: the run an `edit` started from (`ON DELETE SET NULL`). `edited_by`: the `users` row who saved it.
- `motivation` (jsonb, nullable): the motivation scout's decision on the note's opening hook: `needed`, `kind`, `device`, `reason`, `candidates`, `sources`. It is null for edits and for older runs. Run `make db-init` to add the column.
- `trigger`: `manual` (the teacher) or `schedule` (scheduled generation).
- A lecture's current notes are its newest `succeeded` run, found by `course_id`, `session_id` and `started_at`. Older runs stay as earlier versions.

## S3 keys

| Key | Holds |
|---|---|
| `courses/<course-id>/course.json` | Manifest: id, title, created_at |
| `courses/<course-id>/materials/<file-id>/<file-name>` | Files fetched from Moodle |
| `courses/<course-id>/lecture-notes/<session>/<run>/` | A published version: `index.html`, `index_files/`, `assets/*.svg`, `fonts/`, `lecture-notes.css`, `index.qmd` |

Key builders are in [storage.py](../../api/app/storage.py). An edit writes a new `<run>` prefix; a re-render (`rerender.py`) replaces the files under the run's existing prefix.

## Files on disk

`UPLOADS_DIR` (default `uploads/`) holds each course's folder, named by the course key. The API creates it at start. Course layout inside it is set by `routers/uploads.py` and `plan.py`; not described further here yet.

## Browser storage

The notes editor keeps an unsaved edit in `localStorage` under `kse-notes:draft:<run-id>` (`web/src/components/lecture-notes/editor/draft.ts`).
