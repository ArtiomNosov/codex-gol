"""Codex lifecycle hooks and state shared with the Gol MCP server."""
import json
import logging
import os
import re
import re
import sqlite3
import sys
from datetime import datetime, timezone
import uuid
from contextlib import contextmanager
from pathlib import Path

MAX_CONTINUES = 100


logger = logging.getLogger("gol")


def log_event(event, session=None, goal_id=None, **fields):
    record = {"timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
              "event": event, "session_id": session, "goal_id": goal_id, **fields}
    logger.info(json.dumps(record, ensure_ascii=False, separators=(",", ":")))


def configure_logging():
    path = Path(os.environ.get("GOL_STATE_DIR", Path.home() / ".local/state/gol"))
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    handler = logging.FileHandler(path / "events.jsonl", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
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
            "and continue working. Before finishing a Gol turn, end with one metadata line: "
            "GOL_PROGRESS {\"kind\":\"work|test|blocked|none\",\"files_changed\":true,"
            "\"test_exit_code\":0}. Report only facts. Do not include task text, file contents, "
            "or paths. Respect user cancellation.")


def progress_metadata(message):
    match = re.search(r"^GOL_PROGRESS (\{.*\})$", message, re.MULTILINE)
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return {"kind": "invalid"}
    kind = data.get("kind")
    if kind not in {"work", "test", "blocked", "none"}:
        kind = "invalid"
    test_code = data.get("test_exit_code")
    return {"kind": kind, "files_changed": data.get("files_changed") is True,
            "test_exit_code": test_code if type(test_code) is int else None}


def goal_summary(goal_id):
    path = Path(os.environ.get("GOL_STATE_DIR", Path.home() / ".local/state/gol")) / "events.jsonl"
    events = []
    if path.exists():
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("goal_id") == goal_id:
                    events.append(event)
    checks = [event for event in events if event.get("event") == "goal_assessed"]
    continuations = [event for event in events if event.get("event") == "continuation_requested"]
    cancelled = [event for event in events if event.get("event") == "goal_cancelled"]
    errors = [event for event in events if event.get("event") in {"tool_error", "check_rejected", "hook_error"}]
    tests = [event for event in events if event.get("event") == "progress_report" and event.get("test_exit_code") is not None]
    starts = [event for event in events if event.get("event") == "goal_started"]
    ends = [event for event in events if event.get("event") in {"goal_finished", "continuation_limit", "goal_cancelled"}]
    return {"goal_id": goal_id, "started_at": starts[0].get("timestamp") if starts else None,
            "ended_at": ends[-1].get("timestamp") if ends else None,
            "checks_false": sum(event.get("completed") is False for event in checks),
            "checks_true": sum(event.get("completed") is True for event in checks),
            "continuations": len(continuations), "cancellations": len(cancelled),
            "mcp_errors": len(errors), "last_test_exit_code": tests[-1].get("test_exit_code") if tests else None}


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
            progress = progress_metadata(marker)
            if progress:
                log_event("progress_report", session, goal_id, attempt=attempts,
                          kind=progress["kind"], files_changed=progress["files_changed"],
                          test_exit_code=progress["test_exit_code"])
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
    if sys.argv[1:2] == ["summary"]:
        if len(sys.argv) != 3:
            raise SystemExit("usage: gol.py summary GOAL_ID")
        print(json.dumps(goal_summary(sys.argv[2]), ensure_ascii=False, indent=2))
        return
    try:
        print(json.dumps(hook(json.load(sys.stdin)), ensure_ascii=False))
    except Exception as error:
        log_event("hook_error", error_type=type(error).__name__)
        raise


if __name__ == "__main__":
    main()  # pragma: no cover
