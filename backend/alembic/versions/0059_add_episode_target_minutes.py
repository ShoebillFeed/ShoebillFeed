"""Add podcast_episodes.target_length_minutes

PodcastEpisode recorded what it produced but not what it was aiming at, so
PodcastEpisodeTrendChart compared every historical episode against the
show's *current* target. Editing a show's target silently rewrote the past:
episodes that landed exactly on the old target suddenly looked like misses.

Nullable, with no backfill. Episodes generated before this migration
genuinely have no recorded target -- writing today's show setting into them
would manufacture the same false history this column exists to prevent. The
chart falls back to the show's current target for those.

Revision ID: 0059_add_episode_target_minutes
Revises: 0058_add_cluster_is_disliked
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa

revision = "0059_add_episode_target_minutes"
down_revision = "0058_add_cluster_is_disliked"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "podcast_episodes",
        sa.Column("target_length_minutes", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("podcast_episodes", "target_length_minutes")
