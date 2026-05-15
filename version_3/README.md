# Version 3 — Parinidhi WorkOS Competition Edition

This is the recommended submission version.

A company-oriented Team Task Manager built for **Parinidhi Jain** and a realistic 10-person Indian team at **Aurelia Works**. It uses Python/FastAPI for the backend, SQLite for the database, and a polished browser JavaScript frontend served by the same Python app.

## Highlights

- Owner: **Parinidhi Jain**
- 10 Indian team members with real roles and departments
- Real-life projects: e-commerce tracking, hospital appointment system, school LMS, restaurant booking, logistics dashboard, HR onboarding portal
- Signup/login authentication
- Organization roles: `OWNER`, `ADMIN`, `MANAGER`, `MEMBER`
- Project roles: `ADMIN`, `MEMBER`
- Executive dashboard with KPIs, workload, overdue work, audit trail
- Drag-and-drop Kanban
- Task detail drawer with comments, time log, and activity history
- Global command search
- Dark mode and premium SaaS UI
- REST APIs, SQL relationships, Pydantic validation, RBAC
- Railway-ready config

## Run locally

```bash
cd version_3
./run.sh
```

Open: http://localhost:8003

## Demo login

- `parinidhi@aureliaworks.in` / `password123` — Owner
- `aarav@aureliaworks.in` / `password123` — Manager
- `ananya@aureliaworks.in` / `password123` — Product Designer

## Deploy to Railway

1. Push the repo to GitHub.
2. Create a Railway project from the GitHub repo.
3. Set **Root Directory** to:

```text
version_3
```

4. Add environment variable:

```text
APP_SECRET=your-long-random-secret
```

5. If Railway asks for a start command, use:

```bash
python backend/main.py
```

6. Healthcheck path:

```text
/api/health
```

## Demo video flow

1. Login as Parinidhi Jain.
2. Show the dashboard KPIs and explain company-level overview.
3. Open Portfolio and show realistic projects/client names.
4. Open a project, drag a task across the Kanban board.
5. Open task drawer: show comments, activity, and time log.
6. Create a new task and assign it to one of the Indian team members.
7. Use global search.
8. Explain role-based access control.
