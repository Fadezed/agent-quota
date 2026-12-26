"""Roles → colours, for ANSI terminals and for Codex's UI tree."""
import os
import subprocess
import sys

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


def theme(config):
    want = os.environ.get("AGENT_QUOTA_THEME") or config["theme"]
    if isinstance(want, dict):  # {"ghostty": "dark", "default": "auto"}
        want = want.get(os.environ.get("TERM_PROGRAM", ""), want.get("default", "auto"))
    if want in THEMES:
        return want
    tail = os.environ.get("COLORFGBG", "").split(";")[-1]
    if tail.isdigit():
        return "light" if int(tail) in (7, 15) else "dark"
    if sys.platform == "darwin":
        try:
            r = subprocess.run(["/usr/bin/defaults", "read", "-g", "AppleInterfaceStyle"], capture_output=True, text=True, timeout=2)
            return "dark" if r.stdout.strip() == "Dark" else "light"
        except (OSError, subprocess.TimeoutExpired):
            pass
    return "mid"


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
    if hidden:
        body[-1]["children"].append(text([(f"+{hidden}", "dim")]))
    return {"type": "col", "props": {"gap": 0}, "children": body}


def nodes(t):
    return 1 + sum(nodes(c) for c in t.get("children", [])) if isinstance(t, dict) else 1
