from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.config import PublicAPIURL


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    public_api_url: PublicAPIURL = "http://localhost:8000"
    # The web app's address, for links to course files in lecture notes' sources (opened in the
    # app's file viewer, so only course members can read them). Empty: sources are plain text.
    public_web_url: str = ""
    environment: str = "local"
    uploads_dir: Path = Path("uploads")
    openrouter_url: str = "https://openrouter.ai/api/v1"
    openrouter_api_key: str | None = None
    openrouter_model: str = "google/gemini-3.1-flash-lite"
    # Reads book pages whose PDF text garbles formulas or has none; empty turns it off.
    notes_vision_model: str = "google/gemini-3.7-flash"
    # The AI Note Taker agent (app/note_taker); its own variable so it never changes the
    # transcription model above.
    note_taker_model: str = "openai/gpt-5.5"
    # The app's API, which the AI Note Taker uses to fill the course (files, lectures, readings).
    api_url: str = "http://localhost:8000"
    # Signs the worker's calls to the API (app/auth.py); the API's own API_AUTH_SECRET.
    api_auth_secret: str = ""
    quarto_bin: str = "quarto"
    quarto_concurrency: int = 4
    # The lecture-notes agent (app/note_taker/lecture_notes). Empty models use note_taker_model.
    lecture_notes_model: str = ""
    lecture_notes_reviewer_model: str = ""
    lecture_notes_max_renders: int = 12
    # Characters of reading text given to the agent per lecture; the rest is cut.
    lecture_notes_max_chars: int = 400_000
    # Lecture-notes runs at once on this worker.
    lecture_notes_concurrency: int = 2
    # The motivation scout's web access (lecture_notes/web.py): OpenRouter's web search on the
    # search model (empty: openrouter_model), and checked images hot-linked from the web.
    lecture_notes_web: bool = True
    lecture_notes_search_model: str = ""
    lecture_notes_max_searches: int = 6
    lecture_notes_max_images: int = 4
    # Seconds between the clock's calls to the API's POST /schedule/tick (scheduled generation,
    # app/schedule.py); 0 turns the clock off.
    schedule_tick_seconds: int = 300


@lru_cache
def get_worker_settings() -> WorkerSettings:
    return WorkerSettings()
