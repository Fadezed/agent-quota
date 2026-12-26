"""agent-quota: how much of every AI coding plan is used, in the footer of the CLI you are using."""
import json
import os
import sys
import time

from . import __version__, hosts, layout, paint, store

HELP = """agent-quota %s

  agent-quota setup              find your CLIs and add the footer to the ones you pick
  agent-quota uninstall          put every footer back the way it was
  agent-quota add PLAN           save the key of a plan that needs one: %s
  agent-quota remove PLAN        forget that key
  agent-quota refresh            read every plan now and show what came back
  agent-quota demo [N]           draw the footer with made-up numbers

  agent-quota render --host H    what the CLIs call: reads their JSON on stdin, prints the footer
  agent-quota mcp                the same for Codex

  config: %s"""


def width_of(tty):
    import fcntl
    import struct
    import termios
    try:
        f = os.open("/dev/" + tty, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            return struct.unpack("HHHH", fcntl.ioctl(f, termios.TIOCGWINSZ, b"\0" * 8))[1] or None
        finally:
            os.close(f)
    except OSError:
        return None


def screen(program=None):
    """Width of the terminal we end up in, even when our own output is a pipe.

    Codex may run us from a background process that has no terminal: then `program` is looked for among the open
    terminals, and the narrowest one counts, so that nothing is cut off."""
    if os.environ.get("COLUMNS", "").isdigit() and int(os.environ["COLUMNS"]) > 0 and not program:
        return int(os.environ["COLUMNS"])
    import subprocess
    try:
        rows = subprocess.run(["ps", "-axo", "pid=,tty=,comm="], capture_output=True, text=True, timeout=2).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return None
    rows = [r.split(None, 2) for r in rows]
    rows = [r for r in rows if len(r) == 3 and "?" not in r[1] and r[1] != "-"]
    parent = [r[1] for r in rows if r[0] == str(os.getppid())]
    ttys = parent or ({r[1] for r in rows if os.path.basename(r[2]) == program} if program else [])
    return min(filter(None, map(width_of, ttys)), default=None)


APPS = {"ghostty": "ghostty", "kaku-gui": "Kaku", "wezterm-gui": "WezTerm", "iTerm2": "iTerm.app", "Terminal": "Apple_Terminal", "kitty": "kitty"}


def terminals(program):
    """→ which terminals `program` is open in, by the names they give themselves ("" for one we do not know).

    Codex draws all its windows from one background process, whose environment is that of the window it was first opened in."""
    import subprocess
    try:
        rows = subprocess.run(["ps", "-axo", "pid=,ppid=,tty=,comm="], capture_output=True, text=True, timeout=2).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return {""}
    rows = {r[0]: r[1:] for r in (r.split(None, 3) for r in rows) if len(r) == 4}
    found = set()
    for parent, tty, path in rows.values():
        if os.path.basename(path) != program or "?" in tty or tty == "-":
            continue
        for _ in range(20):
            if parent not in rows or os.path.basename(path) in APPS:
                break
            parent, _, path = rows[parent]
        found.add(APPS.get(os.path.basename(path), ""))
    return found or {""}


def looks(config, programs=None):
    """→ theme, logos?; also picks the bar this terminal can draw without holes. `programs`: see paint.theme."""
    if programs is not None:
        each = [look(config, p, "") for p in programs]
        glyph = each[0][0] if len({g for g, _ in each}) == 1 else "line"
        logos = all(l for _, l in each)
    else:
        glyph, logos = look(config, os.environ.get("TERM_PROGRAM", ""), os.environ.get("TERM", ""))
    layout.BAR["on"] = layout.BAR["off"] = {"band": layout.BAND, "line": "━", "block": "█"}.get(glyph, "━")
    return paint.theme(config, programs), logos


def look(config, program, term):
    """→ (bar, logos?) for one terminal"""
    glyph = config["bar"]
    if glyph == "auto":  # these draw block symbols themselves; elsewhere it depends on the font
        glyph = "band" if program in ("Kaku", "WezTerm", "ghostty", "iTerm.app", "kitty") or "kitty" in term else "line"
    logos = config["logos"]
    if logos == "auto":
        fonts = [os.path.expanduser(p) for p in ("~/Library/Fonts/AgentQuotaLogos.ttf", "~/.local/share/fonts/AgentQuotaLogos.ttf")]
        logos = program in ("Kaku", "WezTerm", "ghostty", "Apple_Terminal", "iTerm.app") and any(map(os.path.exists, fonts))
    return glyph, bool(logos)


def wake(config):
    """Read what is due in a process of its own: drawing never waits for the network."""
    from . import sources
    if sources.due(config):
        import subprocess
        subprocess.Popen([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); from agent_quota.cli import main; main()",
                          os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "refresh", "--quiet"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def draw(host, payload, room, programs=None):
    """→ what layout.footer returns, plus the theme."""
    config = store.config()
    s = hosts.read(host, payload, config)
    theme, logos = looks(config, programs)
    rows = min(int(config["rows"]), hosts.ROWS.get(host, 9))
    first, columns, hidden = layout.footer(s, hosts.plans(config, host), room, rows, logos, parts=config["session"])
    wake(config)
    return first, columns, hidden, theme


def render(host):
    try:
        payload = json.load(sys.stdin)
        payload = payload if isinstance(payload, dict) else {}
    except ValueError:
        payload = {}
    room = payload.get("terminal_width") or payload.get("render_width_chars") or screen() or 100
    first, columns, hidden, theme = draw(host, payload, max(20, int(room) - 2))
    sys.stdout.write(paint.ansi(layout.lines(first, columns, hidden), theme))


def demo(count):
    now = time.time()

    def w(label, used, hours):
        return {"label": label, "used": used, "reset": now + hours * 3600}
    made_up = [("claude", [w("5h", 34, 2), w("7d", 71, 55), w("Fable", 14, 34)]), ("codex", [w("5h", 60, 3), w("7d", 9, 150)]),
               ("agy", [w("5h", 28, 3), w("7d", 60, 26)]), ("copilot", [w("mo", 82, 140)]), ("cursor", [w("mo", 44, 140)]),
               ("kimi", [w("5h", 100, 2), w("7d", 40, 70)]), ("glm", [w("5h", 12, 2), w("7d", 33, 90)]), ("deepseek", [])]
    models = {"codex": ("GPT-6.2-Sol", "high"), "agy": ("Gemini 4 Neon", "high")}
    speeds = {"codex": 37, "agy": 153}
    plans = [(p, {"windows": ws, "at": now, "speed": speeds.get(p), **(dict(zip(("model", "effort"), models[p])) if p in models else {}), **({} if ws else {"balance": {"amount": 12.4, "currency": "USD"}})}) for p, ws in made_up[:count]]
    theme, logos = looks(store.config())
    s = {"plan": "claude", "model": "Opus 5.6", "effort": "high", "speed": 85, "context": 41, "dir": "~/shop", "branch": "feat/cart", "added": 120, "removed": 30}
    print(paint.ansi(layout.lines(*layout.footer(s, plans, (screen() or 100) - 2, logos=logos)), theme))


def refresh(quiet):
    from . import sources
    config = store.config()
    results = sources.refresh(config, force=not quiet)
    if quiet:
        return
    now = store.readings()
    for name, error in sorted(results.items()):
        print(f"{'!' if error else '✓'} {name:<12} {error or ''}".rstrip())
    print()
    for plan, r in now.items():
        what = "  ".join(f"{w['label']} {w['used']}%" for w in r.get("windows") or []) or "{amount} {currency}".format(**r["balance"])
        if r.get("cards"):
            count, _ = layout.cards(r, time.time())
            ends = ", ".join(time.strftime("%m-%d %H:%M", time.localtime(e)) for e in r["cards"]["ends"] if e > time.time())
            what += f"  reset ×{count}" + (f" (until {ends})" if ends else "")
        print(f"  {plan:<12} {what}")
    missing = [p for p in sources.API if p not in results]
    if missing:
        print("\n  no key yet: " + ", ".join(missing) + f"   ({store.me()} add PLAN)")


def main():
    args = sys.argv[1:]
    name = args[0] if args else "help"
    if name == "render":
        host = args[args.index("--host") + 1] if "--host" in args[:-1] else "claude"
        return render(host)
    if name == "mcp":
        from . import mcp
        return mcp.serve()
    if name == "refresh":
        return refresh("--quiet" in args)
    if name == "demo":
        return demo(int(args[1]) if len(args) > 1 and args[1].isdigit() else 3)
    from . import setup, sources
    if name in ("setup", "uninstall", "add", "remove"):
        return getattr(setup, name)(args[1:])
    print(HELP % (__version__, ", ".join(sources.API), store.CONFIG))
