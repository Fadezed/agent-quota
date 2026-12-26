"""python3 -m unittest discover tests"""
import datetime
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp()
os.environ["AGENT_QUOTA_CACHE"] = os.path.join(TMP, "cache")
os.environ["XDG_CONFIG_HOME"] = os.path.join(TMP, "config")
sys.path.insert(0, os.path.join(ROOT, "src"))
from agent_quota import cli, hosts, layout, mcp, paint, setup, sources, store  # noqa: E402

NOW = time.time()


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
    def test_always_fits(self):
        for count in range(0, 13):
            for room in range(20, 221, 7):
                for logos in (True, False):
                    for height in (1, 2, 3, 4, 6):
                        out = layout.lines(*layout.footer(SESSION, MANY[:count], room, height, logos, NOW))
                        self.assertLessEqual(len(out), height)
                        for line in out:
                            self.assertLessEqual(layout.width(line), room, (count, room, logos, height, flat(line)))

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
        def drawn(count, *hours, room=112, height=4, host="claude"):
            codex = plan(w("5h", 60, 3), w("7d", 9, 150), cards={"count": count, "ends": [NOW + h * 3600 for h in hours]})
            return layout.lines(*layout.footer({**SESSION, "plan": host}, [MANY[0], ("codex", codex), MANY[2]], room, height, True, NOW))
        day = time.strftime("%m-%d", time.localtime(NOW + 400 * 3600))
        rows = [flat(l) for l in drawn(2, 400, 900)]
        self.assertIn("reset", rows[3])
        self.assertEqual(rows[3].index("×2"), rows[2].index("9%"))  # same columns as the windows above
        self.assertEqual(rows[3].index(day), rows[2].index(time.strftime("%m-%d", time.localtime(NOW + 150 * 3600))))
        for hours, role in ((30, "warn"), (400, "sub")):  # the date of the card is the last one in its row
            self.assertEqual([r for t, r in drawn(1, hours)[3] if "-" in t][-1], role)
        self.assertNotIn("reset", " ".join(map(flat, drawn(0))))
        self.assertNotIn("reset", " ".join(map(flat, drawn(1, -5))))  # expired since we last asked
        self.assertIn("×1", " ".join(map(flat, drawn(2, -5, 400))))
        self.assertIn("×3", " ".join(map(flat, drawn(3))))  # a count without dates
        rows = [flat(l) for l in drawn(2, 400, height=3, host="codex", room=140)]
        self.assertEqual(len(rows), 3)
        self.assertIn("reset ×2 " + day, rows[2])
        for room in range(20, 200):
            for height in (1, 2, 3, 4):
                for line in drawn(2, 400, room=room, height=height):
                    self.assertLessEqual(layout.width(line), room)

    def test_models_of_the_other_plans(self):
        def drawn(room, height=4):
            plans = [(p, {**r, "model": ""}) if p == "claude" else (p, r) for p, r in MANY[:3]]
            first, columns, _ = layout.footer(SESSION, plans, room, height, False, NOW)
            return [[flat(l) for l in c] for c in columns]
        roomy = drawn(160)
        self.assertEqual([c[2].strip() for c in roomy[1:]], ["GPT-6.2-Sol medium", "Gemini 4 Neon"])
        self.assertNotIn("Opus", " ".join(roomy[0]))
        low = drawn(160, 3)  # Codex: no row left below, so it follows the first one
        self.assertTrue(low[1][0].endswith("  GPT-6.2-Sol medium"), low)
        self.assertEqual([len(c) for c in low], [2, 2, 2])
        held = [("claude", MANY[0][1]), ("codex", {**MANY[1][1], "cards": {"count": 2, "ends": [NOW + 864000] * 2}})]
        _, columns, _ = layout.footer(SESSION, held, 160, 4, False, NOW)
        self.assertIn("reset ×2", flat(columns[1][1]))  # the cards make room for the name
        self.assertEqual(flat(columns[1][2]).strip(), "GPT-6.2-Sol medium")
        narrow = " ".join(l for c in drawn(75) for l in c)  # the names go before any number does
        self.assertNotIn("GPT", narrow)
        for number in ("34%", "71%", "14%", "60%", "9%", "28%"):
            self.assertIn(number, narrow)

    def test_current_cli_leads_and_the_rest_stay(self):
        _, columns, _ = layout.footer({**SESSION, "plan": "agy"}, MANY[:4], 200, logos=False, now=NOW)
        self.assertEqual(flat(columns[0][0])[:7], "    5h ")  # its name is on the first row, right above
        self.assertEqual([flat(c[0]).split()[0] for c in columns[1:]], ["claude", "codex", "copilot"])

    def test_a_window_too_many_does_not_shrink_the_rest(self):
        plans = [("codex", plan(w("5h", 60, 9000), w("7d", 9, 500000))), ("claude", plan(w("5h", 34, 7000), w("7d", 71, 200000), w("Fable", 14, 100000)))]
        _, columns, _ = layout.footer({**SESSION, "plan": "codex"}, plans, 112, 3, now=NOW)
        self.assertEqual(len(columns[1]), 2)
        self.assertIn(layout.BAR["on"], flat(columns[1][0]))
        self.assertRegex(flat(columns[1][0]), r"34% .*\d\d:\d\d")

    def test_one_line_hosts(self):
        first, columns, _ = layout.footer({**SESSION, "account": None, "speed": None, "dir": "", "added": 0}, MANY[:3], 120, 1, now=NOW)
        self.assertEqual(columns, [])
        self.assertIn("41%   5h ", flat(first))
        self.assertIn("   7d ", flat(first))

    def test_path_is_only_the_folder(self):
        first = flat(layout.footer(SESSION, MANY[:3], 200, now=NOW)[0])
        self.assertIn("shop-checkout-service checkout-page  +682", first)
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

    def test_codex_tree(self):
        first, columns, hidden = layout.footer({**SESSION, "plan": "codex"}, MANY, 220, now=NOW)
        tree = paint.tree(first, columns, hidden, "mid", lambda c, i: c)
        self.assertLessEqual(paint.nodes(tree), 256)
        self.assertLess(len(json.dumps(tree)), 65536)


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
        plan = {"data": {"codingPlanInstanceInfos": [{"planName": "Pro", "codingPlanQuotaInfo": {
            "per5HourUsedQuota": "52", "per5HourTotalQuota": "1000", "per5HourQuotaNextRefreshTime": 1700000300000, "perWeekUsedQuota": 800, "perWeekTotalQuota": 5000,
            "perBillMonthUsedQuota": 0, "perBillMonthTotalQuota": 0}}]}}
        self.assertEqual([(x["label"], x["used"], x["reset"]) for x in sources.qwen_coding_windows(plan)], [("5h", 5, 1700000300), ("7d", 16, None)])
        with self.assertRaisesRegex(ValueError, "ConsoleNeedLogin"):
            sources.qwen_coding_windows({"code": "ConsoleNeedLogin"})

    def test_cursor_and_qoder(self):
        self.assertEqual(sources.cursor_windows({"billingCycleEnd": "2026-02-01T00:00:00.000Z", "individualUsage": {"plan": {"used": 1500, "limit": 5000, "totalPercentUsed": 30.4}}})[0]["used"], 30)
        self.assertEqual(sources.cursor_windows({"individualUsage": {"plan": {"limit": 0}}, "teamUsage": {"pooled": {"used": 5, "limit": 10}}})[0]["used"], 50)
        q = {"nextResetAt": "2026-09-01T00:00:00Z", "totalQuota": {"quotaSummary": {"usedValue": 1500, "limitValue": 1500}}, "sharedQuota": {"quotaSummary": {"usedValue": 200, "limitValue": 1000}}}
        self.assertEqual(sources.qoder_windows(q)[0]["used"], 68)
        for call in (lambda: sources.cursor_windows({}), lambda: sources.qoder_windows({"totalQuota": None})):
            with self.assertRaises(ValueError):
                call()

    def test_a_cookie_goes_to_its_own_site_and_brings_nothing_else(self):
        seen = []

        def get(url, headers, body=None):
            seen.append((url.split("/")[2], headers["Cookie"]))
            return {"individualUsage": {"plan": {"totalPercentUsed": 1}}, "totalQuota": {"quotaSummary": {"usedValue": 1, "limitValue": 2}}}
        with mock.patch.object(sources, "get", get):
            for pasted in ("Cookie: a=1; WorkosCursorSessionToken=u%3A%3Aj.w.t; b=2", "WorkosCursorSessionToken=u%3A%3Aj.w.t", "u%3A%3Aj.w.t"):
                sources.cursor(pasted)
            with self.assertRaisesRegex(ValueError, "no Workos"):
                sources.cursor("Cookie: session=abc; auth=xyz")
            with mock.patch("sys.stdin", io.StringIO("Cookie: a=1; WorkosCursorSessionToken=t; b=2\n")), mock.patch("sys.stdout", io.StringIO()):
                setup.add(["cursor"])
            self.assertEqual(sources.keys()["cursor"], "WorkosCursorSessionToken=t")
            setup.remove(["cursor"])
            seen.pop()
            sources.qoder("cookie: a=1; b=2")
            sources.qoder_cn("a=1; b=2")
        self.assertEqual(seen, [("cursor.com", "WorkosCursorSessionToken=u%3A%3Aj.w.t")] * 3 + [("qoder.com", "a=1; b=2"), ("qoder.com.cn", "a=1; b=2")])

    def test_a_long_cookie_can_be_pasted(self):
        import pty
        text = "a=" + "x" * 5000
        pid, fd = pty.fork()
        if not pid:
            got = setup.secret("cookie: ")
            os.write(1, f"[{len(got)} {got == text}]".encode())
            os._exit(0)
        out = b""
        while b"cookie: " not in out:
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
            self.assertEqual(sources.refresh(store.DEFAULTS, force=True), {"glm": "ValueError: Invalid API key: … / …"})

    def test_what_is_on_this_machine_is_found(self):
        with mock.patch.object(sources, "find", lambda n: n in ("arkcli", "bl", "gh")), mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "k"}, clear=True):
            self.assertEqual([j[0] for j in sources.jobs(store.DEFAULTS)], ["copilot", "doubao", "qwen", "deepseek"])
            os.environ["BAILIAN_CODING_PLAN_API_KEY"] = "k"
            self.assertEqual([j[0] for j in sources.jobs(store.DEFAULTS)], ["copilot", "doubao", "deepseek", "qwen"])

    def test_tools(self):
        got = sources.codexbar_readings([{"provider": "qoder", "usage": {"primary": {"usedPercent": 31.4, "resetsAt": "2027-01-01T00:00:00Z"}, "updatedAt": "2026-12-26T00:00:00Z"}},
                                         {"provider": "zai", "usage": {"primary": {"usedPercent": 5, "windowMinutes": 300}, "secondary": {"usedPercent": 6, "windowMinutes": 10080}}},
                                         {"provider": "broken", "error": {"message": "x"}}])
        self.assertEqual({k: self.pairs(v["windows"]) for k, v in got.items()}, {"qoder": [("mo", 31)], "glm": [("5h", 5), ("7d", 6)]})
        got = sources.openusage_readings({"providers": {"cursor": {"resources": {"totalUsage": {"kind": "consumption", "utilization": 0.44, "windowSeconds": 2592000}}},
                                                        "openrouter": {"resources": {"credits": {"kind": "balance", "unit": "usd", "available": 3.1}}}}})
        self.assertEqual(self.pairs(got["cursor"]["windows"]), [("mo", 44)])
        self.assertEqual(got["openrouter"]["balance"]["amount"], 3.1)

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
        store.write(path, {"rows": "four", "hide": "agy", "order": ["codex"], "logos": True, "nonsense": 1})
        with mock.patch.object(store, "CONFIG", path):
            config = store.config()
        self.assertEqual((config["rows"], config["hide"], config["order"], config["logos"]), (4, [], ["codex"], True))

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

    def test_command_line_survives_junk(self):
        for junk in ("", "[]", "{", '{"model": 3}'):
            p = subprocess.run([os.path.join(ROOT, "bin", "agent-quota"), "render", "--host", "claude"], input=junk, capture_output=True, text=True,
                               env={**os.environ, "COLUMNS": "100", "PATH": "/usr/bin:/bin"})
            self.assertEqual((p.returncode, p.stderr), (0, ""), junk)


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

    def test_settings_added_next_to_ours_stay_where_they_are(self):
        text = setup.codex_text('[other]\na = 1\n').replace("[mcp_servers.agent-quota]", 'theme = "x"\n\n[mcp_servers.agent-quota]') + '\n[mcp_servers.agent-quota.tools.statusline]\napproval_mode = "auto"\n\n[last]\nb = 2\n'
        path = os.path.join(TMP, "config.toml")
        with open(path, "w") as f:
            f.write(text)
        self.assertTrue(setup.restore(path, {"where": None}))
        self.assertEqual(setup.load(path), '[other]\na = 1\n\n[tui]\n\ntheme = "x"\n\n[last]\nb = 2\n')
        self.assertFalse(setup.restore(path, {"where": None}))

    def test_toml_we_cannot_add_to_is_left_alone(self):
        for text in ('tui = { theme = "a" }\n', 'tui.theme = "a"\n', '[mcp_servers.agent-quota]\ncommand = "mine"\n', '  [tui]\n  status_line_provider = { server = "x", tool = "y" }\n'):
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
            self.assertTrue("".join(t for t, _ in first).endswith(shown), first)

    def test_broken_file_is_left_alone(self):
        with self.assertRaises(ValueError):
            setup.json_set("{ // comment\n}", ("statusLine",), {})


if __name__ == "__main__":
    unittest.main()
