"""Retain signed-in evidence reports and pre-call routing records."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chat_runs", sa.Column("report", JSONB(), nullable=True))
    op.add_column("chat_runs", sa.Column("steps", JSONB(), nullable=False, server_default="[]"))
    op.alter_column("chat_runs", "steps", server_default=None)


def downgrade():
    op.drop_column("chat_runs", "steps")
    op.drop_column("chat_runs", "report")
