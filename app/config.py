from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    host_token: str = Field(default="change-me")
    host_bind: str = Field(default="127.0.0.1")
    host_port: int = Field(default=8787)

    grok_cwd: Path = Field(default_factory=lambda: Path.home() / "Desktop")
    grok_bin: str = Field(default="grok")
    grok_model: str = Field(default="")
    grok_yolo: bool = Field(default=True)
    grok_rules: str = Field(default="")

    max_concurrent_jobs: int = Field(default=1)
    job_timeout_seconds: int = Field(default=0)

    telegram_bot_token: str = Field(default="")
    telegram_allowed_user_ids: str = Field(default="")
    telegram_cwd: str = Field(default="")

    @field_validator("grok_cwd", mode="before")
    @classmethod
    def _expand_cwd(cls, v: object) -> Path:
        p = Path(str(v)).expanduser()
        try:
            return p.resolve()
        except OSError:
            return p.absolute()

    @property
    def telegram_user_ids(self) -> set[int]:
        if not self.telegram_allowed_user_ids.strip():
            return set()
        ids: set[int] = set()
        for part in self.telegram_allowed_user_ids.split(","):
            part = part.strip()
            if part:
                ids.add(int(part))
        return ids

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.telegram_bot_token.strip())

    def resolved_telegram_cwd(self) -> Path:
        if self.telegram_cwd.strip():
            return Path(self.telegram_cwd).expanduser().resolve()
        return self.grok_cwd


@lru_cache
def get_settings() -> Settings:
    return Settings()
