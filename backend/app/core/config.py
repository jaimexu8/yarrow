from urllib.parse import quote

from pydantic import Field
from pydantic_settings import SettingsConfigDict
from yarrow_db.config import DatabaseSettings


class Settings(DatabaseSettings):
    """Backend settings.

    The Postgres fields and ENVIRONMENT (development, staging or production)
    are inherited from DatabaseSettings, which the worker shares. Many
    defaults below are for local development only; app/core/config_checks.py
    lists the ones a staging or production deployment must replace (NFR-23).
    """

    # NFR-23. The git commit this build was made from, set by whatever builds
    # or deploys the image (the Dockerfile's BUILD_COMMIT argument). Reported
    # by GET /api/v1/health so the release smoke check can confirm that the
    # deployment it is testing is the commit being released. Not a secret.
    BUILD_COMMIT: str | None = None

    VALKEY_HOST: str = "valkey"
    VALKEY_PORT: str = "6379"
    # Valkey logical database for the auth data (token denylist, rate limits).
    # The Celery broker and result backend live on their own databases (1 and 2)
    # so queue traffic never shares a database with the persisted auth keys.
    VALKEY_DB: int = 0
    # Empty for the local compose Valkey, which has no auth. Hosted Redis
    # (Railway and most managed providers) requires one.
    VALKEY_PASSWORD: str = ""
    CELERY_BROKER_URL: str = "redis://valkey:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://valkey:6379/2"

    S3_ENDPOINT: str = "http://rustfs:9000"
    S3_ACCESS_KEY: str = "rustfsadmin"
    S3_SECRET_KEY: str = "rustfsadmin"
    S3_BUCKET_NAME: str = "yarrow-documents"
    USE_LOCAL_STORAGE: bool = False

    # The design document (3.1, option 4) bounds user uploads by total bytes,
    # because a file count says nothing about how many pages it holds.
    STORAGE_QUOTA_BYTES: int = 1024 * 1024 * 1024  # 1 GiB per user
    STORAGE_WARNING_RATIO: float = 0.80
    STORAGE_CRITICAL_RATIO: float = 0.95

    # A job still queued or processing with no update for this long was lost
    # Just over the worker's Celery task_time_limit (3600s)
    JOB_INTERRUPTED_AFTER_SECONDS: int = 65 * 60
    MAX_UPLOAD_BYTES: int = 256 * 1024 * 1024  # 256 MiB per file
    # Resumable uploads (US-80): how long an unfinished upload can be resumed
    # after its last chunk. After that its chunks are swept and it starts over.
    UPLOAD_SESSION_TTL_HOURS: int = 24

    # US-60 batch completion notifications. A batch the browser never sealed
    # (its tab closed mid-upload) counts as sealed once no file has joined it
    # for this long.
    BATCH_SEAL_TIMEOUT_SECONDS: int = 10 * 60
    # A claimed notification not acknowledged within this long (the reply was
    # lost, the tab closed) can be claimed again.
    BATCH_NOTIFICATION_LEASE_SECONDS: int = 60

    SECRET_KEY: str = "supersecretkey_please_change_in_production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440

    # NFR-6. Turn on wherever the app is served over HTTPS: plain-HTTP
    # requests are redirected and browsers are told to always use HTTPS. Off
    # for local development on http://localhost.
    ENFORCE_HTTPS: bool = False

    # Kept for an admin health view; the backend itself never calls inference.
    # Which endpoint the *worker* uses is set in its own Settings.
    INFERENCE_SERVICE_URL: str = "http://gateway:8080/layout-parsing"
    INFERENCE_API_KEY: str = ""

    INFERENCE_HEALTH_TARGETS: list[dict[str, str]] = Field(default_factory=list)
    INFERENCE_HEALTH_TIMEOUT_SECONDS: float = 3.0
    INFERENCE_DEGRADED_LATENCY_MS: int = 1500
    WORKER_PING_TIMEOUT_SECONDS: float = 2.0
    WORKER_DEGRADED_LATENCY_MS: int = 1000
    NODE_STATUS_CACHE_SECONDS: int = 5

    # Outbound email (US-1 verification, US-67 reset). SMTP_HOST unset means
    # "no mail server": nothing is sent, which is what a developer running the
    # backend outside compose gets. Compose points this at Mailpit.
    SMTP_HOST: str | None = None
    # Without a mail server, log the full email body (it contains codes and
    # reset links). For local development only; never enable where logs are
    # kept or shared (NFR-6).
    LOG_EMAIL_BODIES: bool = False
    SMTP_PORT: int = 1025
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_USE_TLS: bool = False
    # Send through Resend's HTTPS API instead of SMTP. When set, it is used and
    # the SMTP_* settings are ignored. For hosts that block outbound SMTP, such
    # as Railway below its Pro plan. EMAIL_FROM must be on a domain verified
    # with Resend.
    RESEND_API_KEY: str = ""
    EMAIL_FROM: str = "Yarrow <no-reply@yarrow.local>"
    VERIFICATION_CODE_TTL_MINUTES: int = 15
    VERIFICATION_MAX_ATTEMPTS: int = 5
    VERIFICATION_RESEND_COOLDOWN_SECONDS: int = 60
    VERIFICATION_MAX_SENDS_PER_HOUR: int = 5

    # Password reset (US-67): how long an emailed link works, and how often a
    # reset email may be sent to one address.
    PASSWORD_RESET_TTL_MINUTES: int = 30
    PASSWORD_RESET_COOLDOWN_SECONDS: int = 60
    PASSWORD_RESET_MAX_PER_HOUR: int = 3

    # Cloud Storage Integrations (US-17)
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    DROPBOX_CLIENT_ID: str = ""
    DROPBOX_CLIENT_SECRET: str = ""

    NEXT_PUBLIC_API_URL: str = "http://localhost:8000"
    NEXT_PUBLIC_APP_URL: str = "http://localhost:3000"

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    @property
    def valkey_url(self) -> str:
        """redis:// URL of the auth database, with the password if one is set.

        The password is percent-encoded so characters such as @ or / in it
        cannot be read as part of the host or path.
        """
        auth = (
            f":{quote(self.VALKEY_PASSWORD, safe='')}@" if self.VALKEY_PASSWORD else ""
        )
        return f"redis://{auth}{self.VALKEY_HOST}:{self.VALKEY_PORT}/{self.VALKEY_DB}"


settings = Settings()
