import os

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    GEMINI_API_KEY: str = ""
    DATABASE_URL: str
    FRONTEND_URL: str = "http://localhost:3000"
    GEMINI_MODELS: str = "gemini-3.5-flash-lite,gemini-flash-lite-latest"
    AUTO_MIGRATE: bool = os.getenv("RENDER") == "true"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
