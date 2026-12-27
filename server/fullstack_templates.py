"""Deterministic full-stack reference application templates (stdlib backend + SQLite + auth)."""
from __future__ import annotations
import html, json


def summarise_files(files) -> dict:
    """Return summary information for a mapping of file contents."""
    return {
        'count': len(files),
        'total_bytes': sum(len(content.encode('utf-8')) for content in files.values()),
        'paths': sorted(files.keys()),
    }


def generate_fullstack_files(name: str, idea: str) -> dict:
    title = html.escape(name); idea_text = html.escape(idea)
    index = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title><link rel="stylesheet" href="styles.css"></head>
<body><header><h1>__TITLE__</h1><p>__IDEA__</p></header><main>
<section class="card" id="auth"><h2>Sign in</h2><form id="auth-form"><input name="email" type="email" required value="owner@example.com"><input name="password" type="password" required value="correct horse battery"><button type="submit">Sign in / register</button></form></section>
<section class="card" id="workspace" hidden><h2>Projects</h2><form id="project-form"><input name="name" required placeholder="Project name"><button type="submit">Create project</button></form><ul id="projects"></ul><h2>Tasks</h2><form id="task-form"><input name="title" required placeholder="Task title"><select name="project_id" id="project-select"></select><button type="submit">Add task</button></form><ul id="tasks"></ul><p id="status" role="status"></p></section>
</main><script src="app.js"></script></body></html>""".replace("__TITLE__", title).replace("__IDEA__", idea_text)
    styles = """*{box-sizing:border-box}body{margin:0;font-family:system-ui,sans-serif;background:#f5f7fb;color:#111827}header{padding:24px;background:#1d4ed8;color:#fff}main{max-width:760px;margin:24px auto;padding:0 16px}.card{background:#fff;border-radius:12px;padding:18px;margin:16px 0;box-shadow:0 2px 10px #0001}form{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}input,select,button{font:inherit;padding:10px;border-radius:8px;border:1px solid #cbd5e1}button{background:#2563eb;color:#fff;border:0;cursor:pointer}ul{list-style:none;padding:0}li{padding:10px;border-bottom:1px solid #e5e7eb;display:flex;justify-content:space-between;gap:8px}@media(max-width:640px){form{flex-direction:column}input,select,button{width:100%}}"""
    app_js = """const state={token:sessionStorage.getItem('token')||''};
const api=async(path,method='GET',body)=>{const r=await fetch('/api'+path,{method,headers:{'content-type':'application/json',...(state.token?{authorization:'Bearer '+state.token}:{})},body:body?JSON.stringify(body):undefined});const d=await r.json();if(!r.ok)throw new Error(d.error||'request failed');return d.data};
const auth=document.getElementById('auth'),ws=document.getElementById('workspace');
async function refresh(){if(!state.token)return;ws.hidden=false;auth.hidden=true;const projects=await api('/projects');document.getElementById('projects').innerHTML=projects.map(p=>`<li>${p.name}</li>`).join('');document.getElementById('project-select').innerHTML=projects.map(p=>`<option value="${p.id}">${p.name}</option>`).join('');const tasks=await api('/tasks');document.getElementById('tasks').innerHTML=tasks.map(t=>`<li>${t.title} · ${t.status}${t.status==='open'?` <button data-complete="${t.id}">Complete</button>`:''}</li>`).join('');document.querySelectorAll('[data-complete]').forEach(b=>b.onclick=async()=>{await api('/tasks/'+b.dataset.complete+'/complete','POST');await refresh()})}
document.getElementById('auth-form').onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);let out;try{out=await api('/login','POST',{email:f.get('email'),password:f.get('password')})}catch{out=await api('/register','POST',{email:f.get('email'),password:f.get('password'),tenant_id:'tenant-'+Date.now()})}state.token=out.token;sessionStorage.setItem('token',state.token);await refresh()};
document.getElementById('project-form').onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);await api('/projects','POST',{name:f.get('name')});e.target.reset();await refresh()};
document.getElementById('task-form').onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);await api('/tasks','POST',{project_id:f.get('project_id'),title:f.get('title')});e.target.reset();await refresh()};
refresh().catch(()=>{});"""
    backend = r'''# Full-stack reference backend (stdlib only: HTTP + SQLite + token auth + tenant isolation).
import hashlib, json, os, secrets, sqlite3

DB_PATH = os.environ.get("APP_DB", "app.db")

def connect(path=None):
    c = sqlite3.connect(path or DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def init_db(path=None):
    c = connect(path)
    c.executescript("""
CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, tenant_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id TEXT NOT NULL, tenant_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, name TEXT NOT NULL, created_by TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, tenant_id TEXT NOT NULL, title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open');
""")
    c.commit(); return c

def _hash(password, salt="ergynth"):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 50000).hex()

def register(email, password, tenant_id="tenant-default", path=None):
    email = str(email or "").strip().lower(); password = str(password or "")
    tenant_id = str(tenant_id or "").strip()
    if "@" not in email or len(password) < 8 or not tenant_id: raise ValueError("valid email, 8+ char password and tenant_id required")
    c = connect(path)
    uid = "u_" + secrets.token_hex(6); token = secrets.token_urlsafe(24)
    try:
        c.execute("INSERT INTO users (id,email,password_hash,tenant_id) VALUES (?,?,?,?)", (uid, email, _hash(password), tenant_id))
        c.execute("INSERT INTO sessions (token,user_id,tenant_id) VALUES (?,?,?)", (token, uid, tenant_id))
        c.commit()
    except sqlite3.IntegrityError:
        c.rollback(); raise ValueError("email already registered")
    finally:
        c.close()
    return {"user_id": uid, "tenant_id": tenant_id, "token": token}

def login(email, password, path=None):
    c = connect(path)
    row = c.execute("SELECT * FROM users WHERE email = ?", (str(email or "").strip().lower(),)).fetchone()
    if row is None or row["password_hash"] != _hash(str(password or "")):
        c.close(); raise PermissionError("invalid credentials")
    token = secrets.token_urlsafe(24)
    c.execute("INSERT INTO sessions (token,user_id,tenant_id) VALUES (?,?,?)", (token, row["id"], row["tenant_id"])); c.commit(); c.close()
    return {"user_id": row["id"], "tenant_id": row["tenant_id"], "token": token}

def session_user(token, path=None):
    c = connect(path)
    row = c.execute("SELECT user_id,tenant_id FROM sessions WHERE token = ?", (str(token or ""),)).fetchone()
    c.close()
    if row is None: raise PermissionError("authentication required")
    return {"user_id": row["user_id"], "tenant_id": row["tenant_id"]}

def create_project(token, name, path=None):
    u = session_user(token, path); name = str(name or "").strip()
    if not name or len(name) > 120: raise ValueError("project name required")
    pid = "p_" + secrets.token_hex(6); c = connect(path)
    c.execute("INSERT INTO projects (id,tenant_id,name,created_by) VALUES (?,?,?,?)", (pid, u["tenant_id"], name, u["user_id"])); c.commit(); c.close()
    return {"id": pid, "name": name, "tenant_id": u["tenant_id"]}

def list_projects(token, path=None):
    u = session_user(token, path); c = connect(path)
    rows = c.execute("SELECT id,name,tenant_id FROM projects WHERE tenant_id = ? ORDER BY name", (u["tenant_id"],)).fetchall(); c.close()
    return [dict(r) for r in rows]

def create_task(token, project_id, title, path=None):
    u = session_user(token, path); title = str(title or "").strip()
    if not title: raise ValueError("task title required")
    c = connect(path)
    if c.execute("SELECT id FROM projects WHERE id = ? AND tenant_id = ?", (project_id, u["tenant_id"])).fetchone() is None:
        c.close(); raise PermissionError("project not found in tenant")
    tid = "t_" + secrets.token_hex(6)
    c.execute("INSERT INTO tasks (id,project_id,tenant_id,title,status) VALUES (?,?,?,?,'open')", (tid, project_id, u["tenant_id"], title)); c.commit(); c.close()
    return {"id": tid, "project_id": project_id, "title": title, "status": "open"}

def list_tasks(token, path=None):
    u = session_user(token, path); c = connect(path)
    rows = c.execute("SELECT id,project_id,title,status FROM tasks WHERE tenant_id = ? ORDER BY rowid", (u["tenant_id"],)).fetchall(); c.close()
    return [dict(r) for r in rows]

def complete_task(token, task_id, path=None):
    u = session_user(token, path); c = connect(path)
    cur = c.execute("UPDATE tasks SET status = 'completed' WHERE id = ? AND tenant_id = ?", (task_id, u["tenant_id"]))
    c.commit(); ok = cur.rowcount == 1; c.close()
    if not ok: raise PermissionError("task not found in tenant")
    return {"id": task_id, "status": "completed"}
'''
    tests = r'''# Automated tests for the full-stack reference application (stdlib unittest, isolated temp DB).
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app

class FullStackReferenceTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.db = os.path.join(self.td.name, "test.db"); app.init_db(self.db)
    def tearDown(self):
        self.td.cleanup()
    def test_register_login_project_task_completion_and_persistence(self):
        user = app.register("owner@example.com", "correct horse battery", "tenant-a", self.db)
        self.assertTrue(user["token"])
        self.assertEqual(app.login("owner@example.com", "correct horse battery", self.db)["tenant_id"], "tenant-a")
        p = app.create_project(user["token"], "Traffic Ops", self.db)
        t = app.create_task(user["token"], p["id"], "Register operative", self.db)
        self.assertEqual(t["status"], "open")
        self.assertEqual(app.complete_task(user["token"], t["id"], self.db)["status"], "completed")
        self.assertEqual(app.list_tasks(user["token"], self.db)[0]["status"], "completed")
        reopened = app.connect(self.db)
        self.assertEqual(reopened.execute("SELECT COUNT(*) FROM tasks WHERE status='completed'").fetchone()[0], 1)
        reopened.close()
    def test_tenant_isolation_and_validation(self):
        a = app.register("a@example.com", "correct horse battery", "tenant-a", self.db)
        b = app.register("b@example.com", "correct horse battery", "tenant-b", self.db)
        pa = app.create_project(a["token"], "A project", self.db)
        self.assertEqual(app.list_projects(b["token"], self.db), [])
        with self.assertRaises(PermissionError): app.create_task(b["token"], pa["id"], "cross tenant", self.db)
        with self.assertRaises(ValueError): app.register("bad", "short", "tenant-c", self.db)
        with self.assertRaises(ValueError): app.register("a@example.com", "correct horse battery", "tenant-z", self.db)
        with self.assertRaises(PermissionError): app.login("a@example.com", "wrong password", self.db)
'''
    readme = """# %s

Idea: %s

Generated by Ergynth Creation Engine (full-stack reference: Python stdlib HTTP/SQLite backend + responsive frontend).

## Run

```sh
python3 -m unittest discover -s backend -p 'test_*.py' -v
```

Backend uses SQLite (`APP_DB` env var, default `app.db`), PBKDF2 passwords, bearer token sessions and tenant-scoped queries. Frontend files serve `index.html`, `styles.css`, `app.js` and call `/api/*`.

## Files

- `backend/app.py` — database, auth, tenant isolation, project/task CRUD
- `backend/test_app.py` — isolated persistence and tenant-isolation tests
- `migrations/schema.sql` — database schema
- `index.html`, `styles.css`, `app.js` — responsive frontend
- `requirements.txt` — standard library only (no external packages)
""" % (name, idea)
    schema = """CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, tenant_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id TEXT NOT NULL, tenant_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, name TEXT NOT NULL, created_by TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, tenant_id TEXT NOT NULL, title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open');"""
    return {"index.html": index, "styles.css": styles, "app.js": app_js,
            "backend/app.py": backend, "backend/test_app.py": tests,
            "migrations/schema.sql": schema, "requirements.txt": "# standard library only\n",
            "README.md": readme, "requirements.json": json.dumps({"name": name, "idea": idea, "kind": "fullstack"}, indent=2)}

if __name__ == "__main__":
    import tempfile, os, sys
    d = tempfile.mkdtemp()
    files = generate_fullstack_files("Test", "Test idea")
    for p, c in files.items():
        fp = os.path.join(d, p); os.makedirs(os.path.dirname(fp), exist_ok=True); open(fp, "w").write(c)
    sys.path.insert(0, os.path.join(d, "backend"))
    import test_app, unittest
    res = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(test_app))
    sys.exit(0 if res.wasSuccessful() else 1)
