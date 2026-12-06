"""Persist the reviewed brief and each run's exact response state."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chat_conversations", sa.Column("intake", JSONB(), nullable=True))
    op.add_column("chat_runs", sa.Column("response_state", JSONB(), nullable=True))


def downgrade():
    op.drop_column("chat_runs", "response_state")
    op.drop_column("chat_conversations", "intake")
