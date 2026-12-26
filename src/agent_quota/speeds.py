"""How fast each plan is answering, from the logs its CLI keeps on this machine.

Nothing is asked and no model runs: only times, token counts and model names are read. It works for runs without a
footer too, such as `codex exec` started by another agent. One number is the last finished reply, its tokens over the
time from the request to its end, so it changes with every step and not while a reply is being written.
"""
import contextlib
import datetime
import glob
import json
import os
import re
import time

from . import store

FRESH = 180      # a log that has not moved for this long is not working any more
OLD = 900        # and a reply that ended this long ago is not how fast it is now, even if someone just wrote to it
SHARED = 8       # one terminal looks through the logs, the others take its answer for this long
ENOUGH = 100     # tokens; shorter replies are mostly waiting
TAIL = 400_000
WIDE = 12_000_000  # pictures sit in Codex's log as one line of several MB


def moment(value):
    """ISO time or milliseconds → seconds, with their fraction: a reply can be shorter than two of them."""
    if isinstance(value, (int, float)):
        return value / 1000
    try:
        return datetime.datetime.fromisoformat(re.sub(r"(\.\d{1,6})\d*", lambda m: m[1].ljust(7, "0"), value).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def tail(path, size):
    """The last whole lines of a file, as bytes: not the one the cut goes through, nor one still being written."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        cut = f.tell() > size
        f.seek(max(0, f.tell() - size))
        return f.read().split(b"\n")[1 if cut else 0:-1]


def entries(path, size=TAIL):
    for line in tail(path, size):
        with contextlib.suppress(ValueError):
            e = json.loads(line)
            if isinstance(e, dict):
                yield e


def newest(paths, now):
    """The logs that are being written, the last one first."""
    found = []
    for path in paths:
        try:
            at = os.stat(path).st_mtime
        except OSError:
            continue
        if -60 < now - at < FRESH:
            found.append((at, path))
    return [path for _, path in sorted(found, reverse=True)[:4]]


def reply(found, tokens, start, at, model, effort=""):
    """What is known after one more reply. A short one says nothing about speed, but it can be from another model."""
    if start and at > start and tokens >= ENOUGH:
        return {"speed": round(tokens / (at - start)), "model": model, "effort": effort, "at": at}
    if isinstance(model, str) and model and not model.startswith("<") and not (found and found["model"] == model):
        return {"speed": None, "model": model, "effort": effort, "at": at}
    return found


def claude(path):
    before = start = message = found = None
    for e in entries(path):
        if e.get("type") not in ("user", "assistant") or e.get("isSidechain") or not e.get("timestamp"):
            continue
        at = moment(e["timestamp"])
        if at is None:
            continue
        said = e.get("message") or {}
        if e["type"] == "assistant":
            if said.get("id") != message:
                message, start = said.get("id"), before
            tokens = (said.get("usage") or {}).get("output_tokens") or 0
            found = reply(found, tokens, start, at, said.get("model"), e["effort"] if isinstance(e.get("effort"), str) else "")
        before = at
    return found


def codex(path):
    for size in (TAIL, WIDE):
        start = found = None
        effort = ""
        for line in tail(path, size):
            head = line[:400]
            if b'"token_usage_record"' in head:
                e = json.loads(line)
                at, tokens = moment(e["timestamp"]), e["payload"]["usage"]["output_tokens"]
                found = reply(found, tokens, start, at, e["payload"].get("model"), effort)
            elif b'"turn_context"' in head:
                effort = str(json.loads(line)["payload"].get("effort") or "")
            elif re.search(rb'"type":\s*"(token_count|task_started|\w+_output)"', head):  # what the next reply answers
                stamp = re.search(rb'"timestamp":\s*"([^"]+)"', head)
                start = moment(stamp[1].decode()) if stamp else None
        if found and found["speed"] or os.path.getsize(path) <= size:
            break
    return found


def agy(path):
    """Each step carries the time it began, in whole seconds; a reply ends where the next step begins, or with the file.
    Before something the user wrote there is no telling: they may have been away."""
    steps = list(entries(path))
    ends = [None if s.get("type") == "USER_INPUT" else moment(s.get("created_at") or "") for s in steps[1:]] + [os.path.getmtime(path)]
    found = None
    for step, end in zip(steps, ends):
        start, tokens = moment(step.get("created_at") or ""), step.get("output_tokens") or 0
        if start and tokens:
            name = re.fullmatch(r"(.+?)(?:-(none|low|medium|high|xhigh|max))?", step.get("model") or "")
            sure = end is not None and end - start >= 3
            found = reply(found, tokens if sure else 0, start, end or start, name[1] if name else "", name and name[2] or "")
    return found


def told(path, read):
    """For logs that say it plainly. `read(entry)` → ("ask", None) before a reply, ("reply", (tokens, model)) after it, or None."""
    start = found = None
    for e in entries(path):
        try:
            said = read(e)
        except (KeyError, TypeError, AttributeError):  # not one of the lines this is about
            continue
        at = said and moment(e.get("timestamp") or e.get("time"))
        if not at:
            continue
        if said[0] == "reply":
            found = reply(found, said[1][0] or 0, start, at, said[1][1])
        start = at if said[0] == "ask" else None
    return found


def copilot(path):
    return told(path, lambda e: ("ask", None) if e["type"] == "assistant.turn_start" else
                ("reply", (e["data"].get("outputTokens"), e["data"].get("model"))) if e["type"] == "assistant.message" else None)


def qwen(path):
    return told(path, lambda e: ("ask", None) if e["type"] in ("user", "tool_result") else
                ("reply", (e["usageMetadata"].get("candidatesTokenCount"), e.get("model"))) if e["type"] == "assistant" and e.get("usageMetadata") else None)


def kimi(path):
    return told(path, lambda e: ("ask", None) if e["type"] in ("turn.prompt", "llm.request") else
                ("reply", (e["usage"].get("output"), e.get("model"))) if e["type"] == "usage.record" else None)


READ = {"claude": claude, "codex": codex, "agy": agy, "copilot": copilot, "qwen": qwen, "kimi": kimi}
ELSEWHERE = {"agy": "~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl",
             "copilot": "~/.copilot/session-state/*/events.jsonl",
             "qwen": "~/.qwen/projects/*/chats/*.jsonl",
             "kimi": "~/.kimi-code/sessions/*/*/agents/*/wire.jsonl"}


def logs(plan, folder):
    if plan == "claude":
        return glob.iglob(os.path.join(glob.escape(os.path.expanduser(folder or "~/.claude")), "projects", "*", "*.jsonl"))
    if plan == "codex":  # by the day a session began, and it can go on much later
        root = os.path.join(os.path.expanduser(os.environ.get("CODEX_HOME") or "~/.codex"), "sessions")
        return glob.iglob(os.path.join(glob.escape(root), "*", "*", "*", "*.jsonl"))
    return glob.iglob(os.path.expanduser(ELSEWHERE[plan])) if plan in ELSEWHERE else []


def last(plan, path):
    """→ {"speed", "model", "effort", "at"} of the last long enough reply in this log, or None."""
    try:
        found = READ[plan](path)
        return found and {**found, "model": found["model"] if isinstance(found["model"], str) else ""}
    except Exception:  # a changed format costs this number, never the footer
        return None


def of(plan, path):
    """The same without the time, or {}."""
    return {k: v for k, v in (last(plan, path) or {}).items() if k != "at"}


def running(plan, folder=None):
    """→ {"speed", "model", "effort"} of whichever run of this plan moved last, or {} when none is working."""
    if plan not in READ:
        return {}
    now, kept = time.time(), os.path.join(store.CACHE, "speeds", store.safe(f"{plan}@{folder or ''}") + ".json")
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
        with open(kept, encoding="utf-8") as f:
            said = json.load(f)
        if 0 <= now - said["at"] < SHARED:
            return dict(said["found"])
    found = {}
    for path in newest(logs(plan, folder), now):
        reply = last(plan, path)
        if reply and -60 < now - reply["at"] < OLD:
            found = {k: v for k, v in reply.items() if k != "at"}
            break
    with contextlib.suppress(OSError):
        store.write(kept, {"at": now, "found": found})
    return found


def thread(session):
    """The log of one Codex session."""
    return next((f for f in logs("codex", None) if session and f.endswith(session + ".jsonl")), None)
