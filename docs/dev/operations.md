# Operations

How to run the project locally, what the environment variables do, how the Docker images are built, how the backend is deployed, and what CI does. Locally the `api` and `worker` run in Docker Compose and the web runs on the host (the Docker `web` service is optional, behind the `web` profile). In production the backend (`api` + `worker`) runs on an AWS EC2 host behind CloudFront and the web runs on Vercel.

## Layout

| File | What it holds |
|---|---|
| [Makefile](../../Makefile) | Shortcuts for compose, tests, lint, DB init and prompts sync |
| [compose.yaml](../../compose.yaml) | Local dev stack: bind-mounted sources, hot reload |
| [compose.prod.yaml](../../compose.prod.yaml) | Production backend: `api` (port 80) and `worker`, no `web` |
| [.env.example](../../.env.example) | Every env var, with comments. Copy to `.env` (never commit it) |
| [api/Dockerfile](../../api/Dockerfile) | Targets `dev`, `prod`, `worker-dev`, `worker-prod`, `demo` (see below) |
| [web/Dockerfile](../../web/Dockerfile) | Targets `dev`, `build`, `prod` (Next.js standalone) |
| [scripts/aws/deploy.sh](../../scripts/aws/deploy.sh) | Deploy on the EC2 host |
| [scripts/aws/github-deploy-role.sh](../../scripts/aws/github-deploy-role.sh) | One-time setup of the IAM role the Deploy workflow assumes |
| [scripts/deploy-space.sh](../../scripts/deploy-space.sh) | Upload API and worker to a Hugging Face Docker Space (demo) |
| [.github/workflows/](../../.github/workflows/) | `ci.yml`, `deploy.yml`, `claude-code-review.yml`, `claude.yml`, `docs.yml` |

## Running locally

| Command | What it does |
|---|---|
| `make up` | `docker compose up -d --build`: api on `${API_PORT}` (default 8000, docs at `/docs`), worker internal at `http://worker:8000`, KSE Courses MCP (`mcp`, same image as the api, `app.mcp_server.server:create_app`) on `${MCP_PORT}` (default 8002) |
| `make web` | `cd web && npm run dev:local`: the web on :3000 on the host, with Turbopack ([web/scripts/dev.mjs](../../web/scripts/dev.mjs) passes it the sign-in variables from the root `.env` and `API_URL=http://localhost:${API_PORT}`) |
| `make up-docker` | Everything in Docker, the web too (`docker compose --profile web up --build`; webpack with polling, slow on Windows and macOS) |
| `make down` / `make logs` | Stop the stack / follow logs |
| `make test` | `cd api && uv run pytest` |
| `make lint` | `ruff check` and `ruff format --check` in `api/`, `npm run lint` in `web/` |
| `make db-init` | `python -m app.manage init-db`: create or update the AI Note Taker tables in Aurora (needs `DB_HOST` and AWS credentials) |
| `make prompts-push` / `make prompts-pull` | `python -m app.prompts push` / `pull`: sync prompts with Langfuse |

- The api waits for a healthy worker (`/health`). The web is in the `web` compose profile, off by default: on Windows and macOS every file it compiles crosses Docker Desktop's file share, which the Next.js local-development guide names as the main cause of slow dev compiles.
- `api` and `worker` share the `uploads` volume (`UPLOADS_DIR=/data/uploads`) and mount `~/.aws` for Aurora and S3 (`aws login`; set `AWS_PROFILE` for a non-default profile).
- The API reaches the worker at `WORKER_URL`, the worker reaches the API at `API_URL`. Only the worker calls models (OpenRouter).
- After adding web packages, restart `make web`; for the Docker web, `docker compose --profile web up -d --build -V web`.
- `api/Dockerfile` builds the venv once per flavour (`deps`, `deps-dev`) and copies it into the api and worker stages.

## Environment variables

Defined in [.env.example](../../.env.example); the real values live in `.env`.

| Group | Variables |
|---|---|
| API | `API_PORT`, `PUBLIC_API_URL` (absolute base for links in downloaded notes, including any path prefix) |
| Worker | `PUBLIC_WEB_URL` (the web app's address; lecture notes link their sources to `<web>/api/files?path=…`; empty: plain-text sources) |
| Moodle | `MOODLE_URL`, `MOODLE_TOKEN` |
| Models | `OPENROUTER_API_KEY` (optional; without it syllabus transcription is off), `NOTE_TAKER_MODEL` |
| Sign-in | `API_AUTH_SECRET` (same value for web, api and worker), `PLATFORM_ADMINS` (JSON list of admin emails), `OPEN_COURSE_ACCESS` (test servers only: everyone is an admin), `AUTH_SECRET`, `AUTH_GOOGLE_ID`, `AUTH_GOOGLE_SECRET`, `AUTH_ALLOWED_DOMAINS` |
| Scheduled generation | `KSE_HUB_URL` (default `https://api.kse.today/mcp`), `SCHEDULE_TICK_SECONDS` (worker, 300; 0 off) |
| NotebookLM import | `NOTEBOOKLM_ENABLED` (default off), `GOOGLE_NOTEBOOK_CLIENT_ID`, `GOOGLE_NOTEBOOK_CLIENT_SECRET` (a Web OAuth client; redirect URI `<web origin>/notebooklm/callback`), `GOOGLE_NOTEBOOK_PROJECT` (optional `x-goog-user-project`; leave empty, since quota goes to the OAuth client's project and the header needs each teacher to have `serviceusage.services.use` on it), `NOTEBOOKLM_WORKSPACE_ACCOUNTS` (default off) |
| KSE Courses MCP | `MCP_PORT` (8002), `MCP_PUBLIC_URL` (compose sets it locally), `MCP_REDIRECT_URIS` (Claude's callbacks), `MCP_ALLOW_LOOPBACK_REDIRECTS` (true), `MCP_ALLOWED_HOSTS`, `MCP_CALLS_PER_MINUTE` (60); web: `MCP_ORIGIN` (where `next.config.ts` forwards `/mcp` and the OAuth paths; defaults to the MCP's CloudFront URL on Vercel production, empty elsewhere: no forwarding); signs in with `AUTH_GOOGLE_ID`, `AUTH_GOOGLE_SECRET`, `AUTH_ALLOWED_DOMAINS`. See [mcp.md](mcp.md) |
| AWS | `AWS_REGION`, `S3_BUCKET`, `DB_HOST`, `DB_NAME` (Aurora uses IAM auth) |
| Langfuse | `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`, `LANGFUSE_TRACING` (traces every model call with user, session and cost; attached PDFs are never sent, text prompts are); `ENVIRONMENT` is the Langfuse environment (`production` in `compose.prod.yaml`) |
| Lecture notes | `LECTURE_NOTES_MODEL`, `LECTURE_NOTES_REVIEWER_MODEL`, `LECTURE_NOTES_MAX_CHARS`, `LECTURE_NOTES_MAX_RENDERS`, `LECTURE_NOTES_CONCURRENCY`, `LECTURE_NOTES_WEB` (default on), `LECTURE_NOTES_SEARCH_MODEL` (empty: `OPENROUTER_MODEL`), `LECTURE_NOTES_MAX_SEARCHES` (6), `LECTURE_NOTES_MAX_IMAGES` (4) |

Compose sets `ENVIRONMENT=local`, `CORS_ORIGINS`, `UPLOADS_DIR`, `WORKER_URL` and `API_URL` itself. The web container gets the sign-in variables plus `AUTH_URL` and `AUTH_TRUST_HOST` from compose.

## Deployment

Every push to `main` whose CI passes is deployed by [deploy.yml](../../.github/workflows/deploy.yml) (GitHub environment `production`):

1. It resolves the commit, then assumes the IAM role in the `production` environment variable `AWS_DEPLOY_ROLE_ARN` through GitHub OIDC (no AWS keys in GitHub). The role trusts only this repo's `production` environment (the OIDC subject `repo:1butenko@193812716/kse-ai-notes-taker@1385542116:environment:Production`: the repo uses GitHub's immutable subjects, and the environment is spelled `Production`; the script reads the prefix from GitHub) and may only run `AWS-RunShellScript` on the instance and read the result. [github-deploy-role.sh](../../scripts/aws/github-deploy-role.sh) creates it.
2. It builds the `prod` and `worker-prod` images (layers cached in GitHub Actions, `type=gha`) and pushes them to GHCR as `ghcr.io/1butenko/kse-notes-api:<sha>` and `ghcr.io/1butenko/kse-notes-worker:<sha>`. The packages must be public, so the instance pulls them without credentials.
3. Over `aws ssm send-command` it checks out the commit in `/opt/kse-notes` and runs `deploy.sh <sha>`, waits (up to 30 minutes), prints the output and fails if the command fails.
4. It polls `https://<cloudfront>/health` until `commit` equals the deployed SHA.

Deploys run one at a time (concurrency group `deploy-production`); a newer one waits instead of cancelling. **Roll back**: Actions → Deploy → Run workflow with an older commit, tag or branch as `ref`. The `production` environment only allows the `main` branch; add required reviewers there to gate deploys.

`deploy.sh` exports `GIT_SHA` (the checked-out commit); `compose.prod.yaml` passes it to the `api`, and `/health` returns it as `commit` (empty locally).

By hand, run `sudo /opt/kse-notes/scripts/aws/deploy.sh [ref]` on the EC2 host (default ref `main`), for example through SSM Session Manager. It fetches, checks out the ref, refreshes `.env` (see below), then sets `IMAGE_TAG=<sha>`, pulls the images and runs `docker compose -f compose.prod.yaml up -d --no-build --remove-orphans`. When the registry has no images for the commit (one the workflow never built), it builds them on the instance instead, which takes much longer on the small host. It then prunes images and build cache older than a week. Production containers restart `unless-stopped`, log to json-file (20 MB x 5) and use the instance role for AWS credentials instead of `~/.aws`. CloudFront forwards HTTPS to port 80 of the `api` container. The `mcp` service (KSE Courses MCP) listens on port 8002 and needs its own CloudFront distribution (caching off, `Authorization` forwarded) and `MCP_PUBLIC_URL`; see [mcp.md](mcp.md).

## Deployment: secrets

On the AWS instance, `.env` comes from the SSM SecureString parameter `/kse-notes/env` (override the name with `ENV_PARAMETER`). [deploy.sh](../../scripts/aws/deploy.sh) fetches it on every run and replaces `/opt/kse-notes/.env` (mode 600) before starting the containers. Change secrets in the parameter, then redeploy; manual edits to `.env` are overwritten.

## Docker: API image

[Dockerfile](../../api/Dockerfile) builds from `python:3.12-slim` (matches `api/.python-version`) and copies `uv` from `ghcr.io/astral-sh/uv:0.9`. Do not raise it to 3.15 yet: `zstandard` has no 3.15 wheel and the slim image has no gcc, so the build fails. `api/pyproject.toml` allows `>=3.12`.

| Target | Used by |
|---|---|
| `dev`, `prod` | `api` (dev: all deps, reload; prod: no dev deps, non-root) |
| `worker-dev`, `worker-prod` | `worker`: the API image plus Quarto (typesets the notes PDF with Typst). A warm-up render at build time fails the build if Quarto or fonts are broken |
| `demo` | API and worker in one container on port 7860 (Hugging Face Space); keep it the last stage |

[web/Dockerfile](../../web/Dockerfile) builds from `node:26-alpine`.

## CI: Dependabot version updates

[dependabot.yml](../../.github/dependabot.yml) configures version updates. Security updates are enabled in the repository settings and open PRs regardless of this schedule.

| Ecosystem | Directory | Schedule | Grouping | Commit prefix |
|---|---|---|---|---|
| `uv` | `/api` | weekly, Monday | minor and patch in one PR (`api-minor-and-patch`) | `deps(api)` |
| `npm` | `/web` | weekly, Monday | minor and patch in one PR (`web-minor-and-patch`) | `deps(web)` |
| `docker` | `/api`, `/web` | monthly | none | `deps(docker)` |
| `github-actions` | `/` | monthly | all actions in one PR (`actions`) | `deps(actions)` |

The `docker` entry ignores minor and major updates of the `python` image, so it stays on 3.12 (see Docker: API image); patch-level updates still come.

`uv` and `npm` allow at most 5 open PRs each. Major updates for them arrive as separate PRs, except `@types/node`: its major updates are ignored so the types stay on Node 24 (`web/package.json` has `@types/node` `^24`; the `dependabot.yml` comment still says `node:24`, but `web/Dockerfile` now builds from `node:26-alpine`). After merging a web dependency change, rebuild the web container (`docker compose up -d --build -V web`).

## CI: Claude code review

[claude.yml](../../.github/workflows/claude.yml) runs Claude Code on issue and PR comments, reviews, and new or assigned issues. [claude-code-review.yml](../../.github/workflows/claude-code-review.yml) runs the `claude-review` job on pull requests. It is skipped for PRs opened by `dependabot[bot]`, because those runs have no repository secrets and the job would always fail. It is also skipped for commits pushed by `github-actions[bot]` (the Docs workflow's docs commits), because the action refuses bot actors.

## CI: Docs workflow

[docs.yml](../../.github/workflows/docs.yml) runs Claude Code (`claude -p`, model `claude-sonnet-5-5`, max 100 turns) with the prompt in [docs.md](../../.github/prompts/docs.md). It installs Node 22 and `@anthropic-ai/claude-code`, and authenticates with `ANTHROPIC_API_KEY` or, if that is empty, `CLAUDE_CODE_OAUTH_TOKEN`.

| Trigger | Mode | What happens |
|---|---|---|
| Pull request opened, updated, reopened or marked ready | `pr` | Updates the docs the PR's code changes affect, writes `docs/dev/changes/<date>-pr<number>.md`, commits to the PR branch |
| Monday 06:00 UTC, or manual run | `audit` | Checks every maintained doc against the branch's code, fills stub docs, opens or updates the PR `docs/audit-<branch>` |

- Skipped for draft PRs, Dependabot PRs and PRs from forks (no secrets), and for PRs that only change docs.
- Claude may only edit the maintained docs (`DOC_PATHS` in the workflow); a step reverts anything else before the commit.
- The docs commit (author `github-actions[bot]`) triggers the PR workflows again. `docs.yml` and `claude-code-review.yml` skip runs whose actor is `github-actions[bot]`, so it does not loop; other checks, such as CI, run on it as usual.
- One run per PR at a time; a new push cancels the running one.
