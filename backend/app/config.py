from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    apca_api_key_id: SecretStr = SecretStr("")
    apca_api_secret_key: SecretStr = SecretStr("")
    alpaca_default_feed: Literal["iex"] = "iex"
    alpaca_trading_base_url: Literal[
        "https://paper-api.alpaca.markets", "https://api.alpaca.markets"
    ] = "https://paper-api.alpaca.markets"
    data_dir: Path = ROOT / "data"
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.5-flash-lite"
    sec_user_agent: str = ""
    mcp_server_url: str = "http://127.0.0.1:3000/mcp/"
    ai_max_tool_calls: int = Field(default=8, ge=1, le=12)
    ai_turn_timeout: int = Field(default=150, ge=30, le=240)
    e2b_api_key: SecretStr = SecretStr("")
    redis_url: str = "redis://127.0.0.1:6379/0"
    internal_api_url: str = "http://127.0.0.1:3000"
    sandbox_timeout: int = Field(default=180, ge=60, le=300)

    @field_validator("mcp_server_url")
    @classmethod
    def local_mcp_only(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("The MCP server must be on local loopback HTTP.")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("MCP URLs cannot include credentials, queries or fragments.")
        return value

    @property
    def configured(self) -> bool:
        return bool(self.apca_api_key_id.get_secret_value() and self.apca_api_secret_key.get_secret_value())

    @property
    def headers(self) -> dict[str, str]:
        return {
            "APCA-API-KEY-ID": self.apca_api_key_id.get_secret_value(),
            "APCA-API-SECRET-KEY": self.apca_api_secret_key.get_secret_value(),
        }
