import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.extraction.rules import RuleConfig


class FieldRead(BaseModel):
    key: str
    label: str
    type: str
    required: bool


class ExportColumnRead(BaseModel):
    key: str
    label: str
    type: str
    level: str  # "document", or "item" (one row per line item)


class SchemaRead(BaseModel):
    key: str
    name: str
    fields: list[FieldRead]
    export_columns: list[ExportColumnRead] = []


class IssueRead(BaseModel):
    code: str
    message: str
    field: str | None
    severity: Literal["error", "warning"]


class ExtractionRequest(BaseModel):
    schema_key: str = "invoice"
    # Optional: without a model only the rule-based reader runs (fast, no LLM needed).
    provider_id: uuid.UUID | None = None
    model: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def _model_with_provider(self):
        if (self.provider_id is None) != (self.model is None):
            raise ValueError("provider_id and model must be given together")
        return self


class ExtractionUpdate(BaseModel):
    values: dict[str, Any]


class RejectRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class RunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    engine: str
    model: str | None
    schema_version: str
    status: str
    values: dict[str, Any]
    issues: list[IssueRead]
    note: str | None
    created_at: datetime


class EventRead(BaseModel):
    action: str
    user_email: str | None
    changes: dict[str, Any]
    note: str | None
    created_at: datetime


class HistoryRead(BaseModel):
    runs: list[RunRead]
    events: list[EventRead]


class ExtractionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    schema_key: str
    status: str
    values: dict[str, Any]
    line_items: list[dict[str, Any]] = []
    # How many approved invoices of this vendor taught the memory used to read this one (None: not used).
    vendor_memory: int | None = None
    evidence: dict[str, Any] = {}
    issues: list[IssueRead]
    model: str | None
    error_message: str | None
    reviewed_at: datetime | None
    updated_at: datetime


class RuleParamRead(BaseModel):
    key: str
    label: str
    type: str
    required: bool


class PredefinedRuleRead(BaseModel):
    key: str
    label: str
    description: str
    params: list[RuleParamRead]
    default_enabled: bool
    default_severity: str


class RuleFieldRead(BaseModel):
    key: str
    label: str
    type: str


class RuleEditorRead(BaseModel):
    """Everything the rules page needs: what can be configured, and what currently is."""

    schema_key: str
    fields: list[RuleFieldRead]
    operators: dict[str, list[str]]
    predefined: list[PredefinedRuleRead]
    config: RuleConfig
    rechecked: int | None = None
