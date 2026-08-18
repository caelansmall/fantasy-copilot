"""player_stat_lines and projections

Revision ID: 0006_stats_projections
Revises: 0005_rosters
Create Date: 2026-08-12
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_stats_projections"
down_revision: Union[str, None] = "0005_rosters"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "player_stat_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("player_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("week", sa.Integer(), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("raw_stats", postgresql.JSONB(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "player_id", "week", "season", "source", name="uq_stat_lines_player_week_source"
        ),
    )
    op.create_index(
        "ix_player_stat_lines_player_season_week",
        "player_stat_lines",
        ["player_id", "season", "week"],
    )
    op.create_table(
        "projections",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("player_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("week", sa.Integer(), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("model_version", sa.Text(), nullable=False),
        sa.Column("raw_projection", postgresql.JSONB(), nullable=False),
        sa.Column("floor_json", postgresql.JSONB(), nullable=True),
        sa.Column("ceiling_json", postgresql.JSONB(), nullable=True),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "player_id",
            "week",
            "season",
            "model_version",
            name="uq_projections_player_week_model",
        ),
    )
    op.create_index(
        "ix_projections_player_season_week",
        "projections",
        ["player_id", "season", "week"],
    )


def downgrade() -> None:
    op.drop_index("ix_projections_player_season_week", table_name="projections")
    op.drop_table("projections")
    op.drop_index("ix_player_stat_lines_player_season_week", table_name="player_stat_lines")
    op.drop_table("player_stat_lines")
