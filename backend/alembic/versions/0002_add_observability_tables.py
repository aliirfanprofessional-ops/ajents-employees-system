"""add agent_logs + llm_cost_log tables (agent history & token/cost tracking)

Revision ID: 0002
Revises: 0001
Create Date: 2026-07-05
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("timestamp", sa.DateTime()),
        sa.Column("agent", sa.String()),
        sa.Column("action", sa.String()),
        sa.Column("detail", sa.String()),
        sa.Column("level", sa.String(), server_default="info"),
    )
    op.create_index("ix_agent_logs_timestamp", "agent_logs", ["timestamp"])
    op.create_index("ix_agent_logs_agent", "agent_logs", ["agent"])

    op.create_table(
        "llm_cost_log",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("timestamp", sa.DateTime()),
        sa.Column("provider", sa.String()),
        sa.Column("model", sa.String()),
        sa.Column("prompt_tokens", sa.Integer(), server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), server_default="0"),
        sa.Column("total_tokens", sa.Integer(), server_default="0"),
        sa.Column("estimated_cost_usd", sa.Float(), server_default="0.0"),
    )
    op.create_index("ix_llm_cost_log_timestamp", "llm_cost_log", ["timestamp"])
    op.create_index("ix_llm_cost_log_provider", "llm_cost_log", ["provider"])


def downgrade():
    op.drop_index("ix_llm_cost_log_provider", table_name="llm_cost_log")
    op.drop_index("ix_llm_cost_log_timestamp", table_name="llm_cost_log")
    op.drop_table("llm_cost_log")
    op.drop_index("ix_agent_logs_agent", table_name="agent_logs")
    op.drop_index("ix_agent_logs_timestamp", table_name="agent_logs")
    op.drop_table("agent_logs")
