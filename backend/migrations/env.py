from alembic import context

from vendor_intelligence.storage.chat_models import Base as ChatBase
from vendor_intelligence.storage.checkpoints import library_table_filter
from vendor_intelligence.storage.database import database_url, get_engine
from vendor_intelligence.storage.legacy_models import Base as LegacyBase

# Register active and retired table mappings so autogeneration preserves old data.
assert ChatBase is LegacyBase
Base = ChatBase

config = context.config


def migrate(connection):
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        include_object=library_table_filter,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        url=database_url(),
        target_metadata=Base.metadata,
        literal_binds=True,
        include_object=library_table_filter,
    )
    with context.begin_transaction():
        context.run_migrations()
elif config.attributes.get("connection") is not None:
    migrate(config.attributes["connection"])
else:
    with get_engine().connect() as connection:
        migrate(connection)
