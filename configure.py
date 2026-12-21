"""Register or remove this checkout in a local Codex profile (Python 3.11+)."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shlex
import stat
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parent
EVENTS = ("UserPromptSubmit", "Stop", "Interrupt")


def read(path):
    return path.read_text(encoding="utf-8") if path.exists() else ""


def manage_block(text, body, begin, end, remove):
    block = f"{begin}\n{body.rstrip()}\n{end}\n"
    if begin in text or end in text:
        if text.count(begin) != 1 or text.count(end) != 1 or block not in text:
            raise ValueError(f"Existing block differs from this checkout: {begin}")
        return text.replace(block, "") if remove else text
    if remove:
        return text
    return text + ("" if not text or text.endswith("\n") else "\n") + block


def hook_settings(text, command, remove):
    doc = json.loads(text) if text else {}
    if remove and "hooks" not in doc:
        return text
    events = doc.setdefault("hooks", {})
    group = {"hooks": [{"type": "command", "command": command}]}
    changed = False
    for event in EVENTS:
        groups = events.get(event, [])
        if group in groups and remove:
            groups.remove(group)
            if not groups:
                del events[event]
            changed = True
        elif group not in groups and not remove:
            events.setdefault(event, []).append(group)
            changed = True
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n" if changed else text


def atomic_write(path, text):
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        try:
            os.fchmod(tmp.fileno(), mode)
            tmp.write(text.encode("utf-8"))
            tmp.flush()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def configure(home, remove):
    config = home / "config.toml"
    hooks = home / "hooks.json"
    rules = home / "AGENTS.md"
    python = sys.executable  # Preserve the venv path, including symlinks.
    server = (f'[mcp_servers.gol]\ncommand = {json.dumps(python, ensure_ascii=False)}\n'
              f'args = [{json.dumps(str(ROOT / "server.py"), ensure_ascii=False)}]\n\n'
              '[mcp_servers.gol.tools.check]\napproval_mode = "approve"')
    before = {p: read(p) for p in (config, rules, hooks)}
    if not remove and "# BEGIN codex-gol" not in before[config]:
        if "gol" in tomllib.loads(before[config]).get("mcp_servers", {}):
            raise ValueError("An existing gol server is registered. Resolve that installation first.")
    after = {
        config: manage_block(before[config], server, "# BEGIN codex-gol", "# END codex-gol", remove),
        rules: manage_block(before[rules], read(ROOT / "instructions.md"),
                            "<!-- BEGIN codex-gol -->", "<!-- END codex-gol -->", remove),
        hooks: hook_settings(before[hooks], shlex.join([python, str(ROOT / "gol.py")]), remove),
    }
    tomllib.loads(after[config])
    for p, text in after.items():
        if before[p] != text:
            atomic_write(p, text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "uninstall"])
    args = parser.parse_args(argv)
    if args.action == "install":
        from mcp.server.fastmcp import FastMCP  # Check the interpreter used by Codex.
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve()
    home.mkdir(parents=True, exist_ok=True)
    fd = os.open(home, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        configure(home, args.action == "uninstall")
    finally:
        os.close(fd)
    print(f"Gol {args.action} complete.")


if __name__ == "__main__":
    main()  # pragma: no cover
