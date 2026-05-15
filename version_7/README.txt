PHENOX COMMAND CENTER — FINAL VERSION 7

Owner: Parinidhi Jain
Company: Phenox Works Pvt. Ltd.

PROJECT SUMMARY
Phenox Command Center is a premium full-stack company operations dashboard. It manages company members, projects, tasks, timelines, work hours, access control, hierarchy, and project issue communication in one secure workspace.

TECH STACK
Backend: Python FastAPI
Database: SQLite
Frontend: HTML, CSS, Vanilla JavaScript
Deployment: Railway-ready

RUN LOCALLY
1. Open terminal in the final folder:
   cd pari_project/version_7

2. Start the app:
   ./run.sh

3. Open in browser:
   http://localhost:8007

LOGIN DETAILS
The app does not show credentials on screen.
All login credentials are inside:
LOGIN_CREDENTIALS.txt

Recommended owner login:
Email: parinidhi@phenoxworks.in
Password: password123

MAIN FEATURES
- Secure company login
- Public signup disabled
- Owner/Admin/Manager/Member role-based access
- Block and unblock employee accounts
- Company hierarchy view
- 20 seeded Indian company members
- 10 realistic company projects
- Add company members
- Add projects
- Add members to projects
- Kanban task board
- Optimistic drag-and-drop task movement
- Assigned work and workload view per employee
- Estimated hours and logged hours tracking
- Professional Issue Room chat for blockers, risks, decisions, and updates
- Project timeline and company activity timeline
- Premium dashboard graphics
- Dark mode
- Esc closes modals/search/drawers
- Cmd+K / Ctrl+K global search shortcut

VERSION 7 POLISH
- Product renamed to Phenox Command Center
- Demo guide kept as PDF only
- README kept as TXT only
- Login credentials kept as TXT only
- Private GitHub + Railway deployment guide included as TXT
- Optimistic Kanban drag-and-drop: instant local move, no full refetch on success
- Server rejection rollback with toast message
- Click outside overlays to dismiss
- Login page admin-reset hint
- Better keyboard focus rings

RAILWAY DEPLOYMENT
Deploy root folder: version_7
Start command: python backend/main.py
Health check: /api/health

DEMO GUIDE
Use this PDF for the 4-minute demo:
DEMO_4_MIN_GUIDE.pdf

PRIVATE DEPLOYMENT GUIDE
Use this file:
DEPLOY_STEP_BY_STEP.txt
