from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SavedSearchWrite(BaseModel):
    name: str = Field(max_length=80)
    query: str = Field(default="", max_length=500)
    filters: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be empty")
        return value

    @field_validator("query")
    @classmethod
    def _query(cls, value: str) -> str:
        return value.strip()


class SavedSearchRename(BaseModel):
    name: str = Field(max_length=80)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be empty")
        return value


class SavedSearchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    query: str
    filters: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None
