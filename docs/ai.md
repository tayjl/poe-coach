# AI chat (optional)

`src/poecoach/ai/` answers questions about the player's character. It explains the numbers and
answers the app has already worked out. It never works out a number or a verdict itself, and the
app is complete without it. There is no Qt in it: the page is `ui/ask.py` and the Settings group is
`ui/ai_settings.py`.

## Backends

| Name | Shown as | How | Key | Model |
|---|---|---|---|---|
| `opencode` | OpenCode | one process per question | its own sign-in | its own, or chosen |
| `claude` | Claude Code | one process per question | its own sign-in | its own, or chosen |
| `codex` | Codex | one process per question | its own sign-in | its own, or chosen |
| `anthropic` | Anthropic API | HTTPS, streamed | API key | `claude-sonnet-5-6`, can be changed |
| `openai` | OpenAI-compatible | HTTP(S), streamed | API key, none on this PC | must be chosen |

`openai` also serves OpenRouter, Ollama and LM Studio by changing its address
(`registry.OPENAI_STYLE_URLS`).

**Which one answers:** the pick in the window, then the setting `ai.adapter`, then the environment
(`ANTHROPIC_API_KEY`, then `OPENAI_API_KEY` or `OPENAI_BASE_URL`), then the first of `opencode`,
`claude`, `codex` on PATH, then none with an explanation. A backend the user chose is never swapped
for another one: if it can't be used, the reason is shown and nothing is sent.

Settings keys: `ai.adapter` (a name), `ai.models` (`{name: model}`), `ai.base_urls` (`{name: url}`).

## What is sent

One JSON brief (`poecoach-brief/1`) and the question. Every fact has an id for the answer to cite:
`character`, `stage.now`, `stage.next`, `next.N`, `gap.*`, `item.last`, `stats.*`, `gear.*`,
`item.recent.N`. What the app doesn't know is listed under `unknown`. A check without an answer
from the engine is sent as "no answer", never as the old rough guess.

- **Size:** at most about 4,000 tokens, estimated as UTF-8 bytes / 3 (no tokeniser; this errs on the
  high side). Facts are added in order of importance and one that doesn't fit is left out whole.
- **Name:** the character's name and the save's file name are left out by default.
- **Text from other people:** item names, guide text and log text only go into the data block, as
  one line of JSON with every `<` escaped, so none of it can close the block. The instructions are
  fixed text and tell the model not to follow anything in the data. This lowers the risk of a
  planted instruction; it can't rule it out, so treat every answer as untrusted plain text.
- Each question stands alone: earlier messages are saved but not sent.

## The Ask page

- One question at a time, on its own thread. The page takes over new text at most 15 times a second.
- An answer stays with its question and the character it was asked about. If the character or build
  changes before the question is sent, nothing is sent.
- The answer is shown as plain text only, and no link in it can be clicked. "Show facts" shows the
  brief of the latest question; it isn't saved.
- Each question is its own saved chat, because earlier messages are not sent. It is saved when it is
  sent; one that never got that far is not saved.
- Saved with a chat (migration 0013): the character's name (on this PC only), what answered, its
  model if one is set, and `problem`: why the answer is not a whole one (stopped, cut short, an
  error). A chat without a whole answer has a "!" in the list. The newest 50 are listed.
- Quitting stops a running answer and saves what had arrived as stopped.

The Settings group looks for agents and keys off the UI thread, each time it is shown. It only knows
that a key is saved, never the key. A typed key leaves its field as soon as Save is pressed.

## Keys

Stored in Windows Credential Manager through `keyring`, one per address, as `poe-coach:<address>`.

- A key goes only to the address it was saved for. No redirect is followed.
- https only, except for this PC (`localhost`, `127.0.0.1`, `::1`).
- `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and `OPENROUTER_API_KEY` are only sent to their own vendor's
  address, also when `OPENAI_BASE_URL` points elsewhere. Another address needs its own saved key.
- Claude subscription tokens (`sk-ant-oat…`) are refused.
- Keys, the brief, the question and the answer are never logged.
- An agent CLI gets the app's environment, as it would from a terminal, so it may use a key it finds
  there. The app never reads an agent's sign-in files.

## Agent processes

No shell. The brief and the question go to standard input. The working folder is new and empty, and
is deleted afterwards. The process and everything it starts live in a Windows job object, which ends
with the answer, a cancel, the timeout (180 s) or the app itself. They run below normal priority,
because the game is running. An agent that starts a tool anyway is stopped.

## Adding an agent

Put a `.toml` file in `%LOCALAPPDATA%\poe-coach\adapters\`. The app never creates or downloads one. A
file runs a program on your PC, so only use one you understand. A file with the name of a built-in
backend changes only what it mentions. A broken file is skipped, with the reason in Settings.

```toml
name = "my-agent"
display_name = "My agent"
kind = "agent_cli"             # or "http"
api_mode = "process_oneshot"   # or "anthropic_messages", "chat_completions"
command = ["my-agent", "--ask"]
model_args = ["--model", "{model}"]   # added when a model is chosen
output = "text"                # or "claude_stream", "codex_jsonl", "opencode_json"
timeout_s = 180

[env]
MY_AGENT_MODE = "plain"
```

`{system_file}` becomes the path of a file with the instructions; without it they go first on
standard input. `{prompt}` puts the question and facts in the command line instead of standard
input. It is refused for `.cmd` and `.bat` programs, because cmd.exe would read an item name as part
of the command. For `kind = "http"`, use `base_url`, `default_model` and `env_vars`. Never put an API
key in the file.

## What was checked, and what was not

Checked on 23 December 2026. **No question was sent to any real model.**

| Backend | Checked | Not run |
|---|---|---|
| Claude Code 2.1.356 | `--help`; the whole built-in command starts and accepts every option (with empty input, so it stopped before a request) | an answer; the event format is from the vendor's docs |
| Codex 0.160.0 | the same, through its npm `codex.cmd`; `codex features list` shows the listed tools as off | an answer; the event format is from the vendor's docs |
| OpenCode 2 | nothing: not installed here. Options and events are from its docs and the source of `opencode run` | everything |
| Anthropic API | request and stream against a fake, from the vendor's docs | a real request |
| OpenAI-compatible | the same, and streaming, cancel and redirects against a real local test server | OpenAI, OpenRouter, Ollama, LM Studio |

Open points to settle with a first real run:

- **Codex** has no documented switch for "no tools at all". The app turns off the shell, web search,
  images, apps, plugins, hooks, browser and computer tools, and adds the read-only sandbox. An older
  or newer Codex may not know one of these names and then stops with an error.
- **OpenCode** gets its "deny every tool" agent through `OPENCODE_CONFIG_CONTENT`. Its current source
  reads that variable; version 2.0.31 is reported to ignore it (issue #36990). What `--agent` does
  when the agent is missing was not confirmed. Version 1 lacks `--standalone` and `--archived`.
- **Codex** sends whole messages, so its answer appears at once and not word by word.

Sources: code.claude.com/docs (headless, CLI reference), platform.claude.com/docs (Messages,
streaming, errors), the Codex docs (non-interactive mode, config reference), the OpenAI API
reference (chat completions, streaming), openrouter.ai/docs (streaming), the Ollama and LM Studio
pages on OpenAI compatibility, and github.com/anomalyco/opencode (`packages/cli/src/run`,
`packages/core/src/config.ts`).
