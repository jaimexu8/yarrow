# Yarrow

Yarrow is a multi-component distributed system for document parsing.

## Quickstart (Docker Compose)

1. Copy environment template:
   ```bash
   cp .env.example .env
   ```
2. Start services:
   ```bash
   docker compose up --build
   ```

## Manual Setup

### Backend (FastAPI)

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

### Frontend (Next.js)

```bash
cd frontend
npm install
npm run dev
```

## Database Tasks

Apply migrations:

```bash
cd backend
alembic upgrade head
```

Seed the development sample accounts (development only):

```bash
cd backend
python -m app.db.seed
```

Alternatively, in Docker: `docker compose exec backend python -m app.db.seed`

## Sample Accounts (development only)

- Admin: `admin@yarrow.local` / `admin123`
- User: `user@yarrow.local` / `user123`

These exist for local testing and their passwords are public. They work only
with `ENVIRONMENT=development` (the default): in staging and production the
seed script refuses to run and login rejects them. Create real accounts with
`python -m app.db.create_account <email> [--admin]`.

## Deployment

Staging and production set `ENVIRONMENT`, replace every development default,
and must pass the smoke check before a release. See
[docs/deployment.md](docs/deployment.md). For a step-by-step setup on
Railway (backend, workers, databases) and Vercel (frontend), see
[docs/deploy-railway-vercel.md](docs/deploy-railway-vercel.md).

## API Documentation

Once running, accessible at [http://localhost:8000/docs](http://localhost:8000/docs)

## Contributing Workflow

- **Branch naming**: `feat/US-<number>-<short-description>` (e.g., `feat/US-1-create-account`)
- **Commit messages**: `feat(auth): implement user registration API (US-1)`
