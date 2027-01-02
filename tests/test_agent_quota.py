"""python3 -m unittest discover tests"""
import atexit
import datetime
import fcntl
import http.server
import io
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp()
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
# A home of its own: no settings file, CLI or session log of whoever runs this is ever touched.
os.environ.update(HOME=os.path.join(TMP, "home"), XDG_CONFIG_HOME=os.path.join(TMP, "config"), AGENT_QUOTA_CACHE=os.path.join(TMP, "cache"), no_proxy="*")
os.makedirs(os.environ["HOME"])
sys.path.insert(0, os.path.join(ROOT, "src"))
from agent_quota import cli, hosts, layout, mcp, paint, setup, sources, speeds, store  # noqa: E402

for variable in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "COLUMNS", "AGENT_QUOTA_THEME", *(n for _, names, _ in sources.API.values() for n in names)):
    os.environ.pop(variable, None)
BIN = os.path.join(TMP, "bin")  # the only CLIs the tests can find are the ones they put here
os.makedirs(BIN)
sources.path = lambda: BIN
look_up = socket.getaddrinfo


def nobody_outside(host, *args, **more):
    """A test that would ask a vendor for real fails instead."""
    if host not in ("127.0.0.1", "localhost"):
        raise AssertionError(f"a test wanted to ask {host}")
    return look_up(host, *args, **more)


socket.getaddrinfo = nobody_outside



def forget():
    """What one process may remember between two draws."""
    for remembered in (cli.processes, paint.ghostty, paint.system):
        remembered.forget()


NOW = time.time()
speeds.logs = lambda plan_, folder: []


def flat(line):
    return "".join(t for t, _ in line)


def w(label, used, hours=2):
    return {"id": label, "label": label, "used": used, "reset": int(NOW + hours * 3600)}


def read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def plan(*windows, **more):
    return {"windows": list(windows), "at": NOW, **more}


MANY = [("claude", plan(w("5h", 34), w("7d", 71, 55), w("Fable", 14, 34), model="Opus 5.6", effort="high")),
        ("codex", plan(w("5h", 60, 3), w("7d", 9, 150), model="GPT-6.2-Sol", effort="medium")), ("agy", plan(w("5h", 28, 3), w("7d", 60, 26), model="Gemini 4 Neon")), ("copilot", plan(w("mo", 82, 140))), ("cursor", plan(w("mo", 44, 140))),
        ("kimi", plan(w("5h", 100, 2), w("7d", 40, 70))), ("glm", plan(w("5h", 12, 2), w("7d", 33, 90))),
        ("deepseek", plan(balance={"amount": 12.4, "currency": "USD"})), ("qwen", plan(w("5h", 5), w("7d", 52, 90))),
        ("minimax", plan(w("5h", 97, 1), w("7d", 33, 90), model="A model with a very long name indeed", effort="xhigh")), ("grok", plan(w("7d", 22, 90))), ("openrouter", plan(balance={"amount": 3.1, "currency": "USD"}))]
SESSION = {"plan": "claude", "model": "Opus 5.6", "effort": "high", "context": 41, "dir": "/a/very/long/way/down/shop-checkout-service",
           "branch": "me/shop/checkout-page", "added": 682, "removed": 0, "speed": 85, "account": "work"}


class Layout(unittest.TestCase):
    def fits(self, height):
        for count in range(0, 13):
            for room in range(20, 221, 7):
                for logos in (True, False):
                    out = layout.lines(*layout.footer(SESSION, MANY[:count], room, height, logos, NOW))
                    self.assertLessEqual(len(out), height)
                    for line in out:
                        self.assertLessEqual(layout.width(line), room, (count, room, logos, height, flat(line)))

    # one test per height, so that they can run next to each other
    def test_always_fits_1(self):
        self.fits(1)

    def test_always_fits_2(self):
        self.fits(2)

    def test_always_fits_3(self):
        self.fits(3)

    def test_always_fits_4(self):
        self.fits(4)

    def test_always_fits_6(self):
        self.fits(6)

    def test_running_out_is_never_folded_before_calm(self):
        for room in range(40, 200, 5):
            first, columns, hidden = layout.footer(SESSION, MANY, room, logos=False, now=NOW)
            if hidden and hidden < 8:
                self.assertIn("100%", " ".join(flat(l) for c in columns for l in c), room)

    def test_bar_has_no_hole(self):
        for used in range(0, 101):
            for size in (5, 8, 10):
                parts = layout.bar(used, size, "ok")
                self.assertEqual(sum(n for _, n, _ in parts), size)
                self.assertEqual(parts[0][1] == 0, used == 0)
                self.assertEqual(parts[0][1] == size, used == 100)

    def test_reset_cards(self):
        def drawn(count, *hours, room=170, height=4, host="claude"):
            codex = plan(w("5h", 60, 3), w("7d", 9, 150), cards={"count": count, "ends": [NOW + h * 3600 for h in hours]})
            return layout.lines(*layout.footer({**SESSION, "plan": host}, [MANY[0], ("codex", codex), MANY[2]], room, height, True, NOW))
        day = time.strftime("%m-%d", time.localtime(NOW + 400 * 3600))
        self.assertIn("reset ×2 " + day, flat(drawn(2, 400, 900)[2]))
        for hours, role in ((30, "warn"), (400, "sub")):  # the date of the card is the last one in its row
            self.assertEqual([r for t, r in drawn(1, hours)[2] if "-" in t][-1], role)
        self.assertNotIn("reset", " ".join(map(flat, drawn(0))))
        self.assertNotIn("reset", " ".join(map(flat, drawn(1, -5))))  # expired since we last asked
        self.assertIn("×1", " ".join(map(flat, drawn(2, -5, 400))))
        self.assertIn("×3", " ".join(map(flat, drawn(3))))  # a count without dates
        self.assertIn("reset ×2 " + day, flat(drawn(2, 400, height=3, host="codex")[0]))
        many = [MANY[0], ("codex", plan(w("5h", 60, 3), w("7d", 9, 150), cards={"count": 2, "ends": [NOW + 400 * 3600] * 2}))] + MANY[2:9]
        self.assertIn("×2", " ".join(flat(l) for l in layout.lines(*layout.footer(SESSION, many, 190, 5, True, NOW))))  # stacked blocks have them too
        for room in range(20, 200):
            for height in (1, 2, 3, 4):
                for line in drawn(2, 400, room=room, height=height):
                    self.assertLessEqual(layout.width(line), room)

    def test_one_row_per_agent_and_one_column_per_kind(self):
        plans = [MANY[0], ("codex", {**MANY[1][1], "speed": 37}), ("agy", {**MANY[2][1], "speed": 153}), MANY[3]]

        def drawn(room, height=4, host="claude", **more):
            return [flat(l) for l in layout.lines(*layout.footer({**SESSION, "plan": host, **more}, plans, room, height, False, NOW))]
        top, *rows = drawn(200, 5)
        self.assertEqual(top.split()[0], "ctx")  # only what this session has
        self.assertTrue(top.endswith("41%   shop-checkout-service checkout-page +682"), top)
        self.assertEqual(len(rows), 4)
        for row, inside in zip(rows, (("Opus 5.6 high", "85 tok/s", "34%"), ("GPT-6.2-Sol medium", "37 tok/s"), ("Gemini 4 Neon", "153 tok/s"), ("copilot", "82%"))):
            for text in inside:
                self.assertIn(text, row)
            self.assertNotIn("ctx", row)
        for kind, of in (("tok/s", 3), ("5h ", 3), ("7d ", 3)):
            self.assertEqual(len({r.index(kind) for r in rows if kind in r}), 1, (kind, rows))
            self.assertEqual(sum(kind in r for r in rows), of)
        self.assertEqual(rows[3].index("mo "), rows[0].index("7d "))
        self.assertNotIn("tok/s", drawn(200, 5, speed=None)[1])
        self.assertEqual([top] + rows, drawn(400, 5))  # a wide screen does not stretch it
        self.assertEqual(len(drawn(200, 5, context=None, dir="", added=0)), 4)  # nothing to say about the session: no empty row
        plans[0] = ("claude", plan(w("7d", 71, 55), w("Fable", 14, 34)))  # no short window: the third one takes its place
        rows = drawn(200, 5)[1:]
        self.assertEqual((rows[0].index("Fable ") + 3, rows[0].index("7d ")), (rows[1].index("5h "), rows[1].index("7d ")))
        rows = drawn(200, 4)  # one row too few: the session shares the row of its agent
        self.assertEqual(len(rows), 4)
        for text in ("Opus 5.6 high", "85 tok/s", "Fable ", "ctx ", "41%", "shop-checkout-service"):
            self.assertIn(text, rows[0])
        self.assertLessEqual(len(rows[0]), layout.WIDEST)
        plans[0] = ("claude", plan(w("7d", 71, 55)))  # and no third one: the context
        rows = drawn(200, 4)
        self.assertEqual((rows[0].index("ctx ") + 1, rows[0].index("7d ")), (rows[1].index("5h "), rows[1].index("7d ")))
        plans[0] = MANY[0]
        self.assertIn("85 tok/s", drawn(200, 3, "codex")[0])  # Codex: three rows
        self.assertEqual(len(drawn(260, 3, "codex")), 3)
        for number in ("GPT-6.2-Sol", "37 tok/s", "34%", "60%", "41%"):
            self.assertIn(number, " ".join(drawn(80)))
        narrow = " ".join(drawn(62))  # speeds go first, then names, before any number does
        self.assertNotIn("tok/s", narrow)
        self.assertIn("GPT-6.2-Sol", narrow)
        narrow = " ".join(drawn(45))
        self.assertNotIn("GPT", narrow)
        for number in ("34%", "71%", "60%", "9%", "82%", "41%"):
            self.assertIn(number, narrow)

    def test_current_cli_leads_and_the_rest_stay(self):
        first, columns, _ = layout.footer({**SESSION, "plan": "agy"}, MANY[:4], 200, logos=False, now=NOW)
        self.assertIn("28%", flat(first))
        self.assertEqual([flat(l).split()[0] for l in columns[0]], ["claude", "codex", "copilot"])
        _, columns, _ = layout.footer({**SESSION, "plan": "agy"}, MANY[:9], 200, logos=False, now=NOW)  # more agents than rows
        self.assertEqual([flat(l).split()[0] for c in columns for l in c], ["claude", "codex", "copilot", "cursor", "kimi", "glm", "deepseek", "qwen"])

    def test_a_window_too_many_does_not_shrink_the_rest(self):
        plans = [("codex", plan(w("5h", 60), w("7d", 9, 140))), ("claude", plan(w("5h", 34), w("7d", 71, 55), w("Fable", 14, 34)))]
        _, columns, _ = layout.footer({**SESSION, "plan": "codex"}, plans, 112, 3, now=NOW)
        self.assertIn(layout.BAR["on"], flat(columns[0][1]))
        self.assertIn("71%", flat(columns[0][1]))

    def test_one_line_hosts(self):
        first, columns, _ = layout.footer({**SESSION, "account": None, "speed": None, "dir": "", "added": 0}, MANY[:3], 120, 1, now=NOW)
        self.assertEqual(columns, [])
        self.assertIn("41%   5h ", flat(first))
        self.assertIn("   7d ", flat(first))

    def test_fits_whatever_windows_the_account_has(self):
        shapes = ([w("5h", 34, 2), w("7d", 71, 55), w("Fable", 14, 34)], [w("5h", 34, 2), w("7d", 71, 55)], [w("7d", 71, 55), w("Fable", 14, 34)], [w("7d", 71, 55)], [])
        for windows in shapes:
            plans = [("claude", plan(*windows)), *MANY[1:3]]
            for room in range(42, 260, 9):
                rows = [flat(r) for r in layout.lines(*layout.footer(SESSION, plans, room, now=NOW))]
                self.assertLessEqual(max(map(len, rows)), min(room, layout.WIDEST), (windows, room))
                for number in ["41%", "60%", "9%", "28%"] + [f"{x['used']}%" for x in windows if x["label"] != "Fable"]:
                    self.assertIn(number, " ".join(rows), (windows, room))

    def test_a_third_window_that_came_back_says_so(self):
        gone = [w("5h", 5), {**w("7d", 97), "reset": int(NOW - 60)}, {**w("Fable", 96), "reset": int(NOW - 60)}]
        rows = layout.lines(*layout.footer(SESSION, [("claude", plan(*gone))], 200, 5, now=NOW))
        self.assertEqual(flat(rows[1]).count("↻"), 2)

    def test_path_is_only_the_folder(self):
        first = flat(layout.footer({**SESSION, "dir": "/way/down/shop"}, MANY[1:3], 200, now=NOW)[0])
        self.assertIn("shop checkout-page +682", first)
        self.assertNotIn("way", first)
        self.assertNotIn("-0", first)
        self.assertNotIn("main", flat(layout.footer({**SESSION, "branch": "main"}, MANY[:3], 200, now=NOW)[0]))

    def test_states(self):
        old = {**plan(w("5h", 50)), "at": NOW - 4000}
        gone = plan({**w("5h", 99), "reset": int(NOW - 60)})
        self.assertIn("@", flat(layout.rows("codex", old, layout.FULL, False, NOW)[0]))
        text = flat(layout.rows("codex", gone, layout.FULL, False, NOW)[0])
        self.assertIn("↻", text)
        self.assertNotIn("99", text)
        self.assertIn("$12.40", flat(layout.rows(*MANY[7], layout.FULL, False, NOW)[0]))

    def test_theme_is_never_a_wrong_guess(self):
        def pick(env, system="light", ghostty="", theme="auto"):
            forget()
            def run(cmd, **_):
                if cmd[-1] == "+show-config":
                    if not ghostty:
                        raise OSError
                    return mock.Mock(stdout=ghostty)
                return mock.Mock(stdout="Dark\n" if system == "dark" else "")
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(paint.subprocess, "run", run), mock.patch.object(paint.sys, "platform", "darwin"):
                return paint.theme({**store.DEFAULTS, "theme": theme})
        g = {"TERM_PROGRAM": "ghostty"}
        self.assertEqual(pick(g, ghostty="theme = Catppuccin Mocha\nbackground = #1e1e2e\n"), "dark")  # dark terminal, light system
        self.assertEqual(pick(g, system="dark", ghostty="background = #eff1f5\n"), "light")
        self.assertEqual(pick(g, system="dark", ghostty="theme = light:A,dark:B\nbackground = #eff1f5\n"), "dark")
        self.assertEqual(pick(g), "mid")
        self.assertEqual(pick({}), "mid")
        self.assertEqual(pick({"COLORFGBG": "15;0"}, system="dark", theme={"default": ["dark"]}), "dark")
        self.assertEqual(pick({"COLORFGBG": "0;15"}), "light")
        self.assertEqual(pick({"COLORFGBG": "0;15"}, system="dark"), "mid")
        self.assertEqual(pick({"TERM_PROGRAM": "Kaku", "COLORFGBG": "0;15"}, system="dark", theme={"Kaku": "system"}), "dark")

    def test_codex_takes_the_theme_of_the_terminals_it_is_open_in(self):
        ps = "\n".join(("1 0 ?? /sbin/launchd", "10 1 ?? /Applications/Ghostty.app/Contents/MacOS/ghostty", "11 10 ttys001 /usr/bin/login", "12 11 ttys001 -zsh",
                        "13 12 ttys001 /Applications/Some App/codex", "20 1 ?? /Applications/Kaku.app/Contents/MacOS/kaku-gui", "21 20 ttys002 -zsh",
                        "30 1 ?? /opt/codex"))

        def seen(ps):
            forget()

            def run(cmd, **_):
                return mock.Mock(stdout=ps if cmd[0] == "ps" else "background = #1e1e2e\n" if cmd[-1] == "+show-config" else "")
            with mock.patch.dict(os.environ, {"TERM_PROGRAM": "Kaku", "COLORFGBG": "0;15"}), mock.patch.object(paint.subprocess, "run", run), \
                    mock.patch.object(paint.sys, "platform", "darwin"):
                where = cli.terminals("codex")
                return where, cli.looks({**store.DEFAULTS, "theme": {"Kaku": "system", "default": "auto"}}, where)[0]
        self.assertEqual(seen(ps), ({"ghostty"}, "dark"))  # not the light of the window the background process came from
        self.assertEqual(seen(ps + "\n22 21 ttys002 codex"), ({"ghostty", "Kaku"}, "mid"))  # one tree for both: what reads on both
        self.assertEqual(seen(ps.replace("ttys001 /Applications/Some", "?? /Applications/Some")), ({""}, "mid"))

    def test_codex_tree(self):
        first, columns, hidden = layout.footer({**SESSION, "plan": "codex"}, MANY, 220, now=NOW)
        tree = paint.tree(first, columns, hidden, "mid", lambda c, i: c)
        self.assertLessEqual(paint.nodes(tree), 256)
        self.assertLess(len(json.dumps(tree)), 65536)


    def test_amber_from_80_and_red_from_95(self):
        self.assertEqual([layout.level(u) for u in (79, 80, 94, 95, 100)], ["ok", "warn", "warn", "low", "low"])

    def test_codex_draws_all_day_without_asking_the_system_each_time(self):
        asked = []

        def run(cmd, **more):
            asked.append(cmd[0])
            return mock.Mock(stdout="10 1 ?? /Applications/Ghostty.app/Contents/MacOS/ghostty\n11 10 ttys001 codex\n" if cmd[0] == "ps" else "background = #1e1e2e\n")
        forget()
        with mock.patch.object(subprocess, "run", run), mock.patch.object(cli, "width_of", lambda tty: 100), mock.patch.object(time, "monotonic") as clock:
            for clock.return_value in range(100, 109):
                mcp.footer({"thread": {"model": "gpt-6.2-sol"}})
            first = list(asked)
            clock.return_value = 200
            mcp.footer({"thread": {"model": "gpt-6.2-sol"}})
        self.assertEqual(first.count("ps"), 1)
        self.assertEqual(asked.count("ps"), 2)  # a window opened since then is seen

    def test_claude_code_gets_no_line_it_would_cut(self):
        """It keeps four columns at the end for itself."""
        d = {"model": {"display_name": "Opus 5.6"}, "effort": {"level": "high"}, "workspace": {"current_dir": "/a/shop"}}
        for columns in range(50, 140):
            with mock.patch.object(hosts, "plans", lambda config, host: MANY[:3]), mock.patch.object(cli, "wake"), mock.patch.dict(os.environ, {"COLUMNS": str(columns)}), \
                    mock.patch("sys.stdin", io.StringIO(json.dumps(d))), mock.patch("sys.stdout", io.StringIO()) as out:
                cli.render("claude")
            for line in re.sub(r"\x1b\[[0-9;]*m", "", out.getvalue()).split("\n"):
                self.assertLessEqual(layout.cells(line), columns - 4, line)

    def test_codex_gets_a_tree_it_takes(self):
        full = plan(w("5h", 81, 2), w("7d", 82, 70), w("mo", 83, 300), w("Fable", 84, 80), at=int(NOW) - 7200, model="A model", effort="high", speed=40)
        many = [(p, full) for p, _ in MANY]
        with mock.patch.object(hosts, "plans", lambda config, host: many), mock.patch.object(cli, "screen", lambda p=None: 400), \
                mock.patch.object(store, "config", lambda: {**store.DEFAULTS, "rows": 9}), mock.patch.dict(hosts.ROWS, {"codex": 9}):
            size = lambda: paint.nodes(mcp.footer({"thread": {"model": "gpt-6.2-sol"}}))
            self.assertLessEqual(size(), 256)
            with mock.patch.object(mcp, "NODES", 10 ** 6):
                self.assertGreater(size(), 256)  # or this test says nothing

    def test_every_draw_has_the_numbers_read_again(self):
        ask = {"uri": mcp.URI, "_meta": {}}
        for broken in (False, True):
            draw = mock.Mock(side_effect=OSError("no")) if broken else mock.DEFAULT
            with mock.patch.object(cli, "wake") as wake, mock.patch.object(cli, "draw", draw if broken else cli.draw), \
                    mock.patch("sys.stdin", io.StringIO("{}")), mock.patch("sys.stdout", io.StringIO()):
                cli.run(["render", "--host", "claude"])
                self.assertEqual(wake.call_count, 1, "render")
                try:
                    mcp.answer("resources/read", ask)
                except OSError:
                    self.assertTrue(broken)
                self.assertEqual(wake.call_count, 2, "mcp")

    def test_an_old_reading_says_which_day(self):
        at = lambda day, hour, minute=0: time.mktime((2027, 1, day, hour, minute, 0, 0, 0, -1))
        self.assertEqual([layout.since(at(2, 7, 30), at(2, 9)), layout.since(at(1, 9, 30), at(2, 9)), layout.since(at(1, 22), at(2, 8))], ["@07:30", "@01-01", "@01-01"])

    def test_one_window_older_than_the_rest_goes_alone(self):
        for days, left in ((6, ["5h", "Fable"]), (8, ["5h"])):
            store.save("claude", plan(w("5h", 34), {**w("Fable", 14), "at": int(NOW) - days * 86400}))
            self.assertEqual([x["label"] for x in dict(hosts.plans({**store.DEFAULTS, "models": False}, "codex"))["claude"]["windows"]], left)
        os.remove(os.path.join(store.CACHE, "plans", "claude.json"))

    def test_a_new_session_has_used_nothing_yet(self):
        new = {"context_window": {"current_usage": {"input_tokens": 0}, "displayed_context_limit": 200000}}
        self.assertEqual(hosts.plain("qoder", new)["context"], 0)
        self.assertIsNone(hosts.plain("qoder", {"context_window": {"displayed_context_limit": 200000}})["context"])


class Speeds(unittest.TestCase):
    """Only times, token counts and names are read, from the shapes each CLI writes."""

    def log(self, name, entries):
        path = os.path.join(TMP, "logs", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.writelines((e if isinstance(e, str) else json.dumps(e)) + "\n" for e in entries)
        return path

    def at(self, seconds):
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(1_790_000_000 + seconds)) + ".500Z"

    def test_claude(self):
        def said(at, tokens, message="m1", **more):
            return {"type": "assistant", "timestamp": self.at(at), "effort": "high", "message": {"id": message, "model": "claude-opus-5-6", "usage": {"output_tokens": tokens}}, **more}
        asked = {"type": "user", "timestamp": self.at(0), "message": {"content": "hi"}}
        path = self.log("claude.jsonl", [asked, said(4, 900), said(10, 900), said(11, 20, "m2"), said(12, 5000, "m3", isSidechain=True), "{broken"])
        self.assertEqual(speeds.of("claude", path), {"speed": 90, "model": "claude-opus-5-6", "effort": "high"})

    def codex(self, *replies, junk=0):
        out = [{"timestamp": self.at(0), "type": "turn_context", "payload": {"effort": "high"}}]
        for start, end, tokens in replies:
            out += [{"timestamp": self.at(start), "ordinal": 1, "type": "response_item", "payload": {"type": "custom_tool_call_output", "output": "x" * junk}},
                    {"timestamp": self.at(end), "ordinal": 2, "type": "token_usage_record", "payload": {"model": "gpt-6.3-astra", "usage": {"output_tokens": tokens}}}]
        return out

    def test_codex(self):
        short = self.log("codex.jsonl", self.codex((0, 10, 400)) + [json.loads(json.dumps(e).replace("astra", "sol")) for e in self.codex((12, 13, 20))])
        self.assertEqual([speeds.of("codex", short)[k] for k in ("speed", "model")], [None, "gpt-6.3-sol"])  # too short for a speed, but it is another model
        self.assertEqual(speeds.of("codex", self.log("codex.jsonl", self.codex((0, 10, 400), (12, 22, 600), (23, 24, 50)))),
                         {"speed": 60, "model": "gpt-6.3-astra", "effort": "high"})
        big = self.log("codex-big.jsonl", self.codex((0, 10, 400), (12, 22, 600)) + [{"timestamp": self.at(30), "type": "response_item", "payload": {"type": "message", "x": "y" * 500_000}}])
        self.assertEqual(speeds.of("codex", big)["speed"], 60)  # one line longer than the first look
        with open(big, "a", encoding="utf-8") as f:  # caught in the middle of writing the next one
            f.write('{"timestamp": "x", "type": "token_usage_record", "payl')
        self.assertEqual(speeds.of("codex", big)["speed"], 60)
        odd = self.log("odd.jsonl", ["[1]", "null", {"type": "user", "timestamp": 1e400}, {"type": "assistant", "timestamp": [], "message": 3}])
        for plan in speeds.READ:
            self.assertEqual(speeds.of(plan, odd), {})

    def test_agy(self):
        def step(at, tokens=None):
            return {"type": "PLANNER_RESPONSE" if tokens else "GENERIC", "created_at": self.at(at), **({"output_tokens": tokens, "model": "gemini-4-neon-high"} if tokens else {})}
        path = self.log("agy.jsonl", [step(0, 1500), step(10), step(11, 4000)])
        os.utime(path, (1_790_000_031.5,) * 2)
        self.assertEqual(speeds.of("agy", path), {"speed": 200, "model": "gemini-4-neon", "effort": "high"})  # the last one ends with the file
        path = self.log("agy.jsonl", [step(0, 1500), step(10), step(11, 150), step(12)])
        away = self.log("agy.jsonl", [step(0, 1500), step(10), step(11, 4000), {"type": "USER_INPUT", "created_at": self.at(9000)}])
        self.assertEqual(speeds.of("agy", away)["speed"], 150)  # who knows when that one ended
        path = self.log("agy.jsonl", [step(0, 1500), step(10), step(11, 150), step(12)])
        self.assertEqual(speeds.of("agy", path)["speed"], 150)  # whole seconds say nothing about a reply of one second

    def test_the_others(self):
        ms = lambda at: 1_790_000_000_000 + at * 1000
        self.assertEqual(speeds.of("copilot", self.log("copilot.jsonl", [
            {"type": "assistant.turn_start", "timestamp": self.at(0), "data": {"turnId": "1"}},
            {"type": "assistant.message", "timestamp": self.at(5), "data": {"outputTokens": 500, "model": "gpt-6.2-sol"}}])), {"speed": 100, "model": "gpt-6.2-sol", "effort": ""})
        self.assertEqual(speeds.of("qwen", self.log("qwen.jsonl", [
            {"type": "tool_result", "timestamp": self.at(0)},
            {"type": "assistant", "timestamp": self.at(4), "model": "qwen4-coder", "usageMetadata": {"candidatesTokenCount": 200}}])), {"speed": 50, "model": "qwen4-coder", "effort": ""})
        self.assertEqual(speeds.of("kimi", self.log("kimi.jsonl", [
            {"type": "llm.request", "time": ms(0)}, {"type": "context.append_loop_event", "time": ms(1)},
            {"type": "usage.record", "time": ms(10), "model": "kimi-k3", "usage": {"output": 300}}])), {"speed": 30, "model": "kimi-k3", "effort": ""})

    def test_odd_logs_cost_only_the_number(self):
        for plan_ in speeds.READ:
            for odd in ([], ["{}"], ["[]", "null", "7"], ['{"type": "assistant", "timestamp": 5}'], ['{"type":"token_usage_record"}'], ["\x00"]):
                self.assertEqual(speeds.of(plan_, self.log("odd.jsonl", odd)), {}, (plan_, odd))
            self.assertEqual(speeds.of(plan_, os.path.join(TMP, "nothing")), {})

    def test_only_while_it_works_and_the_model_is_remembered(self):
        path = self.log("run.jsonl", self.codex((0, 10, 400)))
        store.save("codex", {"windows": [w("5h", 1)]})
        store.write(os.path.join(store.CACHE, "models.json"), {"codex": ["GPT-6.2-Sol", "low"]})
        with mock.patch.object(speeds, "logs", lambda plan_, folder: [path] if plan_ == "codex" else []), mock.patch.object(speeds, "SHARED", 0), \
                mock.patch.object(speeds, "OLD", 1e9):
            got = dict(hosts.plans(store.DEFAULTS, "claude"))["codex"]
            self.assertEqual((got["speed"], got["model"], got["effort"]), (40, "GPT-6.3-Astra", "high"))
            self.assertEqual(store.models()["codex"], ("gpt-6.3-astra", "high"))
            quiet = {**store.DEFAULTS, "session": ["model"]}
            self.assertIsNone(dict(hosts.plans(quiet, "claude"))["codex"]["speed"])
            os.utime(path, (time.time() - speeds.FRESH - 5,) * 2)
            got = dict(hosts.plans(store.DEFAULTS, "claude"))["codex"]
            self.assertEqual((got["speed"], got["model"]), (None, "GPT-6.3-Astra"))
            os.utime(path)
            with mock.patch.object(speeds, "SHARED", 60):  # the next terminal takes the answer of this one
                first = speeds.running("codex")
                with mock.patch.object(speeds, "newest", side_effect=AssertionError):
                    self.assertEqual((first["speed"], speeds.running("codex")), (40, first))
            with mock.patch.object(speeds, "OLD", 900):  # someone wrote to it again: hours later that is not its speed
                self.assertEqual(speeds.running("codex"), {})
        self.assertEqual(hosts.spoken("gemini-4-neon"), "Gemini 4 Neon")


class Sources(unittest.TestCase):
    """The answers below are the shapes the vendors document or their own CLIs read."""

    def pairs(self, windows):
        return [(x["label"], x["used"]) for x in windows]

    def test_claude(self):
        now = datetime.datetime(2026, 12, 26, 12, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
        text = ("Current session: 6% used · resets 3:40pm (Asia/Shanghai)\n"
                "Current week (all models): 45% used · resets Dec 27 at 11pm (Asia/Shanghai)\n"
                "Current week (Fable 5): 16% used · resets Jan 2 at 9:30am (Asia/Shanghai)\n")
        got = sources.claude_windows(text, now)
        self.assertEqual(self.pairs(got), [("5h", 6), ("7d", 45), ("Fable", 16)])
        self.assertEqual([x["reset"] for x in got], [sources.when(t) for t in
                         ("2026-12-26T15:40:00+08:00", "2026-12-27T23:00:00+08:00", "2027-01-02T09:30:00+08:00")])

    def test_codex_cards(self):
        got = sources.codex_cards({"rateLimitResetCredits": {"availableCount": 2, "credits": [
            {"id": "b", "status": "available", "expiresAt": 4200000000}, {"id": "a", "status": "available", "expiresAt": 4100000000},
            {"id": "c", "status": "redeemed", "expiresAt": 4150000000}, {"id": "d", "status": "available", "expiresAt": 1700000000}]}})
        self.assertEqual(got, {"count": 2, "ends": [4100000000, 4200000000]})
        self.assertEqual(sources.codex_cards({"rateLimitResetCredits": {"availableCount": 1, "credits": None}}), {"count": 1, "ends": []})
        self.assertEqual(sources.codex_cards({}), {"count": 0, "ends": []})
        store.save("codex", {"windows": [w("5h", 1)], "cards": got})
        hosts.merge("codex", [w("5h", 2)], "cards")  # Codex's own footer payload has no cards: they stay
        self.assertEqual(store.readings()["codex"]["cards"], got)

    def test_codex_both_spellings(self):
        a = {"primary": {"usedPercent": 60, "windowDurationMins": 300, "resetsAt": 1798265498}, "secondary": {"usedPercent": 9, "windowDurationMins": 10080}}
        b = {"primary_limit": {"used_percent": 60, "window_minutes": 300}, "secondary_limit": {"used_percent": 9, "window_minutes": 10080}}
        for x in (a, b):
            self.assertEqual(self.pairs(sources.codex_windows(x)), [("5h", 60), ("7d", 9)])
        self.assertEqual(self.pairs(sources.codex_windows({"primary": {"usedPercent": 3, "windowDurationMins": 10080}})), [("7d", 3)])

    def test_agy(self):
        got = sources.agy_windows({"gemini-5h": {"remaining_fraction": 0.72, "reset_time": "2026-12-26T06:54:41Z"}, "gemini-weekly": {"remaining_fraction": 0.4},
                                   "3p-5h": {"remaining_fraction": 1}, "3p-weekly": {"remaining_fraction": 0.5}})
        self.assertEqual(self.pairs(got), [("5h", 28), ("7d", 60), ("3p 7d", 50)])

    def test_kimi_new_and_old(self):
        new = {"usages": {"limit_5h": {"used_ratio": 0.625}, "limit_7d": {"used_ratio": 0.125, "reset_time": "2026-09-20T00:00:00Z"}, "limit_month_total": {"used_ratio": 0.0056}}}
        old = {"limits": [{"window": {"duration": 300, "timeUnit": "TIME_UNIT_MINUTE"}, "detail": {"limit": "100", "used": "25", "remaining": "75"}}],
               "usage": {"limit": "2048", "remaining": "1024"}}
        self.assertEqual(self.pairs(sources.kimi_windows(new)), [("5h", 62), ("7d", 12), ("mo", 1)])
        self.assertEqual(self.pairs(sources.kimi_windows(old)), [("5h", 25), ("7d", 50)])

    def test_glm(self):
        got = sources.glm_windows({"data": {"limits": [
            {"type": "TIME_LIMIT", "unit": 5, "percentage": 3, "nextResetTime": 1798761600000},
            {"type": "TOKENS_LIMIT", "unit": 6, "number": 7, "percentage": 33, "nextResetTime": 1798500000000},
            {"type": "TOKENS_LIMIT", "unit": 3, "number": 5, "percentage": 12}]}})
        self.assertEqual(self.pairs(got), [("5h", 12), ("7d", 33), ("mcp", 3)])
        self.assertEqual(got[1]["reset"], 1798500000)

    def test_minimax(self):
        got = sources.minimax_windows({"model_remains": [{"model_name": "general", "current_interval_used_percent": "8%", "end_time": 1798265498000,
                                                          "current_weekly_used_percent": "20%", "current_weekly_status": 3}]})
        self.assertEqual(self.pairs(got), [("5h", 8)])

    def test_balances_and_keys(self):
        with mock.patch.object(sources, "get", return_value={"balance_infos": [{"currency": "CNY", "total_balance": "110.00"}]}) as get:
            self.assertEqual(sources.deepseek("k"), {"balance": {"amount": 110.0, "currency": "CNY"}})
            self.assertEqual(get.call_args[0], ("https://api.deepseek.com/user/balance", {"Authorization": "Bearer k"}))
        with mock.patch.object(sources, "get", side_effect=[sources.Refused(), {"data": {"available_balance": 5.5}}]):
            self.assertEqual(sources.moonshot("k"), {"balance": {"amount": 5.5, "currency": "USD"}})
        with mock.patch.object(sources, "get", return_value={"quota": {"total_credits": 200, "used_credits": 50}, "period": {"end_at": "2027-01-01 00:00:00"}}):
            self.assertEqual(self.pairs(sources.mimo("k")["windows"]), [("mo", 25)])
        with mock.patch.object(sources, "get", return_value={"data": {"limit": 10, "limit_remaining": 4, "limit_reset": "monthly"}}):
            self.assertEqual(self.pairs(sources.openrouter("k")["windows"]), [("mo", 60)])

    def test_copilot(self):
        def answer(snapshots):
            return json.dumps({"quota_reset_date": "2027-01-01", "quota_snapshots": snapshots})
        free = {"premium_interactions": {"has_quota": False, "entitlement": 0, "percent_remaining": 100}, "chat": {"entitlement": 200, "percent_remaining": 99.5},
                "completions": {"entitlement": 2000, "percent_remaining": 40}}
        paid = {"premium_interactions": {"entitlement": 300, "percent_remaining": 18}, "chat": {"unlimited": True}, "completions": {"unlimited": True}}
        for data, want in ((free, [("chat", 0), ("code", 60)]), (paid, [("mo", 82)])):
            with mock.patch.object(sources, "run", return_value=answer(data)):
                self.assertEqual(self.pairs(sources.copilot()["copilot"]["windows"]), want)

    def test_doubao(self):
        coding = {"product": "coding-plan", "subscribed": True, "updated_at": 1784191193000, "periods": [
            {"label": "session", "percent": 7.48, "reset_at": "2026-07-16T19:12:07+08:00"}, {"label": "weekly", "percent": 2.71}, {"label": "monthly", "percent": 1.36, "reset_at": 1784191193000}]}
        agent = {"product": "agent-plan", "subscribed": True, "periods": [{"label": "5h", "total": 2000, "percent": 0}, {"label": "weekly", "used": 2009.33, "total": 7000, "percent": 28.7}]}
        self.assertEqual([(x["label"], x["used"], x["reset"]) for x in sources.doubao_windows({"items": [agent, coding]})],
                         [("5h", 7, 1784200327), ("7d", 3, None), ("mo", 1, 1784191193), ("agent 7d", 29, None)])
        self.assertEqual([x["label"] for x in sources.doubao_windows({"items": [agent, {**coding, "subscribed": False}]})], ["5h", "7d"])
        for none in ({"viewer": {"auth_method": "none"}, "items": []}, {"items": [{"product": "coding-plan", "subscribed": True, "error": "x"}]}):
            with self.assertRaises(ValueError):
                sources.doubao_windows(none)
        agent["periods"][0]["percent"], agent["periods"][1]["percent"] = 10, 100
        self.assertEqual(sources.doubao_windows({"items": [agent, coding]})[-1]["label"], "agent 7d")

    def test_qwen(self):
        usage = {"per5HourPercentage": 0.25, "per5HourResetTime": 1787000400000, "per1WeekPercentage": 0, "per1MonthPercentage": 1}
        for d in (usage, {"data": {"DataV2": {"data": json.dumps({"data": usage})}}}):
            self.assertEqual([(x["label"], x["used"]) for x in sources.qwen_windows(d)], [("5h", 25), ("7d", 0), ("mo", 100)])

    def test_a_long_key_can_be_pasted(self):
        import pty
        text = "sk" + "x" * 5000
        pid, fd = pty.fork()
        if not pid:
            got = setup.secret("key: ")
            os.write(1, f"[{len(got)} {got == text}]".encode())
            os._exit(0)
        out = b""
        while b"key: " not in out:
            out += os.read(fd, 1000)
        time.sleep(0.3)
        os.write(fd, ("\x1b[200~" + text + "\x1b[201~\r").encode())
        while b"]" not in out:
            out += os.read(fd, 1000)
        os.waitpid(pid, 0)
        os.close(fd)
        self.assertIn(b"[5002 True]", out)
        self.assertNotIn(b"xxx", out)

    def test_errors_do_not_repeat_a_key(self):
        def call(k):
            raise ValueError(f"Invalid API key: {k} / sk-sp-other123")
        with mock.patch.dict(sources.API, {"glm": (call, ("GLM_API_KEY",), "")}), mock.patch.object(sources, "find", lambda n: None), \
                mock.patch.dict(os.environ, {"GLM_API_KEY": "abc.def"}, clear=True):
            self.assertEqual(sources.refresh(store.DEFAULTS, force=True), {"glm": "Invalid API key: … / …"})
            os.environ["GLM_API_KEY"] = "abc.def\r"  # from an .env file with Windows line ends
            self.assertEqual(sources.key("glm"), "abc.def")
            self.assertEqual(sources.refresh(store.DEFAULTS, force=True), {"glm": "Invalid API key: … / …"})
            os.environ["GLM_API_KEY"] = " \r\n"
            self.assertEqual((sources.key("glm"), sources.hidden("no key")), (None, "no key"))

    def test_what_is_on_this_machine_is_found(self):
        with mock.patch.object(sources, "find", lambda n: n in ("arkcli", "bl", "gh")), mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "k"}, clear=True):
            self.assertEqual([j[0] for j in sources.jobs(store.DEFAULTS)], ["copilot", "doubao", "qwen", "deepseek"])

    def test_no_login_cookie_is_taken_or_used(self):
        old = {"CURSOR_COOKIE": "c", "QODER_COOKIE": "c", "QODER_CN_COOKIE": "c", "BAILIAN_CODING_PLAN_API_KEY": "k"}
        out = io.StringIO()
        with mock.patch.object(sources, "find", lambda n: None), mock.patch.dict(os.environ, old, clear=True), \
                mock.patch.object(setup, "secret", side_effect=AssertionError("asked for it")), mock.patch("sys.stdout", out), mock.patch("sys.stderr", out):
            store.write(sources.KEYS, {"cursor": "a-login", "glm": "k"})  # saved by an earlier version
            self.addCleanup(lambda: os.path.exists(sources.KEYS) and os.remove(sources.KEYS))
            self.assertEqual([j[0] for j in sources.jobs(store.DEFAULTS)], ["glm"])
            for plan in ("cursor", "qoder", "qoder-cn", "qwen"):
                self.assertEqual(setup.add([plan]), 2, plan)
            with mock.patch.object(sources, "refresh", lambda *a, **k: {"glm": None}):
                cli.refresh(quiet=False)
            self.assertIn("not used any more: cursor ", out.getvalue())
            self.assertNotIn("a-login", out.getvalue())
            setup.remove(["cursor"])
            self.assertEqual(sources.keys(), {"glm": "k"})

    def test_numbers_nobody_reads_any_more_are_named(self):
        store.write(sources.KEYS, {"glm": "k"})
        self.addCleanup(lambda: os.path.exists(sources.KEYS) and os.remove(sources.KEYS))
        for plan in ("qoder", "cursor", "glm", "claude"):
            store.save(plan, {"windows": [sources.window("mo", 44, None)]})
            self.addCleanup(lambda f=os.path.join(store.CACHE, "plans", plan + ".json"): os.path.exists(f) and os.remove(f))
        for plan in ("qoder", "glm", "claude"):  # cursor was written just now, by CodexBar for one
            os.utime(os.path.join(store.CACHE, "plans", plan + ".json"), (time.time() - 7200,) * 2)
        with mock.patch.object(sources, "find", lambda n: "/bin/" + n if n == "claude" else None), mock.patch.dict(os.environ, {"QODER_COOKIE": "c"}):
            self.assertEqual(sources.left({**store.DEFAULTS, "sources": {"claude": False}}), ["qoder"])

    def test_tools(self):
        got = sources.codexbar_readings([{"provider": "qoder", "usage": {"primary": {"usedPercent": 31.4, "resetsAt": "2027-01-01T00:00:00Z"}, "updatedAt": "2026-12-26T00:00:00Z"}},
                                         {"provider": "zai", "usage": {"primary": {"usedPercent": 5, "windowMinutes": 300}, "secondary": {"usedPercent": 6, "windowMinutes": 10080}}},
                                         {"provider": "broken", "error": {"message": "x"}}])
        self.assertEqual({k: self.pairs(v["windows"]) for k, v in got.items()}, {"qoder": [("mo", 31)], "glm": [("5h", 5), ("7d", 6)]})
        got = sources.openusage_readings({"providers": {"cursor": {"resources": {"totalUsage": {"kind": "consumption", "utilization": 0.44, "windowSeconds": 2592000}}},
                                                        "openrouter": {"resources": {"credits": {"kind": "balance", "unit": "usd", "available": 3.1}}}}})
        self.assertEqual(self.pairs(got["cursor"]["windows"]), [("mo", 44)])
        self.assertEqual(got["openrouter"]["balance"]["amount"], 3.1)

    def test_kimi_and_moonshot_are_two_plans(self):
        row = lambda name, used: {"provider": name, "usage": {"primary": {"usedPercent": used, "windowMinutes": 300}}}
        got = sources.codexbar_readings([row("moonshot", 7), row("kimi", 8)])
        self.assertEqual({k: self.pairs(v["windows"]) for k, v in got.items()}, {"moonshot": [("5h", 7)], "kimi": [("5h", 8)]})

    def test_nothing_private_is_stored(self):
        store.save("codex", {"windows": [w("5h", 1)]})
        path = os.path.join(store.CACHE, "plans", "codex.json")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(set(read(path)), {"windows", "at"})


class Hosts(unittest.TestCase):
    def setUp(self):
        import shutil
        shutil.rmtree(store.CACHE, ignore_errors=True)
        mock.patch.object(cli, "wake").start()
        self.addCleanup(mock.patch.stopall)

    def test_payloads(self):
        same = {"cwd": "/tmp", "model": {"display_name": "X (High)"}, "context_window": {"used_percentage": 41}}
        self.assertEqual(hosts.read("agy", {**same, "model": {"display_name": "Gemini 4 Neon (High)", "effort": "high"},
                                            "quota": {"gemini-5h": {"remaining_fraction": 0.7}}}, store.DEFAULTS)["model"], "Gemini 4 Neon")
        self.assertEqual(store.readings()["agy"]["windows"][0]["used"], 30)
        s = hosts.read("codex", {"thread": {"model": {"display_name": "GPT-6.2", "reasoning_level": "xhigh"}, "usage": {"context": {"used_percentage": 12}}, "workspace": {"cwd": "/tmp/x"}},
                                 "account": {"rate_limits": [{"limit_id": "codex", "primary_limit": {"used_percent": 7, "window_minutes": 300}}]}}, store.DEFAULTS)
        self.assertEqual((s["model"], s["effort"], s["context"], s["dir"]), ("GPT-6.2", "xhigh", 12, "/tmp/x"))
        self.assertEqual(store.readings()["codex"]["windows"][0]["used"], 7)
        for host in hosts.NAMES:
            for odd in ({}, {"model": None, "workspace": None, "context_window": None}, {"model": "plain"}, same):
                hosts.read(host, odd, store.DEFAULTS)

    def test_live_numbers_keep_what_the_cli_does_not_send(self):
        store.save("claude", {"windows": [w("7d", 40), w("Fable", 16)], "at": int(NOW) - 100})
        hosts.live("claude", [w("7d", 44)], "s")
        got = store.readings()["claude"]["windows"]
        self.assertEqual([(x["label"], x["used"]) for x in got], [("7d", 44), ("Fable", 16)])
        self.assertEqual(got[1]["at"], int(NOW) - 100)

    def test_accounts(self):
        config = {**store.DEFAULTS, "claude_accounts": {"cc": "~/.claude", "cc2": TMP}}
        store.save("claude@cc", {"windows": [w("7d", 1)]})
        store.save("claude@cc2", {"windows": [w("7d", 2)]})
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": TMP}):
            self.assertEqual(hosts.read("claude", {}, config)["account"], "cc2")
        self.assertEqual([p for p, _ in hosts.plans(config, "codex")], ["claude@cc2"])

    def test_a_free_copilot_nobody_uses_is_not_shown(self):
        for used, shown in ((0, False), (3, True)):
            store.save("copilot", {"windows": [w("chat", used), w("code", 0)]})
            self.assertEqual("copilot" in dict(hosts.plans({**store.DEFAULTS, "order": ["copilot"]}, "claude")), shown)
            self.assertIn("copilot", dict(hosts.plans(store.DEFAULTS, "copilot")))

    def test_a_paid_copilot_is_shown_at_zero(self):
        store.save("copilot", {"windows": [w("mo", 0)]})
        self.assertIn("copilot", dict(hosts.plans(store.DEFAULTS, "claude")))

    def test_an_idle_session_does_not_overwrite_newer_numbers(self):
        def send(session, used):
            hosts.read("agy", {"session_id": session, "quota": {"gemini-5h": {"remaining_fraction": 1 - used / 100, "reset_time": NOW + 9000}}}, store.DEFAULTS)
            return store.readings()["agy"]["windows"][0]["used"]
        with mock.patch("time.time", return_value=NOW):
            self.assertEqual(send("old", 10), 10)
        with mock.patch("time.time", return_value=NOW + 60):
            self.assertEqual(send("new", 40), 40)
        with mock.patch("time.time", return_value=NOW + 120):
            self.assertEqual(send("old", 10), 40)
            self.assertEqual(send("old", 41), 41)

    def test_the_model_last_used_is_shown_elsewhere(self):
        def send(session, model, tokens, effort="high"):
            hosts.read("agy", {"session_id": session, "model": {"display_name": model}, "effort": {"level": effort},
                               "context_window": {"used_percentage": 0, "total_input_tokens": tokens}}, store.DEFAULTS)
            return store.models().get("agy")
        store.write(os.path.join(store.CACHE, "models.json"), {})
        self.assertIsNone(send("a", "One", 0))  # opened, not used
        self.assertEqual(send("a", "One", 5), ("One", "high"))
        self.assertEqual(send("b", "Two", 5), ("Two", "high"))
        self.assertEqual(send("a", "One", 5), ("Two", "high"))  # a only redraws
        self.assertEqual(send("a", "One", 9), ("One", "high"))
        hosts.read("agy", {"session_id": "c", "model": "Three", "cost": {"total_api_duration_ms": 9},
                           "context_window": {"used_percentage": 0, "email": "me@example.com"}}, store.DEFAULTS)
        self.assertEqual(store.models()["agy"], ("Three", ""))  # the share is rounded down to 0, but it has answered
        for name in os.listdir(os.path.join(store.CACHE, "seen")):
            with open(os.path.join(store.CACHE, "seen", name)) as f:
                self.assertNotIn("example.com", f.read())
        send("a", "One", 12)
        store.save("agy", {"windows": [w("5h", 1)]})
        shown = dict(hosts.plans(store.DEFAULTS, "codex"))["agy"]
        self.assertEqual((shown["model"], shown["effort"]), ("One", "high"))
        self.assertNotIn("model", dict(hosts.plans(store.DEFAULTS, "agy"))["agy"])
        self.assertNotIn("model", dict(hosts.plans({**store.DEFAULTS, "models": False}, "codex"))["agy"])
        for junk in ([], {"agy": "x"}, {"agy": [1, 2]}):
            store.write(os.path.join(store.CACHE, "models.json"), junk)
            self.assertEqual(store.models(), {})

    def test_sessions_with_the_id_inside_a_path_are_kept_apart(self):
        tail = "/.system_generated/logs/a-rather-long-name-for-a-transcript-file.jsonl"
        self.assertNotEqual(hosts.seen_file("agy", "/brain/one" + tail), hosts.seen_file("agy", "/brain/two" + tail))

    def test_settings_name_the_model_until_a_footer_has_been_drawn(self):
        home = os.path.join(TMP, "someone")
        for path, text in ((".codex/config.toml", '# x\nmodel = "gpt-6.2-sol"\nmodel_reasoning_effort = "low"\n[profiles.a]\nmodel = "other"\n'),
                           (".claude/settings.json", '{"model": "opus[1m]", "env": {"KEY": "secret"}}'),
                           (".gemini/antigravity-cli/settings.json", '{"model": "Gemini 4 Neon (High)"}')):
            os.makedirs(os.path.dirname(os.path.join(home, path)), exist_ok=True)
            with open(os.path.join(home, path), "w") as f:
                f.write(text)
        with mock.patch.dict(os.environ, {"HOME": home}):
            os.environ.pop("CODEX_HOME", None)
            self.assertEqual(hosts.configured("codex", ""), ("gpt-6.2-sol", "low"))
            self.assertEqual(hosts.configured("claude", "~/.claude"), ("opus[1m]", ""))
            self.assertEqual(hosts.configured("agy", ""), ("Gemini 4 Neon", "high"))
            self.assertEqual(hosts.configured("cursor", ""), ("", ""))
        with mock.patch.dict(os.environ, {"HOME": TMP + "/nobody", "CODEX_HOME": TMP + "/nobody"}):
            self.assertEqual([hosts.configured(p, "~/.claude") for p in ("codex", "claude", "agy")], [("", "")] * 3)
        self.assertEqual(hosts.configured("claude", None), ("", ""))  # a broken config
        for said, name in (("gpt-6.2-sol", "GPT-6.2-Sol"), ("opus[1m]", "Opus"), ("claude-opus-5-6", "Opus 5.6"), ("claude-fable-5-20260101", "Fable 5"),
                           ("Opus 5.6 (1M context)", "Opus 5.6"), ("GPT-6.1 Terra", "GPT-6.1 Terra"), ("default", ""), ("", "")):
            self.assertEqual(hosts.spoken(said), name)

    def test_a_typo_in_the_config_is_ignored(self):
        path = os.path.join(TMP, "typo.json")
        store.write(path, {"rows": "four", "hide": "agy", "order": ["codex"], "logos": True, "nonsense": 1, "claude_accounts": {"work": None, "home": "~/.claude"},
                           "commands": {"a": {"command": "x", "every": "5m"}, "b": {"command": 3}, "c": "x", "d": {"command": "x", "every": 60}, "e": {"command": "x", "every": "60"}}})
        with mock.patch.object(store, "CONFIG", path):
            config = store.config()
        self.assertEqual((config["rows"], config["hide"], config["order"], config["logos"]), (5, [], ["codex"], True))
        self.assertEqual((config["claude_accounts"], list(config["commands"])), ({"home": "~/.claude"}, ["d", "e"]))
        self.assertEqual(config["commands"]["e"], config["commands"]["d"])

    def test_second_account_without_config_is_kept_apart(self):
        store.save("claude", {"windows": [w("7d", 1)]})
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": TMP}):
            s = hosts.read("claude", {"rate_limits": {"seven_day": {"used_percentage": 9}}}, store.DEFAULTS)
        self.assertEqual(s["account"], "")
        shown = hosts.plans(store.DEFAULTS, "codex")
        self.assertEqual([r["windows"][0]["used"] for _, r in shown], [9])
        self.assertEqual(list(store.claude_accounts(store.DEFAULTS).values()), [TMP])

    def test_mcp(self):
        ask = [{"id": 1, "method": "initialize"}, {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"},
               {"id": 3, "method": "resources/read", "params": {"uri": mcp.URI, "_meta": {"com.openai/codex-statusline-state": {"thread": {"model": {"display_name": "GPT"}}}}}},
               {"id": 4, "method": "nope"}]
        stdin, out = mock.Mock(buffer=[json.dumps(a).encode() for a in ask] + [b"junk"]), io.StringIO()
        with mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", out):
            mcp.serve()
        got = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual([g["id"] for g in got], [1, 2, 3, 4, None])
        self.assertEqual(json.loads(got[2]["result"]["contents"][0]["text"])["type"], "col")
        self.assertIn("error", got[3])

    def test_an_old_reading_says_which_day_and_then_goes(self):
        for days, shown in ((0.1, "%H:%M"), (3, "%m-%d"), (8, None)):
            at = NOW - days * 86400
            store.save("glm", plan(w("5h", 60), w("7d", 9), at=int(at)))
            found = [p for p in hosts.plans(store.DEFAULTS, "claude") if p[0] == "glm"]
            text = " ".join(map(flat, layout.lines(*layout.footer(SESSION, found, 120, now=NOW))))
            if shown:
                self.assertIn(" @" + time.strftime(shown, time.localtime(int(at))), text)
            else:
                self.assertEqual(found, [])
        os.remove(os.path.join(store.CACHE, "plans", "glm.json"))

    def test_a_field_of_another_kind_costs_that_field_only(self):
        """Every field of what a CLI sends, in turn, as something it never was."""
        common = {"session_id": "s", "transcript_path": "/nope", "model": {"id": "m", "display_name": "M"}, "effort": {"level": "high"}, "terminal_width": 100,
                  "workspace": {"current_dir": "/a/shop", "project_dir": "/a", "branch": "main"}, "vcs": {"branch": "main"},
                  "context_window": {"used_percentage": 4, "current_usage": {"input": 3}, "displayed_context_limit": 9}, "cost": {"total_lines_added": 3, "total_lines_removed": 1}}
        sent = {"claude": {**common, "rate_limits": {"five_hour": {"used_percentage": 3, "resets_at": NOW + 9}}},
                "agy": {**common, "quota": {"gemini-5h": {"remaining_fraction": .5, "reset_time": "2027-06-08T00:00:00Z"}}}, "grok": common,
                "codex": {"thread": {"id": "t", "model": "m", "workspace": {"cwd": "/a"}, "usage": {"context": {"used_percentage": 3}}},
                          "account": {"rate_limits": [{"limit_id": "codex", "primary": {"used_percent": 3, "window_minutes": 300, "resets_at": NOW + 9}}]}}}

        def spoilt(d):
            for k in d if isinstance(d, dict) else range(len(d)):
                for other in (None, "x", 3, [3], {"x": 3}, True):
                    yield {**d, k: other} if isinstance(d, dict) else [*d[:k], other, *d[k + 1:]]
                if isinstance(d[k], (dict, list)):
                    for inner in spoilt(d[k]):
                        yield {**d, k: inner} if isinstance(d, dict) else [*d[:k], inner, *d[k + 1:]]
        for host, d in sent.items():
            for bad in spoilt(d):
                first, columns, hidden, theme = cli.draw(host, bad, 100)
                self.assertTrue(paint.ansi(layout.lines(first, columns, hidden), theme), (host, bad))

    def test_a_footer_that_fails_says_so(self):
        with mock.patch.object(layout, "footer", side_effect=TypeError("x")), mock.patch.object(cli, "wake"), \
                mock.patch("sys.stdin", io.StringIO("{}")), mock.patch("sys.stdout", io.StringIO()) as out:
            cli.render("claude")
        self.assertRegex(out.getvalue(), r"^agent-quota: TypeError at \w+\.py:\d+$")

    def test_no_escape_codes_from_names(self):
        folder = "/a/sh\x1b]0;PWNED\x07op\nx"
        s = hosts.plain("claude", {"model": {"display_name": "M\x1b[41m"}, "workspace": {"current_dir": folder}, "vcs": {"branch": "b\x1b[2J\x9b"}})
        self.assertEqual((s["model"], s["dir"], s["branch"]), ("M[41m", "/a/sh]0;PWNEDopx", "b[2J"))

    def test_what_is_hidden_stays_out(self):
        for name in ("glm", "kimi"):
            store.save(name, plan(w("5h", 60)))
        self.assertEqual([p for p, _ in hosts.plans({**store.DEFAULTS, "hide": ["glm"]}, "codex") if p in ("glm", "kimi")], ["kimi"])
        for name in ("glm", "kimi"):
            os.remove(os.path.join(store.CACHE, "plans", name + ".json"))

    def test_command_line_survives_junk(self):
        os.makedirs(store.CACHE, exist_ok=True)
        open(os.path.join(store.CACHE, "looked"), "w").close()  # just looked: it starts no CLI
        for junk in ("", "[]", "{", '{"model": 3}'):
            p = subprocess.run([os.path.join(ROOT, "bin", "agent-quota"), "render", "--host", "claude"], input=junk, capture_output=True, text=True,
                               env={**os.environ, "COLUMNS": "100", "PATH": "/usr/bin:/bin"})
            self.assertEqual((p.returncode, p.stderr), (0, ""), junk)


class Refresh(unittest.TestCase):
    """Reading, with small scripts in the place of the CLIs and a server of our own in the place of a vendor."""

    def setUp(self):
        for folder in (BIN, store.CACHE):
            shutil.rmtree(folder, ignore_errors=True)
            os.makedirs(folder)
        self.assertEqual(sources.keys(), {}, "a key another test left")

    def cli(self, name, script):
        with open(os.path.join(BIN, name), "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n" + script)
        os.chmod(f.name, 0o755)

    def says(self, name, answer):
        self.cli(name, f"cat <<'END'\n{json.dumps(answer)}\nEND\n".replace("cat", "/bin/cat"))

    def test_agy_leaves_no_log(self):
        logs = os.path.join(TMP, "agy-logs")
        os.makedirs(logs, exist_ok=True)
        self.cli("agy", f"""log="{logs}/$$.log"; [ "$1" = --log-file ] && log=$2 && shift 2
echo started > "$log"; [ "$*" = "usage --json" ] || exit 2
echo '{{"command": {{"data": {{"groups": [{{"buckets": [{{"id": "gemini-5h", "remaining_fraction": 0.7}}]}}]}}}}}}'\n""")
        for _ in range(3):
            self.assertEqual(sources.agy()["agy"]["windows"][0]["used"], 30)
        self.assertEqual(os.listdir(logs), [])
        self.assertEqual(os.listdir(store.CACHE), [])  # it has the account's email in it

    def test_each_claude_account_is_asked_in_its_own_folder(self):
        self.cli("claude", """used=10; [ -n "$CLAUDE_CONFIG_DIR" ] && used=70
echo "{\\"result\\": \\"Current session: $used% used\\"}"\n""")
        work = os.path.join(TMP, "claude-work")
        config = {**store.DEFAULTS, "claude_accounts": {"home": "~/.claude", "work": work}}
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": work}):  # the one we are called from must not win
            self.assertEqual(set(sources.refresh(config).values()), {None})
        self.assertEqual({k: r["windows"][0]["used"] for k, r in store.readings().items()}, {"claude@home": 10, "claude@work": 70})

    def test_a_slow_claude_is_asked_less_often(self):
        self.cli("claude", """/bin/sleep .3; echo '{"result": "Current session: 10% used"}'\n""")
        self.assertEqual([j[1] for j in sources.jobs(store.DEFAULTS)], [300])
        self.assertEqual(sources.refresh(store.DEFAULTS), {"claude": None})
        with open(sources.tried("claude"), encoding="utf-8") as f:
            self.assertGreaterEqual(float(f.read()), .3)
        for took, every in (("0.3", 300), ("7.1", 426), ("24", 1440), ("60.0", 1500), ("", 300), ("x", 300)):
            with open(sources.tried("claude"), "w", encoding="utf-8") as f:
                f.write(took)
            self.assertEqual([j[1] for j in sources.jobs(store.DEFAULTS)], [every], took)
        past = time.time() - 400
        for took, asked in (("24", {}), ("1", {"claude": None})):
            with open(sources.tried("claude"), "w", encoding="utf-8") as f:
                f.write(took)
            os.utime(sources.tried("claude"), (past, past))
            self.assertEqual(sources.refresh(store.DEFAULTS), asked, took)

    def test_a_claude_that_gives_no_answer_is_asked_again_in_ten_minutes(self):
        waits = []

        def run(args, **how):
            waits.append(how.get("wait"))
            raise subprocess.TimeoutExpired(args, how["wait"])
        self.cli("claude", "exit 1\n")
        clock = iter((0, 60, 60))
        with mock.patch.object(sources, "run", run), mock.patch.object(sources.time, "monotonic", lambda: next(clock, 60)):
            self.assertEqual(sources.refresh(store.DEFAULTS), {"claude": "no answer in 60 seconds"})
        self.assertEqual(waits, [60])
        self.assertEqual([j[1] for j in sources.jobs(store.DEFAULTS)], [600])

    def test_a_cache_deleted_meanwhile_is_no_error(self):
        self.cli("claude", "exit 1\n")
        with mock.patch.object(sources, "claude", lambda *a: shutil.rmtree(store.CACHE) or {}), mock.patch.object(threading, "excepthook") as fell:
            self.assertEqual(sources.refresh(store.DEFAULTS), {"claude": None})
        fell.assert_not_called()
        os.makedirs(store.CACHE, exist_ok=True)

    def test_no_cards_are_not_mentioned(self):
        for count, said in ((0, False), (2, True)):
            store.save("codex", {"windows": [w("5h", 10)], "cards": {"count": count, "ends": [NOW + 9e5] * count}})
            with mock.patch.object(sources, "refresh", lambda *a, **k: {}), mock.patch("sys.stdout", io.StringIO()) as out:
                cli.refresh(quiet=False)
            self.assertEqual("reset ×" in out.getvalue(), said)

    def test_a_tool_fills_in_but_never_replaces_the_vendor(self):
        self.says("grok", {"status": "ok", "plan": "Pro", "period": "weekly", "usedPercent": 42.5, "resetsAt": "2027-06-08T00:00:00Z"})
        self.says("codexbar", [{"provider": "grok", "usage": {"primary": {"usedPercent": 1, "windowMinutes": 10080}}},
                               {"provider": "windsurf", "usage": {"primary": {"usedPercent": 5, "windowMinutes": 1440}}}])
        sources.refresh(store.DEFAULTS)
        self.assertEqual({k: r["windows"][0]["used"] for k, r in store.readings().items()}, {"grok": 42, "windsurf": 5})

    def test_only_what_is_due_is_read_and_only_once_at_a_time(self):
        self.cli("agy", f"echo x >> {TMP}/asked; echo nothing")
        asked = lambda: os.path.exists(f"{TMP}/asked") and os.remove(f"{TMP}/asked") is None
        self.assertTrue(sources.due(store.DEFAULTS))
        self.assertFalse(sources.due(store.DEFAULTS))  # looked a moment ago
        sources.refresh(store.DEFAULTS)
        self.assertTrue(asked())
        sources.refresh(store.DEFAULTS)
        self.assertFalse(asked())
        sources.refresh(store.DEFAULTS, force=True)
        self.assertTrue(asked())
        tried = os.path.join(store.CACHE, "tried-agy")
        os.utime(tried, (time.time() - 61,) * 2)
        sources.refresh(store.DEFAULTS)
        self.assertFalse(asked())  # nobody is using it: every five minutes will do
        busy = mock.patch.object(speeds, "running", lambda plan, folder=None: {"model": "m"})
        busy.start()
        self.addCleanup(busy.stop)
        os.utime(tried, (time.time() - 61,) * 2)
        with open(os.path.join(store.CACHE, "lock"), "w") as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            sources.refresh(store.DEFAULTS)
            self.assertFalse(asked())
        sources.refresh(store.DEFAULTS)
        self.assertTrue(asked())

    def test_a_failure_keeps_the_last_reading(self):
        store.save("agy", plan(w("5h", 28), at=int(NOW) - 100))
        before = store.readings()
        self.cli("agy", "echo 'please run login first'; exit 1")
        self.assertEqual(sources.refresh(store.DEFAULTS), {"agy": "no numbers from agy; signed in? (agy)"})
        self.assertEqual(store.readings(), before)

    def test_a_cli_that_hangs_is_stopped_with_its_helpers(self):
        self.cli("slow", f"/bin/sleep 30 & echo $! > {TMP}/helper; wait")
        for wait in (1, 5, 20):  # a busy computer may not have started it within a second
            with self.assertRaises(subprocess.TimeoutExpired):
                sources.run([os.path.join(BIN, "slow")], wait=wait)
            if os.path.exists(f"{TMP}/helper") and os.path.getsize(f"{TMP}/helper"):
                break
        with open(f"{TMP}/helper") as f:
            helper = int(f.read())
        for _ in range(50):  # until whoever takes in orphans has noticed
            if "Z" in (subprocess.run(["ps", "-o", "stat=", "-p", str(helper)], capture_output=True, text=True).stdout or "Z"):
                return
            time.sleep(.1)
        self.fail("the helper is still running")

    def test_a_key_is_not_carried_along_a_redirect(self):
        seen = []

        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.server.server_port, self.headers["Authorization"]))
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{elsewhere.server_port}/")
                self.end_headers()

            def log_message(self, *args):
                pass
        elsewhere, site = (http.server.HTTPServer(("127.0.0.1", 0), Site) for _ in range(2))
        for server in (elsewhere, site):
            threading.Thread(target=server.serve_forever, args=(.05,), daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        with self.assertRaises(sources.Refused):
            sources.get(f"http://127.0.0.1:{site.server_port}/", sources.bearer("secret"))
        self.assertEqual(seen, [(site.server_port, "Bearer secret")])

    def test_a_key_goes_to_its_own_vendor_only(self):
        own = {"glm": "open.bigmodel.cn api.z.ai", "kimi": "api.kimi.com api.kimi.ai", "deepseek": "api.deepseek.com", "minimax": "api.minimax.cn api.minimax.io",
               "mimo": "token-plan-cn.xiaomimimo.com token-plan-sgp.xiaomimimo.com token-plan-ams.xiaomimimo.com", "moonshot": "api.moonshot.cn api.moonshot.ai",
               "openrouter": "openrouter.ai"}
        for name, (call, _, page) in sources.API.items():
            asked = []

            def get(url, headers):
                self.assertTrue(url.startswith("https://"), url)
                asked.append(url.split("/")[2])
                raise sources.Refused("no")
            with mock.patch.object(sources, "get", get), self.assertRaises(sources.Refused):
                call("k")
            self.assertEqual(asked, own[name].split(), name)

    def test_an_international_key_is_found(self):
        def get(url, headers):
            if "minimax.cn" in url:
                return {"base_resp": {"status_code": 1016, "status_msg": "invalid api key"}}  # with status 200
            if "token-plan-cn" in url:
                raise sources.Refused("key or login refused (401)")
            if "minimax.io" in url:
                return {"model_remains": [{"model_name": "general", "current_interval_used_percent": 12}]}
            return {"quota": {"used_credits": 1, "total_credits": 4}}
        with mock.patch.object(sources, "get", get):
            self.assertEqual([sources.minimax("k")["windows"][0]["used"], sources.mimo("k")["windows"][0]["used"]], [12, 25])
        asked = []

        def far(url, headers):
            asked.append(url.split("/")[2])
            if len(asked) == 1:
                raise urllib.error.URLError("no route")
            return get(url, headers)
        with mock.patch.object(sources, "get", far):  # the first site cannot be reached, the key is of the second
            self.assertEqual(sources.minimax("k")["windows"][0]["used"], 12)
        for answer in (urllib.error.URLError("no route"), urllib.error.HTTPError("u", 500, "down", {}, None)):
            with mock.patch.object(sources, "get", side_effect=answer) as got, self.assertRaises(type(answer)):
                sources.kimi("k")
            self.assertEqual(got.call_count, 1 if hasattr(answer, "code") else 2)
        with mock.patch.object(sources, "get", side_effect=[{"code": 500, "msg": "no coding plan"}, {"code": 401, "msg": "token expired"}]) as got:
            with self.assertRaisesRegex(ValueError, "no coding plan"):  # its own site has said why
                sources.glm("k")
        self.assertEqual(got.call_count, 1)
        ours = {"data": {"limits": [{"type": "TOKENS_LIMIT", "unit": 3, "percentage": 12}]}}
        for code in (401, 1000):  # a key it does not know: 1000 when it looks like one of its own
            with mock.patch.object(sources, "get", side_effect=[{"code": code, "msg": "no"}, ours]):
                self.assertEqual(sources.glm("k")["windows"][0]["used"], 12)
        with self.assertRaisesRegex(ValueError, "maintenance"):
            sources.glm_windows({"code": 500, "msg": "maintenance", "success": False})
        with self.assertRaisesRegex(sources.Refused, "expired"):
            sources.glm_windows({"code": 401, "msg": "token expired or incorrect", "success": False})


class Commands(unittest.TestCase):
    """What someone sees who types these by hand."""

    def typed(self, *args, find=lambda name: None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdout", out), mock.patch("sys.stderr", err), mock.patch.object(sources, "find", find), \
                mock.patch.object(setup, "font", return_value=("/nope", "/nope")):
            status = cli.run(list(args))
        return status or 0, out.getvalue(), err.getvalue()

    def test_what_makes_no_sense_fails_and_says_what_would(self):
        for args, hint in ((["bogus"], "help"), (["add"], "glm"), (["add", "nosuch"], "glm"), (["add", "claude"], "signed in"),
                           (["add", "copilot"], "gh"), (["remove"], "Which plan"), (["remove", "nosuch"], "no key saved"), (["setup", "clude"], "claude")):
            status, out, err = self.typed(*args)
            self.assertEqual((status, out), (2, ""), args)
            self.assertIn(hint, err, args)

    def test_a_cli_that_is_not_here_is_named(self):
        self.assertIn("codex is not on this machine", self.typed("setup", "codex")[1])

    def test_help_and_version(self):
        self.assertIn("agent-quota setup", self.typed("help")[1])
        self.assertRegex(self.typed("--version")[1], r"^\d+\.\d+\.\d+\n$")

    def test_asking_for_help_does_nothing_else(self):
        for name in ("setup", "uninstall", "add"):
            with mock.patch.object(setup, name) as done:
                self.assertIn("agent-quota setup", self.typed(name, "--help")[1])
            done.assert_not_called()

    def test_refresh_says_what_is_wrong_with_the_config(self):
        os.makedirs(os.path.dirname(store.CONFIG), exist_ok=True)
        self.addCleanup(os.remove, store.CONFIG)
        for text, said in (('{"hide": ["agy"],}', ["line 1"]), ('[]', ["{...}"]), ('{"rows": 3, "theme": {"kitty": "dark"}}', []),
                           ('{"hide": "agy", "theme": "drak", "colour": 1, "commands": {"a": 3}}', ['"hide" should', '"theme" is one of auto, dark', '"colour": no such', '"a" cannot'])):
            with open(store.CONFIG, "w") as f:
                f.write(text)
            with mock.patch.object(sources, "refresh", return_value={}):
                lines = [l for l in self.typed("refresh")[1].splitlines() if l.startswith("!")]
            self.assertEqual(len(lines), len(said), lines)
            for line, part in zip(lines, said):
                self.assertIn(part, line)

    def test_refresh_dates_what_it_could_not_read(self):
        store.save("agy", plan(w("5h", 28), at=int(NOW) - 3 * 86400))
        with mock.patch.object(sources, "refresh", return_value={"agy": "offline"}):
            out = self.typed("refresh")[1]
        self.assertRegex(out, r"! agy +offline\n(.*\n)*  agy +5h 28%  @\d\d-\d\d\n")

    def test_render_typed_by_hand_does_not_wait(self):
        with mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda: True)):
            status, out, err = self.typed("render")
        self.assertEqual((status, out), (2, ""))
        self.assertIn("demo", err)

    def test_a_forgotten_key_leaves_what_others_read(self):
        store.write(sources.KEYS, {"qwen": "k", "cursor": "c"})  # saved by an earlier version
        self.addCleanup(lambda: os.path.exists(sources.KEYS) and os.remove(sources.KEYS))
        for plan in ("qwen", "cursor"):
            store.save(plan, {"windows": [sources.window("mo", 44, None)]})
        open(sources.tried("codexbar"), "w").close()
        self.assertEqual(self.typed("remove", "qwen", "cursor", find=lambda n: "/bin/bl" if n == "bl" else None)[0], 0)
        self.assertEqual(sources.keys(), {})
        self.assertIn("qwen", store.readings())  # from `bl`
        self.assertNotIn("cursor", store.readings())
        self.assertFalse(os.path.exists(sources.tried("codexbar")))  # so it is asked at the next draw
        self.typed("remove", "qwen")

    def test_a_forgotten_key_takes_its_reading_along(self):
        store.write(sources.KEYS, {"glm": "k", "kimi": "k2"})
        self.addCleanup(os.remove, sources.KEYS)
        store.save("glm", plan(w("5h", 12)))
        self.assertEqual(self.typed("remove", "glm"), (0, "✓ glm: key forgotten\n", ""))
        self.assertEqual(sources.keys(), {"kimi": "k2"})
        self.assertNotIn("glm", store.readings())

    def test_a_cli_that_is_not_signed_in_says_how_to(self):
        for name, call, hint in (("gh", sources.copilot, "gh auth login"), ("arkcli", sources.doubao, "arkcli auth login"), ("bl", sources.qwen, "bl auth login"), ("claude", sources.claude, "/login")):
            with mock.patch.object(sources, "find", lambda n: "/usr/bin/" + n), mock.patch.object(sources, "run", return_value=""):
                with self.assertRaises(ValueError) as e:
                    call()
            self.assertIn(f"no numbers from {name}; signed in? (", sources.said(e.exception))
            self.assertIn(hint, sources.said(e.exception))

    def test_an_error_is_short(self):
        self.assertEqual(sources.said(subprocess.TimeoutExpired(["claude", "-p", "/usage"], 25)), "no answer in 25 seconds")
        self.assertEqual(sources.said(sources.Refused("key refused")), "key refused")
        key = "0123456789abcdef0123456789abcdef.ABCDEFGHIJKLMNOP"  # repeated right where the text is cut
        self.assertNotIn("0123", sources.said(ValueError("x" * 180 + key), key))
        with mock.patch.dict(sources.API, {"glm": (mock.Mock(side_effect=ValueError("x" * 180 + key)), ("GLM_API_KEY",), "page")}), mock.patch.object(setup, "secret", return_value=key):
            self.assertNotIn("0123", "".join(map(str, self.typed("add", "glm"))))
        self.assertEqual(sources.said(KeyError("quota")), "KeyError: 'quota'")


class Setup(unittest.TestCase):
    def test_codex_toml_goes_in_and_out(self):
        for text in ("", "model = \"x\"\n", "[tui]\ntheme = \"a\"\n\n[mcp_servers.other]\ncommand = \"b\"\n", "[tui] # mine\nnotify = true"):
            new = setup.codex_text(text)
            self.assertEqual(new.count("status_line_provider"), 1)
            self.assertEqual(setup.codex_text(new), new)
            self.assertEqual(setup.toml_out(new).strip(), text.strip())
            try:
                import tomllib
            except ImportError:
                continue
            data = tomllib.loads(new)
            self.assertEqual(data["tui"]["status_line_provider"]["server"], "agent-quota")
            self.assertEqual(data["mcp_servers"]["agent-quota"]["args"], ["mcp"])
        with self.assertRaises(ValueError):
            setup.codex_text('[tui]\nstatus_line_provider = { server = "x", tool = "y" }\n')

    def test_setup_does_not_wait_where_nobody_can_answer(self):
        home = tempfile.mkdtemp(dir=TMP)
        os.makedirs(os.path.join(home, ".claude"))
        path = os.path.join(home, ".claude", "settings.json")
        with open(path, "w") as f:
            f.write("{}")
        with open(os.path.join(home, "claude"), "w") as f:  # enough for it to be found
            f.write("#!/bin/sh\n")
        os.chmod(f.name, 0o755)
        env = {"HOME": home, "PATH": home + ":/usr/bin:/bin", "AGENT_QUOTA_CACHE": os.path.join(home, "c"), "XDG_CONFIG_HOME": os.path.join(home, "x")}
        run = lambda *args: subprocess.Popen([sys.executable, os.path.join(ROOT, "bin", "agent-quota"), "setup", *args], env=env, text=True,
                                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        with run() as p:  # its input stays open and says nothing, as an agent's shell does
            try:
                self.assertEqual(p.wait(20), 0)
            finally:
                p.kill()
            out = p.stdout.read()
        self.assertEqual(setup.load(path), "{}")
        self.assertRegex(out, r"To add without being asked: \S+ setup claude\n")
        with run("claude") as p:
            self.assertEqual(p.wait(20), 0)
        self.assertIn("statusLine", setup.load(path))

    def test_settings_added_next_to_ours_stay_where_they_are(self):
        text = setup.codex_text('[other]\na = 1\n').replace("[mcp_servers.agent-quota]", 'theme = "x"\n\n[mcp_servers.agent-quota]') + '\n[mcp_servers.agent-quota.tools.statusline]\napproval_mode = "auto"\n\n[last]\nb = 2\n'
        path = os.path.join(TMP, "config.toml")
        with open(path, "w") as f:
            f.write(text)
        self.assertTrue(setup.restore(path, {"where": None}))
        self.assertEqual(setup.load(path), '[other]\na = 1\n\n[tui]\n\ntheme = "x"\n\n[last]\nb = 2\n')
        self.assertFalse(setup.restore(path, {"where": None}))

    def test_toml_we_cannot_add_to_is_left_alone(self):
        for text in ('[ tui ]\nstatus_line_provider = { server = "x", tool = "y" }\n', '["tui"]\nstatus_line_provider = { server = "x", tool = "y" }\n',
                     '[mcp_servers."agent-quota"]\ncommand = "mine"\n', '[mcp_servers]\nagent-quota = { command = "mine" }\n', 'tui = { theme = "a" }\n', 'tui.theme = "a"\n', '[mcp_servers.agent-quota]\ncommand = "mine"\n', '  [tui]\n  status_line_provider = { server = "x", tool = "y" }\n'):
            with self.assertRaises(ValueError):
                setup.codex_text(text)

    def test_broken_readings_and_payloads_do_not_break_the_footer(self):
        for bad in ([], {"at": None}, {"at": 1, "balance": {"amount": None}}, {"at": 1, "windows": [{"label": "5h"}]}, {"at": 1, "windows": [{"label": "5h", "used": "x"}]}):
            self.assertFalse(store.sound(bad))
        for host, d in (("codex", {"account": {"rate_limits": [{"primary": {}}]}}), ("codex", {"account": {"rate_limits": "x"}}), ("claude", {"rate_limits": {"five_hour": {"used_percentage": "x"}}}), ("agy", {"quota": {"gemini-5h": 3}})):
            hosts.read(host, d, store.DEFAULTS)
        self.assertEqual(sum(n for _, n, _ in layout.bar(-20, 5, "ok")), 5)

    def test_setup_and_uninstall_give_the_file_back(self):
        path = os.path.join(TMP, "claude", "settings.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        before = {"theme": "dark", "statusLine": {"type": "command", "command": "old.sh"}, "名": "字"}
        store.write(path, before)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": os.path.dirname(path)}), mock.patch.object(sources, "find", lambda n: n == "claude"), \
                mock.patch("sys.stdout", io.StringIO()), mock.patch.object(setup, "font", return_value=("/nope", "/nope")):
            setup.setup(["claude"])
            setup.setup(["claude"])
            self.assertIn("render --host claude", read(path)["statusLine"]["command"])
            setup.uninstall([])
        self.assertEqual(read(path), before)

    def test_uninstall_leaves_what_is_not_ours(self):
        path, font = os.path.join(TMP, "later", "settings.json"), os.path.join(TMP, "their.ttf")
        store.write(path, {"statusLine": {"command": "/opt/my-agent-quota/custom.sh"}})
        self.assertFalse(setup.restore(path, {"where": ["statusLine"], "before": setup.MISSING, "wrote": "/usr/local/bin/agent-quota render --host claude"}))
        open(font, "w").close()
        with mock.patch.object(setup, "font", return_value=(font, font)), mock.patch("sys.stdout", io.StringIO()):
            setup.uninstall([])
        self.assertTrue(os.path.exists(font))

    def test_moving_into_a_folder_keeps_the_project_in_sight(self):
        for here, shown in (("/a/shop", " shop"), ("/a/shop/api", "shop/api"), ("/a/shop/api/v2", "shop/…/v2"), ("/b/shopping", " shopping")):
            s = hosts.plain("claude", {"workspace": {"current_dir": here, "project_dir": "/a/shop"}, "model": "X"})
            first = layout.footer({**s, "branch": ""}, MANY[:2], 120, 4, now=NOW)[0]
            self.assertTrue("".join(t for t, _ in first).strip() == shown.strip(), first)

    def test_a_file_we_change_is_copied_and_keeps_its_ways(self):
        folder = tempfile.mkdtemp(dir=TMP)
        real, link = os.path.join(folder, "real.json"), os.path.join(folder, "settings.json")
        with open(real, "w") as f:
            f.write("before")
        os.chmod(real, 0o640)
        os.symlink(real, link)
        setup.put(link, "after")
        self.assertTrue(os.path.islink(link))
        self.assertEqual((setup.load(real), stat.S_IMODE(os.stat(real).st_mode)), ("after", 0o640))
        kept = os.path.join(os.path.dirname(store.CONFIG), "backup")
        copies = [os.path.join(kept, f) for f in os.listdir(kept) if store.safe(os.path.realpath(real).strip("/")) in f]
        self.assertEqual([(setup.load(c), stat.S_IMODE(os.stat(c).st_mode)) for c in copies], [("before", 0o600)])

    def test_kimi_and_grok_toml_go_in_and_out(self):
        for write, header, other in ((setup.kimi_text, "status_line", "theme"), (setup.grok_text, "ui.status_line", "ui")):
            for text in ("", "a = 1\n", f"[{other}]\ncompact = true\n\n[zz]\nb = 2\n"):
                new = write(text)
                self.assertIn(f"[{header}]\n", new)
                self.assertEqual(write(new), new)
                self.assertEqual(setup.toml_out(new).strip(), text.strip())
            for taken in (f'[{header}]\ncommand = "mine"\n', f'[ {header} ]\ncommand = "mine"\n'):
                with self.assertRaises(ValueError):
                    write(taken)
        for taken in ('[ui]\nstatus_line = { type = "builtin" }\n', '[ui]\nstatus_line.type = "builtin"\n', 'ui.status_line.type = "builtin"\n'):
            with self.assertRaises(ValueError):
                setup.grok_text(taken)

    def test_grok_keeps_how_often_it_asks(self):
        text = "[ui.status_line]\nrefresh_interval = 5\n"
        new = setup.grok_text(text)
        self.assertEqual((new.count("refresh_interval"), new.count("render --host grok")), (1, 1))
        self.assertEqual(setup.toml_out(new), text)
        self.assertIn("refresh_interval = 10", setup.grok_text(""))

    def test_an_old_codex_is_left_as_it_is(self):
        path = os.path.join(TMP, "old-codex", "config.toml")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            f.write("[tui]\nnotify = true\n")
        with mock.patch.dict(os.environ, {"CODEX_HOME": os.path.dirname(path)}), mock.patch.object(sources, "find", lambda n: n if n == "codex" else None), \
                mock.patch.object(sources, "run", return_value="codex-cli 0.177.0"), mock.patch("sys.stdout", io.StringIO()) as out, mock.patch.object(setup, "font", return_value=("/nope", "/nope")):
            setup.setup(["codex"])
        self.assertEqual(setup.load(path), "[tui]\nnotify = true\n")
        self.assertIn("0.177.0 cannot show it yet", out.getvalue())

    def test_an_old_codex_is_told_apart(self):
        for said, old in (("codex-cli 0.177.1", "0.177.1"), ("codex-cli 0.178.0", None), ("codex-cli 0.180.0-alpha.5.1", None), ("codex-cli 1.2.0", None), ("who knows", None)):
            with mock.patch.object(sources, "find", lambda n: n), mock.patch.object(sources, "run", return_value=said):
                self.assertEqual(setup.too_old("codex"), old)

    def test_a_footer_without_a_record_is_taken_out_too(self):
        claude, codex = os.path.join(TMP, "lost", "settings.json"), os.path.join(TMP, "lost", "config.toml")
        os.makedirs(os.path.dirname(claude))
        store.write(claude, {"theme": "dark"})
        with open(codex, "w") as f:
            f.write("[tui]\nnotify = true\n")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": os.path.dirname(claude), "CODEX_HOME": os.path.dirname(codex)}), \
                mock.patch.object(sources, "find", lambda n: n if n in ("claude", "codex") else None), mock.patch.object(setup, "too_old", lambda id: None), \
                mock.patch("sys.stdout", io.StringIO()) as out, mock.patch.object(setup, "font", return_value=("/nope", "/nope")):
            setup.setup(["claude", "codex"])
            self.assertIn("agent-quota", setup.load(codex))
            os.remove(setup.UNDO)
            setup.uninstall([])
        self.assertEqual(read(claude), {"theme": "dark"})
        self.assertEqual(setup.load(codex), "[tui]\nnotify = true\n")
        self.assertIn("not known", out.getvalue())

    def test_uninstall_says_what_it_leaves_behind(self):
        store.write(sources.KEYS, {"glm": "k"})
        with mock.patch("sys.stdout", io.StringIO()) as out:
            setup.uninstall([])
        self.assertIn(sources.KEYS, out.getvalue())
        self.assertEqual(sources.keys(), {"glm": "k"})
        os.remove(sources.KEYS)

    def test_uninstall_has_nothing_to_say_about_files_it_was_never_in(self):
        theirs = '{\n  // mine\n  "theme": "dark"\n}\n'
        path = os.path.join(TMP, "theirs.json")
        with open(path, "w") as f:
            f.write(theirs)
        rows = [("qwen", "Qwen Code", path, ("ui", "statusLine"), {"type": "command", "command": "x render --host qwen"})]
        with mock.patch.object(setup, "hosts", lambda config: rows), mock.patch("sys.stdout", io.StringIO()) as out:
            setup.uninstall([])
        self.assertNotIn(path, out.getvalue())
        with open(path) as f:
            self.assertEqual(f.read(), theirs)

    def test_broken_file_is_left_alone(self):
        with self.assertRaises(ValueError):
            setup.json_set("{ // comment\n}", ("statusLine",), {})


if __name__ == "__main__":
    unittest.main()
