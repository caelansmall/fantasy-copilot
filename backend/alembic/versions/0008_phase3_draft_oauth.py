"""draft external ids, platform credentials, recommendation signals

Revision ID: 0008_phase3
Revises: 0007_transactions_draft_chat
Create Date: 2026-08-12
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_phase3"
down_revision: Union[str, None] = "0007_transactions_draft_chat"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "draft_sessions",
        sa.Column("platform", sa.String(length=32), nullable=False, server_default="manual"),
    )
    op.add_column(
        "draft_sessions",
        sa.Column("external_draft_id", sa.Text(), nullable=True),
    )
    op.add_column(
        "draft_sessions",
        sa.Column("meta_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index(
        "ix_draft_sessions_external",
        "draft_sessions",
        ["platform", "external_draft_id"],
        unique=False,
    )

    op.create_table(
        "platform_credentials",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("encrypted_payload", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ix_platform_credentials_user_platform",
        "platform_credentials",
        ["user_id", "platform"],
    )

    op.create_table(
        "recommendation_signals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "league_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("leagues.id"),
            nullable=False,
        ),
        sa.Column("engine", sa.String(length=64), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )


def downgrade() -> None:
    op.drop_table("recommendation_signals")
    op.drop_index("ix_platform_credentials_user_platform", table_name="platform_credentials")
    op.drop_table("platform_credentials")
    op.drop_index("ix_draft_sessions_external", table_name="draft_sessions")
    op.drop_column("draft_sessions", "meta_json")
    op.drop_column("draft_sessions", "external_draft_id")
    op.drop_column("draft_sessions", "platform")
