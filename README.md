<div align="center">
  <h1>agent-quota</h1>
  <p><b>How much of every AI coding plan you have used, in the footer of the CLI you are in.</b></p>
  <p><a href="https://www.fadezed.com/agent-quota/">Homepage</a> · <a href="#install">Install</a> · <a href="#what-it-reads">Supported plans</a> · <a href="README.zh-CN.md">中文</a></p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/hero-dark.png">
    <img src="assets/hero-light.png" width="760" alt="The footer in Claude Code: the context and folder of this session, then one row each for Claude, Codex and Antigravity, with model, output speed, how much is used and when it comes back">
  </picture>
  <br><br>
</div>

The first row is the session you are in: how full its context is, folder, branch, changed lines. Under it every agent has a row of its own, the one you are using first, with the same things in the same columns: model and effort, output speed while it works, how much is used and when it comes back. What is on your machine shows up by itself: a signed-in CLI, a key in the environment. What you do not have is not shown.

No dependencies, no account of ours, and it installs no background service; in Codex, Codex itself keeps it running. Python 3.9 or later, macOS or Linux.

## Install

With [uv](https://docs.astral.sh/uv/) (or `pipx install` in the place of `uv tool install`):

```
uv tool install git+https://github.com/Fadezed/agent-quota
agent-quota setup
```

With nothing but git and Python. The footer runs from this folder, so leave it where it is:

```
git clone https://github.com/Fadezed/agent-quota && cd agent-quota
bin/agent-quota setup
```

`setup` finds your CLIs, shows which file it wants to change, and asks for each one. Every file is copied before it is touched. `agent-quota uninstall` puts your old footer back. From a checkout every command here starts with `bin/`. `agent-quota demo` draws the footer with made-up numbers and changes nothing.

To update: `uv tool upgrade agent-quota`, or `git pull` in the folder. Then run `setup` once more; it changes only what is new.

Nothing changed in Claude Code? If you start it with `--settings some.json` (often hidden in an alias), the `statusLine` in that file wins. Put the same command there.

## Where it shows

| CLI | How | Tried in the real CLI |
|---|---|---|
| Claude Code | `statusLine` | yes |
| Codex | custom status line (MCP), 0.178 or later. Three rows at most | yes |
| Antigravity CLI | `statusLine` | yes |
| Grok Build (was Cursor CLI) | `[ui.status_line]`; an older `cursor-agent` through `statusLine` | not yet |
| Copilot CLI, Qoder CLI | `statusLine` | not yet |
| Qwen Code | `ui.statusLine`, two rows at most | not yet |
| Kimi Code | `[status_line] command`, one row: session and its own limits | not yet |

Codex may draw every window from one background process. With several windows open the footer is drawn for the narrowest one. After updating agent-quota, quit Codex and stop that process (`codex app-server`) to load the new version.

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/more-dark.png">
    <img src="assets/more-light.png" width="900" alt="The same footer in Codex, and in Antigravity with seven plans at once">
  </picture>
</div>

## What it reads

| Plan | Where the number comes from | You need | Tried on a real account |
|---|---|---|---|
| Claude | the CLI's own footer data and `claude -p /usage` | Claude Code signed in | yes |
| Codex | `codex app-server`, the numbers behind `/status` | Codex signed in | yes |
| Antigravity | `agy usage --json` | agy signed in | yes |
| Copilot | `copilot_internal/user` through `gh`; GitHub does not document it | `gh` signed in | yes (Free plan) |
| GLM | quota endpoint of bigmodel.cn / z.ai; not documented | API key | no, sample data |
| Kimi Code | usage endpoint Kimi's own CLI calls; not documented | API key | no, sample data |
| Kimi platform (`moonshot`) | official balance API | API key | no, sample data |
| DeepSeek | official balance API | API key | no, sample data |
| MiniMax | official token plan API | subscription key | no, sample data |
| MiMo | official token plan API | token plan key | no, sample data |
| OpenRouter | official key API | API key | no, sample data |
| Doubao (Volcengine Coding Plan, Agent Plan) | `arkcli usage plan`, Volcengine's own CLI | `arkcli auth login` | no, sample data |
| Qwen (Alibaba Token Plan) | `bl`, Alibaba Model Studio's own CLI | `bl auth login --oauth` | no, sample data |
| Qwen (Alibaba Coding Plan) | quota endpoint of the console; not documented, and some mainland accounts are refused | Coding Plan key (`sk-sp-…`) | no, sample data |
| Grok Build | `grok usage --json`; needs 2.0 or later | grok signed in | no, sample data |
| Cursor | the usage endpoint behind cursor.com's dashboard; not documented | login cookie | no, sample data |
| Qoder (`qoder`, `qoder-cn`) | the endpoint behind Qoder's usage page; not documented | login cookie | no, sample data |
| Anything [CodexBar](https://github.com/steipete/CodexBar) or [OpenUsage](https://github.com/robinebers/openusage) reads | their CLI, if you happen to have it | nothing more | no, sample data |

"Sample data" means the reader was written from the vendor's docs or from another open-source tool and tested against recorded answers, not against a live account. If yours is wrong, [open an issue](CONTRIBUTING.md): that is how it gets fixed.

`agent-quota add glm` asks for a key without showing it, tries it once, and saves it. A key already in the environment is found by itself.

Cursor and Qoder have no key for this, so `agent-quota add cursor` takes the cookie of your login instead and tells you where to copy it. It is never read from your browser. A cookie is as good as being signed in, and it ends when that login does. Their terms do not allow taking data out with a script, and Alibaba allows its Coding Plan key inside coding tools only. Whether a look at your own usage counts is for them to say, so the risk is yours; leave these three out if you would rather not.

`agent-quota refresh` reads everything now and tells you what failed, and what it cannot use in your settings.

## What it does with your logins

- It never opens a CLI's credential files. It asks the CLI.
- A key or cookie you add is kept in `~/.config/agent-quota/keys.json`, readable only by you, and sent only to its own vendor. A vendor with a Chinese and an international site may be asked at both. Redirects are refused.
- The cache (`~/.cache/agent-quota`) holds percentages, reset times, balances, model names, and the labels and folders of your Claude accounts. No email, no key.
- Until a CLI has drawn the footer once, the model name comes from its settings file. The model and effort are the only things kept from it.
- For the output speed it reads times, token counts and model names from the session logs on your disk. Nothing you wrote or were answered is kept or sent.
- Asking does not use up your quota: none of these calls runs a model.

## Reading it

Green below 80%, amber from 80%, red from 95%. A reading older than half an hour turns grey and says when it was taken (`@11:25`, or the day: `@12-30`). After seven days it is left out until it can be read again. `↻` means the window has come back and the new number is not in yet; it does not pretend to be 0%. `reset ×2 01-07` under Codex: you have two reset cards, and the first expires on that day (amber in its last three days). They are only counted, never used. No cards, no row.

Model and effort in another agent's row are what you last used it with, not its default. With several sessions open it is the one that moved last.

### Output speed

`37 tok/s` is how fast the latest finished reply came out. For the other agents it shows only while they work, so you can start Codex or Antigravity from Claude Code and watch both; about three minutes after they stop it goes away.

It is worked out from the session logs these CLIs already keep on your disk. Only times, token counts, model names and efforts are read; nothing is asked of a model or of the network, so **it costs no tokens**. The CLIs write a reply's token count when the reply is done, so the number moves from reply to reply, not every second.

| CLI | Speed |
|---|---|
| Claude Code, Codex | yes |
| Antigravity CLI | yes, a little rougher: its log has whole seconds only |
| Copilot CLI, Qwen Code, Kimi Code | yes, written from their public source and tested with sample data only |
| Cursor CLI, Qoder CLI | no: their logs do not say |

### When there is little room

The columns follow what your accounts have. A Claude account without a 5-hour window has its per-model week (`Fable`) in that place; one that has it shows them all. When a CLI allows too few rows (Codex has three), the context and folder move to the end of the row of the agent you are using. On a wide screen the rows stay short instead of stretching. In a narrow window these go first: branch and folder, long bars, reset times, the bars of the context and of a plan's third window, that window itself (it stays from 80%) and reset cards, speeds, model names, the other bars. With still more agents than rows, tables stand next to each other; in a very narrow window whole plans are left out last, as `+2`.

A free Copilot plan nobody has used is not shown: every GitHub login has one. It appears from 1% on; a paid one always does.

## Settings

`~/.config/agent-quota/config.json`, all optional:

```json
{
  "order": ["claude", "codex"],
  "hide": ["copilot"],
  "rows": 5,
  "theme": "auto",
  "logos": "auto",
  "bar": "auto",
  "models": true,
  "session": ["model", "context", "speed", "place", "changes"],
  "claude_accounts": { "home": "~/.claude", "work": "~/.claude-work" },
  "commands": { "mine": { "command": "my-script", "every": 300 } }
}
```

- `theme`: `auto`, `dark`, `light`, `mid` for colours that hold on both, or `system` to follow macOS. One per terminal also works: `{"ghostty": "dark", "default": "auto"}` (the names are what `$TERM_PROGRAM` says).
- `bar`: `band` is thicker and needs a terminal that draws block symbols itself (Ghostty, WezTerm, Kaku, kitty, iTerm2); `line` works everywhere; `block` fills the whole row.
- `session`: what the first row may show. Without `speed`, no agent shows a speed.
- `models`: `false` leaves out the models of the other plans.
- `commands`: any script that prints `{"windows": [{"label": "5h", "used": 34, "reset": 1798265498}]}` or `{"balance": {"amount": 12.4, "currency": "USD"}}`.

## Tests

```
python3 -m unittest discover tests
```

## Thanks

[CodexBar](https://github.com/steipete/CodexBar) (MIT), [OpenUsage](https://github.com/robinebers/openusage) and cc-switch, whose sources and docs show how these quotas can be read. Doubao, Qwen, Cursor and Qoder were written after reading CodexBar.

Logos are from [gilbarbara/logos](https://github.com/gilbarbara/logos) (CC0) and [lobehub/lobe-icons](https://github.com/lobehub/lobe-icons) (MIT, © 2023 LobeHub); the Antigravity one is traced from Google's icon. All logos belong to their owners; this project is not affiliated with any of them.

MIT
