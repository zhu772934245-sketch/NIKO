from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "LATTE AI System"
    app_env: str = "development"
    storage_backend: str = "local"
    notion_sync_enabled: bool = False
    database_url: str = "sqlite:///./latte_ai.db"
    local_mirror_enabled: bool = True
    local_mirror_database_url: str = "sqlite:///./latte_ai_mirror.db"
    uploads_dir: str = "./uploads"

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    notion_api_key: str = ""
    notion_viral_db_id: str = ""
    notion_content_db_id: str = ""
    notion_operations_db_id: str = ""

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_vision_model: str = "gemma3:27b"

    crawl_worker_token: str = "latte-crawl-local"
    crawl_server_base_url: str = "http://127.0.0.1:8080"
    crawl_worker_name: str = "latte-macmini"
    crawl_platform_filter: str = "xiaohongshu,douyin"
    crawl_poll_interval_seconds: int = 30
    crawl_headless: bool = True
    crawl_profile_root: str = "./crawler_profiles"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    @property
    def operational_local_database_url(self) -> str:
        return self.database_url

    @property
    def local_source_of_truth(self) -> bool:
        return True

    @property
    def effective_storage_backend(self) -> str:
        return "local"

    @property
    def notion_sync_requested(self) -> bool:
        return self.notion_sync_enabled or self.storage_backend.lower().strip() == "notion"

    @property
    def notion_sync_configured(self) -> bool:
        return bool(self.notion_api_key and self.notion_viral_db_id and self.notion_content_db_id)

    @property
    def notion_operations_sync_configured(self) -> bool:
        return bool(self.notion_sync_requested and self.notion_api_key and self.notion_operations_db_id)

    @property
    def resolved_uploads_dir(self) -> Path:
        return Path(self.uploads_dir).resolve()

    @property
    def resolved_crawl_profile_root(self) -> Path:
        return Path(self.crawl_profile_root).resolve()


@lru_cache
def get_settings() -> Settings:
    return Settings()
