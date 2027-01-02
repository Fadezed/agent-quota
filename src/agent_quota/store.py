"""Where things live, the config file and the cached readings.

A reading is what one source says about one plan:

    {"windows": [{"id": "5h", "label": "5h", "used": 34, "reset": 1798265498}],
     "balance": {"amount": 12.4, "currency": "USD"},   # only for pay-as-you-go accounts
     "cards": {"count": 2, "ends": [1799000000]},      # reset cards and when they expire, Codex only
     "at": 1798256607}

Percentages are how much is used. Accounts, emails and keys are never written here.
"""
import contextlib
import fcntl
import functools
import json
import os
import re
import shutil
import sys
import threading
import time

CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "agent-quota", "config.json")
CACHE = os.environ.get("AGENT_QUOTA_CACHE") or os.path.join(
    os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "agent-quota")


def me():
    """What to type to run this: the name when it is installed, else the path it was started with."""
    return "agent-quota" if shutil.which("agent-quota") else sys.argv[0]


def wrong(why):
    """→ the exit status of a command that makes no sense; the reason goes where errors go."""
    print(why, file=sys.stderr)
    return 2


def kept(seconds):
    """Decorator: the same answer for a while. Codex has one process draw all day, a second after the last time; the other
    CLIs start a new one for every draw and never notice."""
    def wrap(call):
        answers = {}

        @functools.wraps(call)
        def ask(*args):
            at, answer = answers.get(args, (None, None))
            if at is None or time.monotonic() - at > seconds:
                answer = call(*args)
                answers[args] = time.monotonic(), answer
            return answer
        ask.forget = answers.clear
        return ask
    return wrap


DEFAULTS = {
    "order": [],            # plans to show first, e.g. ["claude", "codex"]; the CLI you are in always leads
    "hide": [],             # plans to leave out
    "logos": "auto",        # auto: only in terminals known to pick up the installed font; or true / false
    "bar": "auto",          # auto / band / line / block
    "theme": "auto",        # auto / dark / light / mid / system; or one per terminal: {"ghostty": "dark", "default": "auto"}
    "rows": 5,              # the most lines to use
    "session": ["model", "context", "speed", "place", "changes"],
    "models": True,         # the model and effort each plan was last used with, under its limits
    "claude_accounts": {},  # {"work": "~/.claude-work"}; the name is shown before the model
    "sources": {},          # {"codexbar": false} switches a source off
    "commands": {},         # {"mine": {"command": "my-script", "name": "Mine", "logo": "kimi"}}
}


def config():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    # a value of the wrong kind is ignored: a typo must not take the footer away
    out = {k: data[k] if k in data and (isinstance(data[k], type(d)) or k == "logos" or k == "theme" and isinstance(data[k], dict)) else d for k, d in DEFAULTS.items()}
    out["claude_accounts"] = {k: v for k, v in out["claude_accounts"].items() if isinstance(v, str)}
    out["commands"] = {k: {**v, "every": int(v["every"])} if isinstance(v.get("every"), str) and re.fullmatch(r"[0-9]{1,9}", v["every"]) else v for k, v in out["commands"].items() if isinstance(v, dict)}  # "60" is as good as 60
    out["commands"] = {k: v for k, v in out["commands"].items() if isinstance(v.get("command"), str) and isinstance(v.get("every", 300), (int, float))}
    return out


CHOICES = {"bar": ("auto", "band", "line", "block"), "theme": ("auto", "dark", "light", "mid", "system")}


def complaints():
    """What the footer ignores in the config file, for someone who asks."""
    try:
        with open(CONFIG, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        return [f"none of it is used: {e}"]
    if not isinstance(data, dict):
        return ["none of it is used: it should be a {...}"]
    used, out = config(), []
    for name, value in data.items():
        if name not in DEFAULTS:
            out.append(f'"{name}": no such setting')
        elif name in CHOICES and isinstance(value, str) and value not in CHOICES[name]:
            out.append(f'"{name}" is one of {", ".join(CHOICES[name])}')
        elif name in ("claude_accounts", "commands") and isinstance(value, dict):
            out += [f'"{name}": "{k}" cannot be used as it is' for k in value if k not in used[name]]
        elif used[name] != value:
            out.append(f'"{name}" should look like {json.dumps(DEFAULTS[name])}')
    return out


def write(path, data, mode=0o600):
    """Replace a file in one step, so a reader never sees half of it."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = f"{path}.{os.getpid()}-{threading.get_ident()}.new"
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(new, path)


def safe(name):
    return re.sub(r"[^A-Za-z0-9._@-]", "_", name)[:80]


def save(plan, reading):
    """Keep a reading. Each plan has its own file, so sources never overwrite each other."""
    write(os.path.join(CACHE, "plans", safe(plan) + ".json"), {**reading, "at": reading.get("at") or int(time.time())})


@contextlib.contextmanager
def alone():
    """For reading a plan, changing it and saving it, while other windows do the same."""
    os.makedirs(CACHE, exist_ok=True)
    with open(os.path.join(CACHE, "saving"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def sound(r):
    """Is this a reading that can be drawn?"""
    def number(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool)
    return (isinstance(r, dict) and number(r.get("at")) and isinstance(r.get("windows") or [], list)
            and all(isinstance(w, dict) and isinstance(w.get("label"), str) and number(w.get("used")) and (w.get("reset") is None or number(w["reset"]))
                    and number(w.get("at", 0)) for w in r.get("windows") or [])
            and (not r.get("balance") or isinstance(r["balance"], dict) and number(r["balance"].get("amount")) and isinstance(r["balance"].get("currency"), str))
            and (not r.get("cards") or isinstance(r["cards"], dict) and number(r["cards"].get("count")) and isinstance(r["cards"].get("ends"), list)
                 and all(map(number, r["cards"]["ends"]))))


def readings():
    out, folder = {}, os.path.join(CACHE, "plans")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for name in names:
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                data = json.load(f)
            if sound(data):
                out[name[:-5]] = data
        except (OSError, ValueError):
            pass
    return out


def models():
    """{plan: (model, effort)} as each CLI was last seen using it."""
    try:
        with open(os.path.join(CACHE, "models.json"), encoding="utf-8") as f:
            data = json.load(f)
        return {p: (m[0], m[1]) for p, m in data.items() if isinstance(m, list) and len(m) == 2 and all(isinstance(x, str) for x in m)}
    except (OSError, ValueError, AttributeError):
        return {}


ACTIVE = os.path.join(CACHE, "claude-account.json")


def claude_accounts(config):
    """{label: folder}: the ones in the config, or else the one Claude Code last ran with ("" is the default account)."""
    if config["claude_accounts"]:
        return config["claude_accounts"]
    try:
        with open(ACTIVE, encoding="utf-8") as f:
            data = json.load(f)
        return {str(data["label"]): str(data["folder"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"": "~/.claude"}


def claude_plan(label):
    return "claude@" + safe(label) if label else "claude"


def age(name):
    """Seconds since a marker file was touched; a year when it never was."""
    try:
        passed = time.time() - os.path.getmtime(os.path.join(CACHE, name))
        return passed if passed >= 0 else 31536000  # the clock went back: ask again rather than wait for it to catch up
    except OSError:
        return 31536000


def sweep(folder, older):
    """Drop files nobody has written for a while."""
    folder = os.path.join(CACHE, folder)
    for name in os.listdir(folder) if os.path.isdir(folder) else []:
        try:
            if time.time() - os.path.getmtime(os.path.join(folder, name)) > older:
                os.remove(os.path.join(folder, name))
        except OSError:
            pass
