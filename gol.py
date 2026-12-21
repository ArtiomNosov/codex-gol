"""Codex lifecycle hooks and state shared with the Gol MCP server."""
import json
import logging
import os
import re
import sqlite3
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

MAX_CONTINUES = 8


logger = logging.getLogger("gol")


def log_event(event, session=None, goal_id=None, **fields):
    record = {"event": event, "session_id": session, "goal_id": goal_id, **fields}
    logger.info(json.dumps(record, ensure_ascii=False, separators=(",", ":")))


def configure_logging():
    path = Path(os.environ.get("GOL_STATE_DIR", Path.home() / ".local/state/gol"))
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    handler = logging.FileHandler(path / "events.jsonl", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)sZ %(message)s", "%Y-%m-%dT%H:%M:%S"))
    for old_handler in logger.handlers[:]:
        old_handler.close()
        logger.removeHandler(old_handler)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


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
        log_event("check_rejected", goal_id=goal_id, reason="completed_not_boolean")
        raise ValueError("completed must be a boolean")
    with database() as db:
        changed = db.execute("UPDATE goals SET completed=? WHERE id=?", (completed, goal_id))
        if not changed.rowcount:
            log_event("check_rejected", goal_id=goal_id, reason="unknown_goal")
            raise ValueError("Unknown or expired Gol goal")
    log_event("goal_assessed", goal_id=goal_id, completed=completed)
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
    log_event("hook_received", session, event_name=name,
              stop_hook_active=bool(event.get("stop_hook_active")))
    with database() as db:
        if marker == "GOL_CANCEL" or name == "Interrupt" or (name == "UserPromptSubmit" and prompt.casefold() == "gol stop"):
            row = db.execute("SELECT id FROM goals WHERE session=?", (session,)).fetchone()
            db.execute("DELETE FROM goals WHERE session=?", (session,))
            log_event("goal_cancelled", session, row[0] if row else None)
            return {}
        if marker == "GOL_START" and not event.get("stop_hook_active"):
            goal_id = uuid.uuid4().hex
            db.execute("INSERT OR REPLACE INTO goals(session,id) VALUES (?,?)", (session, goal_id))
            log_event("goal_started", session, goal_id, trigger="stop_fallback")
            return {"decision": "block", "reason": guidance(goal_id)}
        if name == "UserPromptSubmit" and re.fullmatch(r"gol\s+\S.*", prompt, re.I | re.S):
            goal_id = uuid.uuid4().hex
            db.execute("INSERT OR REPLACE INTO goals(session,id) VALUES (?,?)", (session, goal_id))
            log_event("goal_started", session, goal_id, trigger="user_prompt_submit")
        row = db.execute("SELECT id,attempts,completed FROM goals WHERE session=?", (session,)).fetchone()
        if row is None:
            return {}
        goal_id, attempts, completed = row
        if name == "UserPromptSubmit":
            return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": guidance(goal_id)}}
        if name == "Stop":
            if completed or attempts >= MAX_CONTINUES:
                db.execute("DELETE FROM goals WHERE session=?", (session,))
                log_event("goal_finished" if completed else "continuation_limit", session, goal_id,
                          attempts=attempts, completed=bool(completed))
                return {} if completed else {"systemMessage": "Gol reached its continuation limit. Completion is unconfirmed."}
            db.execute("UPDATE goals SET attempts=attempts+1 WHERE session=?", (session,))
            log_event("continuation_requested", session, goal_id, attempt=attempts + 1)
            return {"decision": "block", "reason": "continue. " + guidance(goal_id)}
    return {}


def main():
    configure_logging()
    try:
        print(json.dumps(hook(json.load(sys.stdin)), ensure_ascii=False))
    except Exception as error:
        log_event("hook_error", error_type=type(error).__name__)
        raise


if __name__ == "__main__":
    main()  # pragma: no cover
