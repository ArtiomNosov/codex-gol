# Gol for Codex

Start a message with `Gol ` to give a local Codex chat a goal. Before finishing, the assistant calls the MCP tool `gol.check` with its own assessment. If the answer is false, or it skips the check, a Stop hook asks Codex to continue in the same chat. A true answer releases the turn. This is a self-check: the model can still judge its work incorrectly.

## Install

Use macOS or Linux, Python 3.11+ with venv, and a local Codex installation that supports stdio MCP servers, UserPromptSubmit, Stop and Interrupt hooks. The configuration is user-wide and works across local projects. The integration was tested on macOS; Linux has not been verified.

Clone or download this repository to a directory you intend to keep. From that directory run:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python configure.py install
codex mcp get gol
```

In Codex Desktop open **Settings → Hooks**. In the CLI use **/hooks**. Review and allow the three user hooks that run this checkout’s `gol.py`. Start a new local chat to load the instructions and MCP server.

## Try it

Send this as an ordinary chat message:

> Gol Check the continuation loop. Call gol.check with completed=false and end this turn with FIRST. After the automatic continuation, call gol.check with completed=true and reply DONE.

You should see two checks for the same goal and a final DONE without sending a second message. On clients that skip UserPromptSubmit, the assistant first emits `GOL_START`; the Stop hook then supplies the goal ID automatically.

Use `Gol stop` as a separate message or interrupt the active turn to cancel. Gol stops after eight automatic retries if completion remains unconfirmed. The built-in `/goal` command remains available.

## Files and permissions

The installer registers the server in `config.toml`, merges three handlers into `hooks.json`, and adds a marked instruction block to `AGENTS.md` in `$CODEX_HOME` (default `~/.codex`). The generated configuration uses the absolute paths of this checkout and its Python environment. Run uninstall before moving either. An existing independently configured server named gol must be reconciled before installation. If you use a user-level `AGENTS.override.md`, include the instructions from `instructions.md` there as well.

Only the local check tool is configured for automatic approval. The server runs over stdio. Active goal and session IDs, retry counts and completion flags are stored in `~/.local/state/gol/goals.sqlite3`; prompt text is not stored by Gol. To isolate the database, set `GOL_STATE_DIR` to the same directory for both the hooks and MCP server.

## Test and uninstall

```sh
.venv/bin/python test_cycle.py
.venv/bin/python configure.py uninstall
```

The test runs a real MCP stdio client and server against temporary state. Uninstall from the same checkout and environment, then start a new chat. Uninstall removes the Gol configuration entries and leaves the local state database available. You can then remove the checkout and its virtual environment.
