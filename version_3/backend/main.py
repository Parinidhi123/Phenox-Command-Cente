from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.getenv("DATABASE_PATH", ROOT / "parinidhi_workos_v3.db"))
SECRET = os.getenv("APP_SECRET", "dev-secret-change-me")
PORT = int(os.getenv("PORT", "8003"))

app = FastAPI(title="Parinidhi WorkOS v3", version="3.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------- small framework helpers ----------

def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def today_iso() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def uid(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def one(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> dict[str, Any] | None:
    row = conn.execute(sql, args).fetchone()
    return dict(row) if row else None


def all_rows(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 160_000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$", 2)
        check = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 160_000).hex()
        return hmac.compare_digest(check, digest)
    except Exception:
        return False


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def make_token(user_id: str, org_id: str) -> str:
    payload = {"sub": user_id, "org": org_id, "exp": (datetime.now(timezone.utc) + timedelta(days=7)).timestamp()}
    body = b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = b64(hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def decode_token(token: str) -> dict[str, str]:
    try:
        body, sig = token.split(".", 1)
        expected = b64(hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            raise ValueError("bad signature")
        payload = json.loads(unb64(body))
        if payload["exp"] < datetime.now(timezone.utc).timestamp():
            raise ValueError("expired")
        return {"user_id": payload["sub"], "org_id": payload["org"]}
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")


def current_context(authorization: str = Header(default="")) -> dict[str, Any]:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = decode_token(authorization.removeprefix("Bearer ").strip())
    with db() as conn:
        user = one(conn, "SELECT id,name,email,title,department,avatar_color,created_at FROM users WHERE id=?", (token["user_id"],))
        membership = one(
            conn,
            "SELECT org_id,role,department FROM organization_members WHERE org_id=? AND user_id=?",
            (token["org_id"], token["user_id"]),
        )
        org = one(conn, "SELECT id,name,domain,plan,created_at FROM organizations WHERE id=?", (token["org_id"],))
    if not user or not membership or not org:
        raise HTTPException(status_code=401, detail="Session no longer valid")
    return {"user": user, "org": org, "orgRole": membership["role"], "orgDepartment": membership["department"]}


def can_manage_org(ctx: dict[str, Any]) -> bool:
    return ctx["orgRole"] in {"OWNER", "ADMIN", "MANAGER"}


def require_org_manager(ctx: dict[str, Any]) -> None:
    if not can_manage_org(ctx):
        raise HTTPException(403, "Manager, Admin, or Owner role required")


def get_project_role(conn: sqlite3.Connection, project_id: str, user_id: str) -> str | None:
    row = conn.execute("SELECT role FROM project_members WHERE project_id=? AND user_id=?", (project_id, user_id)).fetchone()
    return row["role"] if row else None


def require_project_member(conn: sqlite3.Connection, project_id: str, ctx: dict[str, Any]) -> str:
    project = one(conn, "SELECT id,org_id FROM projects WHERE id=?", (project_id,))
    if not project or project["org_id"] != ctx["org"]["id"]:
        raise HTTPException(404, "Project not found")
    role = get_project_role(conn, project_id, ctx["user"]["id"])
    if not role and not can_manage_org(ctx):
        raise HTTPException(403, "You are not a project member")
    return role or ctx["orgRole"]


def log_activity(conn: sqlite3.Connection, ctx: dict[str, Any], action: str, detail: str, project_id: str | None = None, task_id: str | None = None) -> None:
    conn.execute(
        "INSERT INTO activity VALUES (?,?,?,?,?,?,?,?)",
        (uid("act"), ctx["org"]["id"], project_id, task_id, ctx["user"]["id"], action, detail, utcnow()),
    )


def json_loads(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except Exception:
        return fallback


def user_public(conn: sqlite3.Connection, user_id: str | None) -> dict[str, Any] | None:
    if not user_id:
        return None
    return one(conn, "SELECT id,name,email,title,department,avatar_color FROM users WHERE id=?", (user_id,))


def task_out(conn: sqlite3.Connection, row: dict[str, Any] | sqlite3.Row) -> dict[str, Any]:
    t = dict(row)
    t["dueDate"] = t.pop("due_date")
    t["assigneeId"] = t.pop("assignee_id")
    t["createdById"] = t.pop("created_by_id")
    t["estimatedHours"] = t.pop("estimated_hours")
    t["loggedHours"] = t.pop("logged_hours")
    t["tags"] = json_loads(t.get("tags"), [])
    t["assignee"] = user_public(conn, t["assigneeId"])
    t["creator"] = user_public(conn, t["createdById"])
    return t


def project_out(conn: sqlite3.Connection, p: dict[str, Any], user_id: str | None = None) -> dict[str, Any]:
    project_id = p["id"]
    total = conn.execute("SELECT COUNT(*) c FROM tasks WHERE project_id=?", (project_id,)).fetchone()["c"]
    done = conn.execute("SELECT COUNT(*) c FROM tasks WHERE project_id=? AND status='DONE'", (project_id,)).fetchone()["c"]
    overdue = conn.execute("SELECT COUNT(*) c FROM tasks WHERE project_id=? AND status!='DONE' AND due_date IS NOT NULL AND due_date<?", (project_id, today_iso())).fetchone()["c"]
    logged = conn.execute("SELECT COALESCE(SUM(logged_hours),0) c FROM tasks WHERE project_id=?", (project_id,)).fetchone()["c"]
    members = conn.execute("SELECT COUNT(*) c FROM project_members WHERE project_id=?", (project_id,)).fetchone()["c"]
    out = dict(p)
    out["ownerId"] = out.pop("owner_id")
    out["budgetHours"] = out.pop("budget_hours")
    out["startDate"] = out.pop("start_date")
    out["dueDate"] = out.pop("due_date")
    out["memberCount"] = members
    out["taskCount"] = total
    out["doneCount"] = done
    out["overdueCount"] = overdue
    out["loggedHours"] = round(logged or 0, 2)
    out["progress"] = round((done / total) * 100) if total else 0
    out["owner"] = user_public(conn, out["ownerId"])
    if user_id:
        out["myRole"] = get_project_role(conn, project_id, user_id) or "ORG_" + p.get("status", "MEMBER")
    return out

# ---------- request models ----------

class SignupIn(BaseModel):
    organizationName: str = Field(default="New Company", min_length=2)
    name: str = Field(min_length=2)
    email: EmailStr
    password: str = Field(min_length=8)
    title: str | None = None
    department: str | None = None

class LoginIn(BaseModel):
    email: EmailStr
    password: str

class ProjectIn(BaseModel):
    name: str = Field(min_length=2)
    description: str | None = None
    clientName: str | None = None
    status: str = "ACTIVE"
    budgetHours: float = 120
    startDate: str | None = None
    dueDate: str | None = None

class ProjectPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    clientName: str | None = None
    status: str | None = None
    budgetHours: float | None = None
    startDate: str | None = None
    dueDate: str | None = None

class TaskIn(BaseModel):
    title: str = Field(min_length=2)
    description: str | None = None
    status: str = "TODO"
    priority: str = "MEDIUM"
    impact: str = "MEDIUM"
    dueDate: str | None = None
    assigneeId: str | None = None
    estimatedHours: float = 4
    tags: list[str] = []

class TaskPatch(BaseModel):
    title: str | None = None
    description: str | None = None
    status: str | None = None
    priority: str | None = None
    impact: str | None = None
    dueDate: str | None = None
    assigneeId: str | None = None
    estimatedHours: float | None = None
    loggedHours: float | None = None
    tags: list[str] | None = None

class MemberIn(BaseModel):
    userId: str | None = None
    email: EmailStr | None = None
    role: str = "MEMBER"

class MemberPatch(BaseModel):
    role: str

class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)

class TimeIn(BaseModel):
    minutes: int = Field(gt=0, le=24*60)
    note: str | None = None


# ---------- database + seed ----------

def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS organizations(
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              domain TEXT,
              plan TEXT NOT NULL DEFAULT 'TEAM',
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS users(
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              email TEXT NOT NULL UNIQUE,
              password_hash TEXT NOT NULL,
              title TEXT,
              department TEXT,
              avatar_color TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS organization_members(
              id TEXT PRIMARY KEY,
              org_id TEXT NOT NULL,
              user_id TEXT NOT NULL,
              role TEXT NOT NULL CHECK(role IN ('OWNER','ADMIN','MANAGER','MEMBER')),
              department TEXT,
              created_at TEXT NOT NULL,
              UNIQUE(org_id,user_id),
              FOREIGN KEY(org_id) REFERENCES organizations(id) ON DELETE CASCADE,
              FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS projects(
              id TEXT PRIMARY KEY,
              org_id TEXT NOT NULL,
              name TEXT NOT NULL,
              description TEXT,
              client_name TEXT,
              status TEXT NOT NULL CHECK(status IN ('ACTIVE','AT_RISK','PAUSED','COMPLETED')),
              budget_hours REAL NOT NULL DEFAULT 120,
              start_date TEXT,
              due_date TEXT,
              owner_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              FOREIGN KEY(org_id) REFERENCES organizations(id) ON DELETE CASCADE,
              FOREIGN KEY(owner_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS project_members(
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL,
              user_id TEXT NOT NULL,
              role TEXT NOT NULL CHECK(role IN ('ADMIN','MEMBER')),
              created_at TEXT NOT NULL,
              UNIQUE(project_id,user_id),
              FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
              FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS tasks(
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL,
              title TEXT NOT NULL,
              description TEXT,
              status TEXT NOT NULL CHECK(status IN ('TODO','IN_PROGRESS','IN_REVIEW','DONE')),
              priority TEXT NOT NULL CHECK(priority IN ('LOW','MEDIUM','HIGH','URGENT')),
              impact TEXT NOT NULL CHECK(impact IN ('LOW','MEDIUM','HIGH')),
              due_date TEXT,
              assignee_id TEXT,
              created_by_id TEXT NOT NULL,
              estimated_hours REAL NOT NULL DEFAULT 0,
              logged_hours REAL NOT NULL DEFAULT 0,
              tags TEXT NOT NULL DEFAULT '[]',
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
              FOREIGN KEY(assignee_id) REFERENCES users(id) ON DELETE SET NULL,
              FOREIGN KEY(created_by_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS comments(
              id TEXT PRIMARY KEY,
              task_id TEXT NOT NULL,
              user_id TEXT NOT NULL,
              body TEXT NOT NULL,
              created_at TEXT NOT NULL,
              FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE,
              FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS time_entries(
              id TEXT PRIMARY KEY,
              task_id TEXT NOT NULL,
              user_id TEXT NOT NULL,
              minutes INTEGER NOT NULL,
              note TEXT,
              created_at TEXT NOT NULL,
              FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE,
              FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS activity(
              id TEXT PRIMARY KEY,
              org_id TEXT NOT NULL,
              project_id TEXT,
              task_id TEXT,
              user_id TEXT,
              action TEXT NOT NULL,
              detail TEXT NOT NULL,
              created_at TEXT NOT NULL,
              FOREIGN KEY(org_id) REFERENCES organizations(id) ON DELETE CASCADE,
              FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
              FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE,
              FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id);
            CREATE INDEX IF NOT EXISTS idx_tasks_assignee ON tasks(assignee_id);
            CREATE INDEX IF NOT EXISTS idx_activity_project ON activity(project_id, created_at DESC);
            """
        )
        if conn.execute("SELECT COUNT(*) c FROM organizations").fetchone()["c"] == 0:
            seed(conn)


def seed(conn: sqlite3.Connection) -> None:
    org = uid("org")
    now_s = utcnow()
    today = datetime.now(timezone.utc).date()
    conn.execute("INSERT INTO organizations VALUES (?,?,?,?,?)", (org, "Aurelia Works", "aureliaworks.in", "BUSINESS", now_s))

    # 10-person Indian company team. Parinidhi Jain is the owner.
    people = [
        (uid("usr"), "Parinidhi Jain", "parinidhi@aureliaworks.in", "Founder & CEO", "Leadership", "#7c3aed", "OWNER"),
        (uid("usr"), "Aarav Mehta", "aarav@aureliaworks.in", "Delivery Manager", "Operations", "#2563eb", "MANAGER"),
        (uid("usr"), "Nisha Verma", "nisha@aureliaworks.in", "People Ops Lead", "HR", "#dc2626", "ADMIN"),
        (uid("usr"), "Vikram Rao", "vikram@aureliaworks.in", "Operations Lead", "Operations", "#0f766e", "MANAGER"),
        (uid("usr"), "Ananya Sharma", "ananya@aureliaworks.in", "Product Designer", "Design", "#db2777", "MEMBER"),
        (uid("usr"), "Rohan Iyer", "rohan@aureliaworks.in", "Full-stack Engineer", "Engineering", "#059669", "MEMBER"),
        (uid("usr"), "Dev Patel", "dev@aureliaworks.in", "Backend Engineer", "Engineering", "#0891b2", "MEMBER"),
        (uid("usr"), "Meera Nair", "meera@aureliaworks.in", "QA Lead", "Quality", "#ea580c", "MEMBER"),
        (uid("usr"), "Kabir Malhotra", "kabir@aureliaworks.in", "Data Analyst", "Analytics", "#4f46e5", "MEMBER"),
        (uid("usr"), "Isha Kapoor", "isha@aureliaworks.in", "Marketing Lead", "Marketing", "#be123c", "MEMBER"),
    ]
    ids = {name: user_id for user_id, name, *_ in people}
    for user_id, name, email, title, dept, color, role in people:
        conn.execute("INSERT INTO users VALUES (?,?,?,?,?,?,?,?)", (user_id, name, email, hash_password("password123"), title, dept, color, now_s))
        conn.execute("INSERT INTO organization_members VALUES (?,?,?,?,?,?)", (uid("om"), org, user_id, role, dept, now_s))

    projects = [
        (uid("prj"), "E-commerce Order Tracking Platform", "Live order tracking, customer notifications, refunds workflow, and admin dashboard for a growing online retail brand.", "UrbanKart Retail", "ACTIVE", 320, str(today - timedelta(days=18)), str(today + timedelta(days=28)), ids["Aarav Mehta"]),
        (uid("prj"), "Hospital Appointment & Queue System", "Online doctor booking, OPD queue display, patient SMS updates, and staff scheduling for a clinic chain.", "CarePlus Clinics", "AT_RISK", 260, str(today - timedelta(days=24)), str(today + timedelta(days=10)), ids["Vikram Rao"]),
        (uid("prj"), "School Learning Management Portal", "Homework uploads, attendance, parent notices, teacher dashboard, and student progress reports.", "Greenfield Public School", "ACTIVE", 210, str(today - timedelta(days=12)), str(today + timedelta(days=35)), ids["Parinidhi Jain"]),
        (uid("prj"), "Restaurant Table Booking App", "Table reservations, waitlist management, menu highlights, and WhatsApp confirmation for a busy restaurant group.", "Tandoor & Co.", "ACTIVE", 150, str(today - timedelta(days=7)), str(today + timedelta(days=20)), ids["Ananya Sharma"]),
        (uid("prj"), "Logistics Delivery Operations Dashboard", "Driver assignment, delivery ETA tracking, failed-delivery reasons, and branch performance analytics.", "SwiftMove Logistics", "ACTIVE", 290, str(today - timedelta(days=30)), str(today + timedelta(days=45)), ids["Rohan Iyer"]),
        (uid("prj"), "Employee Onboarding & HR Portal", "Offer acceptance, document collection, onboarding checklist, asset allocation, and HR approval flows.", "Aurelia Works Internal", "COMPLETED", 120, str(today - timedelta(days=55)), str(today - timedelta(days=3)), ids["Nisha Verma"]),
    ]
    for project_id, name, desc, client, status, budget, start, due, owner in projects:
        conn.execute("INSERT INTO projects VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (project_id, org, name, desc, client, status, budget, start, due, owner, now_s, now_s))
        for user_id, person_name, *_ in people:
            project_role = "ADMIN" if user_id in {owner, ids["Parinidhi Jain"], ids["Aarav Mehta"]} else "MEMBER"
            conn.execute("INSERT INTO project_members VALUES (?,?,?,?,?)", (uid("pmem"), project_id, user_id, project_role, now_s))
        log_seed_activity(conn, org, project_id, owner, "PROJECT_CREATED", f"Created real-life project: {name}")

    p1, p2, p3, p4, p5, p6 = [p[0] for p in projects]
    tasks = [
        (p1, "Build customer order timeline", "Show placed, packed, shipped, out-for-delivery, and delivered states with clean customer-facing copy.", "IN_PROGRESS", "URGENT", "HIGH", str(today + timedelta(days=4)), ids["Rohan Iyer"], ids["Aarav Mehta"], 18, 9.5, ["frontend", "customer"]),
        (p1, "Integrate courier webhook events", "Receive Delhivery/Shiprocket-style webhook payloads and normalize delivery status updates.", "TODO", "HIGH", "HIGH", str(today + timedelta(days=8)), ids["Dev Patel"], ids["Rohan Iyer"], 22, 2, ["api", "logistics"]),
        (p1, "Design refund escalation queue", "Create admin screens for delayed refunds, failed pickups, and customer follow-up ownership.", "IN_REVIEW", "HIGH", "MEDIUM", str(today + timedelta(days=6)), ids["Ananya Sharma"], ids["Parinidhi Jain"], 12, 10, ["design", "ops"]),
        (p2, "Fix doctor availability conflict rules", "Prevent double booking when doctors switch between OPD rooms and teleconsultation slots.", "IN_PROGRESS", "URGENT", "HIGH", str(today - timedelta(days=1)), ids["Dev Patel"], ids["Vikram Rao"], 16, 18, ["risk", "scheduling"]),
        (p2, "Create OPD waiting-room display", "Large-screen queue view for token numbers, department, doctor room, and estimated wait time.", "TODO", "HIGH", "HIGH", str(today + timedelta(days=3)), ids["Rohan Iyer"], ids["Aarav Mehta"], 14, 3, ["frontend", "clinic"]),
        (p2, "Run appointment booking QA", "Test patient booking, cancellation, reschedule, and staff override workflows on mobile.", "TODO", "MEDIUM", "HIGH", str(today + timedelta(days=5)), ids["Meera Nair"], ids["Vikram Rao"], 10, 0, ["qa", "mobile"]),
        (p3, "Teacher homework upload module", "Teachers can attach PDFs/images, set deadlines, and view submissions by class.", "IN_PROGRESS", "HIGH", "MEDIUM", str(today + timedelta(days=11)), ids["Rohan Iyer"], ids["Parinidhi Jain"], 20, 8, ["education", "files"]),
        (p3, "Parent notification templates", "Create message templates for absentee alerts, homework reminders, and exam notices.", "TODO", "MEDIUM", "MEDIUM", str(today + timedelta(days=9)), ids["Isha Kapoor"], ids["Parinidhi Jain"], 6, 1, ["content", "notifications"]),
        (p3, "Attendance analytics dashboard", "Daily class attendance, absent trends, and downloadable monthly reports.", "TODO", "HIGH", "HIGH", str(today + timedelta(days=15)), ids["Kabir Malhotra"], ids["Aarav Mehta"], 16, 0, ["analytics", "school"]),
        (p4, "Reservation calendar UI", "Mobile-first booking calendar with available table slots, party size, and special requests.", "IN_REVIEW", "HIGH", "MEDIUM", str(today + timedelta(days=4)), ids["Ananya Sharma"], ids["Ananya Sharma"], 10, 8, ["design", "booking"]),
        (p4, "WhatsApp booking confirmation flow", "Send reservation confirmation and cancellation links through WhatsApp-style messages.", "TODO", "MEDIUM", "MEDIUM", str(today + timedelta(days=13)), ids["Dev Patel"], ids["Rohan Iyer"], 12, 0, ["integration", "whatsapp"]),
        (p5, "Driver dispatch board", "Ops team can assign drivers, update delivery runs, and see delayed packages by branch.", "IN_PROGRESS", "URGENT", "HIGH", str(today + timedelta(days=2)), ids["Vikram Rao"], ids["Rohan Iyer"], 24, 15, ["operations", "dashboard"]),
        (p5, "Failed delivery reason analytics", "Group failed deliveries by route, reason, branch, and driver for weekly operations review.", "TODO", "HIGH", "HIGH", str(today + timedelta(days=18)), ids["Kabir Malhotra"], ids["Aarav Mehta"], 14, 2, ["analytics", "logistics"]),
        (p5, "Delivery ETA API contract", "Document API payloads for ETA updates, driver status, and branch-level SLA metrics.", "IN_REVIEW", "MEDIUM", "MEDIUM", str(today + timedelta(days=7)), ids["Dev Patel"], ids["Rohan Iyer"], 8, 6, ["api", "docs"]),
        (p6, "Offer-letter acceptance flow", "Candidates can accept offer, upload documents, and see onboarding checklist progress.", "DONE", "HIGH", "MEDIUM", str(today - timedelta(days=15)), ids["Nisha Verma"], ids["Nisha Verma"], 14, 14, ["hr", "completed"]),
        (p6, "Asset allocation approval", "Managers approve laptop, ID card, email access, and software accounts for new joiners.", "DONE", "MEDIUM", "MEDIUM", str(today - timedelta(days=9)), ids["Vikram Rao"], ids["Nisha Verma"], 10, 9.5, ["workflow", "internal"]),
        (p6, "New joiner feedback survey", "Collect feedback after week one and summarize onboarding satisfaction for HR.", "DONE", "LOW", "MEDIUM", str(today - timedelta(days=4)), ids["Kabir Malhotra"], ids["Nisha Verma"], 5, 5, ["survey", "hr"]),
    ]
    for project_id, title, desc, status, priority, impact, due, assignee, creator, est, logged, tags in tasks:
        task_id = uid("tsk")
        conn.execute(
            "INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, project_id, title, desc, status, priority, impact, due, assignee, creator, est, logged, json.dumps(tags), now_s, now_s),
        )
        log_seed_activity(conn, org, project_id, creator, "TASK_CREATED", f"Created task: {title}", task_id)
        if logged:
            conn.execute("INSERT INTO time_entries VALUES (?,?,?,?,?,?)", (uid("time"), task_id, assignee, int(logged * 60), "Seeded realistic project work log", now_s))
        if priority in {"URGENT", "HIGH"} or "dashboard" in title.lower():
            conn.execute("INSERT INTO comments VALUES (?,?,?,?,?)", (uid("cmt"), task_id, ids["Parinidhi Jain"], "Please keep this visible in the demo and update blockers before review.", now_s))
            log_seed_activity(conn, org, project_id, ids["Parinidhi Jain"], "COMMENT_ADDED", "Added owner review comment", task_id)

def log_seed_activity(conn: sqlite3.Connection, org_id: str, project_id: str, user_id: str, action: str, detail: str, task_id: str | None = None) -> None:
    conn.execute("INSERT INTO activity VALUES (?,?,?,?,?,?,?,?)", (uid("act"), org_id, project_id, task_id, user_id, action, detail, utcnow()))


@app.on_event("startup")
def startup() -> None:
    init_db()

# ---------- auth ----------

@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": "3.0.0", "stack": "Python FastAPI + SQLite + Vanilla JS"}

@app.post("/api/auth/signup")
def signup(payload: SignupIn) -> dict[str, Any]:
    with db() as conn:
        if one(conn, "SELECT id FROM users WHERE lower(email)=lower(?)", (payload.email,)):
            raise HTTPException(409, "Email already registered")
        org_id = uid("org")
        user_id = uid("usr")
        domain = payload.email.split("@")[-1]
        conn.execute("INSERT INTO organizations VALUES (?,?,?,?,?)", (org_id, payload.organizationName, domain, "TEAM", utcnow()))
        conn.execute(
            "INSERT INTO users VALUES (?,?,?,?,?,?,?,?)",
            (user_id, payload.name, payload.email.lower(), hash_password(payload.password), payload.title or "Founder", payload.department or "General", "#4f46e5", utcnow()),
        )
        conn.execute("INSERT INTO organization_members VALUES (?,?,?,?,?,?)", (uid("om"), org_id, user_id, "OWNER", payload.department or "General", utcnow()))
        user = one(conn, "SELECT id,name,email,title,department,avatar_color,created_at FROM users WHERE id=?", (user_id,))
        org = one(conn, "SELECT id,name,domain,plan,created_at FROM organizations WHERE id=?", (org_id,))
    return {"token": make_token(user_id, org_id), "user": user, "org": org, "orgRole": "OWNER"}

@app.post("/api/auth/login")
def login(payload: LoginIn) -> dict[str, Any]:
    with db() as conn:
        row = one(conn, "SELECT * FROM users WHERE lower(email)=lower(?)", (payload.email,))
        if not row or not verify_password(payload.password, row["password_hash"]):
            raise HTTPException(401, "Invalid email or password")
        membership = one(conn, "SELECT * FROM organization_members WHERE user_id=? ORDER BY created_at LIMIT 1", (row["id"],))
        org = one(conn, "SELECT id,name,domain,plan,created_at FROM organizations WHERE id=?", (membership["org_id"],))
        user = {k: row[k] for k in ["id", "name", "email", "title", "department", "avatar_color", "created_at"]}
    return {"token": make_token(row["id"], org["id"]), "user": user, "org": org, "orgRole": membership["role"]}

@app.get("/api/auth/me")
def me(ctx: dict = Depends(current_context)) -> dict[str, Any]:
    return ctx

# ---------- dashboard + search ----------

@app.get("/api/dashboard")
def dashboard(ctx: dict = Depends(current_context)) -> dict[str, Any]:
    org_id = ctx["org"]["id"]
    user_id = ctx["user"]["id"]
    with db() as conn:
        project_filter = "p.org_id=?" if can_manage_org(ctx) else "p.org_id=? AND EXISTS(SELECT 1 FROM project_members pm WHERE pm.project_id=p.id AND pm.user_id=?)"
        args = (org_id,) if can_manage_org(ctx) else (org_id, user_id)
        projects_raw = all_rows(conn, f"SELECT * FROM projects p WHERE {project_filter} ORDER BY due_date ASC", args)
        projects = [project_out(conn, p, user_id) for p in projects_raw]
        project_ids = [p["id"] for p in projects_raw]
        if project_ids:
            placeholders = ",".join("?" * len(project_ids))
            tasks = all_rows(conn, f"SELECT * FROM tasks WHERE project_id IN ({placeholders}) ORDER BY due_date IS NULL, due_date ASC", tuple(project_ids))
        else:
            tasks = []
        members = all_rows(conn, "SELECT u.id,u.name,u.email,u.title,u.department,u.avatar_color,om.role FROM users u JOIN organization_members om ON om.user_id=u.id WHERE om.org_id=? ORDER BY u.name", (org_id,))
        activity = all_rows(conn, "SELECT a.*,u.name AS actor_name FROM activity a LEFT JOIN users u ON u.id=a.user_id WHERE a.org_id=? ORDER BY a.created_at DESC LIMIT 10", (org_id,))
    today = today_iso()
    counts = {
        "projects": len(projects),
        "members": len(members),
        "tasks": len(tasks),
        "todo": sum(1 for t in tasks if t["status"] == "TODO"),
        "inProgress": sum(1 for t in tasks if t["status"] == "IN_PROGRESS"),
        "inReview": sum(1 for t in tasks if t["status"] == "IN_REVIEW"),
        "done": sum(1 for t in tasks if t["status"] == "DONE"),
        "overdue": sum(1 for t in tasks if t["due_date"] and t["due_date"] < today and t["status"] != "DONE"),
        "atRisk": sum(1 for p in projects if p["status"] == "AT_RISK" or p["overdueCount"] > 0 or p["loggedHours"] > p["budgetHours"]),
        "loggedHours": round(sum(float(t["logged_hours"] or 0) for t in tasks), 1),
        "budgetHours": round(sum(float(p["budgetHours"] or 0) for p in projects), 1),
    }
    my_tasks = []
    overdue_tasks = []
    for t in tasks:
        out = task_out(db(), t) if False else dict(t)
        # lightweight payload for dashboard
        proj = next((p for p in projects if p["id"] == t["project_id"]), None)
        item = {
            "id": t["id"], "projectId": t["project_id"], "projectName": proj["name"] if proj else "Project",
            "title": t["title"], "status": t["status"], "priority": t["priority"], "dueDate": t["due_date"], "assigneeId": t["assignee_id"],
        }
        if t["assignee_id"] == user_id and t["status"] != "DONE":
            my_tasks.append(item)
        if t["due_date"] and t["due_date"] < today and t["status"] != "DONE":
            overdue_tasks.append(item)
    workload = []
    for m in members:
        assigned = [t for t in tasks if t["assignee_id"] == m["id"] and t["status"] != "DONE"]
        workload.append({"user": m, "openTasks": len(assigned), "hours": round(sum(float(t["estimated_hours"] or 0) for t in assigned), 1)})
    return {"counts": counts, "projects": projects, "members": members, "myTasks": my_tasks[:8], "overdueTasks": overdue_tasks[:8], "workload": workload, "activity": activity}

@app.get("/api/search")
def search(q: str = Query(default="", max_length=80), ctx: dict = Depends(current_context)) -> dict[str, Any]:
    q_like = f"%{q.strip()}%"
    org_id = ctx["org"]["id"]
    with db() as conn:
        projects = all_rows(conn, "SELECT id,name,client_name,status FROM projects WHERE org_id=? AND (lower(name) LIKE lower(?) OR lower(client_name) LIKE lower(?)) LIMIT 8", (org_id, q_like, q_like))
        tasks = all_rows(conn, "SELECT t.id,t.project_id,t.title,t.status,t.priority,p.name AS project_name FROM tasks t JOIN projects p ON p.id=t.project_id WHERE p.org_id=? AND lower(t.title) LIKE lower(?) LIMIT 10", (org_id, q_like))
        people = all_rows(conn, "SELECT u.id,u.name,u.email,u.title,u.department FROM users u JOIN organization_members om ON om.user_id=u.id WHERE om.org_id=? AND (lower(u.name) LIKE lower(?) OR lower(u.email) LIKE lower(?)) LIMIT 8", (org_id, q_like, q_like))
    return {"projects": projects, "tasks": tasks, "people": people}

# ---------- projects ----------

@app.get("/api/projects")
def list_projects(ctx: dict = Depends(current_context)) -> dict[str, Any]:
    org_id = ctx["org"]["id"]
    user_id = ctx["user"]["id"]
    with db() as conn:
        if can_manage_org(ctx):
            rows = all_rows(conn, "SELECT * FROM projects WHERE org_id=? ORDER BY updated_at DESC", (org_id,))
        else:
            rows = all_rows(conn, "SELECT p.* FROM projects p JOIN project_members pm ON pm.project_id=p.id WHERE p.org_id=? AND pm.user_id=? ORDER BY p.updated_at DESC", (org_id, user_id))
        projects = [project_out(conn, p, user_id) for p in rows]
    return {"projects": projects}

@app.post("/api/projects")
def create_project(payload: ProjectIn, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    require_org_manager(ctx)
    project_id = uid("prj")
    with db() as conn:
        conn.execute(
            "INSERT INTO projects VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (project_id, ctx["org"]["id"], payload.name, payload.description, payload.clientName, payload.status, payload.budgetHours, payload.startDate, payload.dueDate, ctx["user"]["id"], utcnow(), utcnow()),
        )
        conn.execute("INSERT INTO project_members VALUES (?,?,?,?,?)", (uid("pmem"), project_id, ctx["user"]["id"], "ADMIN", utcnow()))
        log_activity(conn, ctx, "PROJECT_CREATED", f"Created project {payload.name}", project_id)
        project = project_out(conn, one(conn, "SELECT * FROM projects WHERE id=?", (project_id,)), ctx["user"]["id"])
    return {"project": project}

@app.get("/api/projects/{project_id}")
def get_project(project_id: str, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    with db() as conn:
        role = require_project_member(conn, project_id, ctx)
        row = one(conn, "SELECT * FROM projects WHERE id=?", (project_id,))
        project = project_out(conn, row, ctx["user"]["id"])
        project["myRole"] = role
    return {"project": project}

@app.patch("/api/projects/{project_id}")
def update_project(project_id: str, payload: ProjectPatch, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    colmap = {"clientName": "client_name", "budgetHours": "budget_hours", "startDate": "start_date", "dueDate": "due_date"}
    with db() as conn:
        role = require_project_member(conn, project_id, ctx)
        if role not in {"ADMIN", "OWNER", "MANAGER"} and not can_manage_org(ctx):
            raise HTTPException(403, "Admin role required")
        if data:
            fields, vals = [], []
            for k, v in data.items():
                fields.append(f"{colmap.get(k,k)}=?")
                vals.append(v)
            fields.append("updated_at=?")
            vals += [utcnow(), project_id]
            conn.execute(f"UPDATE projects SET {', '.join(fields)} WHERE id=?", vals)
            log_activity(conn, ctx, "PROJECT_UPDATED", "Updated project settings", project_id)
        project = project_out(conn, one(conn, "SELECT * FROM projects WHERE id=?", (project_id,)), ctx["user"]["id"])
    return {"project": project}

@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str, ctx: dict = Depends(current_context)) -> dict[str, bool]:
    with db() as conn:
        role = require_project_member(conn, project_id, ctx)
        if role not in {"ADMIN", "OWNER", "MANAGER"} and ctx["orgRole"] not in {"OWNER", "ADMIN"}:
            raise HTTPException(403, "Admin role required")
        log_activity(conn, ctx, "PROJECT_DELETED", "Deleted project", project_id)
        conn.execute("DELETE FROM projects WHERE id=?", (project_id,))
    return {"ok": True}

# ---------- members ----------

@app.get("/api/projects/{project_id}/members")
def list_project_members(project_id: str, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    with db() as conn:
        require_project_member(conn, project_id, ctx)
        rows = all_rows(conn, """
            SELECT pm.id,pm.project_id,pm.user_id,pm.role,pm.created_at,u.name,u.email,u.title,u.department,u.avatar_color
            FROM project_members pm JOIN users u ON u.id=pm.user_id
            WHERE pm.project_id=? ORDER BY pm.created_at ASC
        """, (project_id,))
    members = []
    for r in rows:
        members.append({
            "id": r["id"], "projectId": r["project_id"], "userId": r["user_id"], "role": r["role"], "created_at": r["created_at"],
            "user": {"id": r["user_id"], "name": r["name"], "email": r["email"], "title": r["title"], "department": r["department"], "avatar_color": r["avatar_color"]}
        })
    return {"members": members}

@app.post("/api/projects/{project_id}/members")
def add_project_member(project_id: str, payload: MemberIn, ctx: dict = Depends(current_context)) -> dict[str, bool]:
    with db() as conn:
        role = require_project_member(conn, project_id, ctx)
        if role not in {"ADMIN", "OWNER", "MANAGER"} and not can_manage_org(ctx):
            raise HTTPException(403, "Admin role required")
        target_id = payload.userId
        if not target_id and payload.email:
            row = one(conn, "SELECT id FROM users WHERE lower(email)=lower(?)", (payload.email,))
            if not row:
                raise HTTPException(404, "User must sign up before they can be added")
            target_id = row["id"]
        if not target_id:
            raise HTTPException(400, "userId or email is required")
        if not one(conn, "SELECT id FROM organization_members WHERE org_id=? AND user_id=?", (ctx["org"]["id"], target_id)):
            conn.execute("INSERT INTO organization_members VALUES (?,?,?,?,?,?)", (uid("om"), ctx["org"]["id"], target_id, "MEMBER", None, utcnow()))
        conn.execute("INSERT OR REPLACE INTO project_members VALUES (?,?,?,?,?)", (uid("pmem"), project_id, target_id, payload.role, utcnow()))
        log_activity(conn, ctx, "MEMBER_ADDED", f"Added member to project as {payload.role}", project_id)
    return {"ok": True}

@app.patch("/api/projects/{project_id}/members/{user_id}")
def change_project_member(project_id: str, user_id: str, payload: MemberPatch, ctx: dict = Depends(current_context)) -> dict[str, bool]:
    with db() as conn:
        role = require_project_member(conn, project_id, ctx)
        if role not in {"ADMIN", "OWNER", "MANAGER"} and not can_manage_org(ctx):
            raise HTTPException(403, "Admin role required")
        conn.execute("UPDATE project_members SET role=? WHERE project_id=? AND user_id=?", (payload.role, project_id, user_id))
        log_activity(conn, ctx, "MEMBER_ROLE_CHANGED", f"Changed member role to {payload.role}", project_id)
    return {"ok": True}

@app.delete("/api/projects/{project_id}/members/{user_id}")
def remove_project_member(project_id: str, user_id: str, ctx: dict = Depends(current_context)) -> dict[str, bool]:
    with db() as conn:
        role = require_project_member(conn, project_id, ctx)
        project = one(conn, "SELECT owner_id FROM projects WHERE id=?", (project_id,))
        if role not in {"ADMIN", "OWNER", "MANAGER"} and not can_manage_org(ctx):
            raise HTTPException(403, "Admin role required")
        if project and project["owner_id"] == user_id:
            raise HTTPException(400, "Cannot remove the project owner")
        conn.execute("DELETE FROM project_members WHERE project_id=? AND user_id=?", (project_id, user_id))
        log_activity(conn, ctx, "MEMBER_REMOVED", "Removed member from project", project_id)
    return {"ok": True}

@app.get("/api/users")
def search_users(q: str = "", ctx: dict = Depends(current_context)) -> dict[str, Any]:
    with db() as conn:
        rows = all_rows(conn, """
            SELECT u.id,u.name,u.email,u.title,u.department,u.avatar_color,om.role
            FROM users u JOIN organization_members om ON om.user_id=u.id
            WHERE om.org_id=? AND (lower(u.name) LIKE lower(?) OR lower(u.email) LIKE lower(?))
            ORDER BY u.name LIMIT 15
        """, (ctx["org"]["id"], f"%{q}%", f"%{q}%"))
    return {"users": rows}

# ---------- tasks, comments, time, activity ----------

@app.get("/api/projects/{project_id}/tasks")
def list_tasks(project_id: str, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    with db() as conn:
        require_project_member(conn, project_id, ctx)
        rows = all_rows(conn, "SELECT * FROM tasks WHERE project_id=? ORDER BY created_at DESC", (project_id,))
        tasks = [task_out(conn, r) for r in rows]
    return {"tasks": tasks}

@app.post("/api/projects/{project_id}/tasks")
def create_task(project_id: str, payload: TaskIn, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    task_id = uid("tsk")
    with db() as conn:
        require_project_member(conn, project_id, ctx)
        if payload.assigneeId and not get_project_role(conn, project_id, payload.assigneeId):
            raise HTTPException(400, "Assignee must be a project member")
        conn.execute(
            "INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, project_id, payload.title, payload.description, payload.status, payload.priority, payload.impact, payload.dueDate, payload.assigneeId, ctx["user"]["id"], payload.estimatedHours, 0, json.dumps(payload.tags), utcnow(), utcnow()),
        )
        log_activity(conn, ctx, "TASK_CREATED", f"Created task: {payload.title}", project_id, task_id)
        task = task_out(conn, one(conn, "SELECT * FROM tasks WHERE id=?", (task_id,)))
    return {"task": task}

@app.get("/api/tasks/{task_id}")
def get_task(task_id: str, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    with db() as conn:
        row = one(conn, "SELECT * FROM tasks WHERE id=?", (task_id,))
        if not row:
            raise HTTPException(404, "Task not found")
        require_project_member(conn, row["project_id"], ctx)
        task = task_out(conn, row)
    return {"task": task}

@app.patch("/api/tasks/{task_id}")
def update_task(task_id: str, payload: TaskPatch, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    mapping = {"dueDate": "due_date", "assigneeId": "assignee_id", "estimatedHours": "estimated_hours", "loggedHours": "logged_hours"}
    with db() as conn:
        row = one(conn, "SELECT * FROM tasks WHERE id=?", (task_id,))
        if not row:
            raise HTTPException(404, "Task not found")
        role = require_project_member(conn, row["project_id"], ctx)
        user_id = ctx["user"]["id"]
        allowed = role == "ADMIN" or can_manage_org(ctx) or row["created_by_id"] == user_id or row["assignee_id"] == user_id
        if not allowed:
            raise HTTPException(403, "You can edit only tasks you own or are assigned to")
        if data:
            fields, vals = [], []
            previous_status = row["status"]
            for k, v in data.items():
                col = mapping.get(k, k)
                if k == "tags":
                    v = json.dumps(v or [])
                fields.append(f"{col}=?")
                vals.append(v)
            fields.append("updated_at=?")
            vals += [utcnow(), task_id]
            conn.execute(f"UPDATE tasks SET {', '.join(fields)} WHERE id=?", vals)
            if "status" in data and data["status"] != previous_status:
                log_activity(conn, ctx, "TASK_STATUS_CHANGED", f"Moved task from {previous_status} to {data['status']}", row["project_id"], task_id)
            else:
                log_activity(conn, ctx, "TASK_UPDATED", "Updated task details", row["project_id"], task_id)
        task = task_out(conn, one(conn, "SELECT * FROM tasks WHERE id=?", (task_id,)))
    return {"task": task}

@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: str, ctx: dict = Depends(current_context)) -> dict[str, bool]:
    with db() as conn:
        row = one(conn, "SELECT * FROM tasks WHERE id=?", (task_id,))
        if not row:
            raise HTTPException(404, "Task not found")
        role = require_project_member(conn, row["project_id"], ctx)
        if role != "ADMIN" and not can_manage_org(ctx) and row["created_by_id"] != ctx["user"]["id"]:
            raise HTTPException(403, "Admin or creator role required")
        log_activity(conn, ctx, "TASK_DELETED", f"Deleted task: {row['title']}", row["project_id"], task_id)
        conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
    return {"ok": True}

@app.get("/api/tasks/{task_id}/comments")
def list_comments(task_id: str, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    with db() as conn:
        row = one(conn, "SELECT project_id FROM tasks WHERE id=?", (task_id,))
        if not row:
            raise HTTPException(404, "Task not found")
        require_project_member(conn, row["project_id"], ctx)
        comments = all_rows(conn, """
            SELECT c.*,u.name,u.email,u.avatar_color,u.title FROM comments c JOIN users u ON u.id=c.user_id
            WHERE c.task_id=? ORDER BY c.created_at ASC
        """, (task_id,))
    return {"comments": [{"id": c["id"], "body": c["body"], "created_at": c["created_at"], "user": {"id": c["user_id"], "name": c["name"], "email": c["email"], "avatar_color": c["avatar_color"], "title": c["title"]}} for c in comments]}

@app.post("/api/tasks/{task_id}/comments")
def add_comment(task_id: str, payload: CommentIn, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    comment_id = uid("cmt")
    with db() as conn:
        row = one(conn, "SELECT project_id,title FROM tasks WHERE id=?", (task_id,))
        if not row:
            raise HTTPException(404, "Task not found")
        require_project_member(conn, row["project_id"], ctx)
        conn.execute("INSERT INTO comments VALUES (?,?,?,?,?)", (comment_id, task_id, ctx["user"]["id"], payload.body, utcnow()))
        log_activity(conn, ctx, "COMMENT_ADDED", "Added a task comment", row["project_id"], task_id)
        comment = one(conn, "SELECT * FROM comments WHERE id=?", (comment_id,))
    return {"comment": comment}

@app.get("/api/tasks/{task_id}/time")
def list_time_entries(task_id: str, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    with db() as conn:
        row = one(conn, "SELECT project_id FROM tasks WHERE id=?", (task_id,))
        if not row:
            raise HTTPException(404, "Task not found")
        require_project_member(conn, row["project_id"], ctx)
        entries = all_rows(conn, """
            SELECT te.*,u.name,u.email,u.avatar_color FROM time_entries te JOIN users u ON u.id=te.user_id
            WHERE te.task_id=? ORDER BY te.created_at DESC
        """, (task_id,))
    return {"entries": [{"id": e["id"], "minutes": e["minutes"], "hours": round(e["minutes"]/60, 2), "note": e["note"], "created_at": e["created_at"], "user": {"id": e["user_id"], "name": e["name"], "email": e["email"], "avatar_color": e["avatar_color"]}} for e in entries]}

@app.post("/api/tasks/{task_id}/time")
def add_time(task_id: str, payload: TimeIn, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    entry_id = uid("time")
    hours = round(payload.minutes / 60, 2)
    with db() as conn:
        row = one(conn, "SELECT project_id FROM tasks WHERE id=?", (task_id,))
        if not row:
            raise HTTPException(404, "Task not found")
        require_project_member(conn, row["project_id"], ctx)
        conn.execute("INSERT INTO time_entries VALUES (?,?,?,?,?,?)", (entry_id, task_id, ctx["user"]["id"], payload.minutes, payload.note, utcnow()))
        conn.execute("UPDATE tasks SET logged_hours=logged_hours+?, updated_at=? WHERE id=?", (hours, utcnow(), task_id))
        log_activity(conn, ctx, "TIME_LOGGED", f"Logged {hours}h", row["project_id"], task_id)
        entry = one(conn, "SELECT * FROM time_entries WHERE id=?", (entry_id,))
    return {"entry": entry}

@app.get("/api/projects/{project_id}/activity")
def project_activity(project_id: str, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    with db() as conn:
        require_project_member(conn, project_id, ctx)
        rows = all_rows(conn, "SELECT a.*,u.name AS actor_name,u.avatar_color FROM activity a LEFT JOIN users u ON u.id=a.user_id WHERE a.project_id=? ORDER BY a.created_at DESC LIMIT 80", (project_id,))
    return {"activity": rows}

@app.get("/api/tasks/{task_id}/activity")
def task_activity(task_id: str, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    with db() as conn:
        row = one(conn, "SELECT project_id FROM tasks WHERE id=?", (task_id,))
        if not row:
            raise HTTPException(404, "Task not found")
        require_project_member(conn, row["project_id"], ctx)
        rows = all_rows(conn, "SELECT a.*,u.name AS actor_name,u.avatar_color FROM activity a LEFT JOIN users u ON u.id=a.user_id WHERE a.task_id=? ORDER BY a.created_at DESC LIMIT 80", (task_id,))
    return {"activity": rows}

# ---------- static frontend ----------

frontend = ROOT / "frontend"
app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

@app.get("/{path:path}")
def spa(path: str, request: Request):
    index = frontend / "index.html"
    if index.exists():
        return FileResponse(index)
    raise HTTPException(404, "Frontend not found")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=PORT, reload=False, app_dir=str(Path(__file__).parent))
