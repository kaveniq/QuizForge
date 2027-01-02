from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from quizforge.domain.enums import JudgeMode

DEFAULT_DATA_DIR = Path("./data")
DATABASE_FILENAME = "quizforge.db"
DEFAULT_DATABASE_URL = f"sqlite:///./{DEFAULT_DATA_DIR.as_posix()}/{DATABASE_FILENAME}"
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    llm_base_url: str = "https://api.deepseek.com"
    llm_api_key: SecretStr = Field(default_factory=lambda: SecretStr(""))
    llm_model: str = "deepseek-chat"
    llm_timeout_seconds: float = Field(default=120, gt=0)
    llm_max_retries: int = Field(default=1, ge=0)
    llm_temperature: float = Field(default=0.1, ge=0, le=0.3)
    extraction_model: str = ""
    extraction_max_concurrency: int = Field(default=4, ge=1)
    extraction_rule_first: bool = True
    extraction_llm_max_retries: int = Field(default=2, ge=0)
    extract_chunk_chars: int = Field(default=6000, gt=0)
    extract_chunk_overlap: int = Field(default=200, ge=0)
    pipeline_strip_headers_footers: bool = True
    pipeline_stitch_broken_lines: bool = True
    pipeline_merge_detached_answers: bool = True
    pipeline_header_footer_min_repeat: int = Field(default=3, ge=2)
    database_url: str = DEFAULT_DATABASE_URL
    db_busy_timeout_ms: int = Field(default=15000, ge=0)
    data_dir: Path = DEFAULT_DATA_DIR
    max_upload_mb: int = Field(default=10, gt=0)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    cors_origins: str = "http://localhost:5173"
    subjective_judge_mode: Literal[JudgeMode.AI, JudgeMode.SELF_EVAL] = JudgeMode.AI
    frontend_dist_dir: Path = Path("frontend/dist")
    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8000, ge=1, le=65535)
    startup_timeout_seconds: float = Field(default=30, gt=0)
    eval_default_dataset_dir: str = ""
    eval_default_output_dir: Path = Path("eval_reports")
    eval_default_concurrency: int = Field(default=1, ge=1)
    eval_default_mode: Literal["offline", "e2e"] = "offline"
    eval_default_target_module: str = "quizforge.eval_adapter"

    @property
    def frontend_dist_path(self) -> Path:
        return (PROJECT_ROOT / self.frontend_dist_dir).resolve()

    @field_validator("log_level", mode="before")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def validate_settings(self) -> Self:
        if self.extract_chunk_overlap >= self.extract_chunk_chars:
            raise ValueError("EXTRACT_CHUNK_OVERLAP 必须小于 EXTRACT_CHUNK_CHARS")
        if self.data_dir != DEFAULT_DATA_DIR and "database_url" not in self.model_fields_set:
            self.database_url = f"sqlite:///{(self.data_dir / DATABASE_FILENAME).as_posix()}"
        return self

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def log_file(self) -> Path:
        return self.logs_dir / "app.log"


@lru_cache
def load_settings() -> Settings:
    return Settings()
