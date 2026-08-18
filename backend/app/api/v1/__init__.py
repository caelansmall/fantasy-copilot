from fastapi import APIRouter

from app.api.v1 import (
    auth,
    chat,
    draft,
    leagues,
    lineups,
    oauth,
    recommendations,
    reports,
    rosters,
    signals,
    simulate,
    trades,
    waivers,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(leagues.router)
api_router.include_router(rosters.router)
api_router.include_router(lineups.router)
api_router.include_router(trades.router)
api_router.include_router(waivers.router)
api_router.include_router(chat.router)
api_router.include_router(reports.router)
api_router.include_router(simulate.router)
api_router.include_router(draft.router)
api_router.include_router(oauth.router)
api_router.include_router(signals.router)
api_router.include_router(recommendations.router)
