"""Roles → colours, for ANSI terminals and for Codex's UI tree."""
import os
import re
import subprocess
import sys

from . import store
from .plans import PLANS

THEMES = {
    "dark": {"text": "#E2E6EE", "sub": "#98A1B3", "dim": "#7C8598", "track": "#414758", "ok": "#4CC38A", "warn": "#F0B94A",
             "low": "#FF7A70", "bad": "#FF7A70", "accent": "#79B0FF", "money": "#E2E6EE"},
    "light": {"text": "#20262F", "sub": "#5F6878", "dim": "#8A92A0", "track": "#D3D9E2", "ok": "#1B8A52", "warn": "#A86400",
              "low": "#C93030", "bad": "#C93030", "accent": "#1F66C2", "money": "#20262F"},
    # nobody told us the background: mid tones that hold on both, text in the terminal's own colour
    "mid": {"text": None, "sub": "#808895", "dim": "#808895", "track": "#8B919C", "ok": "#2A9D66", "warn": "#BF8314",
            "low": "#DE5147", "bad": "#DE5147", "accent": "#438AD9", "money": None},
}


@store.kept(30)
def ghostty():
    """Ghostty does not tell programs its background, but answers when asked for its settings."""
    program = os.path.join(os.environ.get("GHOSTTY_BIN_DIR") or "/Applications/Ghostty.app/Contents/MacOS", "ghostty")
    try:
        out = subprocess.run([program, "+show-config"], capture_output=True, text=True, timeout=2, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    said = dict(re.findall(r"^(theme|background) = (.+)$", out, re.M))
    if re.search(r"\b(light|dark):", said.get("theme", "")):  # one theme for day, one for night
        return system()
    c = re.fullmatch(r"#?([0-9a-fA-F]{6})", said.get("background", "").strip())
    if not c:
        return None
    r, g, b = (int(c[1][i:i + 2], 16) for i in (0, 2, 4))
    return "light" if r * 299 + g * 587 + b * 114 > 128000 else "dark"


@store.kept(30)
def system():
    if sys.platform != "darwin":
        return None
    try:
        r = subprocess.run(["/usr/bin/defaults", "read", "-g", "AppleInterfaceStyle"], capture_output=True, text=True, timeout=2)
        return "dark" if r.stdout.strip() == "Dark" else "light"
    except (OSError, subprocess.SubprocessError):
        return None


def theme(config, programs=None):
    """A wrong guess makes the text unreadable, so anything short of certain is "mid".

    `programs`: the terminals this will be seen in, when they may not be the one we were started from."""
    if programs is not None:
        found = {one(config, p, False) for p in programs} or {one(config, "", False)}
        return found.pop() if len(found) == 1 else "mid"
    return one(config, os.environ.get("TERM_PROGRAM", ""), True)


def one(config, program, ours):
    """The theme for one terminal; `ours`: its environment is the one we have."""
    want = os.environ.get("AGENT_QUOTA_THEME") or config["theme"]
    if isinstance(want, dict):  # {"ghostty": "dark", "default": "auto"}
        want = want.get(program, want.get("default", "auto"))
    if not isinstance(want, str):
        want = "auto"
    if want in THEMES:
        return want
    if want == "system":
        return system() or "mid"
    if program == "ghostty":
        return ghostty() or "mid"
    tail = os.environ.get("COLORFGBG", "").split(";")[-1]
    if not ours or not tail.isdigit():
        return "mid"  # the system may be light while the terminal is dark
    said = "light" if int(tail) in (7, 15) else "dark"
    return said if system() in (said, None) else "mid"  # set when the window opened; the system may have changed since


def colour(role, name):
    """→ (#RRGGBB or None, bold)"""
    colours, bold = THEMES[name], role.startswith("bold:")
    role = role[5:] if bold else role
    if role.startswith("logo:"):
        _, _, dark, light = PLANS.get(role[5:], ("", None, None, None))
        return (light if name == "light" else dark) or colours["text"], False
    return colours.get(role), bold


def merge(line, name):
    """Neighbours that look the same become one piece; spaces take the colour before them."""
    out = []
    for text, role in line:
        if not text:
            continue
        look = colour(role, name)
        if out and (out[-1][1] == look or not text.strip()):
            out[-1][0] += text
        else:
            out.append([text, look])
    return out


def ansi(lines, name):
    """The leading reset is on purpose: some CLIs trim spaces at the start of a line."""
    out = []
    for line in lines:
        s = "\033[0m"
        for text, (c, bold) in merge(line, name):
            code = ["1"] if bold else []
            if c:
                code.append("38;2;%d;%d;%d" % tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)))
            s += f"\033[{';'.join(code)}m{text}\033[0m" if code else text
        out.append(s)
    return "\n".join(out)


def tree(first, columns, hidden, name, pad):
    """Codex draws a tree of rows and columns. Each block of plans is its own column, so a narrow window wraps whole blocks."""
    def text(line):
        kids = []
        for t, (c, bold) in merge(line, name):
            props = {**({"color": c} if c else {}), **({"weight": "bold"} if bold else {})}
            kids.append({"type": "text", "props": {**props, "preserveWhitespace": True}, "children": [t]} if props else t)
        return {"type": "text", "props": {"preserveWhitespace": True}, "children": kids or [" "]}
    body = [text(first)]
    if columns:
        body.append({"type": "row", "props": {"gap": 0, "rowGap": 0, "wrap": "wrap"}, "children": [
            {"type": "col", "props": {"gap": 0}, "children": [text(l) for l in pad(c, i)]} for i, c in enumerate(columns)]})
    if hidden and columns:
        body[-1]["children"].append(text([(f"+{hidden}", "dim")]))
    return {"type": "col", "props": {"gap": 0}, "children": body}


def nodes(t):
    return 1 + sum(nodes(c) for c in t.get("children", [])) if isinstance(t, dict) else 1
