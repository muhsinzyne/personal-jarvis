import sqlite3
import time
import json
import re
import os
from typing import Optional

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "jarvis.db")

PRIORITY_EMOJI = {
    "critical": "🔴",
    "medium": "🟠",
    "low": "🔵",
}


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = _get_conn()
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL,
            content TEXT NOT NULL,
            source TEXT DEFAULT '',
            importance INTEGER DEFAULT 5,
            created_at REAL NOT NULL,
            last_accessed REAL,
            access_count INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            priority TEXT DEFAULT 'medium',
            status TEXT DEFAULT 'open',
            due_date TEXT,
            due_time TEXT,
            project TEXT DEFAULT '',
            tags TEXT DEFAULT '[]',
            notes TEXT DEFAULT '',
            created_at REAL NOT NULL,
            completed_at REAL
        );

        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT DEFAULT '',
            content TEXT NOT NULL,
            topic TEXT DEFAULT '',
            tags TEXT DEFAULT '[]',
            created_at REAL NOT NULL,
            updated_at REAL
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(content, type, source, content='memories', content_rowid='id');
        CREATE VIRTUAL TABLE IF NOT EXISTS task_fts USING fts5(title, description, project, notes, content='tasks', content_rowid='id');
        CREATE VIRTUAL TABLE IF NOT EXISTS note_fts USING fts5(title, content, topic, content='notes', content_rowid='id');
    """)
    conn.commit()
    conn.close()


def remember(content: str, mem_type: str = "fact", source: str = "", importance: int = 5) -> int:
    conn = _get_conn()
    now = time.time()
    c = conn.cursor()
    c.execute(
        "INSERT INTO memories (type, content, source, importance, created_at) VALUES (?, ?, ?, ?, ?)",
        (mem_type, content, source, importance, now)
    )
    row_id = c.lastrowid
    c.execute(
        "INSERT INTO memory_fts (rowid, content, type, source) VALUES (?, ?, ?, ?)",
        (row_id, content, mem_type, source)
    )
    conn.commit()
    conn.close()
    return row_id


def _sanitize_fts_query(query: str) -> str:
    query = re.sub(r"['\"]", "", query)
    query = re.sub(r"\b(AND|OR|NOT)\b", "", query)
    words = [w for w in query.split() if len(w) > 2][:5]
    return " OR ".join(words) if words else query


def recall(query: str, limit: int = 5) -> list[dict]:
    conn = _get_conn()
    c = conn.cursor()
    fts_query = _sanitize_fts_query(query)
    try:
        rows = c.execute(
            """SELECT m.* FROM memories m
               JOIN memory_fts f ON m.id = f.rowid
               WHERE memory_fts MATCH ?
               ORDER BY m.importance DESC, m.created_at DESC
               LIMIT ?""",
            (fts_query, limit)
        ).fetchall()
    except Exception:
        rows = []
    now = time.time()
    results = []
    for row in rows:
        conn.execute(
            "UPDATE memories SET last_accessed=?, access_count=access_count+1 WHERE id=?",
            (now, row["id"])
        )
        results.append(dict(row))
    conn.commit()
    conn.close()
    return results


def get_recent_memories(limit: int = 10) -> list[dict]:
    conn = _get_conn()
    rows = conn.execute(
        "SELECT * FROM memories ORDER BY created_at DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_important_memories(limit: int = 10) -> list[dict]:
    conn = _get_conn()
    rows = conn.execute(
        "SELECT * FROM memories ORDER BY importance DESC, created_at DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def create_task(title: str, description: str = "", priority: str = "medium",
                due_date: str = "", due_time: str = "", project: str = "",
                tags: list = None) -> int:
    conn = _get_conn()
    now = time.time()
    tags_json = json.dumps(tags or [])
    c = conn.cursor()
    c.execute(
        """INSERT INTO tasks (title, description, priority, due_date, due_time, project, tags, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (title, description, priority, due_date or None, due_time or None, project, tags_json, now)
    )
    row_id = c.lastrowid
    c.execute(
        "INSERT INTO task_fts (rowid, title, description, project, notes) VALUES (?, ?, ?, ?, ?)",
        (row_id, title, description, project, "")
    )
    conn.commit()
    conn.close()
    return row_id


_PRIORITY_ORDER = {"critical": 0, "medium": 1, "low": 2}


def get_open_tasks(project: Optional[str] = None) -> list[dict]:
    conn = _get_conn()
    if project:
        rows = conn.execute(
            "SELECT * FROM tasks WHERE status='open' AND project=? ORDER BY due_date ASC NULLS LAST",
            (project,)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM tasks WHERE status='open' ORDER BY due_date ASC NULLS LAST"
        ).fetchall()
    conn.close()
    tasks = [dict(r) for r in rows]
    tasks.sort(key=lambda t: (_PRIORITY_ORDER.get(t.get("priority", "medium"), 1), t.get("due_date") or "9999"))
    return tasks


def get_tasks_for_date(date_str: str) -> list[dict]:
    conn = _get_conn()
    rows = conn.execute(
        "SELECT * FROM tasks WHERE due_date=? AND status='open'", (date_str,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def complete_task(task_id: int):
    conn = _get_conn()
    conn.execute(
        "UPDATE tasks SET status='done', completed_at=? WHERE id=?",
        (time.time(), task_id)
    )
    conn.commit()
    conn.close()


def search_tasks(query: str, limit: int = 10) -> list[dict]:
    conn = _get_conn()
    fts_query = _sanitize_fts_query(query)
    try:
        rows = conn.execute(
            """SELECT t.* FROM tasks t
               JOIN task_fts f ON t.id = f.rowid
               WHERE task_fts MATCH ?
               LIMIT ?""",
            (fts_query, limit)
        ).fetchall()
    except Exception:
        rows = []
    conn.close()
    return [dict(r) for r in rows]


def create_note(content: str, title: str = "", topic: str = "", tags: list = None) -> int:
    conn = _get_conn()
    now = time.time()
    tags_json = json.dumps(tags or [])
    c = conn.cursor()
    c.execute(
        "INSERT INTO notes (title, content, topic, tags, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        (title, content, topic, tags_json, now, now)
    )
    row_id = c.lastrowid
    c.execute(
        "INSERT INTO note_fts (rowid, title, content, topic) VALUES (?, ?, ?, ?)",
        (row_id, title, content, topic)
    )
    conn.commit()
    conn.close()
    return row_id


def search_notes(query: str, limit: int = 10) -> list[dict]:
    conn = _get_conn()
    fts_query = _sanitize_fts_query(query)
    try:
        rows = conn.execute(
            """SELECT n.* FROM notes n
               JOIN note_fts f ON n.id = f.rowid
               WHERE note_fts MATCH ?
               LIMIT ?""",
            (fts_query, limit)
        ).fetchall()
    except Exception:
        rows = []
    conn.close()
    return [dict(r) for r in rows]


def build_memory_context(user_message: str) -> str:
    tasks = get_open_tasks()[:5]
    relevant = recall(user_message, limit=3)
    important = get_important_memories(limit=3)

    seen_ids = {m["id"] for m in relevant}
    deduped_important = [m for m in important if m["id"] not in seen_ids]

    parts = []
    if tasks:
        parts.append("Open tasks: " + "; ".join(
            f"{PRIORITY_EMOJI.get(t['priority'], '🔵')} {t['title']}" for t in tasks
        ))
    if relevant:
        parts.append("Relevant memories: " + "; ".join(m["content"] for m in relevant))
    if deduped_important:
        parts.append("Important context: " + "; ".join(m["content"] for m in deduped_important))

    return "\n".join(parts)


def format_tasks_for_voice(tasks: list) -> str:
    if not tasks:
        return "No open tasks, sir."
    critical = [t for t in tasks if t.get("priority") == "critical"]
    medium = [t for t in tasks if t.get("priority") == "medium"]
    low = [t for t in tasks if t.get("priority") == "low"]
    parts = []
    if critical:
        parts.append(f"{len(critical)} critical task{'s' if len(critical) > 1 else ''}")
    if medium:
        parts.append(f"{len(medium)} medium priority item{'s' if len(medium) > 1 else ''}")
    if low:
        parts.append(f"{len(low)} low priority item{'s' if len(low) > 1 else ''}")
    return f"You have {', '.join(parts)}, sir."


def format_plan_for_voice(tasks: list, events: list) -> str:
    parts = []
    if events:
        parts.append(f"{len(events)} calendar event{'s' if len(events) > 1 else ''}")
    if tasks:
        parts.append(format_tasks_for_voice(tasks))
    if not parts:
        return "Your day looks clear, sir."
    return " ".join(parts)


async def extract_memories(user_text: str, jarvis_response: str, _client=None) -> list[str]:
    if len(user_text) < 15:
        return []
    try:
        import brain as _brain
        text = await _brain.chat(
            (
                "Extract concrete facts from this conversation. "
                "Return a JSON array of objects with keys: type (fact/preference/project/person/decision), "
                "content (the fact as a short statement), importance (1-10). "
                "Only extract CONCRETE facts: preferences, decisions, names, dates, plans, goals. "
                "Return [] if nothing concrete to extract."
            ),
            [{"role": "user", "content": f"User: {user_text}\nJARVIS: {jarvis_response}"}],
            max_tokens=200,
        )
        data = json.loads(text.strip())
        saved = []
        for item in data:
            if isinstance(item, dict) and "content" in item:
                remember(item["content"], item.get("type", "fact"), "conversation", item.get("importance", 5))
                saved.append(item["content"])
        return saved
    except Exception:
        return []


init_db()
