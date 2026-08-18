"""Lightweight retrieval — in-memory/pg-ready stub for Phase 2."""

from __future__ import annotations

_DOCS: list[dict] = [
    {
        "text": "Half-PPR scoring awards 0.5 points per reception.",
        "formats": ["redraft", "keeper", "dynasty", "guillotine"],
        "tags": ["scoring", "ppr"],
    },
    {
        "text": "In Superflex leagues, QB scarcity is elevated; injured QB1s are high priority.",
        "formats": ["dynasty", "redraft"],
        "tags": ["superflex", "injury"],
    },
    {
        "text": (
            "Guillotine leagues should prioritize immediate weekly upside "
            "over long-term stash."
        ),
        "formats": ["guillotine"],
        "tags": ["waivers", "guillotine"],
    },
]


async def search(
    query: str,
    league_id: str,
    k: int = 5,
    *,
    format_name: str | None = None,
) -> list[dict]:
    _ = league_id
    q = query.lower()
    scored: list[tuple[int, dict]] = []
    for doc in _DOCS:
        if format_name and format_name not in doc["formats"]:
            continue
        score = sum(1 for t in doc["tags"] if t in q) + sum(
            1 for word in q.split() if word in doc["text"].lower()
        )
        if score:
            scored.append((score, doc))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [{"text": d["text"], "tags": d["tags"]} for _, d in scored[:k]]


async def index_document(text: str, *, league_id: str, formats: list[str], tags: list[str]) -> None:
    """Phase 2 stub — later writes embeddings to pgvector."""
    _DOCS.append({"text": text, "formats": formats, "tags": tags, "league_id": league_id})
