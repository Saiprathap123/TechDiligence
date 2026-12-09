"""Tables where LangGraph saves graph state, locked down like the other application tables."""

from alembic import op
from langgraph.checkpoint.postgres import PostgresSaver

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")


def upgrade():
    # The library's own setup creates its tables and records its migration version, so a later
    # library upgrade that adds a migration still applies through `setup()`.
    PostgresSaver(op.get_bind().connection.driver_connection).setup()
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM PUBLIC")
    op.execute("""DO $$ DECLARE r text; BEGIN
      FOR r IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon','authenticated') LOOP
        EXECUTE format('REVOKE ALL PRIVILEGES ON TABLE '
          'checkpoints, checkpoint_blobs, checkpoint_writes, checkpoint_migrations FROM %I', r);
      END LOOP; END $$;""")


def downgrade():
    for table in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table}")
