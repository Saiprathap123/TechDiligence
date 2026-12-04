from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Engine

from vendor_intelligence.auth import current_user
from vendor_intelligence.contracts import IntakeRequest
from vendor_intelligence.database import get_engine
from vendor_intelligence.drafts import DraftStore
from vendor_intelligence.persistence_contracts import (
    AssessmentPage,
    AssessmentView,
    ProjectCreate,
    ProjectPage,
    ProjectView,
)

router = APIRouter(prefix="/api/v1", tags=["projects and drafts"])
Owner = Annotated[UUID, Depends(current_user)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=10000)]


def get_store(engine: Annotated[Engine, Depends(get_engine)]) -> DraftStore:
    return DraftStore(engine)


Store = Annotated[DraftStore, Depends(get_store)]


@router.post("/projects", response_model=ProjectView, status_code=201)
def create_project(request: ProjectCreate, owner: Owner, store: Store) -> ProjectView:
    """Create an owned project. Non-idempotent: do not retry ambiguous responses automatically."""
    return store.create_project(owner, request)


@router.get("/projects", response_model=ProjectPage)
def projects(owner: Owner, store: Store, limit: Limit = 20, offset: Offset = 0) -> ProjectPage:
    return ProjectPage(items=store.projects(owner, limit, offset), limit=limit, offset=offset)


@router.post("/projects/{project_id}/assessments", response_model=AssessmentView, status_code=201)
def create_assessment(
    project_id: UUID, request: IntakeRequest, owner: Owner, store: Store,
) -> AssessmentView:
    """Save a draft only. Non-idempotent: do not retry ambiguous responses automatically."""
    return store.create_assessment(owner, project_id, request)


@router.get("/projects/{project_id}/assessments", response_model=AssessmentPage)
def assessments(
    project_id: UUID, owner: Owner, store: Store, limit: Limit = 20, offset: Offset = 0,
) -> AssessmentPage:
    return AssessmentPage(
        items=store.assessments(owner, project_id, limit, offset), limit=limit, offset=offset,
    )


@router.get("/assessments/{assessment_id}", response_model=AssessmentView)
def assessment(assessment_id: UUID, owner: Owner, store: Store) -> AssessmentView:
    return store.assessment(owner, assessment_id)
