-- Applied by `uv run python -m app.manage init-db` (`make db-init`). Safe to run more than once.
-- The AI Note Taker's data. The app's courses themselves live in the uploads directory; a row
-- here links one of them (`course_key`, its Moodle course id) to its fetched materials and runs.

CREATE TABLE IF NOT EXISTS courses (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    title      text NOT NULL CHECK (length(btrim(title)) > 0),
    -- The course's index in the S3 bucket. Derived from id, so it can never drift.
    s3_prefix  text GENERATED ALWAYS AS ('courses/' || id::text || '/') STORED UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS courses_created_at_idx ON courses (created_at DESC);

-- The Moodle course a course is synced from.
ALTER TABLE courses ADD COLUMN IF NOT EXISTS moodle_course_id bigint;

-- The app's course key (the uploads folder name) this row belongs to.
ALTER TABLE courses ADD COLUMN IF NOT EXISTS course_key text UNIQUE;

-- Course files fetched from Moodle by the AI Note Taker's `moodle` subagent.
CREATE TABLE IF NOT EXISTS materials (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    course_id           uuid NOT NULL REFERENCES courses (id) ON DELETE CASCADE,
    moodle_module_id    bigint NOT NULL,
    section             int NOT NULL DEFAULT 0,
    section_name        text NOT NULL DEFAULT '',
    name                text NOT NULL,
    mimetype            text NOT NULL DEFAULT '',
    size                bigint NOT NULL DEFAULT 0,
    s3_key              text NOT NULL UNIQUE,
    source_url          text NOT NULL,
    moodle_timemodified bigint NOT NULL DEFAULT 0,
    reason              text NOT NULL DEFAULT '',
    fetched_at          timestamptz NOT NULL DEFAULT now(),
    -- A re-run skips a file that is unchanged in Moodle.
    UNIQUE (course_id, source_url, moodle_timemodified)
);

ALTER TABLE materials ADD COLUMN IF NOT EXISTS section int NOT NULL DEFAULT 0;
ALTER TABLE materials ADD COLUMN IF NOT EXISTS section_name text NOT NULL DEFAULT '';

-- The course's topics: its Moodle sections, saved when the `moodle` subagent lists the course.
CREATE TABLE IF NOT EXISTS course_topics (
    course_id uuid NOT NULL REFERENCES courses (id) ON DELETE CASCADE,
    section   int NOT NULL,
    name      text NOT NULL DEFAULT '',
    summary   text NOT NULL DEFAULT '',
    PRIMARY KEY (course_id, section)
);

-- One row per AI Note Taker run for a course.
CREATE TABLE IF NOT EXISTS sync_runs (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    course_id   uuid NOT NULL REFERENCES courses (id) ON DELETE CASCADE,
    focus       text,
    status      text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'succeeded', 'failed')),
    report      text,
    error       text,
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);

-- What the agent is doing right now, shown while the run is going.
ALTER TABLE sync_runs ADD COLUMN IF NOT EXISTS step text;
-- The agent's todo list [{content, status}] and its latest actions [{text, status, detail}].
ALTER TABLE sync_runs ADD COLUMN IF NOT EXISTS todos jsonb NOT NULL DEFAULT '[]';
ALTER TABLE sync_runs ADD COLUMN IF NOT EXISTS actions jsonb NOT NULL DEFAULT '[]';

CREATE INDEX IF NOT EXISTS sync_runs_course_idx ON sync_runs (course_id, started_at DESC);

-- One row per run of the lecture-notes agent (app/note_taker/lecture_notes) for one lecture.
CREATE TABLE IF NOT EXISTS lecture_note_runs (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    course_id            uuid NOT NULL REFERENCES courses (id) ON DELETE CASCADE,
    -- The lecture: its session id in the course plan, and its label when the run started.
    session_id           text NOT NULL,
    session_label        text NOT NULL DEFAULT '',
    status               text NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'succeeded', 'failed', 'cancelled')),
    step                 text,
    todos                jsonb NOT NULL DEFAULT '[]',
    actions              jsonb NOT NULL DEFAULT '[]',
    report               text,
    error                text,
    -- The published page: courses/<course-id>/lecture-notes/<session>/<run>/ and its files.
    s3_prefix            text,
    files                jsonb NOT NULL DEFAULT '[]',
    -- The lecture's readings when the run started (app.plan.session_fingerprint).
    readings_fingerprint text NOT NULL DEFAULT '',
    model                text,
    -- Langfuse prompt and skill versions the run used ({"prompts": {...}, "skills": {...}}).
    prompt_versions      jsonb NOT NULL DEFAULT '{}',
    langfuse_trace_id    text,
    renders              int NOT NULL DEFAULT 0,
    started_at           timestamptz NOT NULL DEFAULT now(),
    finished_at          timestamptz
);

CREATE INDEX IF NOT EXISTS lecture_note_runs_session_idx
    ON lecture_note_runs (course_id, session_id, started_at DESC);

-- A teacher's edit of a published version (runs.execute_edit) is a run of its own: `agent`
-- runs are written by the model, `edit` runs render the body the editor saved.
ALTER TABLE lecture_note_runs ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'agent';
ALTER TABLE lecture_note_runs
    ADD COLUMN IF NOT EXISTS edited_from uuid REFERENCES lecture_note_runs (id) ON DELETE SET NULL;
-- The motivation scout's decision on the note's opening hook (lecture_notes/motivation.py):
-- {"needed", "kind", "device", "reason", "candidates", "sources"}; null for edits and older runs.
ALTER TABLE lecture_note_runs ADD COLUMN IF NOT EXISTS motivation jsonb;

-- Teachers, signed in with their KSE Google account (the web's Auth.js; app/routers/auth.py).
CREATE TABLE IF NOT EXISTS users (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    google_sub    text NOT NULL UNIQUE,
    email         text NOT NULL UNIQUE,
    first_name    text NOT NULL DEFAULT '',
    last_name     text NOT NULL DEFAULT '',
    avatar_url    text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz
);

-- The teacher who first set the course up. Superseded by course_members (who may work on a
-- course); still written, so older code keeps working after a rollback.
ALTER TABLE courses ADD COLUMN IF NOT EXISTS owner_id uuid REFERENCES users (id);
CREATE INDEX IF NOT EXISTS courses_owner_idx ON courses (owner_id);

-- Who saved an `edit` lecture-notes run.
ALTER TABLE lecture_note_runs ADD COLUMN IF NOT EXISTS edited_by uuid REFERENCES users (id);

-- Who may work on a course (app/auth.py, app/team.py): one lecturer and any number of TAs.
-- By email, so a TA can be added before their first sign-in; emails are stored lowercase.
CREATE TABLE IF NOT EXISTS course_members (
    course_id uuid NOT NULL REFERENCES courses (id) ON DELETE CASCADE,
    email     text NOT NULL CHECK (email = lower(email)),
    role      text NOT NULL CHECK (role IN ('lecturer', 'ta')),
    added_by  uuid REFERENCES users (id),
    added_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (course_id, email)
);

CREATE UNIQUE INDEX IF NOT EXISTS course_members_one_lecturer
    ON course_members (course_id) WHERE role = 'lecturer';
CREATE INDEX IF NOT EXISTS course_members_email_idx ON course_members (email);

-- Each course's owner becomes its lecturer, once: a course that has members is left alone.
INSERT INTO course_members (course_id, email, role)
SELECT c.id, u.email, 'lecturer'
FROM courses c JOIN users u ON u.id = c.owner_id
WHERE NOT EXISTS (SELECT 1 FROM course_members m WHERE m.course_id = c.id);

-- What happened on a course and who did it (the Team tab's activity). `actor_id` is NULL for
-- the worker and for what happened before the log existed.
CREATE TABLE IF NOT EXISTS course_events (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    course_id  uuid NOT NULL REFERENCES courses (id) ON DELETE CASCADE,
    actor_id   uuid REFERENCES users (id),
    kind       text NOT NULL,
    details    jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS course_events_course_idx ON course_events (course_id, created_at DESC);

-- Runs from before the log, by an unknown user. Once: a run already in the log is skipped.
INSERT INTO course_events (course_id, kind, details, created_at)
SELECT r.course_id, 'moodle_synced', jsonb_build_object('run_id', r.id::text), r.started_at
FROM sync_runs r
WHERE NOT EXISTS (
    SELECT 1 FROM course_events e
    WHERE e.course_id = r.course_id AND e.details ->> 'run_id' = r.id::text
);

INSERT INTO course_events (course_id, kind, details, created_at)
SELECT r.course_id, 'notes_generated',
       jsonb_build_object('run_id', r.id::text, 'session_id', r.session_id, 'label', r.session_label),
       r.started_at
FROM lecture_note_runs r
WHERE NOT EXISTS (
    SELECT 1 FROM course_events e
    WHERE e.course_id = r.course_id AND e.details ->> 'run_id' = r.id::text
);

-- What started an agent run: the teacher (`manual`) or the course's schedule (`schedule`).
ALTER TABLE lecture_note_runs ADD COLUMN IF NOT EXISTS trigger text NOT NULL DEFAULT 'manual';

-- Scheduled generation (app/schedule.py): off by default. `after_lecture` writes lecture N+1's
-- notes when lecture N ends; `weekly` writes next week's lectures on `weekday` at `run_at`.
-- `daily` writes each lecture the day before it at `run_at`.
-- Notifications go to `updated_by`, who turned it on (a shared course has no owner).
CREATE TABLE IF NOT EXISTS course_schedules (
    course_id              uuid PRIMARY KEY REFERENCES courses (id) ON DELETE CASCADE,
    enabled                boolean NOT NULL DEFAULT false,
    mode                   text NOT NULL DEFAULT 'weekly',
    weekday                smallint NOT NULL DEFAULT 4 CHECK (weekday BETWEEN 0 AND 6),
    run_at                 time NOT NULL DEFAULT '18:00',
    timezone               text NOT NULL DEFAULT 'Europe/Kyiv',
    -- The course's name in the teacher's KSE Hub schedule.
    hub_course             text,
    notify                 boolean NOT NULL DEFAULT true,
    lectures_refreshed_at  timestamptz,
    lectures_error         text,
    updated_by             uuid REFERENCES users (id),
    updated_at             timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE course_schedules DROP CONSTRAINT IF EXISTS course_schedules_mode_check;
ALTER TABLE course_schedules ADD CONSTRAINT course_schedules_mode_check
    CHECK (mode IN ('after_lecture', 'weekly', 'daily'));

-- The course's lectures from KSE Hub, in order; `session_id` is the plan lecture it matched.
CREATE TABLE IF NOT EXISTS course_lectures (
    course_id  uuid NOT NULL REFERENCES courses (id) ON DELETE CASCADE,
    starts_at  timestamptz NOT NULL,
    ends_at    timestamptz NOT NULL,
    kind       text NOT NULL DEFAULT '',
    room       text NOT NULL DEFAULT '',
    session_id text,
    PRIMARY KEY (course_id, starts_at)
);

-- One planned generation per lecture.
CREATE TABLE IF NOT EXISTS scheduled_generations (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    course_id  uuid NOT NULL REFERENCES courses (id) ON DELETE CASCADE,
    session_id text NOT NULL,
    due_at     timestamptz NOT NULL,
    status     text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'started', 'skipped', 'failed', 'done')),
    run_id     uuid REFERENCES lecture_note_runs (id) ON DELETE SET NULL,
    reason     text,
    attempts   int NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (course_id, session_id)
);

CREATE INDEX IF NOT EXISTS scheduled_generations_due_idx
    ON scheduled_generations (due_at) WHERE status = 'pending';

-- In-app notifications (the dashboard's bell).
CREATE TABLE IF NOT EXISTS notifications (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    course_key text NOT NULL,
    session_id text,
    run_id     uuid REFERENCES lecture_note_runs (id) ON DELETE SET NULL,
    kind       text NOT NULL,
    title      text NOT NULL DEFAULT '',
    detail     text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    read_at    timestamptz
);

CREATE INDEX IF NOT EXISTS notifications_user_idx ON notifications (user_id, created_at DESC);

-- Scheduled notes, plus the NotebookLM import's events (app/notebooklm.py).
ALTER TABLE notifications DROP CONSTRAINT IF EXISTS notifications_kind_check;
ALTER TABLE notifications ADD CONSTRAINT notifications_kind_check CHECK (kind IN (
    'notes_ready', 'notes_failed', 'skipped',
    'notebook_connected', 'notebook_import_started', 'notebook_imported', 'notebook_import_failed'
));

-- KSE Hub (api.kse.today/mcp) sign-in: OAuth with PKCE and dynamic client registration; each
-- teacher connects once. Tokens are encrypted with a key derived from API_AUTH_SECRET.
CREATE TABLE IF NOT EXISTS hub_clients (
    redirect_uri text PRIMARY KEY,
    client_id    text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS hub_oauth_states (
    state        text PRIMARY KEY,
    user_id      uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    verifier     text NOT NULL,
    redirect_uri text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS hub_tokens (
    user_id       uuid PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    -- The registered client the tokens were issued to (hub_clients), needed to refresh them.
    client_id     text NOT NULL,
    access_token  text NOT NULL,
    refresh_token text,
    expires_at    timestamptz,
    connected_at  timestamptz NOT NULL DEFAULT now()
);

-- NotebookLM (Google's Notebook API, app/notebooklm.py): a teacher connects a personal Google
-- account once and imports a course's syllabus and readings into a notebook. Tokens are
-- encrypted with a key derived from API_AUTH_SECRET.
CREATE TABLE IF NOT EXISTS notebook_oauth_states (
    state        text PRIMARY KEY,
    user_id      uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    verifier     text NOT NULL,
    redirect_uri text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS notebook_tokens (
    user_id       uuid PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    -- The Google account connected, shown to the teacher.
    email         text NOT NULL DEFAULT '',
    access_token  text NOT NULL,
    refresh_token text,
    expires_at    timestamptz,
    connected_at  timestamptz NOT NULL DEFAULT now()
);

-- One import of a course's files into the teacher's notebook (notebooks/<id>). Later imports
-- reuse the notebook and add only new or changed files (notebook_sources).
CREATE TABLE IF NOT EXISTS notebook_imports (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    course_id   uuid NOT NULL REFERENCES courses (id) ON DELETE CASCADE,
    user_id     uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    notebook    text,
    -- running | succeeded | failed
    status      text NOT NULL DEFAULT 'running',
    total       integer NOT NULL DEFAULT 0,
    added       integer NOT NULL DEFAULT 0,
    unchanged   integer NOT NULL DEFAULT 0,
    -- [{path, reason}]: files NotebookLM can't take (type, size) or that failed to upload.
    skipped     jsonb NOT NULL DEFAULT '[]',
    error       text,
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);

-- manual (the teacher) or auto (autosync, from the schedule tick).
ALTER TABLE notebook_imports ADD COLUMN IF NOT EXISTS trigger text NOT NULL DEFAULT 'manual';

CREATE INDEX IF NOT EXISTS notebook_imports_course_user_idx
    ON notebook_imports (course_id, user_id, started_at DESC);

CREATE TABLE IF NOT EXISTS notebook_sources (
    notebook  text NOT NULL,
    path      text NOT NULL,
    sha256    text NOT NULL,
    source    text NOT NULL,
    added_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (notebook, path)
);

-- A file's size and mtime, or the notes' run prefix: autosync compares it without reading the
-- content. source '' marks a file Google refused, which autosync doesn't send again unchanged.
ALTER TABLE notebook_sources ADD COLUMN IF NOT EXISTS version text NOT NULL DEFAULT '';
-- KSE Courses MCP (app/mcp_server): Claude connects as an OAuth client; people sign in with their
-- KSE Google account. Tokens and codes are stored as SHA-256 hashes, never in the clear.
CREATE TABLE IF NOT EXISTS mcp_clients (
    client_id  text PRIMARY KEY,
    -- The registration (RFC 7591 client metadata, including any client secret) as JSON.
    info       jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- A sign-in between our /authorize and Google's callback, then the consent page. Single use.
CREATE TABLE IF NOT EXISTS mcp_pending (
    id             text PRIMARY KEY,
    client_id      text NOT NULL REFERENCES mcp_clients (client_id) ON DELETE CASCADE,
    params         jsonb NOT NULL,
    google_verifier text NOT NULL,
    nonce          text NOT NULL,
    -- Set once Google has said who the user is; the consent page then finishes the sign-in.
    user_id        uuid REFERENCES users (id) ON DELETE CASCADE,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS mcp_codes (
    code_hash  text PRIMARY KEY,
    client_id  text NOT NULL REFERENCES mcp_clients (client_id) ON DELETE CASCADE,
    user_id    uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    data       jsonb NOT NULL,
    expires_at timestamptz NOT NULL
);

-- Access and refresh tokens. `grant_id` ties a refresh token to the access tokens it made, so
-- revoking either revokes the whole grant.
CREATE TABLE IF NOT EXISTS mcp_tokens (
    token_hash text PRIMARY KEY,
    kind       text NOT NULL CHECK (kind IN ('access', 'refresh')),
    grant_id   uuid NOT NULL,
    client_id  text NOT NULL REFERENCES mcp_clients (client_id) ON DELETE CASCADE,
    user_id    uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    scopes     text[] NOT NULL DEFAULT '{}',
    resource   text,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS mcp_tokens_grant_idx ON mcp_tokens (grant_id);
CREATE INDEX IF NOT EXISTS mcp_tokens_user_idx ON mcp_tokens (user_id);

-- Whether a course's students may read it through the MCP: off until a teacher turns it on.
-- `paused_until` hides it from students for a while (an exam); `excluded` lists file paths
-- (<course>/reading/<name>) and lecture session ids students must not get.
CREATE TABLE IF NOT EXISTS mcp_course_access (
    course_key   text PRIMARY KEY,
    enabled      boolean NOT NULL DEFAULT false,
    paused_until timestamptz,
    excluded     text[] NOT NULL DEFAULT '{}',
    updated_by   uuid REFERENCES users (id),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

-- Which Moodle courses a user is enrolled in, as the bot last read it.
CREATE TABLE IF NOT EXISTS mcp_enrolments (
    user_id      uuid PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    course_keys  text[] NOT NULL DEFAULT '{}',
    refreshed_at timestamptz NOT NULL DEFAULT now()
);

-- One row per tool call: who, which course, which tool and item. Never the content.
CREATE TABLE IF NOT EXISTS mcp_calls (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    uuid REFERENCES users (id) ON DELETE SET NULL,
    client_id  text,
    course_key text,
    tool       text NOT NULL,
    item       text,
    role       text,
    ok         boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS mcp_calls_course_idx ON mcp_calls (course_key, created_at DESC);
CREATE INDEX IF NOT EXISTS mcp_calls_user_idx ON mcp_calls (user_id, created_at DESC);
