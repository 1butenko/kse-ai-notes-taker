from functools import lru_cache
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, urlsplit, urlunsplit

from pydantic import AfterValidator
from pydantic_settings import BaseSettings, SettingsConfigDict


def validate_public_api_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or any(char.isspace() for char in value)
        or any(c in value for c in '<>"\\')
    ):
        raise ValueError(
            "PUBLIC_API_URL must be an HTTP(S) base URL without credentials, query or fragment"
        )
    try:
        _ = parsed.port
    except ValueError as error:
        raise ValueError("Invalid PUBLIC_API_URL port") from error
    path = quote(parsed.path.rstrip("/"), safe="/%:@-._~!$&'*+,;=")
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


PublicAPIURL = Annotated[str, AfterValidator(validate_public_api_url)]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    app_name: str = "kse-ai-notes-taker"
    environment: str = "local"
    # Commit the running code was built from; deploy.sh sets it, /health reports it.
    git_sha: str = ""
    cors_origins: list[str] = ["http://localhost:3000"]
    cors_origin_regex: str | None = None
    uploads_dir: Path = Path("uploads")
    moodle_url: str
    moodle_token: str
    public_api_url: PublicAPIURL = "http://localhost:8000"
    worker_url: str = "http://localhost:8001"
    # Signs the tokens the web (for signed-in teachers) and the worker send (app/auth.py).
    api_auth_secret: str = ""
    # Who may work on a course (app/auth.py). Admins have a lecturer's rights on every course,
    # as JSON: PLATFORM_ADMINS=["a@kse.org.ua"].
    platform_admins: list[str] = []
    # Test environments only: every signed-in user is an admin of every course.
    open_course_access: bool = False
    # Course members are added by email; only these domains (the web's AUTH_ALLOWED_DOMAINS).
    member_email_domains: list[str] = ["kse.org.ua"]
    # KSE Hub's MCP server: teachers' timetables for scheduled generation (app/kse_hub.py).
    kse_hub_url: str = "https://api.kse.today/mcp"
    # Import a course's materials into NotebookLM (app/notebooklm.py), off by default: Google's
    # Notebook API is a preview for personal Google accounts only. Needs a Google Cloud project
    # with notebook.googleapis.com enabled and a Web OAuth client whose redirect URI is
    # <web origin>/notebooklm/callback.
    notebooklm_enabled: bool = False
    google_notebook_client_id: str = ""
    google_notebook_client_secret: str = ""
    # Optional quota project (the x-goog-user-project header). Leave empty: calls made with this
    # app's OAuth client count against the client's project, and the header would need every
    # teacher's account to hold serviceusage.services.use on the project.
    google_notebook_project: str = ""
    notebook_api_url: str = "https://notebook.googleapis.com"
    # Let Google Workspace accounts (such as @kse.org.ua) connect: turn on once the API supports
    # them; until then it answers 403 WORKSPACE_ACCOUNT_NOT_SUPPORTED.
    notebooklm_workspace_accounts: bool = False

    @property
    def notebooklm_ready(self) -> bool:
        return bool(
            self.notebooklm_enabled
            and self.google_notebook_client_id
            and self.google_notebook_client_secret
        )

    # The KSE Courses MCP server (app/mcp_server), a separate process: students and teachers
    # connect Claude to their courses. Its public base URL, as Claude reaches it (no path):
    # the MCP endpoint is <MCP_PUBLIC_URL>/mcp.
    mcp_public_url: str = "http://localhost:8002"
    # Where the MCP's OAuth may send a user back after sign-in. Dynamic client registration is
    # open, so only these exact URIs are accepted, plus loopback addresses when allowed (Claude
    # Code, the MCP Inspector).
    mcp_redirect_uris: list[str] = [
        "https://claude.ai/api/mcp/auth_callback",
        "https://claude.com/api/mcp/auth_callback",
    ]
    mcp_allow_loopback_redirects: bool = True
    # More Host headers the MCP accepts besides MCP_PUBLIC_URL's, e.g. the origin's own name
    # when a proxy forwards it, as JSON: MCP_ALLOWED_HOSTS=["origin.example.com"].
    mcp_allowed_hosts: list[str] = []
    # Calls one user may make per minute (per MCP process).
    mcp_calls_per_minute: int = 60
    # Google sign-in for the MCP: the web's OAuth client (add <MCP_PUBLIC_URL>/oauth/google/callback
    # to its redirect URIs) and the Workspace domains it accepts (comma-separated, like the web).
    auth_google_id: str = ""
    auth_google_secret: str = ""
    auth_allowed_domains: str = "kse.org.ua"

    def allowed_domains(self) -> set[str]:
        return {d.strip().lower() for d in self.auth_allowed_domains.split(",") if d.strip()}

    def is_admin(self, email: str | None) -> bool:
        if self.open_course_access:
            return True
        return bool(email) and email.lower() in {a.strip().lower() for a in self.platform_admins}

    # AI Note Taker storage (app/routers/agent.py): Aurora PostgreSQL rows, S3 files.
    aws_region: str = "eu-central-1"
    s3_bucket: str = ""
    # Aurora PostgreSQL (express configuration): IAM authentication only, no password.
    db_host: str = ""
    db_port: int = 5432
    db_name: str = "postgres"
    db_user: str = "postgres"

    # Langfuse Prompt Management (app/prompts.py). Empty keys: use the local prompts/*.md files.
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = "https://cloud.langfuse.com"
    # Trace every model call, with its user, session and cost (app/tracing.py). Attached PDFs are
    # never sent, but text prompts are (readings the agent read, page transcripts): turn this
    # off when nothing may leave the app.
    langfuse_tracing: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
