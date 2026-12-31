from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Settings from environment variables, or the root .env file on a developer machine.

    Secrets are SecretStr so that printing or logging the settings can't reveal them.
    """

    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    environment: str = "local"
    database_url: SecretStr = SecretStr("")
    gemini_api_key: SecretStr = SecretStr("")
    gemini_eval_api_key: SecretStr = SecretStr("")
    alumnx_mcp_url: SecretStr = SecretStr("")
    dashboard_passcode: SecretStr = SecretStr("")

    model_agent: str = "gemini-3.1-flash-lite"
    model_verify: str = "gemini-3.1-flash-lite"
    model_label: str = "gemini-3.1-flash-lite"
    model_rank: str = "gemini-3.1-flash-lite"
    model_judge: str = "gemini-3.1-flash-lite"
    model_embed: str = "gemini-embedding-2"

    # On the free tier Google may use content to improve its products, so uploads show a warning.
    gemini_free_tier: bool = True

    # Off only in evals, to measure whether the check is worth its cost.
    verify_replies: bool = True

    # Our own cap per model per day, kept under Google's limit. Set from AI Studio's rate limit page.
    daily_model_calls: int = 400
    user_messages_per_minute: int = 6
    user_messages_per_day: int = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
