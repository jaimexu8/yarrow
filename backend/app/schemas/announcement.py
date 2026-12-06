from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AnnouncementWrite(BaseModel):
    message: str = Field(max_length=500)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Message cannot be empty")
        return value


class AnnouncementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    message: str
    author_id: UUID | None = None
    author_name: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
