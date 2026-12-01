import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TemplateColumn(BaseModel):
    key: str = Field(min_length=1, max_length=60)
    header: str = Field(min_length=1, max_length=100)

    @field_validator("header")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Heading cannot be blank")
        return value


class ExportTemplateWrite(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    schema_key: str = Field(default="invoice", max_length=60)
    columns: list[TemplateColumn] = Field(min_length=1, max_length=60)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Name cannot be blank")
        return value


class ExportTemplateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    schema_key: str
    columns: list[TemplateColumn]
    created_at: datetime
    updated_at: datetime
