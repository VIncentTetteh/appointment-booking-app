from pydantic import BaseSettings, PostgresDsn
from typing import Optional

class Settings(BaseSettings):
    APP_NAME: str = "appointments"
    ENV: str = "development"
    DATABASE_URL: PostgresDsn
    JWT_SECRET: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    PAYSTACK_SECRET: Optional[str] = None
    PAYSTACK_BASE: str = "https://api.paystack.co"
    SMS_PROVIDER_API_KEY: Optional[str] = None
    TIMEZONE: str = "Africa/Accra"
    COMMISSION_PERCENT: float = 10.0

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

settings = Settings()
