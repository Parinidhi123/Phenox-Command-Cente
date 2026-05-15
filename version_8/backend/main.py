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
DB_PATH = Path(os.getenv("DATABASE_PATH", ROOT / "phenox_command_center_v8.db"))
SECRET = os.getenv("APP_SECRET", "dev-secret-change-me")
PORT = int(os.getenv("PORT", "8008"))

app = FastAPI(title="Phenox Command Center v8", version="8.0.0")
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
        blocked = is_user_blocked(conn, token["org_id"], token["user_id"])
    if not user or not membership or not org:
        raise HTTPException(status_code=401, detail="Session no longer valid")
    if blocked["isBlocked"]:
        raise HTTPException(status_code=403, detail=f"Account blocked: {blocked['blockReason'] or 'Access disabled by management'}")
    user.update(blocked)
    return {"user": user, "org": org, "orgRole": membership["role"], "orgDepartment": membership["department"]}


def can_manage_org(ctx: dict[str, Any]) -> bool:
    return ctx["orgRole"] in {"OWNER", "ADMIN", "MANAGER"}


def require_org_manager(ctx: dict[str, Any]) -> None:
    if not can_manage_org(ctx):
        raise HTTPException(403, "Manager, Admin, or Owner role required")


def is_user_blocked(conn: sqlite3.Connection, org_id: str, user_id: str) -> dict[str, Any]:
    row = one(conn, "SELECT is_blocked,reason,blocked_by,updated_at FROM user_blocks WHERE org_id=? AND user_id=?", (org_id, user_id))
    if not row:
        return {"isBlocked": False, "blockReason": None, "blockedBy": None, "blockedAt": None}
    return {"isBlocked": bool(row["is_blocked"]), "blockReason": row["reason"], "blockedBy": row["blocked_by"], "blockedAt": row["updated_at"]}


def can_block_role(actor_role: str, target_role: str) -> bool:
    if actor_role == "OWNER":
        return target_role != "OWNER"
    if actor_role == "ADMIN":
        return target_role in {"MANAGER", "MEMBER"}
    if actor_role == "MANAGER":
        return target_role == "MEMBER"
    return False


def member_select_sql() -> str:
    return """
        SELECT u.id,u.name,u.email,u.title,u.department,u.avatar_color,om.role,
               COALESCE(ub.is_blocked,0) AS isBlocked,
               ub.reason AS blockReason,
               ub.updated_at AS blockedAt
        FROM users u
        JOIN organization_members om ON om.user_id=u.id
        LEFT JOIN user_blocks ub ON ub.org_id=om.org_id AND ub.user_id=u.id
    """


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

class UserCreateIn(BaseModel):
    name: str = Field(min_length=2)
    email: EmailStr
    title: str = "Team Member"
    department: str = "General"
    role: str = "MEMBER"
    password: str = Field(default="password123", min_length=8)

class UserBlockIn(BaseModel):
    isBlocked: bool
    reason: str | None = None

class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)

class TimeIn(BaseModel):
    minutes: int = Field(gt=0, le=24*60)
    note: str | None = None

class ProjectMessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=3000)
    category: str = "GENERAL"
    isPinned: bool = False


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
            CREATE TABLE IF NOT EXISTS user_blocks(
              id TEXT PRIMARY KEY,
              org_id TEXT NOT NULL,
              user_id TEXT NOT NULL,
              is_blocked INTEGER NOT NULL DEFAULT 0,
              reason TEXT,
              blocked_by TEXT,
              updated_at TEXT NOT NULL,
              UNIQUE(org_id,user_id),
              FOREIGN KEY(org_id) REFERENCES organizations(id) ON DELETE CASCADE,
              FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
              FOREIGN KEY(blocked_by) REFERENCES users(id) ON DELETE SET NULL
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
            CREATE TABLE IF NOT EXISTS project_messages(
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL,
              user_id TEXT NOT NULL,
              category TEXT NOT NULL DEFAULT 'GENERAL',
              body TEXT NOT NULL,
              is_pinned INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL,
              FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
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
    conn.execute("INSERT INTO organizations VALUES (?,?,?,?,?)", (org, "Phenox Works Pvt. Ltd.", "phenoxworks.in", "ENTERPRISE", now_s))

    # Version 8: 45-person Indian company hierarchy, including a 25-person intern cohort. Parinidhi Jain is the owner / CEO.
    people = [
        (uid("usr"), "Parinidhi Jain", "parinidhi@phenoxworks.in", "CEO & Founder", "Executive", "#7c3aed", "OWNER", 1),
        (uid("usr"), "Arjun Khanna", "arjun@phenoxworks.in", "COO", "Executive", "#1d4ed8", "ADMIN", 2),
        (uid("usr"), "Sneha Reddy", "sneha@phenoxworks.in", "CTO", "Engineering", "#0f766e", "ADMIN", 2),
        (uid("usr"), "Aarav Mehta", "aarav@phenoxworks.in", "Head of Delivery", "Delivery", "#2563eb", "MANAGER", 3),
        (uid("usr"), "Nisha Verma", "nisha@phenoxworks.in", "HR & Admin Manager", "People Ops", "#dc2626", "ADMIN", 3),
        (uid("usr"), "Vikram Rao", "vikram@phenoxworks.in", "Operations Manager", "Operations", "#0f766e", "MANAGER", 3),
        (uid("usr"), "Priya Nambiar", "priya@phenoxworks.in", "Finance Manager", "Finance", "#b45309", "MANAGER", 3),
        (uid("usr"), "Ananya Sharma", "ananya@phenoxworks.in", "Design Lead", "Design", "#db2777", "MANAGER", 4),
        (uid("usr"), "Rohan Iyer", "rohan@phenoxworks.in", "Project Lead - Web Apps", "Engineering", "#059669", "MANAGER", 4),
        (uid("usr"), "Kavya Menon", "kavya@phenoxworks.in", "Project Lead - Mobile", "Engineering", "#0891b2", "MANAGER", 4),
        (uid("usr"), "Rahul Sinha", "rahul@phenoxworks.in", "Project Lead - Data", "Analytics", "#4f46e5", "MANAGER", 4),
        (uid("usr"), "Dev Patel", "dev@phenoxworks.in", "Backend Engineer", "Engineering", "#0284c7", "MEMBER", 5),
        (uid("usr"), "Neha Gupta", "neha@phenoxworks.in", "Frontend Engineer", "Engineering", "#9333ea", "MEMBER", 5),
        (uid("usr"), "Aditya Kulkarni", "aditya@phenoxworks.in", "Mobile Engineer", "Engineering", "#16a34a", "MEMBER", 5),
        (uid("usr"), "Meera Nair", "meera@phenoxworks.in", "QA Lead", "Quality", "#ea580c", "MEMBER", 5),
        (uid("usr"), "Kabir Malhotra", "kabir@phenoxworks.in", "Data Analyst", "Analytics", "#4f46e5", "MEMBER", 5),
        (uid("usr"), "Isha Kapoor", "isha@phenoxworks.in", "Marketing Lead", "Marketing", "#be123c", "MEMBER", 5),
        (uid("usr"), "Sanjay Bansal", "sanjay@phenoxworks.in", "Sales Lead", "Sales", "#c2410c", "MEMBER", 5),
        (uid("usr"), "Tanya Bose", "tanya@phenoxworks.in", "Customer Success Manager", "Customer Success", "#db2777", "MEMBER", 5),
        (uid("usr"), "Imran Sheikh", "imran@phenoxworks.in", "DevOps Engineer", "Infrastructure", "#475569", "MEMBER", 5),
        (uid("usr"), "Ira Shah", "ira.intern@phenoxworks.in", "Software Engineering Intern", "Engineering", "#60a5fa", "MEMBER", 6),
        (uid("usr"), "Varun Desai", "varun.intern@phenoxworks.in", "Backend Intern", "Engineering", "#38bdf8", "MEMBER", 6),
        (uid("usr"), "Riya Chatterjee", "riya.intern@phenoxworks.in", "Frontend Intern", "Engineering", "#818cf8", "MEMBER", 6),
        (uid("usr"), "Kunal Bhatia", "kunal.intern@phenoxworks.in", "QA Intern", "Quality", "#fb923c", "MEMBER", 6),
        (uid("usr"), "Simran Kaur", "simran.intern@phenoxworks.in", "Product Design Intern", "Design", "#f472b6", "MEMBER", 6),
        (uid("usr"), "Mohit Agarwal", "mohit.intern@phenoxworks.in", "Data Analytics Intern", "Analytics", "#6366f1", "MEMBER", 6),
        (uid("usr"), "Pooja Ramesh", "pooja.intern@phenoxworks.in", "Marketing Intern", "Marketing", "#e879f9", "MEMBER", 6),
        (uid("usr"), "Harsh Vardhan", "harsh.intern@phenoxworks.in", "Sales Intern", "Sales", "#f97316", "MEMBER", 6),
        (uid("usr"), "Ayesha Khan", "ayesha.intern@phenoxworks.in", "Customer Success Intern", "Customer Success", "#14b8a6", "MEMBER", 6),
        (uid("usr"), "Vivek Nair", "vivek.intern@phenoxworks.in", "DevOps Intern", "Infrastructure", "#64748b", "MEMBER", 6),
        (uid("usr"), "Tara Joshi", "tara.intern@phenoxworks.in", "HR Intern", "People Ops", "#ef4444", "MEMBER", 6),
        (uid("usr"), "Om Prakash", "om.intern@phenoxworks.in", "Finance Intern", "Finance", "#d97706", "MEMBER", 6),
        (uid("usr"), "Mitali Sen", "mitali.intern@phenoxworks.in", "UX Research Intern", "Design", "#ec4899", "MEMBER", 6),
        (uid("usr"), "Nikhil Kapoor", "nikhil.intern@phenoxworks.in", "Mobile Intern", "Engineering", "#22c55e", "MEMBER", 6),
        (uid("usr"), "Siya Malhotra", "siya.intern@phenoxworks.in", "Content Intern", "Marketing", "#be185d", "MEMBER", 6),
        (uid("usr"), "Yash Tiwari", "yash.intern@phenoxworks.in", "Operations Intern", "Operations", "#0891b2", "MEMBER", 6),
        (uid("usr"), "Anika Bose", "anika.intern@phenoxworks.in", "Data Visualization Intern", "Analytics", "#7c3aed", "MEMBER", 6),
        (uid("usr"), "Raghav Pillai", "raghav.intern@phenoxworks.in", "Security Intern", "Infrastructure", "#475569", "MEMBER", 6),
        (uid("usr"), "Kirti Saxena", "kirti.intern@phenoxworks.in", "QA Automation Intern", "Quality", "#ea580c", "MEMBER", 6),
        (uid("usr"), "Manav Arora", "manav.intern@phenoxworks.in", "Business Analyst Intern", "Operations", "#0ea5e9", "MEMBER", 6),
        (uid("usr"), "Diya Iyer", "diya.intern@phenoxworks.in", "Frontend Intern", "Engineering", "#a855f7", "MEMBER", 6),
        (uid("usr"), "Pranav Kulkarni", "pranav.intern@phenoxworks.in", "Backend Intern", "Engineering", "#0284c7", "MEMBER", 6),
        (uid("usr"), "Sakshi Jain", "sakshi.intern@phenoxworks.in", "Product Intern", "Delivery", "#db2777", "MEMBER", 6),
        (uid("usr"), "Arnav Mehra", "arnav.intern@phenoxworks.in", "AI/Data Intern", "Analytics", "#4f46e5", "MEMBER", 6),
        (uid("usr"), "Zoya Merchant", "zoya.intern@phenoxworks.in", "Customer Research Intern", "Customer Success", "#0f766e", "MEMBER", 6),
    ]
    ids = {name: user_id for user_id, name, *_ in people}
    title_by_id = {}
    level_by_id = {}
    for user_id, name, email, title, dept, color, role, level in people:
        title_by_id[user_id] = title
        level_by_id[user_id] = level
        conn.execute("INSERT INTO users VALUES (?,?,?,?,?,?,?,?)", (user_id, name, email, hash_password("password123"), title, dept, color, now_s))
        conn.execute("INSERT INTO organization_members VALUES (?,?,?,?,?,?)", (uid("om"), org, user_id, role, dept, now_s))

    projects = [
        (uid("prj"), "E-commerce Order Tracking Platform", "Order lifecycle tracking, courier webhooks, refund escalations, and admin dashboard for a fast-growing D2C retailer.", "UrbanKart Retail", "ACTIVE", 420, -28, 35, ids["Rohan Iyer"], ["Rohan Iyer", "Dev Patel", "Neha Gupta", "Meera Nair", "Tanya Bose"]),
        (uid("prj"), "Hospital Appointment & Queue System", "Online doctor booking, OPD queue display, staff scheduling, and patient SMS updates for a multi-location clinic chain.", "CarePlus Clinics", "AT_RISK", 360, -32, 12, ids["Vikram Rao"], ["Vikram Rao", "Kavya Menon", "Dev Patel", "Meera Nair", "Tanya Bose"]),
        (uid("prj"), "School Learning Management Portal", "Homework uploads, attendance, parent notices, teacher dashboard, and student progress reports.", "Greenfield Public School", "ACTIVE", 300, -18, 42, ids["Parinidhi Jain"], ["Parinidhi Jain", "Ananya Sharma", "Rohan Iyer", "Kabir Malhotra", "Isha Kapoor"]),
        (uid("prj"), "Restaurant Table Booking App", "Table reservations, waitlist management, menu promotions, and WhatsApp confirmations for a restaurant group.", "Tandoor & Co.", "ACTIVE", 190, -10, 22, ids["Ananya Sharma"], ["Ananya Sharma", "Kavya Menon", "Aditya Kulkarni", "Isha Kapoor", "Sanjay Bansal"]),
        (uid("prj"), "Logistics Delivery Operations Dashboard", "Driver assignment, route delays, failed delivery reasons, ETA tracking, and branch performance analytics.", "SwiftMove Logistics", "ACTIVE", 470, -40, 55, ids["Rohan Iyer"], ["Rohan Iyer", "Vikram Rao", "Dev Patel", "Kabir Malhotra", "Imran Sheikh"]),
        (uid("prj"), "Employee Onboarding & HR Portal", "Offer acceptance, document collection, asset allocation, HR approvals, and new-joiner progress tracking.", "Phenox Works Internal", "COMPLETED", 160, -70, -8, ids["Nisha Verma"], ["Nisha Verma", "Priya Nambiar", "Vikram Rao", "Kabir Malhotra", "Imran Sheikh"]),
        (uid("prj"), "Fintech Loan Application CRM", "Lead intake, KYC checklist, credit document workflow, manager approval, and status tracking for loan officers.", "CapitalBridge Finance", "ACTIVE", 390, -20, 40, ids["Aarav Mehta"], ["Aarav Mehta", "Sneha Reddy", "Dev Patel", "Neha Gupta", "Meera Nair", "Sanjay Bansal"]),
        (uid("prj"), "Real Estate Site Visit Scheduler", "Broker calendar, site visit slots, customer follow-ups, property shortlist, and conversion dashboard.", "MetroNest Realty", "ACTIVE", 230, -14, 28, ids["Kavya Menon"], ["Kavya Menon", "Aditya Kulkarni", "Ananya Sharma", "Sanjay Bansal", "Tanya Bose"]),
        (uid("prj"), "NGO Donation Transparency Portal", "Donation pages, campaign progress, receipt generation, beneficiary updates, and impact reporting.", "Seva Foundation", "PAUSED", 180, -35, 60, ids["Rahul Sinha"], ["Rahul Sinha", "Kabir Malhotra", "Isha Kapoor", "Neha Gupta", "Priya Nambiar"]),
        (uid("prj"), "Manufacturing Inventory & Vendor System", "Stock movement, vendor PO tracking, low-stock alerts, warehouse approvals, and operations reporting.", "Prakash Tools Manufacturing", "AT_RISK", 440, -26, 18, ids["Vikram Rao"], ["Vikram Rao", "Sneha Reddy", "Imran Sheikh", "Dev Patel", "Meera Nair", "Priya Nambiar"]),
        (uid("prj"), "Phenox Internship Program Command Hub", "Structured intern onboarding, mentor assignments, learning sprint tasks, weekly reviews, and conversion readiness for the 25-person internship cohort.", "Phenox Works Internal", "ACTIVE", 260, -5, 75, ids["Nisha Verma"], ["Nisha Verma", "Sneha Reddy", "Aarav Mehta", "Ananya Sharma", "Rohan Iyer", "Rahul Sinha", "Ira Shah", "Varun Desai", "Riya Chatterjee", "Kunal Bhatia", "Simran Kaur", "Mohit Agarwal", "Pooja Ramesh", "Harsh Vardhan", "Ayesha Khan", "Vivek Nair", "Tara Joshi", "Om Prakash", "Mitali Sen", "Nikhil Kapoor", "Siya Malhotra", "Yash Tiwari", "Anika Bose", "Raghav Pillai", "Kirti Saxena", "Manav Arora", "Diya Iyer", "Pranav Kulkarni", "Sakshi Jain", "Arnav Mehra", "Zoya Merchant"]),
    ]
    project_ids = []
    for project_id, name, desc, client, status, budget, start_delta, due_delta, owner, team_names in projects:
        project_ids.append(project_id)
        conn.execute("INSERT INTO projects VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (project_id, org, name, desc, client, status, budget, str(today + timedelta(days=start_delta)), str(today + timedelta(days=due_delta)), owner, now_s, now_s))
        member_ids = {ids["Parinidhi Jain"], ids["Arjun Khanna"], ids["Aarav Mehta"], owner} | {ids[n] for n in team_names}
        for user_id in member_ids:
            project_role = "ADMIN" if user_id in {owner, ids["Parinidhi Jain"], ids["Aarav Mehta"], ids["Arjun Khanna"]} else "MEMBER"
            conn.execute("INSERT INTO project_members VALUES (?,?,?,?,?)", (uid("pmem"), project_id, user_id, project_role, now_s))
        log_seed_activity(conn, org, project_id, owner, "PROJECT_CREATED", f"Created client project: {name}")
        log_seed_activity(conn, org, project_id, ids["Parinidhi Jain"], "PROJECT_REVIEWED", f"Parinidhi reviewed scope for {client}")

    task_templates = {
        "E-commerce Order Tracking Platform": [
            ("Build order timeline UI", "Customer-facing order status with packed, shipped, out-for-delivery, delivered, and refund states.", "IN_PROGRESS", "URGENT", "HIGH", 4, "Neha Gupta", "Rohan Iyer", 20, 11, ["frontend", "timeline"]),
            ("Courier webhook normalization", "Normalize Shiprocket/Delhivery-style webhook events into one internal status model.", "TODO", "HIGH", "HIGH", 8, "Dev Patel", "Rohan Iyer", 22, 3, ["api", "webhooks"]),
            ("Refund escalation workflow", "Admin queue for delayed refunds, failed pickups, and customer support ownership.", "IN_REVIEW", "HIGH", "MEDIUM", 6, "Tanya Bose", "Parinidhi Jain", 12, 9, ["support", "ops"]),
        ],
        "Hospital Appointment & Queue System": [
            ("Doctor availability conflict engine", "Prevent double booking across OPD rooms, teleconsultation slots, and emergency blocks.", "IN_PROGRESS", "URGENT", "HIGH", -1, "Dev Patel", "Vikram Rao", 18, 19, ["risk", "scheduling"]),
            ("OPD waiting-room display", "Large-screen token display for patient queue, room number, doctor, and estimated wait time.", "TODO", "HIGH", "HIGH", 3, "Kavya Menon", "Aarav Mehta", 16, 4, ["clinic", "display"]),
            ("Booking QA matrix", "Test booking, cancellation, reschedule, staff override, and mobile edge cases.", "TODO", "MEDIUM", "HIGH", 5, "Meera Nair", "Vikram Rao", 12, 0, ["qa", "mobile"]),
        ],
        "School Learning Management Portal": [
            ("Homework upload module", "Teachers upload attachments, set deadlines, and track submissions by class and student.", "IN_PROGRESS", "HIGH", "MEDIUM", 12, "Rohan Iyer", "Parinidhi Jain", 22, 9, ["education", "files"]),
            ("Parent notification templates", "Absentee alerts, exam reminders, fee notices, and homework follow-up templates.", "TODO", "MEDIUM", "MEDIUM", 9, "Isha Kapoor", "Parinidhi Jain", 8, 1, ["content", "parents"]),
            ("Attendance analytics dashboard", "Monthly attendance trends, class-wise absentee patterns, and exportable reports.", "TODO", "HIGH", "HIGH", 15, "Kabir Malhotra", "Aarav Mehta", 18, 2, ["analytics", "dashboard"]),
        ],
        "Restaurant Table Booking App": [
            ("Reservation calendar experience", "Mobile-first reservation flow with party size, slot availability, and special requests.", "IN_REVIEW", "HIGH", "MEDIUM", 4, "Ananya Sharma", "Ananya Sharma", 12, 9, ["design", "booking"]),
            ("WhatsApp confirmation integration", "Send reservation confirmation, reminder, and cancellation link through WhatsApp-like messages.", "TODO", "MEDIUM", "MEDIUM", 13, "Aditya Kulkarni", "Kavya Menon", 14, 0, ["mobile", "notifications"]),
            ("Campaign landing page", "Promote weekend offers and table booking conversion with tracking pixels.", "TODO", "LOW", "MEDIUM", 10, "Isha Kapoor", "Sanjay Bansal", 7, 0, ["marketing", "landing-page"]),
        ],
        "Logistics Delivery Operations Dashboard": [
            ("Driver dispatch board", "Assign drivers, update delivery runs, and highlight delayed packages by branch.", "IN_PROGRESS", "URGENT", "HIGH", 2, "Vikram Rao", "Rohan Iyer", 26, 17, ["operations", "dispatch"]),
            ("Failed delivery analytics", "Group failed deliveries by branch, route, reason, and driver for weekly operations review.", "TODO", "HIGH", "HIGH", 18, "Kabir Malhotra", "Rahul Sinha", 16, 3, ["analytics", "logistics"]),
            ("Deployment health monitoring", "Set up uptime checks, error alerts, and backup plan before pilot rollout.", "IN_REVIEW", "MEDIUM", "HIGH", 7, "Imran Sheikh", "Rohan Iyer", 10, 7, ["devops", "monitoring"]),
        ],
        "Employee Onboarding & HR Portal": [
            ("Offer acceptance flow", "Candidates accept offer, upload documents, and see onboarding checklist progress.", "DONE", "HIGH", "MEDIUM", -15, "Nisha Verma", "Nisha Verma", 14, 14, ["hr", "completed"]),
            ("Asset allocation approvals", "Managers approve laptop, ID card, email access, and software accounts.", "DONE", "MEDIUM", "MEDIUM", -9, "Vikram Rao", "Nisha Verma", 10, 10, ["workflow", "internal"]),
            ("New joiner feedback survey", "Collect week-one feedback and summarize onboarding satisfaction for HR.", "DONE", "LOW", "MEDIUM", -4, "Kabir Malhotra", "Nisha Verma", 6, 6, ["survey", "hr"]),
        ],
        "Fintech Loan Application CRM": [
            ("KYC document checklist", "Loan officers track PAN, Aadhaar, bank statement, salary slip, and business proof completion.", "IN_PROGRESS", "HIGH", "HIGH", 5, "Dev Patel", "Sneha Reddy", 20, 8, ["fintech", "kyc"]),
            ("Credit manager approval screen", "Manager review queue with comments, risk tags, and decision history.", "TODO", "URGENT", "HIGH", 9, "Neha Gupta", "Aarav Mehta", 18, 2, ["approval", "crm"]),
            ("Sales lead import validation", "Validate CSV imports from sales teams and reject duplicate borrowers.", "TODO", "MEDIUM", "MEDIUM", 13, "Sanjay Bansal", "Aarav Mehta", 8, 0, ["sales", "data"]),
        ],
        "Real Estate Site Visit Scheduler": [
            ("Broker calendar sync", "Agents can schedule visits without double-booking property slots.", "IN_PROGRESS", "HIGH", "HIGH", 6, "Aditya Kulkarni", "Kavya Menon", 16, 5, ["calendar", "mobile"]),
            ("Customer shortlist board", "Track shortlisted properties, buyer preferences, follow-up status, and site visit outcome.", "TODO", "MEDIUM", "MEDIUM", 11, "Tanya Bose", "Sanjay Bansal", 10, 0, ["crm", "sales"]),
            ("Property detail page redesign", "Improve trust with floor plans, amenities, gallery, price, and neighbourhood highlights.", "IN_REVIEW", "MEDIUM", "MEDIUM", 8, "Ananya Sharma", "Kavya Menon", 12, 9, ["design", "real-estate"]),
        ],
        "NGO Donation Transparency Portal": [
            ("Campaign impact page", "Show donation goals, impact stories, beneficiary updates, and receipt download.", "TODO", "HIGH", "HIGH", 19, "Isha Kapoor", "Rahul Sinha", 14, 2, ["ngo", "impact"]),
            ("Receipt generation workflow", "Generate PDF receipts and send confirmation email after donation success.", "TODO", "MEDIUM", "MEDIUM", 21, "Dev Patel", "Rahul Sinha", 12, 4, ["payments", "pdf"]),
            ("Donor reporting dashboard", "Segment donors by campaign, amount, city, and repeat donation behaviour.", "TODO", "MEDIUM", "HIGH", 26, "Kabir Malhotra", "Rahul Sinha", 16, 1, ["analytics", "donors"]),
        ],
        "Manufacturing Inventory & Vendor System": [
            ("Low-stock alert rules", "Alert warehouse managers when stock crosses reorder thresholds by SKU and branch.", "IN_PROGRESS", "URGENT", "HIGH", 3, "Imran Sheikh", "Vikram Rao", 20, 21, ["risk", "inventory"]),
            ("Vendor purchase order tracker", "Track vendor quote, PO approval, shipment, GRN, and invoice matching.", "TODO", "HIGH", "HIGH", 6, "Dev Patel", "Sneha Reddy", 22, 5, ["vendor", "workflow"]),
            ("Warehouse mobile QA", "Test barcode scan, stock transfer, and offline sync on Android devices.", "TODO", "MEDIUM", "HIGH", 12, "Meera Nair", "Vikram Rao", 12, 0, ["qa", "warehouse"]),
        ],
        "Phenox Internship Program Command Hub": [
            ("Intern onboarding checklist", "Complete company access, policy reading, mentor mapping, and first-week learning plan.", "IN_PROGRESS", "HIGH", "MEDIUM", 2, "Ira Shah", "Nisha Verma", 10, 3, ["interns", "onboarding"]),
            ("Frontend chart polish sprint", "Improve chart spacing, empty states, and responsive visual polish for dashboard graphs.", "TODO", "MEDIUM", "MEDIUM", 9, "Riya Chatterjee", "Ananya Sharma", 12, 0, ["interns", "frontend", "charts"]),
            ("API documentation practice", "Document selected FastAPI endpoints and create a simple testing checklist for interns.", "TODO", "MEDIUM", "MEDIUM", 7, "Varun Desai", "Sneha Reddy", 8, 0, ["interns", "api"]),
            ("QA regression checklist", "Create a smoke-test checklist for login, dashboard, project board, issue room, and timeline.", "IN_REVIEW", "MEDIUM", "HIGH", 5, "Kunal Bhatia", "Meera Nair", 9, 4, ["interns", "qa"]),
            ("Data storytelling mini report", "Use project data to prepare a one-page leadership insight report for Friday review.", "TODO", "LOW", "MEDIUM", 12, "Anika Bose", "Rahul Sinha", 7, 0, ["interns", "analytics"]),
        ],
    }

    project_lookup = {name: project_id for project_id, name, *_ in projects}
    for project_name, task_list in task_templates.items():
        project_id = project_lookup[project_name]
        for title, desc, status, priority, impact, due_delta, assignee_name, creator_name, est, logged, tags in task_list:
            task_id = uid("tsk")
            assignee = ids[assignee_name]
            creator = ids[creator_name]
            conn.execute(
                "INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (task_id, project_id, title, desc, status, priority, impact, str(today + timedelta(days=due_delta)), assignee, creator, est, logged, json.dumps(tags), now_s, now_s),
            )
            log_seed_activity(conn, org, project_id, creator, "TASK_CREATED", f"Created task: {title}", task_id)
            if logged:
                conn.execute("INSERT INTO time_entries VALUES (?,?,?,?,?,?)", (uid("time"), task_id, assignee, int(logged * 60), "Seeded company work log", now_s))
            if priority in {"URGENT", "HIGH"} or status == "IN_REVIEW":
                conn.execute("INSERT INTO comments VALUES (?,?,?,?,?)", (uid("cmt"), task_id, ids["Parinidhi Jain"], "Please keep this visible for company review and update blockers daily.", now_s))
                log_seed_activity(conn, org, project_id, ids["Parinidhi Jain"], "COMMENT_ADDED", "Owner review comment added", task_id)

    # Professional issue-room / project chat seed data.
    chat_messages = [
        ("E-commerce Order Tracking Platform", "BLOCKER", "Courier sandbox is returning inconsistent status names. Backend team to normalize before Friday.", "Dev Patel", 1),
        ("E-commerce Order Tracking Platform", "DECISION", "Parinidhi approved timeline UI copy for customer-facing order states.", "Parinidhi Jain", 1),
        ("Hospital Appointment & Queue System", "BLOCKER", "Doctor availability conflict is the highest-risk item this week. QA to retest after API patch.", "Vikram Rao", 1),
        ("School Learning Management Portal", "UPDATE", "Parent notification templates are ready for content review.", "Isha Kapoor", 0),
        ("Logistics Delivery Operations Dashboard", "DECISION", "Dispatch board pilot will start with Mumbai and Pune branches first.", "Aarav Mehta", 1),
        ("Manufacturing Inventory & Vendor System", "RISK", "Low-stock alerts are over budget on hours; DevOps and backend need joint review.", "Parinidhi Jain", 1),
    ]
    for project_name, category, body, author_name, pinned in chat_messages:
        pid = project_lookup[project_name]
        conn.execute("INSERT INTO project_messages VALUES (?,?,?,?,?,?,?)", (uid("msg"), pid, ids[author_name], category, body, pinned, now_s))
        log_seed_activity(conn, org, pid, ids[author_name], "PROJECT_MESSAGE", f"Posted {category.lower()} in issue room")

    # Company-level activity gives the Timeline page meaningful data.
    timeline_events = [
        ("COMPANY_REVIEW", "Parinidhi approved the company operations roadmap"),
        ("LEADERSHIP_SYNC", "Leadership reviewed at-risk projects and delivery owners"),
        ("HIRING_UPDATE", "HR confirmed 45-member hierarchy including 25 interns for Phenox Works"),
        ("CLIENT_DEMO_READY", "Company dashboard prepared for leadership review"),
    ]
    for action, detail in timeline_events:
        conn.execute("INSERT INTO activity VALUES (?,?,?,?,?,?,?,?)", (uid("act"), org, None, None, ids["Parinidhi Jain"], action, detail, utcnow()))

def log_seed_activity(conn: sqlite3.Connection, org_id: str, project_id: str, user_id: str, action: str, detail: str, task_id: str | None = None) -> None:
    conn.execute("INSERT INTO activity VALUES (?,?,?,?,?,?,?,?)", (uid("act"), org_id, project_id, task_id, user_id, action, detail, utcnow()))


@app.on_event("startup")
def startup() -> None:
    init_db()

# ---------- auth ----------

@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": "8.0.0", "stack": "Python FastAPI + SQLite + Vanilla JS"}

@app.post("/api/auth/signup")
def signup(payload: SignupIn) -> dict[str, Any]:
    # Version 8 is a company-private workspace. New accounts must be created
    # by authorized company users from Team Directory -> Add Member.
    raise HTTPException(
        status_code=403,
        detail="Public signup is disabled. Ask an owner, admin, or manager to create your company account.",
    )

@app.post("/api/auth/login")
def login(payload: LoginIn) -> dict[str, Any]:
    with db() as conn:
        row = one(conn, "SELECT * FROM users WHERE lower(email)=lower(?)", (payload.email,))
        if not row or not verify_password(payload.password, row["password_hash"]):
            raise HTTPException(401, "Invalid email or password")
        membership = one(conn, "SELECT * FROM organization_members WHERE user_id=? ORDER BY created_at LIMIT 1", (row["id"],))
        if not membership:
            raise HTTPException(401, "User is not part of a company workspace")
        org = one(conn, "SELECT id,name,domain,plan,created_at FROM organizations WHERE id=?", (membership["org_id"],))
        blocked = is_user_blocked(conn, org["id"], row["id"])
        if blocked["isBlocked"]:
            raise HTTPException(403, f"Account blocked: {blocked['blockReason'] or 'Access disabled by management'}")
        user = {k: row[k] for k in ["id", "name", "email", "title", "department", "avatar_color", "created_at"]}
        user.update(blocked)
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
        members = all_rows(conn, member_select_sql() + " WHERE om.org_id=? ORDER BY u.name", (org_id,))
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
        people = all_rows(conn, member_select_sql() + " WHERE om.org_id=? AND (lower(u.name) LIKE lower(?) OR lower(u.email) LIKE lower(?)) LIMIT 8", (org_id, q_like, q_like))
    return {"projects": projects, "tasks": tasks, "people": people}

@app.get("/api/hierarchy")
def hierarchy(ctx: dict = Depends(current_context)) -> dict[str, Any]:
    rank_rules = [
        ("CEO", 1), ("Founder", 1), ("COO", 2), ("CTO", 2),
        ("Head", 3), ("Manager", 3), ("Lead", 4), ("Project Lead", 4),
        ("Engineer", 5), ("Analyst", 5), ("Marketing", 5), ("Sales", 5), ("Intern", 6),
    ]
    with db() as conn:
        rows = all_rows(conn, member_select_sql() + " WHERE om.org_id=?", (ctx["org"]["id"],))
    def rank(person: dict[str, Any]) -> int:
        title = person.get("title") or ""
        if person.get("role") == "OWNER":
            return 1
        for text, value in rank_rules:
            if text.lower() in title.lower():
                return value
        return 7
    labels = {1: "CEO / Founder", 2: "Executive Leadership", 3: "Managers", 4: "Project Leads", 5: "Specialists", 6: "Intern Cohort", 7: "Team Members"}
    groups: dict[int, list[dict[str, Any]]] = {}
    for person in sorted(rows, key=lambda p: (rank(p), p.get("department") or "", p.get("name") or "")):
        groups.setdefault(rank(person), []).append(person)
    return {"levels": [{"rank": r, "label": labels.get(r, "Team"), "members": groups[r]} for r in sorted(groups)]}

@app.get("/api/timeline")
def timeline(ctx: dict = Depends(current_context)) -> dict[str, Any]:
    org_id = ctx["org"]["id"]
    with db() as conn:
        activity_rows = all_rows(conn, """
            SELECT a.*,u.name AS actor_name,u.avatar_color,p.name AS project_name
            FROM activity a
            LEFT JOIN users u ON u.id=a.user_id
            LEFT JOIN projects p ON p.id=a.project_id
            WHERE a.org_id=?
            ORDER BY a.created_at DESC LIMIT 80
        """, (org_id,))
        projects = all_rows(conn, "SELECT id,name,client_name,status,start_date,due_date FROM projects WHERE org_id=? ORDER BY due_date ASC", (org_id,))
    milestones = []
    for p in projects:
        milestones.append({"type": "PROJECT_START", "date": p["start_date"], "projectId": p["id"], "projectName": p["name"], "clientName": p["client_name"], "status": p["status"], "detail": f"{p['name']} started"})
        milestones.append({"type": "PROJECT_DUE", "date": p["due_date"], "projectId": p["id"], "projectName": p["name"], "clientName": p["client_name"], "status": p["status"], "detail": f"{p['name']} due date"})
    milestones = sorted([m for m in milestones if m["date"]], key=lambda m: m["date"])
    return {"activity": activity_rows, "milestones": milestones}

@app.post("/api/users")
def create_company_user(payload: UserCreateIn, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    require_org_manager(ctx)
    with db() as conn:
        existing = one(conn, "SELECT * FROM users WHERE lower(email)=lower(?)", (payload.email,))
        if existing:
            user_id = existing["id"]
            if not one(conn, "SELECT id FROM organization_members WHERE org_id=? AND user_id=?", (ctx["org"]["id"], user_id)):
                conn.execute("INSERT INTO organization_members VALUES (?,?,?,?,?,?)", (uid("om"), ctx["org"]["id"], user_id, payload.role, payload.department, utcnow()))
        else:
            user_id = uid("usr")
            conn.execute("INSERT INTO users VALUES (?,?,?,?,?,?,?,?)", (user_id, payload.name, payload.email.lower(), hash_password(payload.password), payload.title, payload.department, "#6d28d9", utcnow()))
            conn.execute("INSERT INTO organization_members VALUES (?,?,?,?,?,?)", (uid("om"), ctx["org"]["id"], user_id, payload.role, payload.department, utcnow()))
        user = one(conn, "SELECT id,name,email,title,department,avatar_color FROM users WHERE id=?", (user_id,))
        log_activity(conn, ctx, "COMPANY_MEMBER_ADDED", f"Added company member {user['name']}")
    return {"user": user, "defaultPassword": payload.password}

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
        rows = all_rows(conn, member_select_sql() + """
            WHERE om.org_id=? AND (lower(u.name) LIKE lower(?) OR lower(u.email) LIKE lower(?))
            ORDER BY u.name LIMIT 15
        """, (ctx["org"]["id"], f"%{q}%", f"%{q}%"))
    return {"users": rows}

@app.get("/api/users/{user_id}/workload")
def user_workload(user_id: str, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    require_org_manager(ctx)
    org_id = ctx["org"]["id"]
    with db() as conn:
        person = one(conn, member_select_sql() + " WHERE om.org_id=? AND u.id=?", (org_id, user_id))
        if not person:
            raise HTTPException(404, "User not found in company")
        tasks = all_rows(conn, """
            SELECT t.*,p.id AS projectId,p.name AS projectName,p.client_name AS clientName
            FROM tasks t JOIN projects p ON p.id=t.project_id
            WHERE p.org_id=? AND t.assignee_id=?
            ORDER BY t.status='DONE', t.due_date IS NULL, t.due_date ASC
        """, (org_id, user_id))
        entries = all_rows(conn, """
            SELECT te.*,t.title AS taskTitle,p.name AS projectName
            FROM time_entries te
            JOIN tasks t ON t.id=te.task_id
            JOIN projects p ON p.id=t.project_id
            WHERE p.org_id=? AND te.user_id=?
            ORDER BY te.created_at DESC LIMIT 50
        """, (org_id, user_id))
    open_tasks = [t for t in tasks if t["status"] != "DONE"]
    done_tasks = [t for t in tasks if t["status"] == "DONE"]
    by_project: dict[str, dict[str, Any]] = {}
    for t in tasks:
        bucket = by_project.setdefault(t["projectId"], {"projectId": t["projectId"], "projectName": t["projectName"], "clientName": t["clientName"], "tasks": 0, "openTasks": 0, "estimatedHours": 0, "loggedHours": 0})
        bucket["tasks"] += 1
        bucket["openTasks"] += 0 if t["status"] == "DONE" else 1
        bucket["estimatedHours"] += float(t["estimated_hours"] or 0)
        bucket["loggedHours"] += float(t["logged_hours"] or 0)
    summary = {
        "totalTasks": len(tasks),
        "openTasks": len(open_tasks),
        "doneTasks": len(done_tasks),
        "estimatedHours": round(sum(float(t["estimated_hours"] or 0) for t in open_tasks), 1),
        "loggedHours": round(sum(float(t["logged_hours"] or 0) for t in tasks), 1),
        "overdueTasks": sum(1 for t in open_tasks if t["due_date"] and t["due_date"] < today_iso()),
    }
    clean_tasks = []
    for t in tasks:
        clean_tasks.append({
            "id": t["id"], "projectId": t["projectId"], "projectName": t["projectName"], "clientName": t["clientName"],
            "title": t["title"], "status": t["status"], "priority": t["priority"], "impact": t["impact"],
            "dueDate": t["due_date"], "estimatedHours": t["estimated_hours"], "loggedHours": t["logged_hours"], "tags": json_loads(t.get("tags"), [])
        })
    return {"user": person, "summary": summary, "byProject": list(by_project.values()), "tasks": clean_tasks, "timeEntries": entries}

@app.patch("/api/users/{user_id}/block")
def block_user(user_id: str, payload: UserBlockIn, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    require_org_manager(ctx)
    if user_id == ctx["user"]["id"]:
        raise HTTPException(400, "You cannot block your own account")
    org_id = ctx["org"]["id"]
    with db() as conn:
        target = one(conn, "SELECT om.role,u.name FROM organization_members om JOIN users u ON u.id=om.user_id WHERE om.org_id=? AND om.user_id=?", (org_id, user_id))
        if not target:
            raise HTTPException(404, "User not found in company")
        if not can_block_role(ctx["orgRole"], target["role"]):
            raise HTTPException(403, "You do not have permission to block this role")
        conn.execute("""
            INSERT INTO user_blocks VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(org_id,user_id) DO UPDATE SET is_blocked=excluded.is_blocked, reason=excluded.reason, blocked_by=excluded.blocked_by, updated_at=excluded.updated_at
        """, (uid("blk"), org_id, user_id, 1 if payload.isBlocked else 0, payload.reason, ctx["user"]["id"], utcnow()))
        log_activity(conn, ctx, "USER_BLOCK_UPDATED", f"{'Blocked' if payload.isBlocked else 'Unblocked'} {target['name']}: {payload.reason or 'No reason'}")
        status = is_user_blocked(conn, org_id, user_id)
    return {"ok": True, "status": status}

@app.get("/api/projects/{project_id}/messages")
def list_project_messages(project_id: str, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    with db() as conn:
        require_project_member(conn, project_id, ctx)
        messages = all_rows(conn, """
            SELECT pm.*,u.name,u.email,u.title,u.avatar_color
            FROM project_messages pm JOIN users u ON u.id=pm.user_id
            WHERE pm.project_id=?
            ORDER BY pm.is_pinned DESC, pm.created_at ASC
        """, (project_id,))
    return {"messages": [{"id": m["id"], "category": m["category"], "body": m["body"], "isPinned": bool(m["is_pinned"]), "created_at": m["created_at"], "user": {"id": m["user_id"], "name": m["name"], "email": m["email"], "title": m["title"], "avatar_color": m["avatar_color"]}} for m in messages]}

@app.post("/api/projects/{project_id}/messages")
def create_project_message(project_id: str, payload: ProjectMessageIn, ctx: dict = Depends(current_context)) -> dict[str, Any]:
    message_id = uid("msg")
    with db() as conn:
        role = require_project_member(conn, project_id, ctx)
        pinned = 1 if (payload.isPinned and (role == "ADMIN" or can_manage_org(ctx))) else 0
        conn.execute("INSERT INTO project_messages VALUES (?,?,?,?,?,?,?)", (message_id, project_id, ctx["user"]["id"], payload.category, payload.body, pinned, utcnow()))
        log_activity(conn, ctx, "PROJECT_MESSAGE", f"Posted {payload.category.lower()} in issue room", project_id)
        message = one(conn, "SELECT * FROM project_messages WHERE id=?", (message_id,))
    return {"message": message}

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
