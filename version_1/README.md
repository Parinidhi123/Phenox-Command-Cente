# Version 1 — Team Task Manager Base

A stable Python/FastAPI version of the Team Task Manager. This is the baseline version: auth, projects, project members, Kanban tasks, role-based access, dashboard, and seed data.

## Run locally

```bash
cd version_1
./run.sh
```

Open: http://localhost:8001

Seed users:

- `alice@acme.com` / `password123` — Admin
- `bob@acme.com` / `password123` — Member

## API

- `POST /api/auth/login`
- `POST /api/auth/signup`
- `GET /api/auth/me`
- `GET /api/dashboard`
- `GET/POST /api/projects`
- `GET/PATCH/DELETE /api/projects/{project_id}`
- `GET/POST /api/projects/{project_id}/tasks`
- `PATCH/DELETE /api/tasks/{task_id}`
- `GET/POST /api/projects/{project_id}/members`
- `GET /api/users?q=...`
