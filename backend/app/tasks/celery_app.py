from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "fantasy_copilot",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=[
        "app.tasks.sync_leagues",
        "app.tasks.sync_stats",
        "app.tasks.recompute_projections",
        "app.tasks.poll_injuries",
        "app.tasks.generate_recommendations",
        "app.api.v1.simulate",
    ],
)
celery_app.conf.update(
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "sync-leagues-season": {
            "task": "app.tasks.sync_leagues.sync_leagues",
            "schedule": crontab(minute="*/15"),
        },
        "sync-stats-nightly": {
            "task": "app.tasks.sync_stats.sync_stats",
            "schedule": crontab(hour=6, minute=0),
        },
        "recompute-projections-nightly": {
            "task": "app.tasks.recompute_projections.recompute_projections",
            "schedule": crontab(hour=7, minute=0),
        },
        "poll-injuries": {
            "task": "app.tasks.poll_injuries.poll_injuries",
            "schedule": crontab(minute="*/10"),
        },
        "generate-recommendations-nightly": {
            "task": "app.tasks.generate_recommendations.generate_recommendations",
            "schedule": crontab(hour=8, minute=15),
        },
    },
)
