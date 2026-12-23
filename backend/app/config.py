from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

DEMO_EMAIL = "demo@memsearch.test"


class Settings(BaseSettings):
    """Настройки backend из переменных окружения (имена совпадают с .env.example)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "memsearch"
    postgres_user: str = "memsearch"
    postgres_password: str = ""

    redis_url: str = "redis://localhost:6379/0"

    ml_url: str = "http://localhost:8100"  # ML-сервис: векторы, речь, текст в кадре
    storage_dir: str = "storage"  # превью роликов
    public_url: str = "http://localhost:5173"  # адрес сайта для ссылок в письмах
    bot_token: str = ""  # общий секрет сервера и бота (X-Bot-Token), не токен Telegram
    admin_token: str = ""  # X-Admin-Token; пустой — методы администратора закрыты
    telegram_bot_username: str = ""
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_from: str = "MemSearch <no-reply@memsearch.test>"
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = False
    topics_min_clips: int = 20
    # Сайт без входа открывает общую демо-коллекцию (app.seed). Только для показа.
    demo_mode: bool = False
    # Текст в кадре (EasyOCR): пока выключен — субтитры по одному слову дают обрывки.
    use_ocr: bool = False

    @property
    def database_url(self) -> str:
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        ).render_as_string(hide_password=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()
