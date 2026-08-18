"""Platform credential storage + Yahoo OAuth start/callback stubs."""

from __future__ import annotations

from urllib.parse import urlencode
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.config import get_settings
from app.core.crypto import decrypt_json, encrypt_json
from app.db.session import get_db
from app.models.platform_credential import PlatformCredential
from app.models.user import User

router = APIRouter(prefix="/oauth", tags=["oauth"])


class EspnCredentialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    swid: str = Field(min_length=3)
    espn_s2: str = Field(min_length=8)
    label: str | None = None


class CredentialOut(BaseModel):
    id: str
    platform: str
    label: str | None


@router.get("/credentials", response_model=list[CredentialOut])
async def list_credentials(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CredentialOut]:
    rows = (
        await db.scalars(
            select(PlatformCredential).where(PlatformCredential.user_id == user.id)
        )
    ).all()
    return [
        CredentialOut(id=str(r.id), platform=r.platform, label=r.label) for r in rows
    ]


@router.post("/espn/credentials", response_model=CredentialOut)
async def store_espn_credentials(
    body: EspnCredentialRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CredentialOut:
    enc = encrypt_json({"swid": body.swid.strip(), "espn_s2": body.espn_s2.strip()})
    row = PlatformCredential(
        id=uuid4(),
        user_id=user.id,
        platform="espn",
        encrypted_payload=enc,
        label=body.label or "ESPN",
    )
    db.add(row)
    await db.commit()
    return CredentialOut(id=str(row.id), platform=row.platform, label=row.label)


@router.get("/yahoo/start")
async def yahoo_oauth_start(
    user: User = Depends(get_current_user),
) -> dict:
    settings = get_settings()
    if not settings.yahoo_client_id:
        raise HTTPException(
            status_code=503,
            detail="Yahoo OAuth not configured (set YAHOO_CLIENT_ID / YAHOO_CLIENT_SECRET)",
        )
    # state carries user id for callback binding (signed via JWT-style secrecy in production)
    params = urlencode(
        {
            "client_id": settings.yahoo_client_id,
            "redirect_uri": settings.yahoo_redirect_uri,
            "response_type": "code",
            "language": "en-us",
            "state": str(user.id),
        }
    )
    return {
        "authorize_url": f"https://api.login.yahoo.com/oauth2/request_auth?{params}",
    }


@router.get("/yahoo/callback")
async def yahoo_oauth_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    settings = get_settings()
    if not settings.yahoo_client_id or not settings.yahoo_client_secret:
        raise HTTPException(status_code=503, detail="Yahoo OAuth not configured")
    try:
        user_id = UUID(state)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid state") from exc

    import httpx

    async with httpx.AsyncClient() as client:
        token_resp = await client.post(
            "https://api.login.yahoo.com/oauth2/get_token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.yahoo_redirect_uri,
            },
            auth=(settings.yahoo_client_id, settings.yahoo_client_secret),
        )
        if token_resp.status_code >= 400:
            raise HTTPException(status_code=502, detail="Yahoo token exchange failed")
        tokens = token_resp.json()

    enc = encrypt_json(
        {
            "access_token": tokens.get("access_token"),
            "refresh_token": tokens.get("refresh_token"),
            "expires_in": tokens.get("expires_in"),
            "token_type": tokens.get("token_type"),
        }
    )
    row = PlatformCredential(
        id=uuid4(),
        user_id=user_id,
        platform="yahoo",
        encrypted_payload=enc,
        label="Yahoo",
    )
    db.add(row)
    await db.commit()
    # Bounce back to frontend leagues page
    return RedirectResponse(url="http://localhost:3000/leagues?yahoo=connected")


async def load_credential_payload(
    db: AsyncSession, *, user_id: UUID, credential_id: UUID, platform: str
) -> dict:
    row = await db.get(PlatformCredential, credential_id)
    if row is None or row.user_id != user_id or row.platform != platform:
        raise HTTPException(status_code=404, detail="Credential not found")
    return decrypt_json(row.encrypted_payload)
