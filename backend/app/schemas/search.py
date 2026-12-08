from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: Literal["confidence"]

    operator: Literal["=", "!=", "<", ">", "<=", ">="]

    value: float = Field(ge=0, le=1)
    valueSource: Literal["value"] = "value"


class RuleGroup(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    combinator: Literal["and", "or"]
    rules: list[Rule | RuleGroup] = Field(min_length=1)
    negate: bool = Field(default=False, alias="not")


class TableCellMatch(BaseModel):
    table_id: UUID
    region_table_id: UUID
    cell_id: UUID
    row: int
    col: int
    row_span: int
    col_span: int
    is_header: bool
    column_header: str | None = None


class SearchSnippet(BaseModel):
    region_id: UUID
    page_number: int
    text: str
    match_start: int
    match_end: int
    edited: bool = False
    source: Literal["text", "table_cell"] = "text"
    table_cell: TableCellMatch | None = None


class SearchHit(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    snippets: list[SearchSnippet] = Field(default_factory=list)


class DocumentSearchMatch(BaseModel):
    """One matching region or table cell inside a single document (US-94)."""

    region_id: UUID
    page_number: int
    cell_id: UUID | None = None


class DocumentSearchResponse(BaseModel):
    """In-document find results: matches in reading order, plus the page list."""

    matches: list[DocumentSearchMatch] = Field(default_factory=list)
    pages: list[int] = Field(default_factory=list)


RuleGroup.model_rebuild()
