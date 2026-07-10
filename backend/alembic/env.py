import os
import sys
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool
from alembic import context

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import every module that defines a table on the shared Base so
# target_metadata sees the full schema for autogenerate.
from app.core.key_vault import Base  # noqa: E402
import app.core.model_registry  # noqa: E402,F401 (registers ModelConfigRecord)
import app.core.observability  # noqa: E402,F401 (registers AgentLogRecord, LlmCostRecord)

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# Single source of truth for the DB location: same DATABASE_URL the app reads,
# defaulting to the same sqlite file used by app/core/key_vault.py.
db_url = os.getenv("DATABASE_URL", "sqlite:////data/vault.db")
config.set_main_option("sqlalchemy.url", db_url)


def run_migrations_offline():
    context.configure(url=db_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
