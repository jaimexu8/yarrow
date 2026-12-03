from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

Environment = Literal["development", "staging", "production"]


class DatabaseSettings(BaseSettings):
    """Connection settings shared by every service that talks to Postgres."""

    # NFR-23. Which kind of deployment this process belongs to. Lives here
    # because every service (backend, worker) already loads these settings.
    # "development" accepts the defaults below and the sample accounts;
    # "staging" and "production" refuse to start with them (see deployment.py).
    ENVIRONMENT: Environment = "development"

    POSTGRES_USER: str = "yarrow"
    POSTGRES_PASSWORD: str = "yarrow_password"
    POSTGRES_DB: str = "yarrow"
    POSTGRES_HOST: str = "postgres"
    POSTGRES_PORT: str = "5432"

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    @field_validator("ENVIRONMENT", mode="before")
    @classmethod
    def _normalize_environment(cls, value: object) -> object:
        # "Production" and " production " mean production; anything that is
        # not one of the three names is rejected rather than read as
        # development.
        return value.strip().lower() if isinstance(value, str) else value

    @property
    def async_url(self) -> URL:
        return self._url("postgresql+asyncpg")

    @property
    def sync_url(self) -> URL:
        return self._url("postgresql+psycopg2")

    def _url(self, driver: str) -> URL:
        # A URL object, never a formatted string. URL.create takes each part
        # as it is, so a password containing "@", "/", ":" or "%" connects
        # instead of being misread as part of the address, and str() of the
        # result masks the password. Hand this object to the engine as it
        # is: do not interpolate it into a string or an Alembic option.
        return URL.create(
            driver,
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_HOST,
            port=int(self.POSTGRES_PORT) if self.POSTGRES_PORT.strip() else None,
            database=self.POSTGRES_DB,
        )


db_settings = DatabaseSettings()
