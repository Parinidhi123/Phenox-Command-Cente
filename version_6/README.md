# Aurelia Command Center — Final Version 6

Aurelia Command Center is a premium full-stack company operations dashboard for **Aurelia Works Pvt. Ltd.**, owned by **Parinidhi Jain**.

It helps leadership manage people, real projects, task status, work hours, project issues, company hierarchy, access control, and delivery timelines from one secure workspace.

---

## Final submission folder

Use only this folder for final work/submission:

```text
pari_project/version_6
```

---

## Tech stack

- **Backend:** Python, FastAPI
- **Database:** SQLite
- **Frontend:** HTML, CSS, Vanilla JavaScript
- **Deployment-ready:** Railway compatible

---

## How to run locally

```bash
cd pari_project/version_6
./run.sh
```

Then open:

```text
http://localhost:8006
```

Health check:

```text
http://localhost:8006/api/health
```

---

## Login credentials

The app does **not** show passwords on screen. Credentials are stored only in:

```text
LOGIN_CREDENTIALS.txt
```

Recommended owner login for demo/testing:

```text
Email: parinidhi@aureliaworks.in
Password: password123
```

All seeded company accounts use `password123` for local/demo use.

---

## Core capabilities

### 1. Secure company login

- Public signup is disabled in Version 6.
- Only seeded company accounts or accounts created by Owner/Admin/Manager can log in.
- Blocked users cannot log in.

### 2. Role-based access control

Roles included:

- OWNER
- ADMIN
- MANAGER
- MEMBER

Owner/Admin/Manager users can create members and manage access depending on their role.

### 3. Premium command dashboard

Dashboard shows:

- Project count
- Member count
- Open tasks
- Overdue tasks
- Logged hours
- Portfolio health graphics
- Status mix graphics
- Workload overview
- Latest activity

### 4. Project portfolio

Includes 10 realistic company projects such as:

- Enterprise client portal rollout
- HR onboarding automation
- Finance reconciliation dashboard
- Mobile field service app
- Customer support knowledge base
- Sales CRM cleanup sprint
- Data warehouse foundation
- Vendor compliance tracker
- Marketing campaign command center
- DevOps reliability upgrade

### 5. Project workspace

Each project includes:

- Kanban task board
- Drag-and-drop task status updates
- Task assignment
- Priority and due dates
- Project members
- Project pulse
- Timeline
- Issue Room chat

### 6. Professional Issue Room chat

Project teams can post:

- Issues
- Blockers
- Risks
- Decisions
- Updates
- General messages

Pinned messages are supported for important project notes.

### 7. Company hierarchy

The hierarchy page shows people in company order:

```text
CEO / Founder
→ COO / CTO / Managers
→ Project Leads
→ Engineers / QA / Sales / Support / Analysts
```

### 8. Team directory

Team page supports:

- View all members
- Add new company members
- View person workload
- See assigned work
- See estimated hours
- See logged hours
- See project allocation
- Block/unblock access

### 9. Timeline and audit activity

Timeline page shows:

- Project milestones
- Company-level activity
- Task updates
- Access-control activity
- Message and issue activity

### 10. Version 6 interaction polish

- Optimistic Kanban drag-and-drop updates the board instantly.
- No full project refetch after every successful drop.
- If the server rejects a move, the task snaps back and shows a toast.
- Press `Esc` to close search, modals, task drawer, or person drawer.
- Press `Cmd+K` / `Ctrl+K` to open global search from anywhere.
- Click outside overlays to dismiss them.
- Dark/light theme toggles without rebuilding the full shell.
- Login page includes a company-admin password reset hint.
- Keyboard focus rings are visible for professional accessibility.

---

## Railway deployment

Use `version_6` as the deploy root.

Recommended Railway start command:

```bash
python backend/main.py
```

The app reads Railway's `PORT` variable automatically. Locally it uses port `8006`.

---

## Files to submit

```text
Live URL
GitHub Repository Link
README.txt
4-minute demo video
```

Use this file for README upload if `.txt` is required:

```text
version_6/README.txt
```

Use this PDF to plan/show the demo:

```text
version_6/DEMO_4_MIN_GUIDE.pdf
```

---

## Demo recommendation

Use the owner account:

```text
parinidhi@aureliaworks.in / password123
```

Follow the PDF guide for a clean 4-minute walkthrough.
