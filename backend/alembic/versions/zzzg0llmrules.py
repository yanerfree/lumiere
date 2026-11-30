"""LLM Mock 对话路由：按内容规则回复（content_rules）

Revision ID: zzzg0llmrules
Revises: zzzf0llmemb
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "zzzg0llmrules"
down_revision = "zzzf0llmemb"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mock_routes", sa.Column("content_rules", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("mock_routes", "content_rules")
