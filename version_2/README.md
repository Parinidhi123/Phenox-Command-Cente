# Version 2 — Enterprise WorkOS Competition Edition

A company-oriented Python/FastAPI project management system designed to look and feel closer to modern B2B SaaS tools.

## What changed from v1

- Organization/company model with company roles (`OWNER`, `ADMIN`, `MANAGER`, `MEMBER`)
- Client/project portfolio dashboard with executive KPIs
- Project health, budget hours, completion progress, and risk indicators
- Advanced Kanban with drag-and-drop status changes
- Task detail drawer with comments, activity timeline, and time logging
- Global search palette for projects, tasks, people, and clients
- Audit/activity log for task and project changes
- Dark mode, skeleton-like states, command/search UI, responsive company-grade shell
- Static frontend served by Python: no Node/npm required to run

## Run locally

```bash
cd version_2
./run.sh
```

Open: http://localhost:8002

Seed users:

- `ceo@luminaops.com` / `password123` — Owner
- `pm@luminaops.com` / `password123` — Manager
- `designer@luminaops.com` / `password123` — Member

## Key API endpoints

- Auth: `POST /api/auth/login`, `POST /api/auth/signup`, `GET /api/auth/me`
- Dashboard: `GET /api/dashboard`
- Search: `GET /api/search?q=...`
- Projects: `GET/POST /api/projects`, `GET/PATCH/DELETE /api/projects/{id}`
- Members: `GET/POST /api/projects/{id}/members`, `PATCH/DELETE /api/projects/{id}/members/{user_id}`
- Tasks: `GET/POST /api/projects/{id}/tasks`, `GET/PATCH/DELETE /api/tasks/{id}`
- Comments: `GET/POST /api/tasks/{id}/comments`
- Time: `GET/POST /api/tasks/{id}/time`
- Activity: `GET /api/projects/{id}/activity`, `GET /api/tasks/{id}/activity`

## Deploy note

Railway can run this as a single service. Set root directory to `version_2`, start command:

```bash
python backend/main.py
```

For production, set `APP_SECRET` to a long random value. SQLite is fine for judging/demo. For a real company deployment, switch the persistence layer to PostgreSQL.
