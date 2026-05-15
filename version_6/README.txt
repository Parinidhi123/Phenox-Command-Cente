AURELIA COMMAND CENTER — FINAL VERSION 6

Owner: Parinidhi Jain
Company: Aurelia Works Pvt. Ltd.

PROJECT SUMMARY
Aurelia Command Center is a premium full-stack company operations dashboard. It manages company members, projects, tasks, timelines, work hours, access control, hierarchy, and project issue communication in one secure workspace.

TECH STACK
Backend: Python FastAPI
Database: SQLite
Frontend: HTML, CSS, Vanilla JavaScript
Deployment: Railway-ready

RUN LOCALLY
1. Open terminal in the final folder:
   cd pari_project/version_6

2. Start the app:
   ./run.sh

3. Open in browser:
   http://localhost:8006

LOGIN DETAILS
The app does not show credentials on screen.
All login credentials are inside:
LOGIN_CREDENTIALS.txt

Recommended owner login:
Email: parinidhi@aureliaworks.in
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
- Drag-and-drop task status updates
- Assigned work and workload view per employee
- Estimated hours and logged hours tracking
- Professional Issue Room chat for blockers, risks, decisions, and updates
- Project timeline and company activity timeline
- Premium dashboard graphics
- Dark mode

VERSION 6 POLISH
- Optimistic Kanban drag-and-drop: instant local move, no full refetch on success
- Server rejection rollback with toast message
- Esc closes modals, search, task drawer, and person drawer
- Cmd+K / Ctrl+K opens global search
- Click outside overlays to dismiss
- Smooth theme toggle without layout shake
- Login page admin-reset hint
- Better keyboard focus rings

RAILWAY DEPLOYMENT
Deploy root folder: version_6
Start command: python backend/main.py
Health check: /api/health

DEMO GUIDE
A 4-minute demo guide PDF is included:
DEMO_4_MIN_GUIDE.pdf
