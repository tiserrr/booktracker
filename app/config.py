from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BT_")

    database_url: str = "sqlite:////data/books.db"
    secret_key: str
    data_dir: Path = Path("/data")
    secure_cookies: bool = True
    voice_enabled: bool = False
    google_books_api_key: str | None = None
