"""Exercise Codex hook payloads and the real MCP stdio transport in isolation."""
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from gol import MAX_CONTINUES

ROOT = Path(__file__).resolve().parent


async def exercise(state):
    env = dict(os.environ, GOL_STATE_DIR=state)

    def hook(name, prompt="", session="first", **fields):
        result = subprocess.run([sys.executable, str(ROOT / "gol.py")], env=env,
                                input=json.dumps(dict(session_id=session, hook_event_name=name, prompt=prompt, **fields)),
                                capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    def start():
        context = hook("UserPromptSubmit", "Gol test")["hookSpecificOutput"]["additionalContext"]
        return re.search(r"goal_id=([0-9a-f]{32})", context)[1]

    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "server.py")],
                                   env={"GOL_STATE_DIR": state})
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        assert [tool.name for tool in (await client.list_tools()).tools] == ["check"]
        goal = start()

        async def check(value):
            return await client.call_tool("check", {"goal_id": goal, "completed": value})

        assert hook("Stop", session="other") == {}
        assert hook("Stop")["decision"] == "block"
        assert (await check("false")).isError
        assert not (await check(False)).isError
        assert hook("Stop")["reason"].startswith("continue")
        assert not (await check(True)).isError
        assert hook("Stop") == {}
        assert (await check(True)).isError
        started = hook("Stop", last_assistant_message="GOL_START")
        goal = re.search(r"goal_id=([0-9a-f]{32})", started["reason"])[1]
        assert not (await check(False)).isError
        assert hook("Stop", last_assistant_message="GOL_START", stop_hook_active=True)["reason"].startswith("continue")
        assert hook("Stop", last_assistant_message="GOL_CANCEL") == {}
        assert (await check(True)).isError
        for cancel in ("Interrupt", "UserPromptSubmit"):
            goal = start()
            hook(cancel, "Gol stop")
            assert hook("Stop") == {}
            assert (await check(True)).isError
        start()
        for _ in range(MAX_CONTINUES):
            assert hook("Stop")["decision"] == "block"
        assert "systemMessage" in hook("Stop")
        assert hook("Stop") == {}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as state:
        asyncio.run(exercise(state))
    print("Gol MCP and hook cycle passed")
