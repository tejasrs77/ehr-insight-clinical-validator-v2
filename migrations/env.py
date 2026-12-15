from alembic import context

from src.platform_v2.db import Base, make_engine
from src.platform_v2.settings import configured_db_url

if context.is_offline_mode():
    context.configure(
        url=configured_db_url(), target_metadata=Base.metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()
else:

    def run_migrations(connection):
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()

    connection = context.config.attributes.get("connection")
    if connection is not None:
        run_migrations(connection)
    else:
        engine = make_engine(configured_db_url())
        with engine.connect() as connection:
            run_migrations(connection)
