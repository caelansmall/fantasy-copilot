"""players and player_platform_ids

Revision ID: 0004_players
Revises: 0003_teams
Create Date: 2026-08-12
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_players"
down_revision: Union[str, None] = "0003_teams"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "players",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("position", sa.String(length=16), nullable=False),
        sa.Column("nfl_team", sa.String(length=8), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=True),
        sa.Column("birthdate", sa.Date(), nullable=True),
        sa.Column("draft_year", sa.Integer(), nullable=True),
        sa.Column("bye_week", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_table(
        "player_platform_ids",
        sa.Column("player_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("platform", sa.String(length=32), primary_key=True),
        sa.Column("platform_player_id", sa.Text(), primary_key=True),
    )


def downgrade() -> None:
    op.drop_table("player_platform_ids")
    op.drop_table("players")
