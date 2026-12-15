"""Codex lifecycle hooks and state shared with the Gol MCP server."""
import json
import os
import re
import sqlite3
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

MAX_CONTINUES = 8


@contextmanager
def database():
    path = Path(os.environ.get("GOL_STATE_DIR", Path.home() / ".local/state/gol"))
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(path / "goals.sqlite3", timeout=10)
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS goals (
                session TEXT PRIMARY KEY, id TEXT UNIQUE NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0, completed INTEGER NOT NULL DEFAULT 0
            )""")
            db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


def assess(goal_id, completed):
    if type(completed) is not bool:
        raise ValueError("completed must be a boolean")
    with database() as db:
        changed = db.execute("UPDATE goals SET completed=? WHERE id=?", (completed, goal_id))
        if not changed.rowcount:
            raise ValueError("Unknown or expired Gol goal")
    return "Goal complete." if completed else "Goal open. Continue working."


def guidance(goal_id):
    return (f"Use gol.check with goal_id={goal_id} for this Gol task. "
            "This is a self-assessment. Check the original user request before finishing. "
            "Pass completed=true only when the whole goal is met. Otherwise pass false "
            "and continue working. Respect user cancellation.")


def hook(event):
    name = event["hook_event_name"]
    session = event["session_id"]
    prompt = event.get("prompt", "").strip()
    marker = (event.get("last_assistant_message") or "").strip() if name == "Stop" else ""
    with database() as db:
        if marker == "GOL_CANCEL" or name == "Interrupt" or (name == "UserPromptSubmit" and prompt.casefold() == "gol stop"):
            db.execute("DELETE FROM goals WHERE session=?", (session,))
            return {}
        if marker == "GOL_START" and not event.get("stop_hook_active"):
            goal_id = uuid.uuid4().hex
            db.execute("INSERT OR REPLACE INTO goals(session,id) VALUES (?,?)", (session, goal_id))
            return {"decision": "block", "reason": guidance(goal_id)}
        if name == "UserPromptSubmit" and re.fullmatch(r"gol\s+\S.*", prompt, re.I | re.S):
            db.execute("INSERT OR REPLACE INTO goals(session,id) VALUES (?,?)",
                       (session, uuid.uuid4().hex))
        row = db.execute("SELECT id,attempts,completed FROM goals WHERE session=?", (session,)).fetchone()
        if row is None:
            return {}
        goal_id, attempts, completed = row
        if name == "UserPromptSubmit":
            return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": guidance(goal_id)}}
        if name == "Stop":
            if completed or attempts >= MAX_CONTINUES:
                db.execute("DELETE FROM goals WHERE session=?", (session,))
                return {} if completed else {"systemMessage": "Gol reached its continuation limit. Completion is unconfirmed."}
            db.execute("UPDATE goals SET attempts=attempts+1 WHERE session=?", (session,))
            return {"decision": "block", "reason": "continue. " + guidance(goal_id)}
    return {}


if __name__ == "__main__":
    print(json.dumps(hook(json.load(sys.stdin)), ensure_ascii=False))
