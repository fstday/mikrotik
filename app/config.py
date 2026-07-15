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

    # --- Доступ к роутерам магазинов (REST) ---
    # ОДИН общий сервисный кред на весь флот. Пароли самих магазинов хранятся в БД
    # для людей и в интеграции не участвуют.
    mikrotik_svc_user: str = "olma-svc"
    mikrotik_svc_password: str = ""
    mikrotik_scheme: str = "http"
    mikrotik_verify_ssl: bool = False
    mikrotik_timeout: float = 15.0

    # --- Баланс ---
    # Остаток интернета в МБ. Ниже порога → статус "low".
    balance_low_threshold: float = 500.0
    balance_unit: str = "MB"
    # Проверка запускается только вручную (кнопкой): каждый прогон — реальные USSD и SMS.
    # Ждём до 5 минут суммарно (20+40+80+160): на живом роутере первая часть ответа
    # приходила за ~25с, но остальные — уже после трёхминутного окна, и проверка
    # ложно сообщала «SMS не пришла». Найденный баланс прерывает ожидание сразу.
    balance_ussd_wait_seconds: float = 20.0
    balance_ussd_retries: int = 4
    balance_ussd_retry_backoff: float = 2.0
    balance_max_concurrency: int = 10

    # --- Шифрование паролей роутеров магазинов ---
    fernet_key: str = ""

    # --- Роль line1: общий кред вместо настоящего пароля магазина ---
    line1_login: str = "1linya"
    line1_password: str = ""

    # --- Ping-мониторинг ---
    ping_interval_seconds: int = 60
    ping_timeout_seconds: float = 1.0
    ping_max_concurrency: int = 50

    # --- Telegram ---
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # --- Авторизация ---
    session_secret: str = "change-me-in-production"
    bootstrap_admin_username: str = "admin"
    bootstrap_admin_password: str = "admin"
    bootstrap_admin_email: str = "admin@olma.local"


@lru_cache
def get_settings() -> Settings:
    return Settings()
