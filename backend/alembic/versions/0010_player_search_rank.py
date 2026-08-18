"""player search_rank for projection quality

Revision ID: 0010_player_search_rank
Revises: 0009_recommendations
Create Date: 2026-08-17
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010_player_search_rank"
down_revision: Union[str, None] = "0009_recommendations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("players", sa.Column("search_rank", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("players", "search_rank")
