# Gol for Codex

[English](#english) · [Русский](#русский)

## English

Start a message with `Gol ` to give a local Codex chat a goal. Before finishing, the assistant calls the MCP tool `gol.check` with its own assessment. If the answer is false, or it skips the check, a Stop hook asks Codex to continue in the same chat. A true answer releases the turn. This is a self-check: the model can still judge its work incorrectly.

### Install

Use macOS or Linux, Python 3.11+ with venv, and a local Codex installation that supports stdio MCP servers, UserPromptSubmit, Stop and Interrupt hooks. The configuration is user-wide and works across local projects. The integration was tested on macOS; Linux has not been verified.

Clone or download this repository to a directory you intend to keep. From that directory run:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python configure.py install
codex mcp get gol
```

In Codex Desktop open **Settings → Hooks**. In the CLI use **/hooks**. Review and allow the three user hooks that run this checkout’s `gol.py`. Start a new local chat to load the instructions and MCP server.

### Try it

Send this as an ordinary chat message:

> Gol Check the continuation loop. Call gol.check with completed=false and end this turn with FIRST. After the automatic continuation, call gol.check with completed=true and reply DONE.

You should see two checks for the same goal and a final DONE without sending a second message. On clients that skip UserPromptSubmit, the assistant first emits `GOL_START`; the Stop hook then supplies the goal ID automatically.

Use `Gol stop` as a separate message or interrupt the active turn to cancel. Gol stops after 100 automatic retries if completion remains unconfirmed. The built-in `/goal` command remains available.

### Files and permissions

The installer registers the server in `config.toml`, merges three handlers into `hooks.json`, and adds a marked instruction block to `AGENTS.md` in `$CODEX_HOME` (default `~/.codex`). The generated configuration uses the absolute paths of this checkout and its Python environment. Run uninstall before moving either. An existing independently configured server named gol must be reconciled before installation. If you use a user-level `AGENTS.override.md`, include the instructions from `instructions.md` there as well.

Only the local check tool is configured for automatic approval. The server runs over stdio. Active goal and session IDs, retry counts and completion flags are stored in `~/.local/state/gol/goals.sqlite3`; prompt text is not stored by Gol. To isolate state, set `GOL_STATE_DIR` to the same directory for hooks and MCP server. Structured JSONL events are written to `~/.local/state/gol/events.jsonl` with UTC ISO 8601 timestamps. They include goal start, checks, cancellation, continuation, completion, retry limit and errors. Event records include session and goal IDs, never task text.

Before ending a Gol turn, report safe progress metadata on a final line such as `GOL_PROGRESS {"kind":"test","files_changed":true,"test_exit_code":0}`. The hook records the attempt number, progress kind, file-change boolean and test exit code. Do not put task text, file contents or paths in this line. Read an aggregate summary with `.venv/bin/python gol.py summary GOAL_ID`.

### Test and uninstall

Run `.venv/bin/coverage run --branch -m unittest discover` and `.venv/bin/coverage report --fail-under=100 --include='gol.py,server.py,configure.py'`. The suite uses a real MCP stdio client and server with temporary state and enforces 100% statement and branch coverage for application modules.

To uninstall Gol, run the following command from the same checkout and environment.

```sh
.venv/bin/python configure.py uninstall
```

Start a new chat after uninstalling. Uninstall removes Gol configuration entries and leaves the local state database and event log available. You can then remove the checkout and its virtual environment.

## Русский

Начните сообщение с `Gol ` и опишите задачу. Например, «Gol Запусти тесты и исправь ошибки». Перед завершением работы модель сама оценивает результат и вызывает MCP-инструмент `gol.check`. Если модель передала `false` или пропустила проверку, хук `Stop` просит Codex продолжить работу в том же чате. При `true` ответ завершается. Модель может ошибиться в своей оценке.

### Установка

Понадобятся Python 3.11 или новее с модулем `venv` и локальная версия Codex с поддержкой MCP через stdio и хуков `UserPromptSubmit`, `Stop` и `Interrupt`. Установка действует во всех локальных проектах пользователя. Интеграцию проверили на macOS. Работа в Linux пока не проверена.

Клонируйте репозиторий или скачайте и распакуйте архив в постоянную папку. Откройте её в терминале и выполните команды установки.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python configure.py install
codex mcp get gol
```

В Codex Desktop откройте **Настройки → Hooks**, в Codex CLI введите **/hooks**. Проверьте и разрешите три пользовательских хука, которые запускают `gol.py` из этой папки. Откройте новый локальный чат, чтобы Codex загрузил инструкции и MCP-сервер.

### Первый запуск

Отправьте в чат одно сообщение.

> Gol Проверь цикл продолжения. Вызови gol.check с completed=false и заверши ответ словом FIRST. После автоматического продолжения вызови gol.check с completed=true и ответь DONE.

В чате должны появиться две проверки одной цели и итоговый ответ `DONE`. Второе сообщение отправлять не нужно. Если клиент пропускает `UserPromptSubmit`, модель сначала выводит `GOL_START`, а хук `Stop` регистрирует цель и передаёт её идентификатор.

Чтобы отменить цель, прервите текущий ход или отправьте отдельное сообщение `Gol stop`. После 100 автоматических продолжений без подтверждения Gol остановится. Встроенная команда Codex `/goal` остаётся доступной.

### Файлы и разрешения

Установщик изменяет три файла в `$CODEX_HOME` (по умолчанию `~/.codex`).

- В `config.toml` регистрирует MCP-сервер и включает автоматическое одобрение для `gol.check`.
- В `hooks.json` добавляет три обработчика событий.
- В `AGENTS.md` добавляет блок инструкций Gol. Если используете пользовательский `AGENTS.override.md`, добавьте в него содержимое [instructions.md](instructions.md).

В настройках сохраняются абсолютные пути к папке проекта и виртуальному окружению. Перед переносом любой из этих папок удалите интеграцию и установите её заново на новом месте. Если сервер с именем `gol` уже настроен вручную, сначала устраните конфликт имён.

Сервер работает через stdio. Gol хранит в `~/.local/state/gol/goals.sqlite3` идентификаторы активных целей и чатов, число продолжений и результат проверки. Текст запросов в базу не попадает. Структурированные события записываются в JSONL-файл `~/.local/state/gol/events.jsonl` с временными метками UTC в формате ISO 8601. Журнал фиксирует старт, проверки, отмену, продолжение, завершение, лимит повторов и ошибки. В события попадают идентификаторы чатов и целей, но не текст задач.

Перед завершением хода Gol модель добавляет последней строкой безопасные метаданные, например `GOL_PROGRESS {"kind":"test","files_changed":true,"test_exit_code":0}`. Хук записывает номер попытки, тип продвижения, признак изменения файлов и код завершения тестов. Не включайте в эту строку текст задачи, содержимое файлов или пути. Итоговую сводку можно получить командой `.venv/bin/python gol.py summary GOAL_ID`.

### Тестирование и удаление

Запустите `.venv/bin/coverage run --branch -m unittest discover`, затем `.venv/bin/coverage report --fail-under=100 --include='gol.py,server.py,configure.py'`. Набор использует настоящий MCP-клиент и сервер через stdio с временной базой и требует полного покрытия строк и ветвей модулей приложения.

Для удаления интеграции выполните команду из той же папки и в том же окружении, где запускали установку.

```sh
.venv/bin/python configure.py uninstall
```

Скрипт удалит настройки Gol и сохранит локальную базу и журнал событий. Откройте новый чат. Теперь папку репозитория и виртуальное окружение можно удалить.
