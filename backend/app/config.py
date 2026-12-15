"""Application settings, loaded from the project-root `.env` file."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime configuration. Values come from environment variables or `.env`."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        env_prefix="JOBPILOT_",
        extra="ignore",
    )

    app_name: str = "JobPilot"
    version: str = "0.1.0"
    db_path: Path = PROJECT_ROOT / "data" / "jobpilot.db"
    output_dir: Path = PROJECT_ROOT / "output"
    cv_dir: Path = PROJECT_ROOT / "cv"
    cors_origins: list[str] = ["http://localhost:5173"]
    # Folder holding latexmk.exe, if it is not on PATH (MiKTeX installs per user by default).
    latex_bin_dir: Path | None = None
    latex_timeout_s: int = 180
    # Claude Code headless (`claude -p`). Name on PATH or a full path to the executable.
    claude_bin: str = "claude"
    claude_timeout_s: int = 300
    claude_model: str | None = None
    # LangGraph checkpoints live next to the app database.
    checkpoint_path: Path = PROJECT_ROOT / "data" / "checkpoints.db"
    # Working folder for `claude -p`: empty, so no project CLAUDE.md is loaded into prompts.
    claude_workdir: Path = PROJECT_ROOT / "data" / "claude_work"
    # Hunter.io (free tier). The key is a secret: never logged, sent only as a header.
    hunter_api_key: SecretStr | None = None
    hunter_base_url: str = "https://api.hunter.io/v2"
    # Minimum Hunter confidence for an email we keep (besides status "valid").
    hunter_min_confidence: int = 90
    # By default Hunter also runs when the JD names an application email, to find named
    # HR people. True saves that credit (the JD email is then the only HR contact).
    hunter_skip_if_jd_email: bool = False
    # n8n (local). The create-draft webhook makes a Gmail draft; it never sends.
    n8n_base_url: str = "http://localhost:5678"
    n8n_create_draft_path: str = "/webhook/create-draft"
    n8n_notify_path: str = "/webhook/notify"
    # "Check now" asks the Gmail alerts workflow to run at once through this webhook.
    n8n_check_alerts_path: str = "/webhook/check-alerts"
    # Shared secret for both directions: n8n -> backend ingest and backend -> n8n webhooks.
    # Sent as the X-JobPilot-Secret header. When unset, the ingest endpoints accept any
    # local caller (the API only listens on localhost).
    n8n_webhook_secret: SecretStr | None = None
    # StepStone alert emails only hold click-tracking links. When true, the ingest reads
    # where the job-title links point (Location header only, never the job page).
    alert_resolve_stepstone: bool = True
    # Email yourself (through n8n) when a job waits on you: needs_jd, needs_input, review.
    notify_enabled: bool = True
    # Where the job links in notifications point.
    frontend_base_url: str = "http://localhost:5173"
    http_timeout_s: float = 20.0
    # Headless Chromium (Playwright) for job and careers pages that need JavaScript.
    browser_enabled: bool = True
    browser_timeout_s: float = 30.0
    # Read new jobs' pages right after they arrive (no Claude), so the board shows full
    # titles and companies and the filter can read the job text. Pause between pages.
    prefetch_enabled: bool = True
    prefetch_delay_s: float = 3.0
    prefetch_max_per_run: int = 40

    @property
    def n8n_secret(self) -> str | None:
        if self.n8n_webhook_secret is None:
            return None
        return self.n8n_webhook_secret.get_secret_value().strip() or None

    @property
    def master_cv_dir(self) -> Path:
        return self.cv_dir / "master"

    @property
    def projects_dir(self) -> Path:
        return self.cv_dir / "projects"

    @property
    def facts_path(self) -> Path:
        return self.cv_dir / "facts.yaml"

    @property
    def profile_path(self) -> Path:
        return self.cv_dir / "profile.yaml"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.db_path.as_posix()}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
