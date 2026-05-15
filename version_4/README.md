# Version 4 — Aurelia Command Center

This is the best company-demo version.

Owner: **Parinidhi Jain**  
Company: **Aurelia Works Pvt. Ltd.**

## What is inside

- Python FastAPI backend
- SQLite SQL database
- Browser JavaScript frontend served by FastAPI
- Premium company-oriented UI with dashboard graphics
- 20 Indian company members
- Company hierarchy: CEO, executives, managers, project leads, specialists
- 10 realistic business projects
- Project-specific members
- Add company member option
- Add project option
- Add member to specific project option
- Add task to project option
- Drag-and-drop Kanban
- Task comments
- Time logging
- Project timeline and audit trail
- Company timeline page
- Global search
- Dark mode
- Railway deployment config


## Real company controls added

- Owner/Admin/Manager can block accounts depending on role level.
- Blocked users cannot log in.
- Team page shows active/blocked status.
- Work details drawer shows each person’s assigned tasks, open tasks, overdue tasks, estimated hours, logged hours, project breakdown, and recent time entries.
- Each project has a professional Issue Room for issues, blockers, risks, decisions, and updates.
- Messages can be pinned by managers/admins.

## Login

The login screen intentionally does **not** show credentials.

Use this file:

```text
LOGIN_DETAILS.txt
```

Recommended demo login:

```text
parinidhi@aureliaworks.in
password123
```

## Run locally

```bash
cd version_4
./run.sh
```

Open:

```text
http://localhost:8004
```

## Railway deploy

Root directory:

```text
version_4
```

Start command:

```bash
python backend/main.py
```

Health check:

```text
/api/health
```
