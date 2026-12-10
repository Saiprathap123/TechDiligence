"""Tables where LangGraph saves graph state, locked down like the other application tables.

The statements are the checkpointer library's own (`PostgresSaver.MIGRATIONS`), applied on this
connection with their version recorded the way the library's `setup()` does. `setup()` itself
cannot run here: three of its statements are `CREATE INDEX CONCURRENTLY`, which Postgres refuses
inside the transaction Alembic uses. The tables are new and empty, so the indexes are simply built
without it.

If a library upgrade adds a migration, add a new Alembic migration that applies it; a test fails
until that is done.
"""

from alembic import op
from langgraph.checkpoint.postgres import PostgresSaver

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")


def upgrade():
    with op.get_bind().connection.driver_connection.cursor() as cursor:
        cursor.execute(PostgresSaver.MIGRATIONS[0])  # the version table comes first
        for version, statement in enumerate(PostgresSaver.MIGRATIONS):
            cursor.execute(statement.replace("CONCURRENTLY", ""))
            cursor.execute(
                "INSERT INTO checkpoint_migrations (v) VALUES (%s) ON CONFLICT DO NOTHING",
                (version,),
            )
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
