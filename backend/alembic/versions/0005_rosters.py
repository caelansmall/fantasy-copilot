"""rosters and roster_players

Revision ID: 0005_rosters
Revises: 0004_players
Create Date: 2026-08-12
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_rosters"
down_revision: Union[str, None] = "0004_players"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "rosters",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("team_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("week", sa.Integer(), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column(
            "captured_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("team_id", "week", "season", name="uq_rosters_team_week"),
    )
    op.create_table(
        "roster_players",
        sa.Column("roster_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("rosters.id"), primary_key=True),
        sa.Column("player_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("players.id"), primary_key=True),
        sa.Column("slot", sa.String(length=16), nullable=False),
    )
    op.create_index("ix_roster_players_roster_id", "roster_players", ["roster_id"])
    op.create_index("ix_roster_players_player_id", "roster_players", ["player_id"])


def downgrade() -> None:
    op.drop_index("ix_roster_players_player_id", table_name="roster_players")
    op.drop_index("ix_roster_players_roster_id", table_name="roster_players")
    op.drop_table("roster_players")
    op.drop_table("rosters")
