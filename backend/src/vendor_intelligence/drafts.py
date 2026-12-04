from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from vendor_intelligence.contracts import IntakeRequest
from vendor_intelligence.models import AssessmentDraft, AuditEvent, Project
from vendor_intelligence.persistence_contracts import (
    AssessmentView,
    ProjectCreate,
    ProjectView,
)


class ResourceNotFound(Exception):
    pass


class DraftStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @staticmethod
    def require_project(session: Session, owner: UUID, project_id: UUID) -> None:
        project = session.scalar(select(Project.id).where(
            Project.id == project_id, Project.owner_id == owner,
        ))
        if project is None:
            raise ResourceNotFound

    def create_project(self, owner: UUID, request: ProjectCreate) -> ProjectView:
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            project = Project(owner_id=owner, name=request.name)
            session.add(project)
            session.flush()
            session.add(AuditEvent(
                actor_id=owner, project_id=project.id, event_type="project.created", details={},
            ))
            session.flush()
            return ProjectView.model_validate(project)

    def projects(self, owner: UUID, limit: int, offset: int) -> list[ProjectView]:
        with Session(self.engine) as session:
            rows = session.scalars(select(Project).where(Project.owner_id == owner)
                .order_by(Project.created_at.desc(), Project.id.desc()).limit(limit).offset(offset))
            return [ProjectView.model_validate(row) for row in rows]

    def create_assessment(
        self, owner: UUID, project_id: UUID, intake: IntakeRequest,
    ) -> AssessmentView:
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            self.require_project(session, owner, project_id)
            draft = AssessmentDraft(project_id=project_id, intake=intake.model_dump(mode="json"))
            session.add(draft)
            session.flush()
            session.add(AuditEvent(
                actor_id=owner, project_id=project_id, assessment_id=draft.id,
                event_type="assessment.created", details={
                    "candidate_count": len(intake.candidates),
                    "requirement_count": len(intake.requirements),
                },
            ))
            session.flush()
            return AssessmentView.model_validate(draft)

    def assessments(
        self, owner: UUID, project_id: UUID, limit: int, offset: int,
    ) -> list[AssessmentView]:
        with Session(self.engine) as session:
            self.require_project(session, owner, project_id)
            rows = session.scalars(select(AssessmentDraft)
                .where(AssessmentDraft.project_id == project_id)
                .order_by(AssessmentDraft.created_at.desc(), AssessmentDraft.id.desc())
                .limit(limit).offset(offset))
            return [AssessmentView.model_validate(row) for row in rows]

    def assessment(self, owner: UUID, assessment_id: UUID) -> AssessmentView:
        with Session(self.engine) as session:
            row = session.scalar(select(AssessmentDraft).join(
                Project, AssessmentDraft.project_id == Project.id,
            ).where(AssessmentDraft.id == assessment_id, Project.owner_id == owner))
            if row is None:
                raise ResourceNotFound
            return AssessmentView.model_validate(row)
