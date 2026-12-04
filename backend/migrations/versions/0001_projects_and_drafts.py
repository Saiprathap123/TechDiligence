"""Owner-scoped projects, intake drafts, and transactional audit events."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "projects",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 200", name="project_name_length"),
    )
    op.create_index("ix_projects_owner_created", "projects", ["owner_id", "created_at", "id"])
    op.create_table(
        "assessment_drafts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("intake", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("status = 'draft'", name="assessment_draft_status"),
        sa.CheckConstraint("revision = 1 AND schema_version = 1", name="assessment_draft_versions"),
        sa.CheckConstraint("jsonb_typeof(intake) = 'object'", name="assessment_intake_object"),
    )
    op.create_index(
        "ix_assessments_project_created", "assessment_drafts", ["project_id", "created_at", "id"]
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("assessment_id", sa.Uuid(), sa.ForeignKey("assessment_drafts.id")),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "event_type IN ('project.created', 'assessment.created')", name="audit_event_type"
        ),
    )
    for table in ("projects", "assessment_drafts", "audit_events"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM PUBLIC")
    op.execute("""
        DO $$
        DECLARE browser_role text;
        BEGIN
          FOR browser_role IN
            SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated')
          LOOP
            EXECUTE format(
              'REVOKE ALL PRIVILEGES ON TABLE projects, assessment_drafts, audit_events FROM %I',
              browser_role
            );
          END LOOP;
        END $$;
    """)


def downgrade():
    op.drop_table("audit_events")
    op.drop_table("assessment_drafts")
    op.drop_table("projects")
