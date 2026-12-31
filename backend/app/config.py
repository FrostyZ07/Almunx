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

    model_agent: str = "gemini-3.5-flash-lite"
    model_verify: str = "gemini-3.5-flash-lite"
    model_label: str = "gemini-3.5-flash-lite"
    model_rank: str = "gemini-3.5-flash-lite"
    model_judge: str = "gemini-3.8-flash"


@lru_cache
def get_settings() -> Settings:
    return Settings()
