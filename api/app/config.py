from datetime import date

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://library:changeme@localhost:55432/aleksandr_alekseenko"
    db_schema: str = "aleksandr_alekseenko"
    secret_key: str = "changeme"

    # Пул соединений с базой на один процесс сервиса: параметры опыта с настройкой.
    db_pool_size: int = 10
    db_max_overflow: int = 10

    # Правила выдачи: срок в днях и штраф в рублях за каждый день просрочки.
    loan_days: int = 14
    fine_per_day: int = 10

    max_file_bytes: int = 10 * 1024 * 1024

    s3_endpoint: str = "http://localhost:9000"
    s3_public_endpoint: str = "http://localhost:9000"
    s3_access_key: str = "library"
    s3_secret_key: str = "changeme123"
    s3_bucket: str = "aleksandr-alekseenko-files"
    s3_region: str = "us-east-1"
    file_link_seconds: int = 300

    # Дата, относительно которой строится наполнение. Фиксирована, чтобы
    # повторный запуск давал те же данные.
    seed_base_date: date = date(2026, 10, 1)


settings = Settings()
