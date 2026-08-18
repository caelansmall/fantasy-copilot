# Fantasy Sports AI Co-Pilot

League-aware fantasy sports recommendations with scoring, adapters, and AI chat grounded in your real league config.

## Stack

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, Celery, Redis, PostgreSQL 16
- **Frontend:** Next.js (App Router), TypeScript, TanStack Query, Tailwind CSS
- **Local ops:** Docker Compose (`infra/docker-compose.yml`)

## Quick start

```bash
cp .env.example .env
cd infra && docker compose up --build
```

- API health: `GET http://localhost:8000/healthz`
- Frontend: `http://localhost:3000`

### Backend (without Docker)

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
pytest
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

## Phase status

Phase 1 foundation: auth, Sleeper connect, LeagueContext, scoring, team analysis, lineup optimizer, and dashboard pages.
