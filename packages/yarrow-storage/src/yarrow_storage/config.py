from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class StorageSettings(BaseSettings):
    """Object store settings shared by every service that reads or writes files.

    The defaults describe the compose stack (rustfs). On AWS, leave S3_ENDPOINT
    unset so boto3 resolves the regional endpoint, and leave the key pair unset
    so it picks up the task or instance role.
    """

    S3_ENDPOINT: str | None = "http://rustfs:9000"  # None on real AWS
    S3_ACCESS_KEY: str | None = None
    S3_SECRET_KEY: str | None = None
    S3_REGION: str = "us-east-1"
    S3_BUCKET_NAME: str = "yarrow-documents"

    USE_LOCAL_STORAGE: bool = False
    LOCAL_STORAGE_DIR: str = "storage"

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    @field_validator("S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY", mode="before")
    @classmethod
    def _blank_means_unset(cls, value: object) -> object:
        # An env file or a platform console can only say "unset" as an empty
        # string (S3_ACCESS_KEY=). boto3 treats an empty key as an explicit
        # credential, which switches the instance or task role off and makes
        # every request fail, so blank is normalized to None here, once, for
        # every reader of these settings (NFR-23).
        if isinstance(value, str) and not value.strip():
            return None
        return value


storage_settings = StorageSettings()
