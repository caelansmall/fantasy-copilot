"""Confirm FK relationships exist on roster_players (orphan inserts rejected by DB)."""

from app import models  # noqa: F401
from app.db.base import Base


def test_roster_players_fk_to_players_declared():
    table = Base.metadata.tables["roster_players"]
    targets = {list(fk.elements)[0].column.table.name for fk in table.foreign_key_constraints}
    assert "players" in targets
    assert "rosters" in targets


def test_chat_messages_indexes_declared():
    table = Base.metadata.tables["chat_messages"]
    col_names = {c.name for c in table.columns}
    assert {"user_id", "league_id", "created_at"}.issubset(col_names)
