"""Injury feed provider — Phase 2 stub with injectable updates for tests/tasks."""

from __future__ import annotations

_PENDING: list[dict] = []


def enqueue_injury_update(full_name: str, status: str) -> None:
    _PENDING.append({"full_name": full_name, "status": status})


async def fetch_injury_updates() -> list[dict]:
    updates = list(_PENDING)
    _PENDING.clear()
    return updates
