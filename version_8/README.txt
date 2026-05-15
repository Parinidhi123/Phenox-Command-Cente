PHENOX COMMAND CENTER — FINAL VERSION 8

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
   cd pari_project/version_8

2. Start the app:
   ./run.sh

3. Open in browser:
   http://localhost:8008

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
- 45 seeded Indian company members
- 11 realistic company projects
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
- Executive Insights page
- Dedicated Intern Cohort section
- 25 seeded interns with login accounts
- Intern workload lanes, department heatmap, roadmap graphic, and intern cards
- Donut, bar, line, radar, matrix, heatmap, and workload lane charts
- Calming eye-friendly gradient UI
- Portfolio health score and leadership focus recommendations
- Dark mode
- Esc closes modals/search/drawers
- Cmd+K / Ctrl+K global search shortcut

VERSION 8 POLISH
- Calmer premium blue/mint/lavender visual system
- Executive chart wall with graph cards
- Portfolio risk matrix and department heatmap
- People workload lane charts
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
Deploy root folder: version_8
Start command: python backend/main.py
Health check: /api/health

DEMO GUIDE
Use this PDF for the 4-minute demo:
DEMO_4_MIN_GUIDE.pdf

PRIVATE DEPLOYMENT GUIDE
Use this file:
DEPLOY_STEP_BY_STEP.txt
