"""LLM communication layer — explanations from structured evidence only."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

PROMPT_VERSION = "explain-v1"

SYSTEM = (
    "You explain fantasy football recommendations. "
    "Use ONLY the supplied JSON evidence. "
    "Never invent statistics, injuries, projections, or probabilities. "
    "If a number is missing, say it is unavailable. "
    "State that figures are model estimates. "
    "Keep the explanation to 3-5 sentences. Mention the main risk."
)


def explanation_cache_key(payload: dict[str, Any]) -> str:
    blob = json.dumps(payload, sort_keys=True, default=str)
    digest = hashlib.sha256(f"{PROMPT_VERSION}:{blob}".encode()).hexdigest()[:24]
    return f"explain:{PROMPT_VERSION}:{digest}"


def template_explanation(payload: dict[str, Any]) -> str:
    rec_type = payload.get("type") or "action"
    if rec_type == "trade":
        trade = payload.get("trade") or {}
        impact = payload.get("impact") or {}
        roster = payload.get("roster") or {}
        partner = payload.get("partner") or {}
        give = ", ".join(trade.get("give") or []) or "a player"
        recv = ", ".join(trade.get("receive") or []) or "a player"
        need = roster.get("need") or "a weaker position"
        surplus = roster.get("surplus") or "depth"
        weekly = impact.get("weekly_points")
        playoff = impact.get("playoff_probability")
        champ = impact.get("championship_probability")
        accept = payload.get("acceptance_probability")
        you = payload.get("you") or {}
        your_grade = you.get("trade_grade") or payload.get("your_trade_grade")
        their_grade = partner.get("trade_grade") or payload.get("their_trade_grade")
        bits = [
            f"This trade sends {give} and brings back {recv}.",
            f"Your roster needs {need} and has surplus at {surplus}.",
        ]
        if your_grade or their_grade:
            bits.append(
                f"We grade this deal {your_grade or 'C'} for you"
                + (f" and {their_grade} for {partner.get('team_name') or 'them'}" if their_grade else "")
                + "."
            )
        if partner.get("need"):
            bits.append(
                f"The other manager needs {partner.get('need')} "
                f"and is surplus at {partner.get('surplus') or 'another position'}."
            )
        if payload.get("why"):
            bits.append(str(payload["why"]))
        if weekly is not None:
            bits.append(f"Estimated weekly lineup change: {weekly:+.1f} points.")
        if playoff is not None:
            bits.append(f"Estimated playoff-odds change: {playoff:+.1%}.")
        if champ is not None:
            bits.append(f"Estimated championship-odds change: {champ:+.1%}.")
        if accept is not None:
            bits.append(f"Heuristic acceptance chance: {accept:.0%}.")
        bits.append("These are model estimates from your league scoring, not guarantees.")
        return " ".join(bits)
    if rec_type == "waiver":
        w = payload.get("waiver") or {}
        impact = payload.get("impact") or {}
        name = w.get("claim") or "this player"
        drop = w.get("drop")
        weekly = impact.get("weekly_points")
        faab = w.get("faab_bid")
        line = f"Claim {name}"
        if drop:
            line += f" and drop {drop}"
        line += "."
        if weekly is not None:
            line += f" Estimated weekly impact: {weekly:+.1f} points."
        if faab is not None:
            line += f" Suggested FAAB ${faab}."
        line += " Figures come from league-scored projections."
        return line
    if rec_type == "lineup":
        lu = payload.get("lineup") or {}
        impact = payload.get("impact") or {}
        start = lu.get("start") or "the higher-projected player"
        bench = lu.get("bench")
        weekly = impact.get("weekly_points")
        line = f"Start {start}"
        if bench:
            line += f" over {bench}"
        line += "."
        if weekly is not None:
            line += f" Estimated gain: {weekly:+.1f} points this week."
        line += " Based on this league's scoring and current projections."
        return line
    return payload.get("summary") or "See the attached analysis for the supporting numbers."


async def explain_recommendation(payload: dict[str, Any]) -> str:
    settings = get_settings()
    fallback = template_explanation(payload)
    if not settings.anthropic_api_key:
        return fallback
    try:
        import anthropic

        client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
        response = await client.messages.create(
            model="claude-sonnet-4-6",
            system=SYSTEM,
            max_tokens=320,
            messages=[
                {
                    "role": "user",
                    "content": (
                        "Explain this recommendation using only this evidence JSON:\n"
                        + json.dumps(payload, default=str)
                    ),
                }
            ],
        )
        text = "".join(
            b.text for b in response.content if getattr(b, "type", None) == "text"
        ).strip()
        return text or fallback
    except Exception:
        logger.exception("LLM explanation failed; using template")
        return fallback
