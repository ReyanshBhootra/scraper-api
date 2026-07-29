"""
Application configuration, loaded from environment variables (or a .env file).
All settings are prefixed with SCRAPER_ when set as environment variables,
e.g. SCRAPER_REQUEST_TIMEOUT=30
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    request_timeout: float = 15.0
    default_delay: float = 1.0
    output_dir: str = "output"
    user_agent: str = "PoliteScraperBot/1.0 (+https://example.com/bot-info)"
    max_concurrent_requests: int = 5
    max_pages_default: int = 100

    model_config = SettingsConfigDict(env_file=".env", env_prefix="SCRAPER_", extra="ignore")


settings = Settings()
