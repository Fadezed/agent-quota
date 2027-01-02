"""Adding the footer to each CLI and taking it out again. Nothing is written before it was shown and agreed to."""
import json
import os
import re
import shutil
import subprocess
import sys
import time

from . import sources, store
from .store import wrong

UNDO = os.path.join(os.path.dirname(store.CONFIG), "undo.json")
MISSING = {"missing": True}
PROGRAMS = {"claude": "claude", "codex": "codex", "agy": "agy", "grok": "grok", "cursor": "cursor-agent", "copilot": "copilot", "qoder": "qodercli", "qwen": "qwen", "kimi": "kimi"}


def me():
    """How the CLIs should call us: the installed command, or this checkout."""
    here = os.path.abspath(sys.argv[0])
    if os.path.basename(here) == "agent-quota" and os.access(here, os.X_OK):
        return here
    return shutil.which("agent-quota") or here


def quote(path):
    return path if re.fullmatch(r"[\w@%+=:,./-]+", path) else "'" + path.replace("'", "'\\''") + "'"


def home(*parts):
    return os.path.join(os.path.expanduser("~"), *parts)


def hosts(config):
    """[(id, name, file, where in it, what to write)] for the CLIs that are on this machine."""
    run = f"{quote(me())} render --host "
    folders = list(config["claude_accounts"].values()) or [os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"]
    out = [("claude", "Claude Code", os.path.join(os.path.expanduser(f), "settings.json"), ("statusLine",),
            {"type": "command", "command": run + "claude", "padding": 0, "refreshInterval": 10}) for f in folders]  # often enough to follow agents working in the background
    out += [
        ("codex", "Codex", os.path.join(os.path.expanduser(os.environ.get("CODEX_HOME") or "~/.codex"), "config.toml"), None, None),
        ("agy", "Antigravity CLI", home(".gemini", "antigravity-cli", "settings.json"), ("statusLine",),
         {"type": "command", "command": run + "agy", "padding": 0, "enabled": True}),
        ("grok", "Grok Build", home(".grok", "config.toml"), None, None),
        ("cursor", "Cursor CLI", home(".cursor", "cli-config.json"), ("statusLine",), {"type": "command", "command": run + "cursor", "padding": 0}),
        ("copilot", "Copilot CLI", home(".copilot", "settings.json"), ("statusLine",),
         {"type": "command", "command": run + "copilot", "padding": 0, "refreshInterval": 10}),
        ("qoder", "Qoder CLI", home(".qoder", "settings.json"), ("statusLine",), {"type": "command", "command": run + "qoder", "padding": 0}),
        ("qwen", "Qwen Code", home(".qwen", "settings.json"), ("ui", "statusLine"),
         {"type": "command", "command": run + "qwen", "refreshInterval": 10, "respectUserColors": True, "hideContextIndicator": True}),
        ("kimi", "Kimi Code", home(".kimi-code", "tui.toml"), None, None),
    ]
    return [h for h in out if sources.find(PROGRAMS[h[0]])]


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def put(path, text):
    """Keep a copy, then replace the file in one step, through a link if it is one, with the same permissions."""
    path = os.path.realpath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = 0o600
    if os.path.exists(path):
        mode = os.stat(path).st_mode & 0o777
        keep = os.path.join(os.path.dirname(store.CONFIG), "backup")
        os.makedirs(keep, mode=0o700, exist_ok=True)
        copy = os.path.join(keep, f"{store.safe(path.strip('/'))}.{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(path, copy)
        os.chmod(copy, 0o600)
    new = f"{path}.{os.getpid()}.new"
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(new, mode)
    os.replace(new, path)


# ---------- JSON files

def json_set(text, where, value):
    """→ (new text, what was there). Raises ValueError when the file is not plain JSON: then we leave it alone."""
    data = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    at = data
    for name in where[:-1]:
        at = at.setdefault(name, {})
    before = at.get(where[-1], MISSING)
    if value == MISSING:
        at.pop(where[-1], None)
    else:
        at[where[-1]] = value
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n", before


# ---------- TOML files: only whole lines of ours go in and out, everything else stays as typed

BEGIN, END = "# agent-quota: begin", "# agent-quota: end"


def spelled(part):
    """One part of a name as TOML lets you write it: bare or in quotes."""
    return rf"""(?:{re.escape(part)}|"{re.escape(part)}"|'{re.escape(part)}')"""


def head(header):
    return r"^[ \t]*\[[ \t]*" + r"[ \t]*\.[ \t]*".join(map(spelled, header.split("."))) + r"[ \t]*\][ \t]*(?:#.*)?$\n?"


def toml_out(text):
    """Take our lines out, and a table that has nothing left in it. Settings added next to ours stay in their table."""
    text = re.sub(rf"^{BEGIN}\n.*?^{END}(?:\n|\Z)", "", text, flags=re.S | re.M)
    for header in ("tui", "mcp_servers.agent-quota", "status_line", "ui.status_line"):
        text = re.sub(head(header) + r"\s*(?=^[ \t]*\[|\Z)", "", text, flags=re.M)
    return text.rstrip("\n") + "\n" if text.strip() else ""


def toml_all_out(text):
    """For good: also what Codex itself noted about us, such as approvals."""
    return re.sub(r"^[ \t]*\[mcp_servers\.agent-quota\.[^\n]*\n(?s:.*?)(?=^[ \t]*\[|\Z)", "", toml_out(text), flags=re.M)


def toml_table(text, header, lines):
    """Put lines right under [header], or add the table at the end."""
    block = f"{BEGIN}\n{lines}\n{END}\n"
    found = re.search(head(header), text, re.M)
    if not found:
        return text.rstrip("\n") + ("\n\n" if text.strip() else "") + f"[{header}]\n{block}"
    above = text[:found.end()]
    return (above if above.endswith("\n") else above + "\n") + block + text[found.end():]


def has(text, header, *keys):
    """Is one of `keys` set in [header] already, in any of the ways TOML allows that we know how to look for?"""
    def inside(table):
        found = re.search(head(table) + r"(?s:.*?)(?=^[ \t]*\[|\Z)", text, re.M)
        return found[0] if found else ""
    parts, root = header.split("."), re.split(r"^[ \t]*\[", text, maxsplit=1, flags=re.M)[0]
    return bool(re.search(rf"^[ \t]*(?:{'|'.join(map(spelled, keys))})\s*[.=]", inside(header), re.M)
                or re.search(rf"^[ \t]*{spelled(parts[0])}\s*[.=]", root, re.M)
                or len(parts) > 1 and re.search(rf"^[ \t]*{spelled(parts[1])}\s*[.=]", inside(parts[0]), re.M))


def checked(before, after):
    """Python 3.11 and later can read TOML: never write a file the CLI could not open."""
    try:
        import tomllib
    except ImportError:
        return after
    tomllib.loads(before)
    tomllib.loads(after)
    return after


def codex_text(text):
    new = toml_out(text)
    if has(new, "tui", "status_line_provider"):
        raise ValueError("another footer is already set (status_line_provider)")
    if has(new, "mcp_servers.agent-quota", "command"):
        raise ValueError("there is already an [mcp_servers.agent-quota] we did not write")
    new = toml_table(new, "tui", 'status_line_provider = { server = "agent-quota", tool = "statusline" }')
    # Codex hands on next to nothing of its environment. These are names only; one that is not set is skipped.
    names = ["TERM_PROGRAM", "COLORFGBG", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "AGENT_QUOTA_CACHE", "AGENT_QUOTA_THEME", "CODEX_HOME", "CLAUDE_CONFIG_DIR",
             *(n for _, names, _ in sources.API.values() for n in names)]
    return checked(text, toml_table(new, "mcp_servers.agent-quota", f'command = {json.dumps(me())}\nargs = ["mcp"]\nenv_vars = {json.dumps(names)}'))


def kimi_text(text):
    new = toml_out(text)
    if has(new, "status_line", "command"):
        raise ValueError("another footer is already set ([status_line] command)")
    return checked(text, toml_table(new, "status_line", f"command = {json.dumps(quote(me()) + ' render --host kimi')}"))


def grok_text(text):
    new = toml_out(text)
    if has(new, "ui.status_line", "type", "command"):
        raise ValueError("another footer is already set ([ui.status_line])")
    often = "" if has(new, "ui.status_line", "refresh_interval") else "\nrefresh_interval = 10"
    return checked(text, toml_table(new, "ui.status_line", f'type = "command"\ncommand = {json.dumps(quote(me()) + " render --host grok")}' + often))


TOML = {"codex": codex_text, "kimi": kimi_text, "grok": grok_text}


def too_old(id):
    """→ the version of a CLI that could not show the footer yet, or None. Until 0.178 Codex kept it behind a switch."""
    if id != "codex":
        return None
    try:
        found = re.search(r"(\d+)\.(\d+)\S*", sources.run([sources.find("codex"), "--version"], wait=10))
    except (OSError, subprocess.SubprocessError):
        return None
    return found[0] if found and (int(found[1]), int(found[2])) < (0, 178) else None


# ---------- commands

def ask(question):
    if not sys.stdin.isatty():  # run by an agent or a script: nobody will answer, and its input may never end
        print(question + " nobody here to ask, left alone")
        return False
    try:
        return input(question + " [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def undo_list():
    try:
        with open(UNDO, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def font():
    """The logos are one small font. Terminals find it by themselves once it is installed."""
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "AgentQuotaLogos.ttf")
    to = home("Library", "Fonts") if sys.platform == "darwin" else home(".local", "share", "fonts")
    return here, os.path.join(to, "AgentQuotaLogos.ttf")


def setup(args):
    """`setup`, or `setup claude codex` to add just those without asking."""
    config, undo = store.config(), undo_list()
    found, asked = hosts(config), []
    wanted = [a for a in args if not a.startswith("-")]
    strange = [a for a in wanted if a not in PROGRAMS]
    if strange:
        return wrong(f"{', '.join(strange)}: not a CLI we can add the footer to. Those are: {', '.join(PROGRAMS)}")
    print("Found: " + (", ".join(dict.fromkeys(h[1] for h in found)) or "no CLI that can show a footer") + "\n")
    for id, name, path, where, value in found:
        if wanted and id not in wanted:
            continue
        text = load(path)
        try:
            if where:
                new, before = json_set(text, where, value)
            else:
                new, before = TOML[id](text), None
        except (ValueError, AttributeError) as e:
            print(f"- {name}: left alone, {path}: {e}")
            continue
        if new == text or (where and before == value):
            print(f"✓ {name}: already there")
            continue
        old = too_old(id)
        if old:
            print(f"- {name}: {old} cannot show it yet; update {name} to 0.178 or later and run this again")
            continue
        print(f"{name}  {path}")
        if where and before != MISSING:
            print("    replaces: " + str(before.get("command", before) if isinstance(before, dict) else before)[:120])
        if not wanted and not ask("    add the footer?"):
            asked.append(id)
            continue
        put(path, new)
        if not ours(before, undo.get(path)):
            undo[path] = {"where": where, "before": before}
        undo[path]["wrote"] = value and value["command"]
        store.write(UNDO, undo)
        print(f"✓ {name}: added; shows in the next session")
    for id in wanted:
        if id not in [h[0] for h in found]:
            print(f"- {id}: {PROGRAMS[id]} is not on this machine")
    used = [n for _, names, _ in sources.API.values() for n in names if os.environ.get(n)]
    if used:
        print(f"\nKeys in your environment that are read too: {', '.join(used)}\n(to leave a plan out, put it in \"hide\" in {store.CONFIG})")
    here, there = font()
    if there in undo and os.path.exists(there):
        shutil.copyfile(here, there)  # ours already: bring the logos up to date
    if os.path.exists(here) and not os.path.exists(there) and (("--font" in args) if wanted else ask("Logos instead of names? Copies one small font to " + os.path.dirname(there))):
        os.makedirs(os.path.dirname(there), exist_ok=True)
        shutil.copyfile(here, there)
        undo[there] = {"font": True}
        store.write(UNDO, undo)
        print("✓ font installed; restart the terminal to see the logos")
    if asked and not sys.stdin.isatty():
        print(f"\nTo add without being asked: {store.me()} setup {' '.join(asked)}")
    print(f"\n{store.me()} refresh shows what can be read; {store.me()} uninstall undoes this.")


def ours(now, was):
    """Is this the very command we wrote? A program with a similar name is not ours to take out."""
    return bool(was and isinstance(now, dict) and now.get("command") and now["command"] == was.get("wrote"))


def restore(path, was):
    """→ False when there is nothing of ours in the file."""
    text = load(path)
    if not text.strip():
        return False
    if not was["where"]:
        if BEGIN not in text:
            return False
        put(path, checked(text, toml_all_out(text)))
        return True
    now = json.loads(text)
    for name in was["where"]:
        now = now.get(name) if isinstance(now, dict) else None
    if not ours(now, was):  # someone else's footer has moved in since
        return False
    put(path, json_set(text, was["where"], was["before"])[0])
    return True


def unrecorded(text, path, where, value):
    """Take out a footer that is exactly what setup writes. → False when there is none."""
    if not where:
        if BEGIN not in text:
            return False
        put(path, checked(text, toml_all_out(text)))
        return True
    if "render --host " not in text:  # what another program wrote there may not even be plain JSON, and that is no business of ours
        return False
    now = json.loads(text)
    for part in where:
        now = now.get(part) if isinstance(now, dict) else None
    if not ours(now, {"wrote": value["command"]}):
        return False
    put(path, json_set(text, where, MISSING)[0])
    return True


def uninstall(args):
    undo = undo_list()
    for path, was in list(undo.items()):
        try:
            if was.get("font"):
                done = os.path.exists(path)
                if done:
                    os.remove(path)
            else:
                done = restore(path, was)
        except (OSError, ValueError, AttributeError) as e:
            print(f"! {path}: {e}; remove the footer by hand")
            continue
        print(f"✓ {path}" if done else f"- {path}: not ours any more, left alone")
        del undo[path]
        store.write(UNDO, undo)  # after each one, so a failure further on loses nothing
    for id, name, path, where, value in hosts(store.config()):  # the same command without a record: the record got lost, or it was put there by hand
        try:
            if unrecorded(load(path), path, where, value):
                print(f"✓ {path}: taken out; what was there before us is not known")
        except (OSError, ValueError, AttributeError) as e:
            print(f"! {path}: {e}; remove the footer by hand")
    backup = os.path.join(os.path.dirname(store.CONFIG), "backup")
    if os.path.isdir(backup):
        print(f"\nCopies of the files as they were: {backup}")
    if sources.keys():
        if sys.stdin.isatty() and ask(f"Forget the saved keys and cookies too ({', '.join(sources.keys())})?"):
            os.remove(sources.KEYS)
            print("✓ forgotten")
        else:
            print(f"Your keys and cookies are still in {sources.KEYS}")


def secret(prompt):
    """Read a line without showing it. Not getpass: a terminal cuts a line at 1024 bytes, and cookies are longer."""
    if not sys.stdin.isatty():
        return sys.stdin.readline().strip()
    import termios
    print(prompt, end="", flush=True)
    fd, got = sys.stdin.fileno(), b""
    before = termios.tcgetattr(fd)
    quiet = termios.tcgetattr(fd)
    quiet[3] &= ~(termios.ECHO | termios.ICANON)
    try:
        termios.tcsetattr(fd, termios.TCSAFLUSH, quiet)
        while not got.endswith((b"\n", b"\r", b"\x04")):
            byte = os.read(fd, 1)
            if not byte:
                break
            got = got[:-1] if byte in (b"\x7f", b"\x08") else got + byte
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, before)
        print()
    return re.sub(r"\x1b\[20[01]~", "", got.decode("utf-8", "ignore")).strip("\r\n\x04 ")


SCRIPTS = "Their terms do not allow taking data out with a script."
RISKY = {"cursor": SCRIPTS, "qoder": SCRIPTS, "qoder-cn": SCRIPTS, "qwen": "Alibaba allows this key inside coding tools only, and may block one used elsewhere."}


def add(args):
    """Ask for a key without showing it, try it once, and keep it in a file only you can read."""
    if args and args[0] in sources.CLIS and args[0] not in sources.API:
        return wrong(f"{args[0]} takes no key: it is read through {sources.NEEDS.get(args[0], args[0])}, signed in on this machine")
    if not args or args[0] not in sources.API:
        return wrong((f"{args[0]}: not a plan that takes a key. " if args else "Which plan? ") + ", ".join(sources.API))
    plan, (call, names, page) = args[0], sources.API[args[0]]
    if plan in sources.COOKIES:
        print(f"{plan} has no keys, so this takes the cookie of your login. Whoever has it is signed in as you; it is kept in\n"
              f"{sources.KEYS}, readable only by you, and sent to {page.split('/')[2]} only. It ends with that login.\n"
              f"Open {page}, developer tools, Network, reload, pick a request to {page.split('/')[2]}, copy its Cookie header.")
    else:
        print(f"{plan}: get a key at {page}\nIt is kept in {sources.KEYS} and sent to {plan} only. ({names[0]} in the environment works too.)")
    if plan in RISKY:
        print(RISKY[plan] + " Whether a look at your own usage counts is for them to say; the risk is yours.")
    key = secret(("cookie" if plan in sources.COOKIES else "key") + " (not shown): ")
    if not key:
        return
    if not key.isascii() or not key.isprintable():
        return wrong("! That does not look like one. Not saved.")
    try:
        if plan in sources.COOKIES:
            key = sources.cookie(key, sources.SESSION.get(plan))
        reading = call(key)
    except Exception as e:
        return wrong("! " + sources.said(e, key) + "\nNot saved.")
    store.write(sources.KEYS, {**sources.keys(), plan: key})
    store.save(plan, reading)
    print("✓ " + ("  ".join(f"{w['label']} {w['used']}%" for w in reading.get("windows") or []) or "{amount} {currency}".format(**reading["balance"])))


def remove(args):
    """Forget a key, and the last reading with it: a plan nobody reads any more would stay in the footer."""
    if not args:
        return wrong("Which plan? " + (", ".join(sources.keys()) or "No key is saved."))
    keys, status = sources.keys(), 0
    for plan in args:
        reading = os.path.join(store.CACHE, "plans", store.safe(plan) + ".json")
        had, seen = keys.pop(plan, None), os.path.exists(reading)
        if had:
            store.write(sources.KEYS, keys)
        if seen:
            os.remove(reading)
        if had or seen:
            print(f"✓ {plan}: {'key' if had else 'last reading'} forgotten")
        else:
            status = wrong(f"- {plan}: no key saved")
    return status
