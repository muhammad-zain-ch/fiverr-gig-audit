from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

import os

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseModel):
    ollama_host: str
    ollama_model: str
    ollama_max_retries: int
    ollama_timeout_seconds: int
    niche_max_length: int
    keyword_count_min: int
    keyword_count_max: int
    output_dir: Path
    log_dir: Path
    workbook_path: Path
    workbook_keep_vba: bool
    workbook_backup_directory: Path
    fiverr_search_url: str = "https://www.fiverr.com/search/gigs"
    fiverr_headless: bool = True
    playwright_headless: bool = True
    fiverr_navigation_timeout_ms: int = 15000
    fiverr_typing_delay_ms: int = 80
    debug_dir: Path = Field(default_factory=lambda: Path("logs/debug"))
    playwright_use_persistent_profile: bool = False
    playwright_profile_dir: Path = Field(default_factory=lambda: Path(".playwright-profile"))
    playwright_browser_channel: str = "chrome"
    playwright_proxy_server: str | None = None
    playwright_proxy_username: str | None = None
    playwright_proxy_password: str | None = None
    playwright_proxy_pool: list[str] = Field(default_factory=list)
    playwright_locale: str = "en-US"
    playwright_timezone_id: str | None = None
    seed_query_delay_min_seconds: float = 3.0
    seed_query_delay_max_seconds: float = 8.0


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_settings() -> Settings:
    load_dotenv(BASE_DIR / ".env")
    return Settings(
        ollama_host=os.getenv("OLLAMA_HOST", "http://localhost:11434"),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3"),
        ollama_max_retries=int(os.getenv("OLLAMA_MAX_RETRIES", "3")),
        ollama_timeout_seconds=int(os.getenv("OLLAMA_TIMEOUT_SECONDS", "180")),
        niche_max_length=int(os.getenv("NICHE_MAX_LENGTH", "100")),
        keyword_count_min=int(os.getenv("KEYWORD_COUNT_MIN", "1")),
        keyword_count_max=int(os.getenv("KEYWORD_COUNT_MAX", "50")),
        output_dir=Path(os.getenv("OUTPUT_DIR", "output")),
        log_dir=Path(os.getenv("LOG_DIR", "logs")),
        workbook_path=Path(
            os.getenv("WORKBOOK_PATH", "data/Fiverr_Niche_Audit_Workbook.xlsm")
        ),
        workbook_keep_vba=_parse_bool(os.getenv("WORKBOOK_KEEP_VBA", "true")),
        workbook_backup_directory=Path(
            os.getenv("WORKBOOK_BACKUP_DIRECTORY", "output/backups")
        ),
        fiverr_search_url=os.getenv("FIVERR_SEARCH_URL", "https://www.fiverr.com/search/gigs"),
        fiverr_headless=_parse_bool(os.getenv("FIVERR_HEADLESS", "true")),
        playwright_headless=_parse_bool(os.getenv("PLAYWRIGHT_HEADLESS", "true")),
        fiverr_navigation_timeout_ms=int(os.getenv("FIVERR_NAVIGATION_TIMEOUT_MS", "15000")),
        fiverr_typing_delay_ms=int(os.getenv("FIVERR_TYPING_DELAY_MS", "80")),
        debug_dir=Path(os.getenv("DEBUG_DIR", "logs/debug")),
        playwright_use_persistent_profile=_parse_bool(
            os.getenv("PLAYWRIGHT_USE_PERSISTENT_PROFILE", "false")
        ),
        playwright_profile_dir=Path(
            os.getenv("PLAYWRIGHT_PROFILE_DIR", ".playwright-profile")
        ),
        playwright_browser_channel=os.getenv("PLAYWRIGHT_BROWSER_CHANNEL", "chrome"),
        playwright_proxy_server=os.getenv("PLAYWRIGHT_PROXY_SERVER") or None,
        playwright_proxy_username=os.getenv("PLAYWRIGHT_PROXY_USERNAME") or None,
        playwright_proxy_password=os.getenv("PLAYWRIGHT_PROXY_PASSWORD") or None,
        playwright_proxy_pool=[
            server.strip()
            for server in os.getenv("PLAYWRIGHT_PROXY_POOL", "").split(",")
            if server.strip()
        ],
        playwright_locale=os.getenv("PLAYWRIGHT_LOCALE", "en-US"),
        playwright_timezone_id=os.getenv("PLAYWRIGHT_TIMEZONE_ID") or None,
        seed_query_delay_min_seconds=float(os.getenv("SEED_QUERY_DELAY_MIN_SECONDS", "3.0")),
        seed_query_delay_max_seconds=float(os.getenv("SEED_QUERY_DELAY_MAX_SECONDS", "8.0")),
    )
