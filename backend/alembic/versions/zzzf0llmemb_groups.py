"""LLM Mock 向量接口：按关键词分组返回相似向量（embedding_groups）+ 路由级向量维度（embedding_dim）

Revision ID: zzzf0llmemb
Revises: zzze0notes
Create Date: 2026-11-26
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "zzzf0llmemb"
down_revision = "zzze0notes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mock_routes", sa.Column("embedding_groups", postgresql.JSONB(), nullable=True))
    op.add_column("mock_routes", sa.Column("embedding_dim", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("mock_routes", "embedding_dim")
    op.drop_column("mock_routes", "embedding_groups")
