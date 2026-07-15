"""Конфигурация приложения (pydantic-settings, читается из env / .env)."""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- База данных ---
    database_url: str = "postgresql+asyncpg://olma:olma@localhost:5432/olma"

    # --- Mikrotik REST API ---
    mikrotik_base_url: str = "https://10.6.149.1"
    mikrotik_user: str = "olma-svc"
    mikrotik_password: str = ""
    mikrotik_verify_ssl: bool = False
    mikrotik_address_list: str = "olma-stores"
    mikrotik_timeout: float = 10.0

    # --- Баланс / пороги ---
    # Баланс = остаток интернета (по умолчанию в МБ). Ниже порога → статус "low".
    balance_low_threshold: float = 500.0
    balance_unit: str = "MB"

    # --- Сервис OD (источник списка магазинов) ---
    od_base_url: str = ""
    od_api_key: str = ""

    # --- Telegram ---
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # --- Планировщик ---
    poll_interval_minutes: int = 15

    # --- Авторизация ---
    session_secret: str = "change-me-in-production"
    bootstrap_admin_username: str = "admin"
    bootstrap_admin_password: str = "admin"
    bootstrap_admin_email: str = "admin@olma.local"


@lru_cache
def get_settings() -> Settings:
    return Settings()
