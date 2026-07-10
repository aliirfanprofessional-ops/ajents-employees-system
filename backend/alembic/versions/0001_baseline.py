"""baseline: api_keys + model_config (schema already created by create_all on prior deployments)

Revision ID: 0001
Revises:
Create Date: 2026-07-05

Existing deployments: this schema already exists (created by
Base.metadata.create_all() at startup before Alembic was introduced).
Run `alembic stamp 0001` once to mark it as applied without re-running it,
then `alembic upgrade head` for everything after this point.

Fresh deployments: `alembic upgrade head` creates everything, this
migration included.
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "api_keys",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("slot", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(), nullable=True),
        sa.Column("encrypted_value", sa.String(), nullable=False),
        sa.Column("status", sa.String(), server_default="active"),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("cooldown_until", sa.DateTime(), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.true()),
        sa.Column("created_at", sa.DateTime()),
        sa.Column("updated_at", sa.DateTime()),
    )
    op.create_index("ix_api_keys_provider", "api_keys", ["provider"])

    op.create_table(
        "model_config",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("provider", sa.String(), nullable=False, unique=True),
        sa.Column("default_model", sa.String(), nullable=False),
        sa.Column("param_style", sa.String(), server_default="chat_completions"),
        sa.Column("supports_temperature", sa.Boolean(), server_default=sa.true()),
        sa.Column("supports_top_p", sa.Boolean(), server_default=sa.true()),
        sa.Column("reasoning_effort_param", sa.String(), nullable=True),
        sa.Column("extra_default_params_json", sa.Text(), server_default="{}"),
        sa.Column("updated_at", sa.DateTime()),
    )


def downgrade():
    op.drop_table("model_config")
    op.drop_index("ix_api_keys_provider", table_name="api_keys")
    op.drop_table("api_keys")
