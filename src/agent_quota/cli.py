"""agent-quota: how much of every AI coding plan is used, in the footer of the CLI you are using."""
import json
import os
import sys
import time

from . import __version__, hosts, layout, paint, store
from .store import wrong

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


@store.kept(10)
def processes():
    """→ {pid: (parent, terminal or "", program)}"""
    import subprocess
    try:
        rows = subprocess.run(["ps", "-axo", "pid=,ppid=,tty=,comm="], capture_output=True, text=True, timeout=2).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return {}
    rows = (r.split(None, 3) for r in rows)
    return {r[0]: (r[1], "" if "?" in r[2] or r[2] == "-" else r[2], r[3]) for r in rows if len(r) == 4}


def screen(program=None):
    """Width of the terminal we end up in, even when our own output is a pipe.

    Codex may run us from a background process that has no terminal: then `program` is looked for among the open
    terminals, and the narrowest one counts, so that nothing is cut off."""
    if os.environ.get("COLUMNS", "").isdigit() and int(os.environ["COLUMNS"]) > 0 and not program:
        return int(os.environ["COLUMNS"])
    rows = processes()
    _, parent, _ = rows.get(str(os.getppid()), ("", "", ""))
    ttys = {parent} if parent else {tty for _, tty, path in rows.values() if tty and os.path.basename(path) == program}
    return min(filter(None, map(width_of, ttys)), default=None)


APPS = {"ghostty": "ghostty", "kaku-gui": "Kaku", "wezterm-gui": "WezTerm", "iTerm2": "iTerm.app", "Terminal": "Apple_Terminal", "kitty": "kitty"}


def terminals(program):
    """→ which terminals `program` is open in, by the names they give themselves ("" for one we do not know).

    Codex draws all its windows from one background process, whose environment is that of the window it was first opened in."""
    rows, found = processes(), set()
    for parent, tty, path in rows.values():
        if os.path.basename(path) != program or not tty:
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
    try:
        due = sources.due(config)
    except Exception:  # `refresh` by hand runs into the same and says so
        return
    if due:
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
    return *layout.footer(s, hosts.plans(config, host), room, rows, logos, parts=config["session"]), theme


EDGE = {"claude": 4}  # columns at the end of a line that the CLI keeps for itself: it cuts what comes there


def render(host):
    try:
        payload = json.load(sys.stdin)
        payload = payload if isinstance(payload, dict) else {}
    except ValueError:
        payload = {}
    try:
        room = hosts.number(payload.get("terminal_width"), payload.get("render_width_chars")) or screen() or 100
        first, columns, hidden, theme = draw(host, payload, max(20, int(room) - EDGE.get(host, 2)))
        sys.stdout.write(paint.ansi(layout.lines(first, columns, hidden), theme))
    except Exception as e:  # an empty footer says nothing; this can be reported
        import traceback
        at = traceback.extract_tb(e.__traceback__)[-1]
        sys.stdout.write(f"agent-quota: {type(e).__name__} at {os.path.basename(at.filename)}:{at.lineno}")
    sys.stdout.flush()
    wake(store.config())


def demo(count):
    now = time.time()

    def w(label, used, hours):
        return {"label": label, "used": used, "reset": now + hours * 3600}
    made_up = [("claude", [w("5h", 34, 2), w("7d", 71, 55), w("Fable", 14, 34)]), ("codex", [w("5h", 60, 3), w("7d", 9, 150)]),
               ("agy", [w("5h", 28, 3), w("7d", 60, 26)]), ("copilot", [w("mo", 82, 140)]), ("qwen", [w("5h", 5, 2), w("7d", 44, 90)]),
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
    for wrong_ in store.complaints():
        print(f"! {store.CONFIG}: {wrong_}")
    now = store.readings()
    for name, error in sorted(results.items()):
        print(f"{'!' if error else '✓'} {name:<12} {error or ''}".rstrip())
    print()
    for plan, r in now.items():
        what = "  ".join(f"{w['label']} {w['used']}%" for w in r.get("windows") or []) or "{amount} {currency}".format(**r["balance"])
        count, _ = layout.cards(r, time.time())
        if count:
            ends = ", ".join(time.strftime("%m-%d %H:%M", time.localtime(e)) for e in r["cards"]["ends"] if e > time.time())
            what += f"  reset ×{count}" + (f" (until {ends})" if ends else "")
        old = time.time() - r["at"] > 600
        print(f"  {plan:<12} {what}" + (f"  {layout.since(r['at'], time.time())}" if old else ""))
    missing = [p for p in sources.API if p not in results]
    if missing:
        print("\n  no key yet: " + ", ".join(missing) + f"   ({store.me()} add PLAN)")
    left = sources.left(config)
    if left:
        print(f"\n! left from before, not used any more: {', '.join(left)}   (to delete: {store.me()} remove {' '.join(left)})")


def main():
    try:
        sys.exit(run(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)


def run(args):
    """→ the exit status: 0 or None when it went well, 2 when the command makes no sense."""
    name = args[0] if args and not {"-h", "--help"} & set(args) else "help"
    if name == "render":
        if sys.stdin.isatty():  # typed by hand: it would wait for a CLI that is not there
            return wrong("render is what the CLIs call, with their JSON on stdin. To look at the footer: " + store.me() + " demo")
        return render(args[args.index("--host") + 1] if "--host" in args[:-1] else "claude")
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
    if name in ("--version", "-V", "version"):
        return print(__version__)
    if name != "help":
        return wrong(f"{name}: no such command. {store.me()} help lists them.")
    print(HELP % (__version__, ", ".join(sources.API), store.CONFIG))
    if store.me() != "agent-quota":
        print(f"  here it is called {store.me()}")
