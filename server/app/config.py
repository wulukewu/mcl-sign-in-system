"""Runtime configuration. Everything comes from environment variables."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo


def _int(name: str, default: int) -> int:
    return int(os.getenv(name) or default)


@dataclass
class Config:
    secret_key: str = field(default_factory=lambda: os.getenv("SECRET_KEY", ""))
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR") or "/data"))
    public_url: str = field(
        default_factory=lambda: (os.getenv("PUBLIC_URL") or "http://localhost:8080").rstrip("/")
    )
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo(os.getenv("TZ") or "Asia/Taipei"))

    portal_base: str = field(
        default_factory=lambda: (os.getenv("PORTAL_BASE") or "https://portal.ncu.edu.tw").rstrip("/")
    )
    humansys_base: str = field(
        default_factory=lambda: (os.getenv("HUMANSYS_BASE") or "https://cis.ncu.edu.tw/HumanSys").rstrip("/")
    )
    # Only the browser goes through this proxy; the panel is never affected.
    browser_proxy: str = field(default_factory=lambda: os.getenv("BROWSER_PROXY", ""))
    max_browsers: int = field(default_factory=lambda: _int("MAX_BROWSERS", 2))
    step_timeout: int = field(default_factory=lambda: _int("STEP_TIMEOUT_SECONDS", 20))

    # A punch later than this is reported as missed instead of being submitted.
    grace_minutes: int = field(default_factory=lambda: _int("GRACE_MINUTES", 15))
    max_attempts: int = field(default_factory=lambda: _int("MAX_ATTEMPTS", 3))
    retry_seconds: int = field(default_factory=lambda: _int("RETRY_SECONDS", 30))
    keep_screenshot_days: int = field(default_factory=lambda: _int("KEEP_SCREENSHOT_DAYS", 14))

    default_project: str = field(default_factory=lambda: os.getenv("DEFAULT_PROJECT", "").strip())
    default_content: str = field(default_factory=lambda: os.getenv("DEFAULT_CONTENT", "").strip() or "工讀")

    discord_bot_token: str = field(default_factory=lambda: os.getenv("DISCORD_BOT_TOKEN", ""))

    @property
    def secure_cookie(self) -> bool:
        return self.public_url.startswith("https://")

    @property
    def shots_dir(self) -> Path:
        return self.data_dir / "screenshots"
