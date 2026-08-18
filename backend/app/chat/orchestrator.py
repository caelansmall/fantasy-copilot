"""Chat orchestrator with tool-calling loop (Claude when keyed; deterministic local fallback)."""

from __future__ import annotations

import json
import logging
import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.retrieval import search
from app.chat.tools import TOOLS, dispatch_tool
from app.config import get_settings
from app.core.league_context import LeagueContext
from app.models.chat import ChatMessage
from app.models.player import Player
from app.models.team import Team

logger = logging.getLogger(__name__)
MAX_TOOL_ITERATIONS = 5


def build_system_prompt(ctx: LeagueContext, retrieved: list[dict]) -> str:
    scoring_bits = []
    rec = ctx.scoring.multipliers.get("rec")
    if rec is not None:
        if rec == 0:
            scoring_bits.append("standard (0 PPR)")
        elif rec == 0.5:
            scoring_bits.append("0.5 PPR")
        elif rec == 1.0:
            scoring_bits.append("full PPR")
        else:
            scoring_bits.append(f"{rec} PPR")
    if ctx.roster.starting_slots.get("SUPERFLEX"):
        scoring_bits.append("Superflex")
    format_line = (
        f"This league is {', '.join(scoring_bits) or 'custom scoring'}, "
        f"{ctx.season.teams_in_league}-team, {ctx.keeper_dynasty.format} format."
    )
    if ctx.keeper_dynasty.format == "dynasty" and ctx.keeper_dynasty.rookie_draft_rounds:
        format_line += f" Rookie draft: {ctx.keeper_dynasty.rookie_draft_rounds} rounds."

    context_blurb = "\n".join(f"- {r['text']}" for r in retrieved) or "- (no extra context)"
    return (
        f"{format_line}\n"
        "Rules:\n"
        "- Never state a projection or point value that did not come from a tool result.\n"
        "- If no tool covers the question, say so rather than estimating.\n"
        "- Prefer calling tools for lineup, trade, waiver, and start/sit questions.\n"
        f"Retrieved context:\n{context_blurb}"
    )


async def load_recent_chat_history(
    db: AsyncSession, user_id: str, league_id: str, limit: int = 10
) -> list[dict[str, str]]:
    rows = (
        await db.scalars(
            select(ChatMessage)
            .where(
                ChatMessage.user_id == UUID(user_id),
                ChatMessage.league_id == UUID(league_id),
                ChatMessage.role.in_(("user", "assistant")),
            )
            .order_by(ChatMessage.created_at.desc())
            .limit(limit)
        )
    ).all()
    history = [{"role": r.role, "content": r.content} for r in reversed(rows)]
    return history


async def persist_chat_turn(
    db: AsyncSession,
    user_id: str,
    league_id: str,
    message: str,
    final_text: str,
    tool_calls: list[dict] | None = None,
) -> None:
    db.add(
        ChatMessage(
            user_id=UUID(user_id),
            league_id=UUID(league_id),
            role="user",
            content=message,
        )
    )
    db.add(
        ChatMessage(
            user_id=UUID(user_id),
            league_id=UUID(league_id),
            role="assistant",
            content=final_text,
            tool_calls_json={"calls": tool_calls} if tool_calls else None,
        )
    )
    await db.commit()


async def handle_chat_message(
    user_id: str,
    league_id: str,
    message: str,
    db: AsyncSession,
    *,
    team_id: str | None = None,
) -> dict[str, Any]:
    ctx = await LeagueContext.load(db, league_id)
    history = await load_recent_chat_history(db, user_id, league_id, limit=10)
    retrieved = await search(
        query=message,
        league_id=league_id,
        k=5,
        format_name=ctx.keeper_dynasty.format,
    )
    system_prompt = build_system_prompt(ctx, retrieved)

    if not team_id:
        team = await db.scalar(
            select(Team).where(Team.league_id == UUID(league_id), Team.user_id == UUID(user_id))
        )
        team_id = str(team.id) if team else None

    settings = get_settings()
    tool_trace: list[dict] = []

    if settings.anthropic_api_key:
        final_text = await _claude_tool_loop(
            system_prompt,
            history,
            message,
            ctx,
            db,
            league_id,
            tool_trace,
        )
    else:
        final_text = await _local_tool_loop(
            message,
            ctx,
            db,
            league_id,
            team_id,
            tool_trace,
        )

    await persist_chat_turn(db, user_id, league_id, message, final_text, tool_trace)
    return {
        "content": final_text,
        "config_version_id": ctx.config_version_id,
        "tool_calls": tool_trace,
    }


async def _claude_tool_loop(
    system_prompt: str,
    history: list[dict[str, str]],
    message: str,
    ctx: LeagueContext,
    db: AsyncSession,
    league_id: str,
    tool_trace: list[dict],
) -> str:
    try:
        import anthropic
    except ImportError as exc:
        raise RuntimeError("anthropic package not installed") from exc

    client = anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key)
    messages: list[dict[str, Any]] = [*history, {"role": "user", "content": message}]

    for _ in range(MAX_TOOL_ITERATIONS):
        response = await client.messages.create(
            model="claude-sonnet-4-6",
            system=system_prompt,
            messages=messages,
            tools=TOOLS,
            max_tokens=1024,
        )
        tool_uses = [b for b in response.content if getattr(b, "type", None) == "tool_use"]
        text_blocks = [
            b.text for b in response.content if getattr(b, "type", None) == "text"
        ]
        if not tool_uses:
            return "\n".join(text_blocks).strip() or "Done."

        messages.append({"role": "assistant", "content": response.content})
        tool_results = []
        for tu in tool_uses:
            result = await dispatch_tool(
                tu.name, tu.input, ctx=ctx, db=db, league_id=league_id
            )
            tool_trace.append({"name": tu.name, "input": tu.input, "result": result})
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": json.dumps(result),
                }
            )
        messages.append({"role": "user", "content": tool_results})

    logger.error("Chat tool loop exceeded max iterations for league %s", league_id)
    return "I hit a tool-loop limit. Please try a narrower question."


async def _local_tool_loop(
    message: str,
    ctx: LeagueContext,
    db: AsyncSession,
    league_id: str,
    team_id: str | None,
    tool_trace: list[dict],
) -> str:
    """Deterministic fallback when ANTHROPIC_API_KEY is unset — still uses real tools."""
    lower = message.lower()

    if team_id and any(
        k in lower
        for k in ("what should i do", "next best", "recommend", "moves", "improve my team")
    ):
        result = await dispatch_tool(
            "get_recommendations",
            {"team_id": team_id},
            ctx=ctx,
            db=db,
            league_id=league_id,
        )
        tool_trace.append(
            {"name": "get_recommendations", "input": {"team_id": team_id}, "result": result}
        )
        recs = result.get("recommendations") or []
        if not recs:
            return "I don't have ranked moves yet. Refresh Next Best Moves on the dashboard."
        lines = ["Here are the highest-value actions from the decision engine:"]
        for r in recs[:5]:
            lines.append(f"- {r['title']}: {r['summary']}")
        return "\n".join(lines)

    if team_id and ("need" in lower or "surplus" in lower or "weak" in lower):
        result = await dispatch_tool(
            "get_roster_needs",
            {"team_id": team_id},
            ctx=ctx,
            db=db,
            league_id=league_id,
        )
        tool_trace.append(
            {"name": "get_roster_needs", "input": {"team_id": team_id}, "result": result}
        )
        needs = (result.get("needs") or {})
        return (
            f"Primary need: {needs.get('primary_need') or 'balanced'}. "
            f"Primary surplus: {needs.get('primary_surplus') or 'none'}. "
            f"Weekly projection {needs.get('weekly_projection')}."
        )

    if team_id and ("waiver" in lower or "faab" in lower or "pick up" in lower):
        result = await dispatch_tool(
            "get_waiver_targets",
            {"team_id": team_id},
            ctx=ctx,
            db=db,
            league_id=league_id,
        )
        tool_trace.append(
            {"name": "get_waiver_targets", "input": {"team_id": team_id}, "result": result}
        )
        return result.get("summary") or json.dumps(result)

    if team_id and ("lineup" in lower or "who should i start" in lower or "optimize" in lower):
        args = {"team_id": team_id, "week": ctx.season.current_week}
        result = await dispatch_tool(
            "get_lineup_recommendation", args, ctx=ctx, db=db, league_id=league_id
        )
        tool_trace.append({"name": "get_lineup_recommendation", "input": args, "result": result})
        return result.get("summary") or json.dumps(result)

    # Start/sit: "should I start X or Y"
    if team_id and ("start" in lower and " or " in lower):
        names = _extract_player_names(message)
        players = await _resolve_players_by_name(db, names)
        if len(players) >= 2:
            args = {
                "team_id": team_id,
                "player_a_id": str(players[0].id),
                "player_b_id": str(players[1].id),
                "week": ctx.season.current_week,
            }
            result = await dispatch_tool(
                "compare_starters", args, ctx=ctx, db=db, league_id=league_id
            )
            tool_trace.append({"name": "compare_starters", "input": args, "result": result})
            a = result["player_a"]
            b = result["player_b"]
            return (
                f"In this {ctx.keeper_dynasty.format} league "
                f"(rec={ctx.scoring.multipliers.get('rec', 0)}), "
                f"start **{result['recommendation']}**. "
                f"{a['name']} projects {a['projected_points']} vs "
                f"{b['name']} at {b['projected_points']} "
                f"(edge {result['edge']}). {result['scoring_note']}"
            )

    return (
        "I can help with lineups, start/sit, waivers, and trades for this league. "
        "Try: “should I start CeeDee Lamb or Tyreek Hill?” "
        "(Set ANTHROPIC_API_KEY for full conversational tool use.)"
    )


def _extract_player_names(message: str) -> list[str]:
    # Patterns: "start A or B", "A or B"
    m = re.search(r"start\s+(.+?)\s+or\s+(.+?)[\?\.]?$", message, re.I)
    if not m:
        m = re.search(r"(.+?)\s+or\s+(.+?)[\?\.]?$", message, re.I)
    if not m:
        return []
    return [m.group(1).strip(" ?."), m.group(2).strip(" ?.")]


async def _resolve_players_by_name(db: AsyncSession, names: list[str]) -> list[Player]:
    found: list[Player] = []
    for name in names:
        player = await db.scalar(
            select(Player).where(Player.full_name.ilike(f"%{name}%")).limit(1)
        )
        if player:
            found.append(player)
    return found
