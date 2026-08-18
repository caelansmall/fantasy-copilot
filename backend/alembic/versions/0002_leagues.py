"""leagues and league_config_versions

Revision ID: 0002_leagues
Revises: 0001_users
Create Date: 2026-08-12
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_leagues"
down_revision: Union[str, None] = "0001_users"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "leagues",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("format", sa.String(length=32), nullable=False),
        sa.Column("active_config_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("platform", "external_id", name="uq_leagues_platform_ext"),
    )
    op.create_table(
        "league_config_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("league_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("leagues.id"), nullable=False),
        sa.Column("scoring_json", postgresql.JSONB(), nullable=False),
        sa.Column("roster_json", postgresql.JSONB(), nullable=False),
        sa.Column("waivers_json", postgresql.JSONB(), nullable=False),
        sa.Column("keeper_dynasty_json", postgresql.JSONB(), nullable=False),
        sa.Column("season_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "effective_from",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_foreign_key(
        "fk_active_config",
        "leagues",
        "league_config_versions",
        ["active_config_version_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_active_config", "leagues", type_="foreignkey")
    op.drop_table("league_config_versions")
    op.drop_table("leagues")
