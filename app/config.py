"""Application settings loaded from environment variables or a local .env file."""


from pydantic_settings import BaseSettings, SettingsConfigDict



class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )


    app_name: str = "AuditFlow Agent"
    app_version: str = "0.1.0"
    environment: str = "development"
    log_level: str = "INFO"
    database_url: str = (
        "postgresql+psycopg://postgres:postgres@db:5432/audit_flow"
    )

settings = Settings()