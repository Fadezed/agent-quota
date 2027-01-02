"""Fitting the footer into the terminal.

A line is a list of (text, role) pairs; what colour a role is gets decided later (paint.py), so the same
layout serves ANSI hosts and Codex's UI tree.

    row 1      the session you are in: model, speed, its own limits, context, folder
    below      every other agent on a row of its own, the same kind of thing under each other: model, speed, short
               window, long window, the rest

When there are more agents than rows, or no room for that, each plan becomes a block of stacked windows (grid).
Agents never move because of usage: people remember where each one is.
"""
import functools
import re
import time
import unicodedata

from .logos import DRAWN
from .plans import PLANS

GAP = 3
SOON = 3 * 86400  # a reset card that expires within this is worth using now
STALE = 1800     # a reading older than this is shown grey, with the time it was taken
WARN, LOW = 80, 95
WIDEST = 125     # the first row does not run far past the others, however wide the screen is


@functools.lru_cache(4096)  # the same few words are measured thousands of times per footer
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


def since(at, now):
    """When an old reading was taken: the time alone means today."""
    at, now = time.localtime(at), time.localtime(now)
    return "@" + time.strftime("%H:%M" if at[:3] == now[:3] else "%m-%d", at)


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
            out[0].append((" " + since(at, now), "warn"))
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
            line.append((" " + since(taken, now), "warn"))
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

    def attempt(style, keep, extra=False):
        def block(i, lead=0):
            lines = rows(*plans[i], style, logos, now, keep[i], lead, own)
            return with_cards(lines, *plans[i], style, logos, now, height, lead) if extra else lines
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
    for extra in (True, False) if held else (False,):  # with the reset cards, then without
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


def context(ctx, size, lead=3):
    """How full the conversation is. Blue while calm: this is not a limit."""
    line = [("ctx".rjust(lead) + " ", "sub")]
    if size:
        line += [(BAR[k] * n, r) for k, n, r in bar(ctx, size, "accent" if ctx < WARN else level(ctx)) if n] + [(" ", "")]
    return line + [(f"{round(ctx)}%".rjust(4 if size else 0), "accent" if ctx < WARN and not size else "text" if ctx < WARN else "bold:" + level(ctx))]


def place(s, parts):
    """Where this session works, longest first: folder, branch, changed lines."""
    here, project = (s.get("dir") or "").rstrip("/"), (s.get("project") or "").rstrip("/")
    inside, folder, branch, changes = [], [], [], []
    if "place" in parts and s.get("dir"):
        # only the folder and the last part of the branch: whole paths push everything else around
        folder = [(short(here.rpartition("/")[2] or "/", 24), "text")]
        if project and here.startswith(project + "/"):  # it has moved to a folder inside the one it was started in
            inside = [(short(project.rpartition("/")[2], 18) + ("/…/" if "/" in here[len(project) + 1:] else "/"), "sub")]
        if s.get("branch") and s["branch"] not in ("main", "master"):
            branch = [(" " + short(s["branch"].rpartition("/")[2], 18), "sub")]
    if "changes" in parts:
        changes = [(f" {sign}{s[k]}", role) for k, sign, role in (("added", "+", "ok"), ("removed", "-", "low")) if s.get(k)]
    out = []
    for kept in ((inside, folder, branch, changes), (inside, folder, branch), (inside, folder), (folder,), ()):
        line = [piece for part in kept for piece in part]
        out.append([(line[0][0].lstrip(), line[0][1])] + line[1:] if line else [])
    return out


def kinds(reading):
    """→ (the short window, the long one, the others): the first two have a column of their own, each a list of at most one."""
    brief, long, rest = [], [], []
    for w in reading.get("windows") or []:
        kind = brief if w["label"].endswith("h") else long if re.fullmatch(r"\d*[dw]|mo", w["label"]) else rest
        (kind if not kind else rest).append(w)
    if not brief:  # an account without a short window: the next one stands there
        brief, rest = rest[:1], rest[1:]
    if not long:
        long, rest = rest[:1], rest[1:]
    return brief, long, rest


def cell(w, taken, style, now, lead=2):
    """One window: how full it is and when it comes back."""
    old = now - taken >= STALE
    role = "dim" if old else level(w["used"])
    line = [(" " * (lead - cells(w["label"])) + w["label"] + " ", "sub")]
    if w.get("reset") and w["reset"] <= now:  # it has come back, and nobody has told us yet how much is used
        return line + ([(BAR["off"] * style.size, "track"), (" ", "")] if style.size else []) + [("   ↻", "dim")]
    if style.size:
        line += [(BAR[k] * n, r) for k, n, r in bar(w["used"], style.size, role) if n] + [(" ", "")]
    line.append((f"{w['used']}%".rjust(4), {"ok": "text", "dim": "dim"}.get(role, "bold:" + role)))
    at = stamp(w.get("reset"), style, now, w["used"])
    return line + ([(" " + at, "text" if w["used"] >= LOW and not old else "sub")] if at else [])


def record(plan, reading, style, logos, now, session=None, names=True, extra=True, third=True, leads=(2, 2, 3)):
    """One agent → its cells: who, speed, short window, long window, a third one or the context, the rest. The same kind of thing has the same place."""
    who = tag(plan, logos)
    name, effort = reading.get("model"), reading.get("effort")
    if session and session.get("account"):
        who = who + [(session["account"] + " ", "bold:accent")]
    if names and name:
        who = who + [(short(name, 22), "bold:text" if session else "text")] + ([(" " + effort, "sub")] if effort else [])
    elif names and logos and not session:  # nothing known about the model: at least say what this is
        who = who + [(PLANS.get(plan.split("@")[0], (plan[:12],))[0], "sub")]
    speed = [(f"{reading['speed']}".rjust(4), "text"), (" tok/s", "sub")] if reading.get("speed") else []
    brief, long, rest = kinds(reading)
    shown = rest if extra else [w for w in rest if w["used"] >= WARN]
    at = lambda w: w.get("at", reading["at"])
    cells_ = [who, speed] + [cell(k[0], at(k[0]), style, now, lead) if k else [] for k, lead in zip((brief, long), leads)]
    tail, slim = [], Style(style.size if third else 0, "need")
    ctx = session.get("context") if session else None
    if ctx is not None and not brief:  # no window at all for that place
        cells_[2], ctx = context(ctx, style.size, leads[0]), None
    parts = []
    for w in shown:  # no time when it is the one just before
        line = cell(w, at(w), slim, now, 0)
        if w["used"] >= LOW and long and w.get("reset") == long[0].get("reset") and len(line) > 2 and not line[-1][0].endswith(("%", "↻")):
            line = line[:-1]
        parts.append(line)
    if ctx is not None:
        parts.append(context(ctx, slim.size, 0))
    if not slim.size:
        parts = [[(piece.lstrip() if piece.endswith("%") else piece, role) for piece, role in line] for line in parts]
    if parts:
        label = cells(parts[0][0][0]) - 1
        cells_.append([(" " * (leads[2] - label), "")] + parts[0] if slim.size and leads[2] > label else parts[0])
    else:
        cells_.append([])
    for line in parts[1:]:
        tail += ([("  ", "")] if tail else []) + line
    if reading.get("balance") and not reading.get("windows"):
        b = reading["balance"]
        sign = {"USD": "$", "CNY": "¥", "EUR": "€"}.get(b["currency"], b["currency"] + " ")
        cells_[2] = [("   ", ""), (f"{sign}{b['amount']:.2f}", "dim" if now - reading["at"] >= STALE else "bad" if b["amount"] <= 0 else "money")]
    count, end = cards(reading, now)
    if count and extra:
        line = [("reset ", "sub"), (f"×{count}", "text")] + ([(" " + stamp(end, style, now, 100), "warn" if end - now < SOON else "sub")] if end else [])
        if cells_[4]:
            tail += ([("  ", "")] if tail else []) + line
        else:  # no third window: they take its place
            cells_[4] = ([(" " * (leads[2] - 5), "")] if slim.size and leads[2] > 5 else []) + line
    late = sorted({at(w) for w in brief + long + shown if now - at(w) >= STALE} | ({reading["at"]} if reading.get("balance") and now - reading["at"] >= STALE else set()))
    if late:
        tail += ([(" ", "")] if tail else []) + [(since(late[0], now), "warn")]
    return cells_ + [tail]


def join(records, tails=None):
    """Rows of cells → lines with every kind of cell under each other; kinds nobody has take no room."""
    wide = [max(width(r[i]) for r in records) for i in range(6)]
    out = []
    for n, r in enumerate(records):
        line = []
        for i, c in enumerate(r):
            if wide[i]:
                line = line + ([("  ", "")] if line else []) + (pad(c, wide[i]) if i < 5 else c)
        if tails and tails[n]:
            line = pad(line, sum(wide[:5]) + 2 * (sum(map(bool, wide[:5])) - 1) + (2 + width(r[5]) if r[5] else 0)) + [("  ", "")] + tails[n]
        while line and not line[-1][0].strip():
            line = line[:-1]
        out.append(line)
    return out


def table(s, plans, height, room, logos, now, parts):
    """What only this session has on the first row (context, folder, branch, changes), then one row per agent, this one first.
    With too few rows for that, the session shares the row of its agent. None when neither fits."""
    mine = plans[0] if plans and plans[0][0].split("@")[0] == s["plan"] else None
    others = plans[1:] if mine else plans
    if height < 2 and others:
        return None
    if "context" not in parts:
        s = {**s, "context": None}
    here = {**(mine[1] if mine else {"at": now}), "model": s.get("model") if "model" in parts else "", "effort": s.get("effort") if "model" in parts else "",
            "speed": s.get("speed") if "speed" in parts else None}
    apart = (s.get("context") is not None or place(s, parts)[0]) and height >= 2 + len(others) and (mine or here["model"] or here["speed"])
    mine_free = not apart and s.get("context") is not None and not kinds(here)[0]  # the context goes where the short window would be
    count = max(1, -(-len(others) // max(1, height - 1)))  # tables next to each other when there are more agents than rows
    deep = max(1, -(-len(others) // count))
    room_for = [max([3 if not i and mine_free else 2] + [cells(w["label"]) for r in [here] + [r for _, r in others] for w in kinds(r)[i]]) for i in (0, 1)]
    room_for.append(max([3] + [cells(w["label"]) for r in [here] + [r for _, r in others] for w in kinds(r)[2][:1]]))

    def attempt(own, style, names=True, speeds=True, extra=True, third=True, bare=()):
        """`own`: how much is given up of what only this session has."""
        first = record(s["plan"], {**here, **dict.fromkeys(bare)}, style, logos, now, {**s, "context": None} if apart else s, True, extra, third, room_for)
        rest = [record(p, r if speeds else {**r, "speed": None}, style, logos, now, None, names, extra, third, room_for) for p, r in others]
        if apart:
            most_ = min(room, WIDEST)
            head = context(s["context"], style.size) if s.get("context") is not None else []
            where = place(s, parts)[own]
            head = ([("   ", "")] if logos else []) + head + ([("   ", "")] if head and where else []) + where
            body = join([first] + rest)
            return (head, [body], 0) if width(head) <= most_ and max(map(width, body)) <= most_ else None
        groups = [rest[i:i + deep] for i in range(0, len(rest), deep)] or [[]]
        lines = join([first] + groups[0], [place(s, parts)[own]] + [[]] * len(groups[0]))
        columns = [lines[1:]] + [join(g) for g in groups[1:]] if others else []
        wide = sum(max(map(width, c)) for c in columns) + GAP * (len(columns) - 1)
        return (lines[0], columns, 0) if width(lines[0]) <= min(room, WIDEST) and wide <= room else None
    for most, options in (
            (2, dict(style=NORMAL)), (3, dict(style=DATED)), (3, dict(style=DATED, third=False)),
            (3, dict(style=SMALL)), (3, dict(style=SMALL, third=False)),
            *((most, dict(third=False, extra=False, **more)) for most, more in (
                (3, dict(style=SMALL)), (3, dict(style=SMALL, speeds=False)), (4, dict(style=SMALL, names=False, speeds=False)),
                (4, dict(style=TINY)), (4, dict(style=TINY, names=False, speeds=False)),
                (4, dict(style=TINY, names=False, speeds=False, bare=("speed", "effort"))),
                (4, dict(style=TINY, names=False, speeds=False, bare=("speed", "effort", "model")))))):
        for own in range(5 if apart else most + 1):
            done = attempt(own, **options)
            if done:  # the first row may be the wide one: take back what costs nothing
                for more in ("names", "speeds", "extra", "third"):
                    again = attempt(own, **{**options, more: True})
                    if again:
                        done, options = again, {**options, more: True}
                return done
    return None


def footer(s, plans, room, height=4, logos=False, now=None, parts=("model", "context", "speed", "place", "changes")):
    """→ (first line, columns, how many plans did not fit)."""
    now = now or time.time()
    plans = [(p, r) for p, r in plans if r.get("windows") or r.get("balance")]
    plans = sorted(plans, key=lambda p: p[0].split("@")[0] != s["plan"])  # stable: only this CLI's plan moves
    room = min(room, WIDEST) if height == 1 else room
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
    done = table(s, plans, height, room, logos, now, parts)
    if done:
        return done
    own = plans[0][0] if plans and plans[0][0].split("@")[0] == s["plan"] and "model" in parts else None
    columns, hidden = grid(plans, height - 1, room, logos, now, own)
    return session(s, columns, min(room, WIDEST), logos, parts), columns, hidden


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
