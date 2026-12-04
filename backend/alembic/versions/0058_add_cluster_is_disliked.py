"""Add news_clusters.is_disliked

NewsCluster had no is_disliked column, unlike NewsItem. Two consequences
this fixes: the frontend's cluster card read `cluster.is_disliked` (always
undefined, so the dislike button never rendered as active), and
stats.py::source_signal_quality could not attribute a clustered story's
dislike to any source at all.

Server-side default false so existing rows are backfilled in place rather
than left NULL for a non-nullable Boolean.

Revision ID: 0058_add_cluster_is_disliked
Revises: 0057_add_api_token_scopes
Create Date: 2026-12-04
"""
from alembic import op
import sqlalchemy as sa

revision = "0058_add_cluster_is_disliked"
down_revision = "0057_add_api_token_scopes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "news_clusters",
        sa.Column("is_disliked", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("news_clusters", "is_disliked")
