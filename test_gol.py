import asyncio
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import configure
import gol
import server


class GolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name)
        self.previous = os.environ.get("GOL_STATE_DIR")
        os.environ["GOL_STATE_DIR"] = str(self.state)
        gol.configure_logging()

    def tearDown(self):
        if self.previous is None:
            os.environ.pop("GOL_STATE_DIR", None)
        else:
            os.environ["GOL_STATE_DIR"] = self.previous
        self.temp.cleanup()

    def event(self, name, session="session", **fields):
        return gol.hook({"hook_event_name": name, "session_id": session, **fields})

    def start(self, session="session"):
        result = self.event("UserPromptSubmit", session, prompt="Gol do task")
        context = result["hookSpecificOutput"]["additionalContext"]
        return context.split("goal_id=")[1].split()[0]

    def test_database_creates_private_state_directory(self):
        with patch.dict(os.environ, {"GOL_STATE_DIR": str(self.state / "nested")}):
            with gol.database():
                pass
        self.assertTrue((self.state / "nested/goals.sqlite3").exists())
        self.assertEqual((self.state / "nested").stat().st_mode & 0o777, 0o700)

    def test_assess_validates_boolean_and_goal(self):
        goal = self.start()
        self.assertEqual(gol.assess(goal, False), "Goal open. Continue working.")
        self.assertEqual(gol.assess(goal, True), "Goal complete.")
        with self.assertRaisesRegex(ValueError, "completed must be a boolean"):
            gol.assess(goal, 1)
        with self.assertRaisesRegex(ValueError, "Unknown or expired"):
            gol.assess("missing", True)

    def test_cancel_paths(self):
        goal = self.start()
        self.assertEqual(self.event("Interrupt"), {})
        with self.assertRaises(ValueError):
            gol.assess(goal, True)
        goal = self.start()
        self.assertEqual(self.event("UserPromptSubmit", prompt="Gol stop"), {})
        with self.assertRaises(ValueError):
            gol.assess(goal, True)
        self.start()
        self.assertEqual(self.event("Stop", last_assistant_message="GOL_CANCEL"), {})

    def test_stop_without_goal_and_unknown_event(self):
        self.assertEqual(self.event("Stop"), {})
        self.assertEqual(self.event("Other"), {})
        with self.assertRaises(KeyError):
            gol.hook({})
        self.start()
        self.assertEqual(self.event("Other"), {})

    def test_prompt_starts_and_replaces_goal(self):
        first = self.start()
        second = self.start()
        self.assertNotEqual(first, second)
        with self.assertRaises(ValueError):
            gol.assess(first, True)
        self.assertEqual(self.event("UserPromptSubmit", prompt="ordinary"),
                         {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                          "additionalContext": gol.guidance(second)}})

    def test_stop_continues_until_true_and_limit(self):
        goal = self.start()
        self.assertEqual(self.event("Stop", "other"), {})
        for attempt in range(1, gol.MAX_CONTINUES + 1):
            result = self.event("Stop")
            self.assertEqual(result["decision"], "block")
            self.assertIn("continue.", result["reason"])
        result = self.event("Stop")
        self.assertIn("systemMessage", result)
        with self.assertRaises(ValueError):
            gol.assess(goal, False)
        goal = self.start()
        gol.assess(goal, True)
        self.assertEqual(self.event("Stop"), {})

    def test_fallback_start_and_guard(self):
        result = self.event("Stop", last_assistant_message="GOL_START")
        self.assertEqual(result["decision"], "block")
        goal = result["reason"].split("goal_id=")[1].split()[0]
        self.assertEqual(self.event("Stop", last_assistant_message="GOL_START",
                                    stop_hook_active=True)["decision"], "block")
        self.assertEqual(gol.assess(goal, True), "Goal complete.")

    def test_logging_is_jsonl_and_excludes_prompt(self):
        gol.configure_logging()
        self.event("UserPromptSubmit", prompt="Gol private task text")
        records = (self.state / "events.jsonl").read_text().splitlines()
        data = [json.loads(record) for record in records]
        self.assertIn("+00:00", data[0]["timestamp"])
        self.assertTrue(any(item["event"] == "goal_started" for item in data))
        self.assertTrue(all("private task text" not in record for record in records))

    def test_progress_metadata_validation(self):
        self.assertIsNone(gol.progress_metadata("ordinary final answer"))
        self.assertEqual(gol.progress_metadata('GOL_PROGRESS {"kind":"test","files_changed":true,"test_exit_code":1}'),
                         {"kind": "test", "files_changed": True, "test_exit_code": 1})
        self.assertEqual(gol.progress_metadata('GOL_PROGRESS {bad}'), {"kind": "invalid"})
        self.assertEqual(gol.progress_metadata('GOL_PROGRESS {"kind":"secret","test_exit_code":false}'),
                         {"kind": "invalid", "files_changed": False, "test_exit_code": None})

    def test_summary_counts_goal_events_and_ignores_bad_lines(self):
        goal = self.start()
        self.event("Stop", last_assistant_message='GOL_PROGRESS {"kind":"test","files_changed":true,"test_exit_code":0}')
        gol.assess(goal, False)
        self.event("Stop")
        gol.assess(goal, True)
        self.event("Stop")
        with (self.state / "events.jsonl").open("a") as stream:
            stream.write("bad-json\\n")
        summary = gol.goal_summary(goal)
        self.assertEqual((summary["checks_false"], summary["checks_true"], summary["continuations"]), (1, 1, 2))
        self.assertEqual(summary["last_test_exit_code"], 0)
        self.assertIsNotNone(summary["started_at"])
        self.assertIsNotNone(summary["ended_at"])
        self.assertEqual(gol.goal_summary("missing")["checks_true"], 0)

    def test_summary_when_log_is_missing(self):
        with patch.dict(os.environ, {"GOL_STATE_DIR": str(self.state / "absent")}):
            self.assertEqual(gol.goal_summary("missing"), {
                "goal_id": "missing", "started_at": None, "ended_at": None,
                "checks_false": 0, "checks_true": 0, "continuations": 0,
                "cancellations": 0, "mcp_errors": 0, "last_test_exit_code": None})

    def test_summary_cli(self):
        with patch.object(gol, "configure_logging"), patch.object(sys, "argv", ["gol.py", "summary", "id"]), \
                patch("builtins.print") as output:
            gol.main()
        self.assertIn('"goal_id": "id"', output.call_args.args[0])
        with patch.object(gol, "configure_logging"), patch.object(sys, "argv", ["gol.py", "summary"]):
            with self.assertRaises(SystemExit):
                gol.main()

    def test_hook_cli_success_and_failure(self):
        environment = {**os.environ, "GOL_STATE_DIR": str(self.state)}
        payload = json.dumps({"hook_event_name": "Other", "session_id": "s"})
        result = subprocess.run([sys.executable, str(Path(gol.__file__))], input=payload,
                                text=True, capture_output=True, env=environment, check=True)
        self.assertEqual(json.loads(result.stdout), {})
        result = subprocess.run([sys.executable, str(Path(gol.__file__))], input="{}",
                                text=True, capture_output=True, env=environment)
        self.assertNotEqual(result.returncode, 0)
        events = (self.state / "events.jsonl").read_text()
        self.assertIn('"event":"hook_error"', events)

    def test_hook_main_success_and_error(self):
        with patch.object(gol, "configure_logging"), patch.object(gol.sys, "stdin") as stdin, \
                patch("builtins.print") as output:
            stdin.read.return_value = json.dumps({"hook_event_name": "Other", "session_id": "s"})
            gol.main()
        output.assert_called_once_with("{}")
        with patch.object(gol, "configure_logging"), patch.object(gol.sys, "stdin") as stdin:
            stdin.read.return_value = "{}"
            with self.assertRaises(KeyError):
                gol.main()

    def test_mcp_tool_logs_errors(self):
        goal = self.start()
        self.assertEqual(server.check(goal, False), "Goal open. Continue working.")
        with self.assertRaises(ValueError):
            server.check("unknown", True)

    def test_server_main_starts_logging_and_server(self):
        with patch.object(server, "configure_logging") as configure_logging, \
                patch.object(server.server, "run") as run:
            server.main()
        configure_logging.assert_called_once_with()
        run.assert_called_once_with()


class ConfigureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_blocks_install_remove_and_conflict(self):
        block = configure.manage_block("# old\n", "body", "BEGIN", "END", False)
        self.assertEqual(configure.manage_block(block, "body", "BEGIN", "END", False), block)
        self.assertEqual(configure.manage_block(block, "body", "BEGIN", "END", True), "# old\n")
        self.assertEqual(configure.manage_block("plain", "body", "BEGIN", "END", True), "plain")
        with self.assertRaises(ValueError):
            configure.manage_block("BEGIN\nother\nEND\n", "body", "BEGIN", "END", False)

    def test_hooks_merge_remove_and_keep_other_handlers(self):
        original = json.dumps({"hooks": {"Stop": [{"hooks": [{"command": "keep"}]}]}})
        installed = configure.hook_settings(original, "python gol.py", False)
        self.assertEqual(configure.hook_settings(installed, "python gol.py", False), installed)
        removed = json.loads(configure.hook_settings(installed, "python gol.py", True))
        self.assertEqual(removed["hooks"]["Stop"], [{"hooks": [{"command": "keep"}]}])
        self.assertEqual(configure.hook_settings("", "cmd", True), "")

    def test_atomic_write_and_idempotent_profile(self):
        path = self.state / "file"
        configure.atomic_write(path, "first")
        configure.atomic_write(path, "second")
        self.assertEqual(path.read_text(), "second")
        home = self.state / "profile"
        home.mkdir()
        configure.configure(home, False)
        first = [p.read_bytes() for p in (home / "config.toml", home / "hooks.json", home / "AGENTS.md")]
        configure.configure(home, False)
        self.assertEqual(first, [p.read_bytes() for p in (home / "config.toml", home / "hooks.json", home / "AGENTS.md")])
        configure.configure(home, True)
        self.assertNotIn("codex-gol", (home / "config.toml").read_text())

    def test_install_conflict_rejected(self):
        home = self.state / "profile"
        home.mkdir()
        (home / "config.toml").write_text('[mcp_servers.gol]\ncommand="x"\n')
        with self.assertRaisesRegex(ValueError, "server is registered"):
            configure.configure(home, False)

    def test_cli_install_uninstall_and_invalid_action(self):
        with patch.dict(os.environ, {"CODEX_HOME": str(self.state / "profile")}):
            configure.main(["install"])
            self.assertTrue((self.state / "profile/config.toml").exists())
            configure.main(["uninstall"])
        with self.assertRaises(SystemExit):
            configure.main(["bad"])

    def test_configure_cli_entry_point(self):
        namespace = {"__name__": "__main__", "__file__": configure.__file__}
        with patch.object(sys, "argv", [configure.__file__, "uninstall"]), \
                patch.dict(os.environ, {"CODEX_HOME": str(self.state / "profile")}):
            exec(compile(Path(configure.__file__).read_text(), configure.__file__, "exec"), namespace)


class McpIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_discovery_and_check(self):
        with tempfile.TemporaryDirectory() as state:
            params = StdioServerParameters(command=sys.executable, args=[str(Path(server.__file__))],
                                           env={**os.environ, "GOL_STATE_DIR": state})
            async with stdio_client(params) as streams:
                async with ClientSession(*streams) as client:
                    await client.initialize()
                    self.assertEqual([tool.name for tool in (await client.list_tools()).tools], ["check"])


if __name__ == "__main__":
    unittest.main()
