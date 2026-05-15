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

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.getenv("DATABASE_PATH", ROOT / "teamtask_v1.db"))
SECRET = os.getenv("APP_SECRET", "dev-secret-change-me")
PORT = int(os.getenv("PORT", "8001"))

app = FastAPI(title="Team Task Manager v1", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def uid(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def row_to_dict(row: sqlite3.Row | None) -> Optional[dict[str, Any]]:
    return dict(row) if row else None


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$", 2)
        check = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
        return hmac.compare_digest(check, digest)
    except Exception:
        return False


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def make_token(user_id: str) -> str:
    payload = {"sub": user_id, "exp": (datetime.now(timezone.utc) + timedelta(days=7)).timestamp()}
    body = b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = b64(hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def decode_token(token: str) -> str:
    try:
        body, sig = token.split(".", 1)
        expected = b64(hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            raise ValueError("bad signature")
        payload = json.loads(unb64(body))
        if payload["exp"] < datetime.now(timezone.utc).timestamp():
            raise ValueError("expired")
        return payload["sub"]
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")


def current_user(authorization: str = Header(default="")) -> dict[str, Any]:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    user_id = decode_token(authorization.removeprefix("Bearer ").strip())
    with db() as conn:
        user = conn.execute("SELECT id,name,email,created_at FROM users WHERE id=?", (user_id,)).fetchone()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return dict(user)


class SignupIn(BaseModel):
    name: str = Field(min_length=2)
    email: EmailStr
    password: str = Field(min_length=8)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class ProjectIn(BaseModel):
    name: str = Field(min_length=2)
    description: str | None = None


class TaskIn(BaseModel):
    title: str = Field(min_length=2)
    description: str | None = None
    status: str = "TODO"
    priority: str = "MEDIUM"
    dueDate: str | None = None
    assigneeId: str | None = None


class TaskPatch(BaseModel):
    title: str | None = None
    description: str | None = None
    status: str | None = None
    priority: str | None = None
    dueDate: str | None = None
    assigneeId: str | None = None


class MemberIn(BaseModel):
    userId: str | None = None
    email: EmailStr | None = None
    role: str = "MEMBER"


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              email TEXT NOT NULL UNIQUE,
              password_hash TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS projects(
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              description TEXT,
              owner_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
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
              status TEXT NOT NULL CHECK(status IN ('TODO','IN_PROGRESS','DONE')),
              priority TEXT NOT NULL CHECK(priority IN ('LOW','MEDIUM','HIGH')),
              due_date TEXT,
              assignee_id TEXT,
              created_by_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
              FOREIGN KEY(assignee_id) REFERENCES users(id) ON DELETE SET NULL,
              FOREIGN KEY(created_by_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )
        count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        if count == 0:
            seed(conn)


def seed(conn: sqlite3.Connection) -> None:
    alice = uid("usr")
    bob = uid("usr")
    project = uid("prj")
    today = datetime.now(timezone.utc).date()
    conn.execute("INSERT INTO users VALUES (?,?,?,?,?)", (alice, "Alice Admin", "alice@acme.com", hash_password("password123"), now()))
    conn.execute("INSERT INTO users VALUES (?,?,?,?,?)", (bob, "Bob Member", "bob@acme.com", hash_password("password123"), now()))
    conn.execute("INSERT INTO projects VALUES (?,?,?,?,?)", (project, "Website Relaunch", "Baseline v1 project with auth, roles, and Kanban tasks.", alice, now()))
    conn.execute("INSERT INTO project_members VALUES (?,?,?,?,?)", (uid("pm"), project, alice, "ADMIN", now()))
    conn.execute("INSERT INTO project_members VALUES (?,?,?,?,?)", (uid("pm"), project, bob, "MEMBER", now()))
    tasks = [
        ("Finalize landing page copy", "Update hero, pricing, and FAQ sections.", "TODO", "MEDIUM", str(today + timedelta(days=4)), bob),
        ("QA checkout flow", "Regression test checkout and payment edge cases.", "IN_PROGRESS", "HIGH", str(today + timedelta(days=1)), alice),
        ("Archive old assets", "Move legacy campaign files to the archive.", "DONE", "LOW", str(today - timedelta(days=2)), bob),
    ]
    for title, desc, status, priority, due, assignee in tasks:
        conn.execute(
            "INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (uid("tsk"), project, title, desc, status, priority, due, assignee, alice, now(), now()),
        )


def project_role(conn: sqlite3.Connection, project_id: str, user_id: str) -> str | None:
    row = conn.execute(
        "SELECT role FROM project_members WHERE project_id=? AND user_id=?", (project_id, user_id)
    ).fetchone()
    return row["role"] if row else None


def require_member(conn: sqlite3.Connection, project_id: str, user_id: str) -> str:
    role = project_role(conn, project_id, user_id)
    if not role:
        raise HTTPException(status_code=403, detail="You are not a project member")
    return role


def task_out(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    task = dict(row)
    task["dueDate"] = task.pop("due_date")
    task["assigneeId"] = task.pop("assignee_id")
    task["createdById"] = task.pop("created_by_id")
    assignee = None
    if task["assigneeId"]:
        assignee = row_to_dict(conn.execute("SELECT id,name,email FROM users WHERE id=?", (task["assigneeId"],)).fetchone())
    task["assignee"] = assignee
    return task


@app.on_event("startup")
def startup() -> None:
    init_db()


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": "1.0.0"}


@app.post("/api/auth/signup")
def signup(payload: SignupIn) -> dict[str, Any]:
    with db() as conn:
        existing = conn.execute("SELECT id FROM users WHERE lower(email)=lower(?)", (payload.email,)).fetchone()
        if existing:
            raise HTTPException(409, "Email already registered")
        user_id = uid("usr")
        conn.execute("INSERT INTO users VALUES (?,?,?,?,?)", (user_id, payload.name, payload.email.lower(), hash_password(payload.password), now()))
        user = row_to_dict(conn.execute("SELECT id,name,email,created_at FROM users WHERE id=?", (user_id,)).fetchone())
    return {"token": make_token(user_id), "user": user}


@app.post("/api/auth/login")
def login(payload: LoginIn) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute("SELECT * FROM users WHERE lower(email)=lower(?)", (payload.email,)).fetchone()
    if not row or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(401, "Invalid email or password")
    user = {"id": row["id"], "name": row["name"], "email": row["email"], "created_at": row["created_at"]}
    return {"token": make_token(row["id"]), "user": user}


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)) -> dict[str, Any]:
    return {"user": user}


@app.get("/api/dashboard")
def dashboard(user: dict = Depends(current_user)) -> dict[str, Any]:
    with db() as conn:
        tasks = conn.execute(
            """
            SELECT t.*, p.name AS project_name, p.id AS project_id
            FROM tasks t
            JOIN projects p ON p.id=t.project_id
            JOIN project_members pm ON pm.project_id=p.id
            WHERE pm.user_id=?
            ORDER BY t.due_date IS NULL, t.due_date ASC
            """,
            (user["id"],),
        ).fetchall()
        project_count = conn.execute("SELECT COUNT(*) AS c FROM project_members WHERE user_id=?", (user["id"],)).fetchone()["c"]
    today = datetime.now(timezone.utc).date().isoformat()
    counts = {
        "total": len(tasks),
        "todo": sum(1 for t in tasks if t["status"] == "TODO"),
        "inProgress": sum(1 for t in tasks if t["status"] == "IN_PROGRESS"),
        "done": sum(1 for t in tasks if t["status"] == "DONE"),
        "assignedToMe": sum(1 for t in tasks if t["assignee_id"] == user["id"] and t["status"] != "DONE"),
        "overdue": sum(1 for t in tasks if t["due_date"] and t["due_date"] < today and t["status"] != "DONE"),
    }
    my_tasks = [dict(t) for t in tasks if t["assignee_id"] == user["id"] and t["status"] != "DONE"][:6]
    overdue = [dict(t) for t in tasks if t["due_date"] and t["due_date"] < today and t["status"] != "DONE"][:6]
    for item in my_tasks + overdue:
        item["project"] = {"id": item.pop("project_id"), "name": item.pop("project_name")}
        item["dueDate"] = item.pop("due_date")
        item["assigneeId"] = item.pop("assignee_id")
        item["createdById"] = item.pop("created_by_id")
    return {"counts": counts, "projectCount": project_count, "myTasks": my_tasks, "overdueTasks": overdue}


@app.get("/api/projects")
def list_projects(user: dict = Depends(current_user)) -> dict[str, Any]:
    with db() as conn:
        rows = conn.execute(
            """
            SELECT p.*, pm.role AS myRole,
              (SELECT COUNT(*) FROM project_members WHERE project_id=p.id) AS memberCount,
              (SELECT COUNT(*) FROM tasks WHERE project_id=p.id) AS taskCount
            FROM projects p JOIN project_members pm ON pm.project_id=p.id
            WHERE pm.user_id=? ORDER BY p.created_at DESC
            """,
            (user["id"],),
        ).fetchall()
    return {"projects": [dict(r) for r in rows]}


@app.post("/api/projects")
def create_project(payload: ProjectIn, user: dict = Depends(current_user)) -> dict[str, Any]:
    project_id = uid("prj")
    with db() as conn:
        conn.execute("INSERT INTO projects VALUES (?,?,?,?,?)", (project_id, payload.name, payload.description, user["id"], now()))
        conn.execute("INSERT INTO project_members VALUES (?,?,?,?,?)", (uid("pm"), project_id, user["id"], "ADMIN", now()))
        project = row_to_dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
    project["myRole"] = "ADMIN"
    return {"project": project}


@app.get("/api/projects/{project_id}")
def get_project(project_id: str, user: dict = Depends(current_user)) -> dict[str, Any]:
    with db() as conn:
        role = require_member(conn, project_id, user["id"])
        project = row_to_dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
        if not project:
            raise HTTPException(404, "Project not found")
        owner = row_to_dict(conn.execute("SELECT id,name,email FROM users WHERE id=?", (project["owner_id"],)).fetchone())
    project["myRole"] = role
    project["ownerId"] = project.pop("owner_id")
    project["owner"] = owner
    return {"project": project}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str, user: dict = Depends(current_user)) -> dict[str, bool]:
    with db() as conn:
        role = require_member(conn, project_id, user["id"])
        if role != "ADMIN":
            raise HTTPException(403, "Admin role required")
        conn.execute("DELETE FROM projects WHERE id=?", (project_id,))
    return {"ok": True}


@app.get("/api/projects/{project_id}/members")
def list_members(project_id: str, user: dict = Depends(current_user)) -> dict[str, Any]:
    with db() as conn:
        require_member(conn, project_id, user["id"])
        rows = conn.execute(
            """
            SELECT pm.*, u.name, u.email FROM project_members pm
            JOIN users u ON u.id=pm.user_id WHERE pm.project_id=? ORDER BY pm.created_at ASC
            """,
            (project_id,),
        ).fetchall()
    members = []
    for r in rows:
        d = dict(r)
        d["userId"] = d.pop("user_id")
        d["projectId"] = d.pop("project_id")
        d["user"] = {"id": d["userId"], "name": d.pop("name"), "email": d.pop("email")}
        members.append(d)
    return {"members": members}


@app.post("/api/projects/{project_id}/members")
def add_member(project_id: str, payload: MemberIn, user: dict = Depends(current_user)) -> dict[str, Any]:
    with db() as conn:
        role = require_member(conn, project_id, user["id"])
        if role != "ADMIN":
            raise HTTPException(403, "Admin role required")
        target = payload.userId
        if not target and payload.email:
            row = conn.execute("SELECT id FROM users WHERE lower(email)=lower(?)", (payload.email,)).fetchone()
            if not row:
                raise HTTPException(404, "User not found; ask them to sign up first")
            target = row["id"]
        if not target:
            raise HTTPException(400, "userId or email required")
        conn.execute("INSERT OR REPLACE INTO project_members VALUES (?,?,?,?,?)", (uid("pm"), project_id, target, payload.role, now()))
    return {"ok": True}


@app.get("/api/projects/{project_id}/tasks")
def list_tasks(project_id: str, user: dict = Depends(current_user)) -> dict[str, Any]:
    with db() as conn:
        require_member(conn, project_id, user["id"])
        rows = conn.execute("SELECT * FROM tasks WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()
        tasks = [task_out(conn, r) for r in rows]
    return {"tasks": tasks}


@app.post("/api/projects/{project_id}/tasks")
def create_task(project_id: str, payload: TaskIn, user: dict = Depends(current_user)) -> dict[str, Any]:
    with db() as conn:
        require_member(conn, project_id, user["id"])
        task_id = uid("tsk")
        conn.execute(
            "INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, project_id, payload.title, payload.description, payload.status, payload.priority, payload.dueDate, payload.assigneeId, user["id"], now(), now()),
        )
        task = task_out(conn, conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())
    return {"task": task}


@app.patch("/api/tasks/{task_id}")
def update_task(task_id: str, payload: TaskPatch, user: dict = Depends(current_user)) -> dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    mapping = {"dueDate": "due_date", "assigneeId": "assignee_id"}
    with db() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Task not found")
        role = require_member(conn, row["project_id"], user["id"])
        if role != "ADMIN" and row["created_by_id"] != user["id"] and row["assignee_id"] != user["id"]:
            raise HTTPException(403, "You can only edit tasks you created or are assigned to")
        if data:
            fields = []
            values = []
            for key, value in data.items():
                col = mapping.get(key, key)
                fields.append(f"{col}=?")
                values.append(value)
            fields.append("updated_at=?")
            values.append(now())
            values.append(task_id)
            conn.execute(f"UPDATE tasks SET {', '.join(fields)} WHERE id=?", values)
        task = task_out(conn, conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())
    return {"task": task}


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: str, user: dict = Depends(current_user)) -> dict[str, bool]:
    with db() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Task not found")
        role = require_member(conn, row["project_id"], user["id"])
        if role != "ADMIN" and row["created_by_id"] != user["id"]:
            raise HTTPException(403, "Admin or creator required")
        conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
    return {"ok": True}


@app.get("/api/users")
def search_users(q: str = "", user: dict = Depends(current_user)) -> dict[str, Any]:
    with db() as conn:
        rows = conn.execute(
            "SELECT id,name,email FROM users WHERE lower(name) LIKE lower(?) OR lower(email) LIKE lower(?) ORDER BY name LIMIT 10",
            (f"%{q}%", f"%{q}%"),
        ).fetchall()
    return {"users": [dict(r) for r in rows]}


# Serve static frontend last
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
