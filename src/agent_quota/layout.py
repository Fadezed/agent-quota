"""Fitting the footer into the terminal.

A line is a list of (text, role) pairs; what colour a role is gets decided later (paint.py), so the same
layout serves ANSI hosts and Codex's UI tree.

    row 1      the CLI you are in: model, context, folder
    below      one block per plan, the plan of this CLI first, the rest in a fixed order: windows stacked, then
               the model the plan was last used with

Blocks never move because of usage: people remember where each plan is.
"""
import time
import unicodedata

from .logos import DRAWN
from .plans import PLANS

GAP = 3
SOON = 3 * 86400  # a reset card that expires within this is worth using now
STALE = 1800     # a reading older than this is shown grey, with the time it was taken
WARN, LOW = 80, 95


def cells(text):
    n = 0
    for c in text:
        if 0xF8D0 <= ord(c) <= 0xF8FF:
            n += 1  # logos are drawn two wide but terminals count one; a space always follows
        elif not unicodedata.combining(c):
            n += 2 if unicodedata.east_asian_width(c) in "WF" else 1
    return n


def width(line):
    return sum(cells(t) for t, _ in line)


def pad(line, to):
    missing = to - width(line)
    return line + [(" " * missing, "")] if missing > 0 else line


def level(used):
    return "low" if used >= LOW else "warn" if used >= WARN else "ok"


def short(text, most):
    if cells(text) <= most:
        return text
    while cells(text) > most - 1:
        text = text[:-1]
    return text + "…"


def bar(used, size, role):
    """Whole cells only: a cell has one colour, so half a cell would leave a hole before the track."""
    full = max(0, min(size, int(used * size / 100 + 0.5)))
    if used > 0:
        full = max(1, full)
    if used < 100:
        full = min(size - 1, full)
    return [("on", full, role), ("off", size - full, "track")]


class Style:
    """How much room a block may take."""

    def __init__(self, size, dates):
        self.size, self.dates = size, dates  # dates: "full" 12-28 19:17, "short" 12-28, "need" only when nearly out


FULL, NORMAL, SMALL, TINY = Style(10, "full"), Style(8, "short"), Style(5, "need"), Style(0, "need")
DATED = Style(5, "short")
BAR = {"on": "━", "off": "━"}
BAND = "\U0001FB0B"  # the middle third of a cell: thicker than ━, and stacked bars still do not touch


def stamp(at, style, now, used):
    """When a window comes back, as short as it can be said."""
    if not at or used <= 0:
        return ""
    if style.dates == "need" and used < LOW:
        return ""
    clock, day = time.strftime("%H:%M", time.localtime(at)), time.strftime("%m-%d", time.localtime(at))
    if at - now < 86400 and (style.dates != "full" or day == time.strftime("%m-%d", time.localtime(now))):
        return clock
    return f"{day} {clock}" if style.dates == "full" else day


def tag(plan, logos):
    """Logo (drawn two wide), or a short name."""
    plan = plan.split("@")[0]
    name, code, _, _ = PLANS.get(plan, (plan[:12], None, None, None))
    if logos and plan in DRAWN:
        return [(chr(code) + "  ", "logo:" + plan)]
    return [(name + " ", "text")]  # no brand colour: a red name would look like a warning


def rows(plan, reading, style, logos, now, only=None, lead=0, lead_plan=None):
    """One plan → its lines, without the padding between blocks. `lead`: how wide the name must be at least."""
    windows = [w for w in reading.get("windows") or []]
    if only is not None:
        windows = [windows[i] for i in only]
    at = min([w.get("at", reading["at"]) for w in windows] + [reading["at"]])
    name = tag(plan, logos)
    if plan == lead_plan:  # its logo is on the row above
        name = [(" " * width(name), "")]
    head = pad(name, lead)
    lead = width(head)
    out = []
    if not windows and reading.get("balance"):
        b = reading["balance"]
        sign = {"USD": "$", "CNY": "¥", "EUR": "€"}.get(b["currency"], b["currency"] + " ")
        old = now - at >= STALE
        role = "dim" if old else "bad" if b["amount"] <= 0 else "money"
        out.append(name + [(f"{sign}{b['amount']:.2f}", role)])
        if old:
            out[0].append((" @" + time.strftime("%H:%M", time.localtime(at)), "warn"))
        return out
    room = max([2] + [cells(w["label"]) if i == 0 else cells(w["label"]) - lead for i, w in enumerate(windows)])
    stamps = [stamp(w.get("reset"), style, now, w["used"]) for w in windows]
    for i, w in enumerate(windows):
        taken = w.get("at", reading["at"])
        old = now - taken >= STALE
        used, passed = w["used"], bool(w.get("reset") and w["reset"] <= now)
        label = w["label"].rjust(room if i == 0 else room + lead)
        line = (list(head) if i == 0 else []) + [(label + " ", "sub")]
        role = "dim" if old else level(used)
        if passed:  # it has come back, and nobody has told us yet how much is used
            if style.size:
                line += [(BAR["off"] * style.size, "track"), (" ", "")]
            line.append(("   ↻", "dim"))
        else:
            if style.size:
                for kind, n, r in bar(used, style.size, role):
                    if n:
                        line.append((BAR[kind] * n, r))
                line.append((" ", ""))
            line.append((f"{used}%".rjust(4), {"ok": "text", "dim": "dim"}.get(role, "bold:" + role)))
            if stamps[i]:
                line.append((" " + stamps[i], "text" if used >= LOW and not old else "sub"))
        if old and (i == 0 or taken != windows[i - 1].get("at", reading["at"])):
            line.append((" @" + time.strftime("%H:%M", time.localtime(taken)), "warn"))
        out.append(line)
    return out


def cards(reading, now):
    """→ (how many reset cards are left, when the first of them expires)."""
    c = reading.get("cards") or {}
    ends = [e for e in c.get("ends") or [] if e > now]
    return max(0, c.get("count", 0) - (len(c.get("ends") or []) - len(ends))), min(ends, default=None)


def with_cards(lines, plan, reading, style, logos, now, height, lead=0):
    """A row for the reset cards, in the same columns as the windows; at the end of the last row when there is no room below."""
    count, end = cards(reading, now)
    if not count or not lines:
        return lines
    until = [(" " + stamp(end, style, now, 100), "warn" if end - now < SOON else "sub")] if end else []
    if len(lines) >= height:
        return lines[:-1] + [lines[-1] + [("  reset ", "sub"), (f"×{count}", "text")] + until]
    lead = max(lead, width(tag(plan, logos)))
    room = max([2] + [cells(w["label"]) if i == 0 else cells(w["label"]) - lead for i, w in enumerate(reading["windows"])])
    return lines + [[("reset".rjust(room + lead) + " ", "sub"), (" " * (style.size + 1 if style.size else 0), ""), (f"×{count}".rjust(4), "text")] + until]


def with_model(lines, plan, reading, logos, height, lead=0):
    """What this plan was last used with: under its rows, or after the first one when there is no room below."""
    if not reading.get("model") or not lines:
        return lines
    text = [(short(reading["model"], 22) + (" " + reading["effort"] if reading.get("effort") else ""), "sub")]
    if len(lines) >= height:
        return [lines[0] + [("  ", "")] + text] + lines[1:]
    return lines + [[(" " * max(lead, width(tag(plan, logos))), "")] + text]


def pack(blocks, height, room):
    """Blocks → columns no taller than `height`, or None when they do not fit in `room` cells.

    The first block stays first; the others go in by height, so a one-line plan can sit under a two-line one.
    """
    if any(len(b) > height for b in blocks):
        return None
    order = [0] + sorted(range(1, len(blocks)), key=lambda i: -len(blocks[i])) if blocks else []
    fewest = max(1, -(-sum(len(b) for b in blocks) // height))
    for count in range(fewest, len(blocks) + 1):
        columns = [[] for _ in range(count)]
        for i in order:
            free = [c for c in columns if sum(len(blocks[j]) for j in c) + len(blocks[i]) <= height]
            if not free:
                break
            min(free, key=lambda c: sum(len(blocks[j]) for j in c)).append(i)
        else:
            columns = [c for c in columns if c]
            if sum(max(width(l) for i in c for l in blocks[i]) for c in columns) + GAP * (len(columns) - 1) <= room:
                return columns
    return None


def spread(blocks, height, room):
    """Prefer one plan per column; stack plans only when that is what makes them fit."""
    one = [[i] for i in range(len(blocks))]
    if blocks and all(len(b) <= height for b in blocks) and \
            sum(max(width(l) for l in b) for b in blocks) + GAP * (len(blocks) - 1) <= room:
        return one
    return pack(blocks, height, room)


def settle(found, blocks, again, room, logos, plans):
    """Columns of block numbers → columns of lines, with the bars of plans in one column under each other if there is room."""
    loose = [[line for i in c for line in blocks[i]] for c in found]
    neat = []
    for c in found:
        lead = max(width(tag(plans[i][0], logos)) for i in c)
        neat.append([line for i in c for line in again(i, lead)])
    fits = sum(max(width(l) for l in c) for c in neat) + GAP * (len(neat) - 1) <= room
    return neat if fits else loose


def grid(plans, height, room, logos, now, own=None):
    """[(plan, reading)] → columns of lines, giving up the least useful things first."""
    if not plans or height < 1:
        return [], 0
    n = len(plans)
    all_windows = [list(range(len(r.get("windows") or []))) for _, r in plans]

    def attempt(style, keep, extra=False, models=0):
        def block(i, lead=0):
            lines = rows(*plans[i], style, logos, now, keep[i], lead, own)
            named = i < models and bool(plans[i][1].get("model"))
            if extra:  # the row below is for the model first, so that the models of all plans line up
                lines = with_cards(lines, *plans[i], style, logos, now, height - named, lead)
            return with_model(lines, *plans[i], logos, height, lead) if named else lines
        blocks = [block(i) for i in range(n)]
        found = spread(blocks, height, room)
        return found and settle(found, blocks, block, room, logos, plans)

    def used(i, w):
        return plans[i][1]["windows"][w]["used"]

    keep = [sorted(sorted([w for k, w in enumerate(ws) if k < 2 or used(i, w) >= WARN], key=lambda w: -used(i, w))[:height])
            for i, ws in enumerate(all_windows)]
    # 1. shorter bars and dates; a plan with more windows than there are rows loses the extra ones right away
    fits = [ws if len(ws) <= height else keep[i] for i, ws in enumerate(all_windows)]
    held = any(cards(r, now)[0] for _, r in plans)
    for models in range(n, 0, -1):  # then the names of models, from the last plan on
        if plans[models - 1][1].get("model"):
            for style in (FULL, NORMAL, DATED):
                done = attempt(style, fits, held, models)
                if done:
                    return done, 0
    for extra in (True, False) if held else (False,):  # then the reset cards
        for style in (FULL, NORMAL, SMALL):
            done = attempt(style, fits, extra)
            if done:
                return done, 0
    # 2. third and fourth windows that are not running out
    done = attempt(SMALL, keep)
    if done:
        return done, 0
    # 3. plans from the end shrink to their fullest window
    for i in range(n - 1, -1, -1):
        if len(keep[i]) > 1:
            keep[i] = [max(keep[i], key=lambda w: used(i, w))]
            done = attempt(SMALL, keep)
            if done:
                return done, 0
    # 4. no bars
    done = attempt(TINY, keep)
    if done:
        return done, 0
    # 5. calm plans fold into +N, the last ones first; plans running out stay
    calm = [i for i in range(1, n) if not any(used(i, w) >= WARN for w in keep[i])]
    hidden = 0
    left = list(range(n))
    while len(left) > 1:
        left.remove(calm.pop() if calm else left[-1])
        hidden += 1
        blocks = [rows(plans[i][0], plans[i][1], TINY, logos, now, keep[i], 0, own) for i in left]
        found = spread(blocks, height, room - 5)
        if found:
            return [[line for i in c for line in blocks[i]] for c in found], hidden
    return [], n


def session(s, columns, room, logos, parts):
    """The first row. Its pieces line up with the blocks below when they can."""
    lead = tag(s["plan"], logos)
    if s.get("account"):
        lead = lead + [(s["account"] + " ", "bold:accent")]
    model = lead + [(s.get("model") or "", "bold:text")] if "model" in parts else lead
    effort = [(" " + s["effort"], "sub")] if s.get("effort") and "model" in parts else []
    speed = [(f"  {s['speed']} ", "text"), ("tok/s", "sub")] if s.get("speed") and "speed" in parts else []
    ctx = s.get("context")
    place, folder = [], []
    if "place" in parts and s.get("dir"):
        # only the folder and the last part of the branch: whole paths push everything else around
        here, project = s["dir"].rstrip("/"), (s.get("project") or "").rstrip("/")
        folder = [(short(here.rpartition("/")[2] or "/", 24), "text")]
        if project and here.startswith(project + "/"):  # it has moved to a folder inside the one it was started in
            place = [(short(project.rpartition("/")[2], 18) + ("/…/" if "/" in here[len(project) + 1:] else "/"), "sub")]
        place += folder
        if s.get("branch") and s["branch"] not in ("main", "master"):
            place += [(" " + short(s["branch"].rpartition("/")[2], 18), "sub")]
    changes = [(f"  {sign}{s[k]}", role) for k, sign, role in (("added", "+", "ok"), ("removed", "-", "low")) if s.get(k)] if "changes" in parts else []
    starts, x = [], 0
    for c in columns:
        starts.append(x)
        x += max(width(l) for l in c) + GAP

    def build(size, *use):
        effort_, speed_, changes_, place_ = use
        first = model + effort_ + speed_
        blocks = [first]
        if ctx is not None and "context" in parts:
            b = [("ctx".rjust(width(tag(s["plan"], logos)) + 2) + " ", "sub")] if len(starts) > 1 else [("ctx ", "sub")]
            if size:  # blue while calm: this one is the conversation, not a limit
                b += [(BAR[k] * n, r) for k, n, r in bar(ctx, size, "accent" if ctx < WARN else level(ctx)) if n] + [(" ", "")]
            b.append((f"{round(ctx)}%".rjust(4), "text" if ctx < WARN else "bold:" + level(ctx)))
            blocks.append(b)
        if place_ or changes_:
            blocks.append(place_ + (changes_ if place_ else [(changes_[0][0].lstrip(), changes_[0][1])] + changes_[1:]))
        line = []
        for i, b in enumerate(blocks):
            if i:
                at = width(line) + 2
                aligned = next((x for x in starts[i:] if x >= at), None)
                line = pad(line, aligned if aligned is not None and aligned - at < 40 else at + 1)
            line = line + b
        return line
    size = next((sum(cells(t) for t, _ in l if t and t[0] in BAR.values()) for c in columns for l in c if any(t and t[0] in BAR.values() for t, _ in l)), 10)
    tries = [(size, effort, speed, changes, place), (size, effort, [], changes, place), (min(size, 5), effort, [], changes, place),
             (size, effort, [], changes, folder), (min(size, 5), effort, [], changes, folder), (min(size, 5), effort, [], [], folder),
             (min(size, 5), [], [], [], folder),
             (min(size, 5), [], [], [], []), (0, [], [], [], [])]
    for t in tries:
        line = build(*t)
        if width(line) <= room:
            return line
    return clip(line, room)


def clip(line, room):
    out, left = [], room
    for t, r in line:
        if cells(t) > left:
            cut = ""
            for c in t:
                if cells(cut + c) > left - 1:
                    break
                cut += c
            return out + [(cut + "…", r)] if left > 0 else out
        out.append((t, r))
        left -= cells(t)
    return out


def footer(s, plans, room, height=4, logos=False, now=None, parts=("model", "context", "speed", "place", "changes")):
    """→ (first line, columns, how many plans did not fit)."""
    now = now or time.time()
    plans = sorted(plans, key=lambda p: p[0].split("@")[0] != s["plan"])  # stable: only this CLI's plan moves
    if height == 1:  # a one-line footer: this CLI's own limits follow the session
        line = session(s, [], room, logos, parts)
        mine = plans[:1] if plans and plans[0][0].split("@")[0] == s["plan"] else []
        for part in [row for p, r in mine for row in rows(p, r, SMALL, logos, now, lead_plan=p)]:
            while part and not part[0][0].strip():
                part = part[1:]
            part = [(part[0][0].lstrip(), part[0][1])] + part[1:]
            if width(line) + 3 + width(part) <= room:
                line = line + [("   ", "")] + part
        return line, [], 0
    own = plans[0][0] if plans and plans[0][0].split("@")[0] == s["plan"] and "model" in parts else None
    columns, hidden = grid(plans, height - 1, room, logos, now, own)
    return session(s, columns, room, logos, parts), columns, hidden


def lines(first, columns, hidden=0):
    out = [first]
    for y in range(max([len(c) for c in columns] + [0])):
        line = []
        for x, c in enumerate(columns):
            line = line + (c[y] if y < len(c) else [])
            if x < len(columns) - 1:
                line = pad(line, sum(max(width(l) for l in d) + GAP for d in columns[:x + 1]))
        out.append(line)
    if hidden and len(out) > 1:
        out[-1] = out[-1] + [(f"  +{hidden}", "dim")]
    return out
