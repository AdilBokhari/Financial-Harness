from pathlib import Path
from typing import Literal

from pydantic import SecretStr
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

    @property
    def configured(self) -> bool:
        return bool(self.apca_api_key_id.get_secret_value() and self.apca_api_secret_key.get_secret_value())

    @property
    def headers(self) -> dict[str, str]:
        return {
            "APCA-API-KEY-ID": self.apca_api_key_id.get_secret_value(),
            "APCA-API-SECRET-KEY": self.apca_api_secret_key.get_secret_value(),
        }
