"""What each CLI tells its footer, turned into one shape.

    {"plan", "model", "effort", "account", "context", "dir", "project", "branch", "added", "removed", "speed"}

plus the limits it already knows, which are fresher than anything we could ask for.
"""
import contextlib
import hashlib
import json
import os
import re
import time

from . import sources, speeds, store

NAMES = ("claude", "codex", "agy", "grok", "cursor", "copilot", "qoder", "qwen", "kimi")
GONE = 7 * 86400  # a plan nobody could read for this long is not in use here any more
ROWS = {"kimi": 1, "qwen": 2, "codex": 3, "grok": 5}  # how many lines the CLI shows at most


def dig(d, *names):
    for name in names:
        d = d.get(name) if isinstance(d, dict) else None
    return d


def branch(folder):
    """The branch from .git/HEAD: no git process, no lock."""
    while folder and folder != os.path.dirname(folder):
        git = os.path.join(folder, ".git")
        try:
            if os.path.isfile(git):  # a worktree
                with open(git, encoding="utf-8") as f:
                    git = os.path.join(folder, f.read().split("gitdir:")[1].strip())
            with open(os.path.join(git, "HEAD"), encoding="utf-8") as f:
                head = f.read().strip()
            return head[16:] if head.startswith("ref: refs/heads/") else head[:7]
        except (OSError, IndexError):
            folder = os.path.dirname(folder)
    return ""


def account(config):
    """→ (label, folder) of the Claude account this process runs with; "" for the default one."""
    folder = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")
    for label, other in {**config["claude_accounts"], "": "~/.claude"}.items():
        if os.path.realpath(os.path.expanduser(other)) == os.path.realpath(folder):
            return label, folder
    return os.path.basename(folder.rstrip("/")), folder


EFFORT = re.compile(r"\s*\((none|minimal|low|medium|high|xhigh|max)\)$", re.I)


def split(model, effort=""):
    """→ (model, effort): "Gemini 4 Neon (High)" says both, and some CLIs send the effort once more next to it."""
    found = EFFORT.search(model)
    if found and (not effort or found[1].lower() == effort.lower()):
        return model[:found.start()], effort or found[1].lower()
    return model, effort


def text(*values):
    """The first of them that is words, on one line: names of folders and branches may hold anything, escape codes too."""
    return next((re.sub(r"[\x00-\x1f\x7f-\x9f]", "", v) for v in values if v and isinstance(v, str)), "")


def number(*values):
    return next((v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)), None)


def plain(host, d):
    """The fields nearly every CLI copied from Claude Code. One that is not what we know costs that field, not the footer."""
    model = d.get("model")
    folder = text(dig(d, "workspace", "current_dir"), d.get("cwd"))
    effort = text(dig(d, "effort", "level"), dig(d, "model", "effort"), dig(d, "model", "reasoning_level"), dig(d, "model", "param_summary"))
    name, effort = split(text(dig(model, "display_name"), dig(model, "id"), model), effort)
    used = number(dig(d, "context_window", "used_percentage"))
    if used is None:
        now, limit = dig(d, "context_window", "current_usage"), number(dig(d, "context_window", "displayed_context_limit"))
        now = sum(v for v in now.values() if isinstance(v, (int, float))) if isinstance(now, dict) else number(now)
        used = now / limit * 100 if now is not None and limit else None
    return {"plan": host, "model": name, "effort": effort, "context": used, "dir": folder, "project": text(dig(d, "workspace", "project_dir")),
            "branch": text(dig(d, "vcs", "branch"), dig(d, "git", "branch"), dig(d, "workspace", "branch")) or text(branch(folder)),
            "added": number(dig(d, "cost", "total_lines_added"), dig(d, "metrics", "files", "total_lines_added")),
            "removed": number(dig(d, "cost", "total_lines_removed"), dig(d, "metrics", "files", "total_lines_removed"))}


def limits(host, d):
    """Limits inside the payload, if this CLI sends them."""
    if host == "claude":
        rows = d.get("rate_limits") or {}
        return [sources.window(label, rows[n]["used_percentage"], rows[n].get("resets_at"))
                for n, label in (("five_hour", "5h"), ("seven_day", "7d")) if dig(rows, n, "used_percentage") is not None]
    if host == "agy" and d.get("quota"):
        try:
            return sources.agy_windows(d["quota"])
        except ValueError:
            return []
    if host == "codex":
        rows = dig(d, "account", "rate_limits") or []
        main = next((r for r in rows if r.get("limit_id") == "codex"), rows[0] if rows else None)
        return sources.codex_windows(main) if main else []
    return []


def read(host, d, config):
    """→ session; saves the limits that came with it for the other CLIs to show."""
    if host == "codex":
        t = d.get("thread")
        d = {**d, "model": dig(t, "model"), "cwd": dig(t, "workspace", "cwd"), "context_window": dig(t, "usage", "context")}
    s = plain(host, d)
    plan = host
    log = text(d.get("transcript_path")) if host != "codex" else speeds.thread(text(dig(d, "thread", "id")))
    s["speed"] = speeds.of(host, log).get("speed") if log and "speed" in config["session"] else None
    if host == "claude":
        label, folder = account(config)
        s["account"] = label if label in config["claude_accounts"] else ""
        plan = store.claude_plan(label)
        store.write(store.ACTIVE, {"label": label, "folder": folder})
    try:
        windows = limits(host, d)
    except (TypeError, ValueError, KeyError, AttributeError):  # a changed format costs these numbers, not the footer
        windows = []
    session = dig(d, "session_id") or dig(d, "conversation_id") or dig(d, "thread", "id") or d.get("transcript_path") or s["dir"]
    if windows:
        live(plan, windows, session)
    remember(plan, s, session, [d.get("context_window"), dig(d, "cost", "total_api_duration_ms")])
    return s


def seen_file(plan, session):
    """One file per session. The id may sit anywhere in what we were given, a path for instance."""
    return os.path.join(store.CACHE, "seen", store.safe(plan + "-" + hashlib.sha256(str(session).encode()).hexdigest()[:24]) + ".json")


def remember(plan, s, session, progress):
    """Keep the model for the other CLIs to show. A session that only sits there redraws too, so it counts when it has moved."""
    window, took = progress
    if not s["model"] or isinstance(window, dict) and not (s["context"] or took or window.get("current_usage") or window.get("total_input_tokens")):
        return  # opened, and nothing said yet
    seen = seen_file("model-" + plan, session)
    now = hashlib.sha256(json.dumps([s["model"], s["effort"], progress], sort_keys=True, default=str).encode()).hexdigest()
    try:
        with open(seen, encoding="utf-8") as f:
            if json.load(f) == now:
                os.utime(seen)  # still open: do not sweep it away and take it for a new one
                return
    except (OSError, ValueError):
        pass
    with store.alone():
        store.write(seen, now)
        note(plan, s["model"], s["effort"], locked=True)


def note(plan, model, effort, locked=False):
    with contextlib.nullcontext() if locked else store.alone():
        known = store.models()
        if known.get(plan) != (model, effort):
            store.write(os.path.join(store.CACHE, "models.json"), {**known, plan: [model, effort]})


def configured(plan, folder):
    """→ (model, effort) from the settings of a CLI that has not drawn a footer yet. Only these two are read."""
    try:
        if plan == "codex":
            with open(os.path.join(os.path.expanduser(os.environ.get("CODEX_HOME") or "~/.codex"), "config.toml"), encoding="utf-8") as f:
                top = re.split(r"^\s*\[", f.read(), maxsplit=1, flags=re.M)[0]
            said = dict(re.findall(r"""^\s*(model|model_reasoning_effort)\s*=\s*["']([^"'\n]+)["']""", top, re.M))
            return said.get("model", ""), said.get("model_reasoning_effort", "")
        path = {"claude": os.path.join(os.path.expanduser(folder), "settings.json"),
                "agy": os.path.expanduser("~/.gemini/antigravity-cli/settings.json")}.get(plan)
        if path:
            with open(path, encoding="utf-8") as f:
                said = json.load(f)
            return split(str(said.get("model") or ""), str(said.get("effortLevel") or ""))
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return "", ""


def spoken(model):
    """An id the way its vendor writes the name: gpt-6.2-sol → GPT-6.2-Sol, claude-opus-5-6 → Opus 5.6, opus[1m] → Opus."""
    model = re.sub(r"\s*(\([^)]*\)|\[[^]]*\])$", "", model)
    claude = re.fullmatch(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?", model)
    if claude:
        return claude[1].capitalize() + " " + ".".join(filter(None, claude.groups()[1:]))
    if re.fullmatch(r"gemini-[a-z0-9.-]+", model):  # its vendor writes spaces
        return " ".join(part.capitalize() for part in model.split("-"))
    if model == model.lower() and " " not in model:
        model = "-".join("GPT" if part == "gpt" else part[:1].upper() + part[1:] for part in model.split("-"))
    return "" if model == "Default" else model


def live(plan, windows, session):
    with store.alone():
        merge(plan, windows, session)


def merge(plan, windows, session):
    """An idle session keeps sending the numbers of its last reply. They are as old as the first time we saw them."""
    before, now = store.readings().get(plan) or {}, int(time.time())
    seen = seen_file(plan, session)
    try:
        with open(seen, encoding="utf-8") as f:
            last = json.load(f)
    except (OSError, ValueError):
        last = {}
    if last.get("windows") == windows:
        now = last["at"]
        os.utime(seen)
        if now <= before.get("at", 0):
            return
    else:
        store.write(seen, {"windows": windows, "at": now})
    new = {w["label"] for w in windows}
    # what the CLI does not send (Claude's per-model week) stays, with the time it was read
    rest = [{**w, "at": w.get("at", before["at"])} for w in before.get("windows") or [] if w["label"] not in new]
    if now - before.get("at", 0) >= 15 or [w for w in before.get("windows") or [] if w["label"] in new] != windows:
        store.save(plan, {**({"cards": before["cards"]} if before.get("cards") else {}), "windows": windows + rest, "at": now})


def plans(config, host):
    """Every reading worth a place, in the order of the config, with one Claude account."""
    all_, now = store.readings(), time.time()
    if host == "claude":
        mine, folder = account(config)
    else:  # elsewhere: the account Claude Code last ran with
        mine, folder = next(iter(store.claude_accounts({"claude_accounts": {}}).items()))
        if mine not in config["claude_accounts"] and config["claude_accounts"]:
            mine, folder = next(iter(config["claude_accounts"].items()))
    all_ = {k: {**v, "windows": [w for w in v.get("windows") or [] if now - w.get("at", v["at"]) < GONE]}  # a single one can be older than the rest
            for k, v in all_.items() if k.split("@")[0] != "claude" or k == store.claude_plan(mine)}
    order = config["order"] or ["claude", "codex", "agy", "grok", "cursor", "copilot"]
    rank = lambda p: order.index(p.split("@")[0]) if p.split("@")[0] in order else len(order)
    keep = [(p, r) for p, r in all_.items() if p.split("@")[0] not in config["hide"] and (r.get("windows") or r.get("balance")) and now - r["at"] < GONE
            # every GitHub login has the free plan, used or not; a paid one counts by the month
            and not (p == "copilot" and host != p and not any(w["used"] or w["label"] == "mo" for w in r.get("windows") or []))]
    known = store.models() if config["models"] else {}
    for i, (p, r) in enumerate(keep):
        name = p.split("@")[0]
        if name == host:  # its own model and speed are the session's
            continue
        busy = speeds.running(name, folder) if config["models"] or "speed" in config["session"] else {}
        if config["models"]:
            model, effort = known.get(p) or configured(name, folder)
            if busy.get("model"):  # it is working right now, maybe without a footer
                same = spoken(busy["model"]) == spoken(model)
                model, effort = busy["model"], busy["effort"] or (effort if same else "")
                if known.get(p) != (model, effort) and not (same and known.get(p, ("", ""))[1] == effort):
                    note(p, model, effort)
            r = {**r, "model": spoken(model), "effort": effort}
        keep[i] = p, {**r, "speed": busy.get("speed") if "speed" in config["session"] else None}
    return sorted(keep, key=lambda x: (rank(x[0]), x[0]))
