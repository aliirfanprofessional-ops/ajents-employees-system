"""add social_recommendations table (data-driven posting time + hashtag suggestions)

Revision ID: 0003
Revises: 0002
Create Date: 2026-07-05
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "social_recommendations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("platform", sa.String(), unique=True),
        sa.Column("updated_at", sa.DateTime()),
        sa.Column("best_hour_utc", sa.Integer(), nullable=True),
        sa.Column("best_day_of_week", sa.Integer(), nullable=True),
        sa.Column("top_hashtags_json", sa.Text(), server_default="[]"),
        sa.Column("suggested_hashtags_json", sa.Text(), server_default="[]"),
        sa.Column("sample_size", sa.Integer(), server_default="0"),
    )
    op.create_index("ix_social_recommendations_platform", "social_recommendations", ["platform"])


def downgrade():
    op.drop_index("ix_social_recommendations_platform", table_name="social_recommendations")
    op.drop_table("social_recommendations")
