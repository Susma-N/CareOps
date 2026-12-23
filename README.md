# CareOps — Unified Business Operations Platform

A full-stack business operations platform for service businesses, evolved from the original CareOps hackathon prototype (`index.html` preserved in the repository root).

## Architecture

- **Frontend (`frontend/`)**: Next.js 15 (`15.5.31`, App Router, `output: "standalone"`), React 18, TypeScript, Tailwind CSS, Recharts, Lucide React, Sonner toasts, Vitest + React Testing Library
- **Backend (`backend/`)**: Python FastAPI, Pydantic v2, SQLAlchemy 2.0 Async ORM, Alembic migrations, `PyJWT`, `bcrypt`, `cryptography` (Fernet / `MultiFernet` encryption at rest)
- **Database**: Portable async schema supporting **PostgreSQL 15** (`asyncpg`, `pg_advisory_xact_lock`) in Docker/production and **SQLite** (`aiosqlite`, `PRAGMA foreign_keys=ON`) for zero-config local development
- **Reliability & Background Jobs**:
  - **Transactional Outbox** (`outbox_events` table) — persists outbound email/SMS jobs inside DB transactions so slow provider HTTP calls never hold database connections open; retries with exponential backoff & idempotency keys
  - **Celery + Redis + Beat** (`backend/app/tasks/celery_app.py`) — dispatches outbox every 60s and scans 24h booking reminders every 15m (idempotent via `bookings.reminder_sent_at`)
- **External Integrations (`backend/app/integrations/providers.py`)**:
  - Supported & optional: SendGrid (Email), Twilio (SMS), Google Gemini (server-side AI reply suggestions)
  - Not yet implemented (honestly labeled in Settings): Google Calendar, AWS S3
- **Preserved Prototype**: `index.html` (original static hackathon SPA)

## Main Features

- **Business Onboarding**: 8-step persistent setup wizard with operating hours, booking preferences, services, forms, inventory, staff, and activation
- **Dashboard**: SQL-aggregated KPIs, timezone-aware day bounds, completed/projected revenue, booking breakdown chart, dynamic alerts, recent conversations, and paginated activity log
- **Unified Inbox**: Window-function optimized conversations (zero N+1), pagination, search/channel filters, transactional outbox delivery tracking, auto-pause on manual reply, and server-side AI reply suggestions
- **Bookings**: Full CRUD + edit, staff assignment/unassignment, status workflows, `buffer_min` + operating-hour validation, conflict locks, and automation triggers (`booking_created`, `booking_confirmed`, `booking_cancelled`, `booking_completed`)
- **Contacts**: CRUD, tags, search, server-side pagination, duplicate-email protection, and linked history profile modal
- **Forms**: Custom field builder (`text`, `textarea`, `email`, `number`, `checkbox`), soft-delete archiving preserving historical submissions, server-side field validation, and public submission route `/forms/[slug]/[formId]`
- **Inventory**: CRUD, search, pagination, atomic conditional stock adjustments (`UPDATE ... WHERE quantity + delta >= 0`), movement history, and automatic low-stock alerts
- **Staff Invitations & RBAC**: Secure CSPRNG invite tokens (stored as SHA-256 hash only, 72h expiry), `/invite/[token]` acceptance page, role enforcement (`owner`/`admin` vs `staff`), and JWT `token_version` invalidation on password change
- **Public Pages**: `/book/[slug]`, `/contact/[slug]`, `/forms/[slug]/[formId]`, and `/invite/[token]` with rate limiting
- **Profile & Security Settings**: Profile editing, password change with live token refresh, Fernet-encrypted integration credentials, and `X-Request-ID` / security headers

## Folder Structure

```text
careops/
├── backend/
│   ├── alembic/                 # Migrations: 11a9e4238a45 -> 0002_p1_hardening -> 0003_p2_p3
│   ├── app/
│   │   ├── api/v1/              # Auth, Workspace, Dashboard, Inbox, Bookings, Contacts, Forms, Inventory, Automation, Public
│   │   ├── core/                # Config, DB, security, encryption, pagination, rate limit, timezone utils
│   │   ├── integrations/        # SendGrid, Twilio, Gemini REST adapters
│   │   ├── models/              # 18 relational tables (workspace-isolated)
│   │   ├── schemas/             # Strict Pydantic v2 schemas
│   │   ├── services/            # Automation engine, transactional outbox, activity log, optional demo seeder
│   │   ├── tasks/               # Celery worker & Beat schedule
│   │   └── main.py              # FastAPI app, CORS, request ID, security headers, /health
│   ├── tests/                   # pytest suite (API, P0 security, P1 hardening, P2+P3)
│   ├── Dockerfile               # Non-root production container
│   ├── .dockerignore
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── src/app/                 # /, /book/[slug], /contact/[slug], /forms/[slug]/[formId], /invite/[token], error.tsx
│   ├── src/components/          # Modular views + shared UI primitives & PaginationControls
│   ├── src/lib/                 # Typed API client (401 auth sync) & AuthContext
│   ├── src/test/                # Vitest + React Testing Library tests
│   ├── Dockerfile               # Multi-stage standalone non-root container
│   ├── .dockerignore
│   ├── .env.example
│   └── package.json
├── docker-compose.yml           # Postgres 15 + Redis 7 + Backend + Celery Worker + Beat + Frontend
├── index.html                   # Original preserved hackathon prototype (static SPA)
├── vercel.json                  # Legacy static Vercel config for index.html only (NOT the full-stack app)
└── README.md
```

## Database Schema (18 Relational Tables)

`users` (`token_version`), `workspaces`, `staff`, `staff_invitations`, `integrations`, `contacts` (partial unique non-empty email), `services`, `availability`, `bookings` (`reminder_sent_at`, `RESTRICT` FK on `service_id`), `messages`, `forms`, `form_submissions` (`RESTRICT` FK on `form_id`), `inventory_items`, `inventory_transactions`, `automation_rules`, `automation_logs`, `activity_logs`, `outbox_events`.

## Local Setup

### 1. Backend (FastAPI)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env

# Initialize / upgrade database strictly via Alembic
alembic upgrade head

# Optional (development ONLY): seed demo workspace
python -m app.services.seed_demo

# Start API server (Swagger UI at http://localhost:8000/api/docs)
uvicorn app.main:app --reload --port 8000
```

**Development-only demo credentials**: `demo@careops.app` / `CareOps123!` (slug: `careops-wellness-clinic`). Remove/disable demo autofill in production builds.

### 2. Frontend (Next.js)

```powershell
cd frontend
copy .env.example .env.local
npm install
npm run dev
# Open http://localhost:3000
```

### 3. Docker Compose (PostgreSQL + Redis + Celery Worker & Beat + Full Stack)

Create a `.env` file in the repository root with `POSTGRES_PASSWORD`, `SECRET_KEY`, and `INTEGRATION_ENCRYPTION_KEY` (plus `ENVIRONMENT=production`, `ALLOWED_ORIGINS`, `PUBLIC_APP_URL`, `NEXT_PUBLIC_API_URL`, and `NEXT_PUBLIC_APP_URL` for production deployments), then run:

```bash
docker compose up -d --build
```

> **Note:** The root `vercel.json` serves only the preserved legacy `index.html` static prototype. Deploy the full-stack platform using Docker Compose (or separate Next.js, FastAPI, PostgreSQL 15, and Redis hosts).

Services bind PostgreSQL (`127.0.0.1:5432`) and Redis (`127.0.0.1:6379`) to localhost only for safety. `backend` runs `alembic upgrade head` automatically before starting `uvicorn --workers 2`, and `celery_worker` / `celery_beat` share the same database and Redis broker.

#### Health Verification

```bash
curl -fsS http://127.0.0.1:8000/health
curl -fsS -I http://127.0.0.1:3000/
```

#### PostgreSQL Backup & Restore

```bash
# Backup
docker compose exec -T postgres pg_dump -U "${POSTGRES_USER:-careops}" "${POSTGRES_DB:-careops}" > careops_$(date +%Y%m%d_%H%M%S).sql

# Restore (into target empty database)
docker compose exec -T postgres psql -U "${POSTGRES_USER:-careops}" "${POSTGRES_DB:-careops}" < careops_YYYYMMDD_HHMMSS.sql
```

#### SQLite Local Backup

```powershell
Copy-Item backend\careops.db "careops_backup_$(Get-Date -Format yyyyMMdd_HHmmss).db"
```

#### Integration Credential Configuration

Save SendGrid, Twilio, or Google Gemini credentials through **Settings → Integrations** (requires `INTEGRATION_ENCRYPTION_KEY` set) or via `backend/.env`. API responses mask secrets and never return plaintext credentials. See `GET /health` to verify whether email, SMS, AI, and Redis are configured.

## Environment Variables & Key Rotation

See [`backend/.env.example`](backend/.env.example) and [`frontend/.env.example`](frontend/.env.example). Never commit `.env` files.

- **Generate `SECRET_KEY`** (required when `ENVIRONMENT=production`, >=32 non-placeholder chars):
  ```bash
  python -c "import secrets; print(secrets.token_urlsafe(48))"
  ```
- **Generate `INTEGRATION_ENCRYPTION_KEY`** (required before saving provider keys via Settings):
  ```bash
  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```
- **Rotate `INTEGRATION_ENCRYPTION_KEY` (zero downtime)**: supply comma-separated keys `<new_key>,<old_key>`. New writes encrypt with `<new_key>`, while reads decrypt against both keys. Re-save integrations (or run a rotation script using `rotate_encrypted_value`) before removing `<old_key>`.

## Running Tests

```powershell
# Backend (pytest — all 12 tests)
cd backend
.\.venv\Scripts\python.exe -m pytest tests/ -v

# Frontend (Vitest + production build)
cd frontend
npm test
npm run build
```

## Known Limitations & External Dependencies

- **Local vs PostgreSQL/Docker/Redis**: Local tests ran on SQLite (`aiosqlite`). PostgreSQL 15 (`pg_advisory_xact_lock`, partial indexes, FK migrations), Docker Compose image builds, and live Redis/Celery runtime require a host with Docker/PostgreSQL/Redis installed.
- **External Providers**: SendGrid, Twilio, and Gemini require real API keys in `backend/.env` or Settings; otherwise actions honestly report `unconfigured` (and AI suggestions use a clearly labeled template fallback).
- **Google Calendar & AWS S3**: Not yet implemented and honestly labeled as *Not yet supported* in Settings.
- **In-memory rate limiter & auth storage**: Public endpoint rate limiting uses an in-memory sliding window (back with Redis for multi-instance scale). Auth tokens remain in `localStorage` with `token_version` revocation; migrating to `HttpOnly` cookies + CSRF is recommended as a separate future enhancement.
