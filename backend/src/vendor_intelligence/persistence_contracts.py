from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

from vendor_intelligence.contracts import IntakeRequest


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class ProjectView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    created_at: datetime


class AssessmentView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    status: Literal["draft"]
    revision: Literal[1]
    schema_version: Literal[1]
    intake: IntakeRequest
    created_at: datetime


class ProjectPage(BaseModel):
    items: list[ProjectView]
    limit: int
    offset: int


class AssessmentPage(BaseModel):
    items: list[AssessmentView]
    limit: int
    offset: int
