"""Reading each plan. Every reader returns {plan: reading} or raises; a failure keeps the last reading.

Three kinds, in the order they are trusted:
  1. the vendor's own CLI (claude, codex, agy, gh, arkcli, bl), which never costs quota and never shows us a login;
  2. the vendor's own API, with a key (or, where there are no keys, a login cookie) you gave us, sent to that vendor
     and nowhere else;
  3. a usage tool you already run (CodexBar, OpenUsage) and any command that prints our JSON.
"""
import datetime
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time

from . import __version__, speeds, store
from .plans import known

WAIT = 25
KEYS = os.path.join(os.path.dirname(store.CONFIG), "keys.json")
EXTRA_PATH = ["~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "~/.npm-global/bin", "~/.bun/bin"]


def path():
    """Footers often run with a bare PATH; add the usual places CLIs live."""
    return os.pathsep.join([os.environ.get("PATH", "")] + [os.path.expanduser(p) for p in EXTRA_PATH])


def find(name):
    return shutil.which(name, path=path())


def run(cmd, wait=WAIT, env=None, shell=False):
    os.makedirs(store.CACHE, exist_ok=True)
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                         cwd=store.CACHE, env={k: v for k, v in {**os.environ, "PATH": path(), **(env or {})}.items() if v != ""}, shell=shell, start_new_session=True)
    try:
        return p.communicate(timeout=wait)[0]
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)  # the whole group: CLIs start helpers of their own
        p.communicate()
        raise


def ask(cmd, sign_in, **more):
    """Run a vendor's CLI and read its JSON. One that prints something else is mostly not signed in."""
    try:
        return json.loads(run(cmd, **more))
    except ValueError:
        raise ValueError(f"no numbers from {os.path.basename(cmd[0])}; signed in? ({sign_in})") from None


# ---------- small helpers

def when(value):
    """ISO time, 'YYYY-MM-DD', seconds or milliseconds → seconds; None when there is none."""
    if value in (None, "", 0):
        return None
    if isinstance(value, (int, float)):
        return int(value / 1000 if value > 1e11 else value)
    text = str(value).strip()
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return when(float(text))
    text = re.sub(r"(\.\d{1,6})\d*", r"\1", text).replace("Z", "+00:00")
    text = re.sub(r"\.(\d{1,6})(?=[+-]|$)", lambda m: "." + m[1].ljust(6, "0"), text)
    try:
        at = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    return int((at if at.tzinfo else at.replace(tzinfo=datetime.timezone.utc)).timestamp())


def percent(value):
    return max(0, round(float(str(value).rstrip("%"))))


def span(minutes):
    """Window length → its label."""
    m = float(minutes or 0)
    if not m:
        return ""
    if m <= 90:
        return f"{round(m)}m" if m < 60 else "1h"
    if m < 1440:
        return f"{round(m / 60)}h"
    if m < 40000:
        return f"{round(m / 1440)}d"
    return "mo"


def window(label, used, reset=None, id=None):
    return {"id": id or label, "label": label, "used": percent(used), "reset": when(reset)}


def money(amount, currency="USD"):
    return {"amount": round(float(amount), 2), "currency": (currency or "USD").upper()}


def keys():
    try:
        with open(KEYS, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def key(plan):
    """A key saved with `agent-quota add`, or one already in the environment. Without the line end an .env file from Windows leaves on it."""
    for k in (keys().get(plan), *map(os.environ.get, API[plan][1])):
        if str(k or "").strip():
            return str(k).strip()
    return None


def hidden(text, *typed):
    """An error, fit to be shown and pasted into an issue: vendors sometimes repeat the key they refuse. Cut only once no key is left: half a key would not be found."""
    for k in [*typed, *keys().values(), *(os.environ.get(n) for _, names, _ in API.values() for n in names)]:
        if str(k or "").strip():
            text = text.replace(str(k).strip(), "…")
    return re.sub(r"\b(sk-|eyJ)[\w.-]{6,}", "…", text)[:200]


class Refused(Exception):
    """The vendor does not accept this key or cookie."""


def said(e, *typed):
    """An error in words: what we raise ourselves needs no class name in front."""
    if isinstance(e, subprocess.TimeoutExpired):  # its own text is the whole command
        return f"no answer in {round(e.timeout)} seconds"
    return hidden(str(e) if type(e) in (ValueError, Refused) else f"{type(e).__name__}: {e}", *typed)


def get(url, headers, body=None):
    import urllib.error
    import urllib.request  # here, not on top: drawing the footer must not pay for it

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):  # a key must not follow a redirect to another host
            return None
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Accept": "application/json", "User-Agent": f"agent-quota/{__version__}",
                                                 **({"Content-Type": "application/json"} if data else {}), **headers})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=WAIT) as answer:
            return json.loads(answer.read(2_000_000))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403) or 300 <= e.code < 400:  # a redirect is the way to a login page
            raise Refused(f"key or login refused ({e.code})") from None
        raise


def dig(data, name):
    """The first object that has `name`, however deep; consoles wrap answers in layers, some of them JSON in a string."""
    if isinstance(data, str) and name in data:
        try:
            data = json.loads(data)
        except ValueError:
            return None
    if isinstance(data, dict) and data.get(name) is not None:
        return data
    inner = data.values() if isinstance(data, dict) else data if isinstance(data, list) else ()
    return next(filter(None, (dig(x, name) for x in inner)), None)


def bearer(k):
    return {"Authorization": "Bearer " + k}


# ---------- 1. the vendor's own CLI

def claude(plan="claude", folder=None):
    """`claude -p /usage` prints the plan limits without calling a model."""
    default = not folder or os.path.realpath(os.path.expanduser(folder)) == os.path.realpath(os.path.expanduser("~/.claude"))
    env = {"CLAUDE_CONFIG_DIR": "" if default else os.path.expanduser(folder)}  # "": the CLI that called us may have one of its own
    out = ask([find("claude"), "-p", "/usage", "--output-format", "json", "--no-session-persistence",
               "--setting-sources", "", "--strict-mcp-config"], "claude, then /login", env=env)
    return {plan: {"windows": claude_windows(out["result"])}}


def claude_windows(text, now=None):
    out = []
    for name, used, at, zone in re.findall(
            r"^Current (session|week \([^)]*\)): <?(\d+(?:\.\d+)?)% used(?:.*?resets (.+?) \(([^)]+)\))?", text, re.M):
        inside = re.search(r"\((.*)\)", name)
        label = "5h" if name == "session" else "7d" if inside[1].lower() == "all models" else inside[1].split()[0]
        out.append(window(label, used, claude_reset(at, zone, now) if at else None))
    if not out:
        raise ValueError("no plan limits from claude; offline, or not signed in with a subscription? (claude, then /login)")
    return out


def claude_reset(text, zone, now=None):
    """'Dec 27 at 11pm' or '3:40pm' in 'Asia/Shanghai' → seconds. No year is given: take the next one."""
    try:
        import zoneinfo
        tz = zoneinfo.ZoneInfo(zone)
    except Exception:
        tz = None
    now = now or datetime.datetime.now(tz)
    text = text.strip().upper().replace(" AT ", " ")
    for form in ("%b %d %I%p", "%b %d %I:%M%p", "%I%p", "%I:%M%p"):
        for year in (now.year, now.year + 1):
            try:
                at = datetime.datetime.strptime(f"{year} {text}", "%Y " + form)
            except ValueError:
                continue
            if "%b" not in form:
                at = at.replace(month=now.month, day=now.day)
                if at.replace(tzinfo=tz) < now - datetime.timedelta(minutes=5):
                    at += datetime.timedelta(days=1)
                return int(at.replace(tzinfo=tz).timestamp())
            if at.replace(tzinfo=tz) > now - datetime.timedelta(days=2):
                return int(at.replace(tzinfo=tz).timestamp())
    return None


def codex():
    """`codex app-server` answers account/rateLimits/read, the same numbers as /status."""
    os.makedirs(store.CACHE, exist_ok=True)
    p = subprocess.Popen([find("codex"), "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         text=True, cwd=store.CACHE, env={**os.environ, "PATH": path()}, start_new_session=True)

    def stop():
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
    timer = threading.Timer(WAIT, stop)
    timer.start()

    def send(message):
        p.stdin.write(json.dumps(message) + "\n")
        p.stdin.flush()
    try:
        send({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "agent-quota", "version": __version__}}})
        for line in p.stdout:
            m = json.loads(line)
            if m.get("id") == 1:
                send({"method": "initialized"})
                send({"id": 2, "method": "account/rateLimits/read"})
            elif m.get("id") == 2:
                if "result" not in m:
                    raise ValueError(f"{(m.get('error') or {}).get('message') or 'no numbers from codex'}; signed in? (codex login)")
                return {"codex": {"windows": codex_windows(m["result"]["rateLimits"]), "cards": codex_cards(m["result"])}}
        raise ValueError("codex did not answer")
    finally:
        timer.cancel()
        stop()
        p.wait()


def codex_cards(result):
    """Reset cards: each one brings the limits back once, and most expire. We only count them, never use one."""
    d = result.get("rateLimitResetCredits") or {}
    ends = [when(c.get("expiresAt")) for c in d.get("credits") or [] if c.get("status", "available") == "available"]
    return {"count": int(d.get("availableCount") or 0), "ends": sorted(e for e in ends if e and e > time.time())}


def codex_windows(limits):
    """Both spellings: app-server (usedPercent) and the footer snapshot (used_percent)."""
    out = []
    for names in (("primary", "primary_limit"), ("secondary", "secondary_limit")):
        w = next((limits[n] for n in names if limits.get(n)), None)
        if w:
            used = w.get("usedPercent", w.get("used_percent"))
            if used is None:
                continue
            label = span(w.get("windowDurationMins", w.get("window_minutes"))) or ("5h" if not out else "7d")
            out.append(window(label, used, w.get("resetsAt", w.get("resets_at"))))
    return out


def agy():
    """`agy usage --json`, documented by Google for scripts. It starts a new log on every run, never removes one, and writes the account's email into it: no log for ours."""
    out = ask([find("agy"), "--log-file", os.devnull, "usage", "--json"], "agy")
    buckets = {b["id"]: b for g in out["command"]["data"]["groups"] for b in g["buckets"]}
    return {"agy": {"windows": agy_windows(buckets)}}


def agy_windows(buckets):
    out = []
    for prefix, name in (("gemini", ""), ("3p", "3p")):
        for tail, label in (("5h", "5h"), ("weekly", "7d")):
            b = buckets.get(f"{prefix}-{tail}")
            if not b or b.get("disabled") or b.get("remaining_fraction") is None:
                continue
            used = (1 - b["remaining_fraction"]) * 100
            if name and round(used) == 0:
                continue  # Claude and GPT inside agy: only worth a row once used
            out.append(window(name + " " + label if name else label, used, b.get("reset_time")))
    if not out:
        raise ValueError("no buckets")
    return out


def copilot():
    """GitHub's own endpoint behind the Copilot menu, asked through your `gh` login. Not a documented API."""
    d = ask([find("gh"), "api", "copilot_internal/user"], "gh auth login")
    reset = d.get("quota_reset_date_utc") or d.get("quota_reset_date") or d.get("limited_user_reset_date")
    out = []
    for name, label in (("premium_interactions", "mo"), ("chat", "chat"), ("completions", "code")):
        q = (d.get("quota_snapshots") or {}).get(name) or {}
        if q.get("unlimited") or not q.get("entitlement") or q.get("percent_remaining") is None:
            continue
        out.append(window(label, 100 - q["percent_remaining"], reset))
        if label == "mo":
            break  # paid plans: chat and completions are not what runs out
    if not out:
        raise ValueError("no limited Copilot quota")
    return {"copilot": {"windows": out}}


def grok():
    """`grok usage --json` of Grok Build, which was the Cursor CLI until December 2026. Version 1 has the option but no numbers."""
    return {"grok": {"windows": grok_windows(ask([find("grok"), "usage", "--json"], "grok login; older than 2: grok update --channel unified"))}}


def grok_windows(d):
    if d.get("status") != "ok" or d.get("usedPercent") is None:
        raise ValueError(f"no plan usage from grok (status: {d.get('status')})")
    return [window({"daily": "1d", "weekly": "7d", "monthly": "mo"}.get(d.get("period"), "mo"), d["usedPercent"], d.get("resetsAt"))]


def doubao():
    """`arkcli usage plan`, Volcengine's own CLI: Coding Plan and Agent Plan, yours or your team's."""
    return {"doubao": {"windows": doubao_windows(ask([find("arkcli"), "usage", "plan", "--format", "json"], "arkcli auth login", env={"ARKCLI_NO_UPDATE_NOTIFIER": "1"}))}}


def doubao_windows(d):
    """The first plan you have is shown by its windows alone; a second one gets its name in front, once it is used."""
    out, more, plans = [], [], {i.get("product"): i for i in d.get("items") or [] if i.get("subscribed") is not False and i.get("periods")}
    for product, name in (("coding-plan", "code"), ("agent-plan", "agent"), ("coding-plan-team", "team"), ("agent-plan-team", "team")):
        first = not out
        for row in (plans.get(product) or {}).get("periods") or []:
            label = {"session": "5h", "weekly": "7d", "monthly": "mo"}.get(row["label"], row["label"])
            if row.get("percent") is not None and (first or round(row["percent"])):
                (out if first else more).append(window(label if first else name + " " + label, row["percent"], row.get("reset_at")))
    if not out:
        raise ValueError("no plan, or not signed in (arkcli auth login)")
    return (out + sorted(more, key=lambda w: -w["used"]))[:4]


def qwen():
    """Token Plan of Alibaba Model Studio (Bailian), asked through its own CLI, `bl`. China first, then international."""
    error = None
    for region, site in (("cn-beijing", "domestic"), ("ap-southeast-1", "international")):
        try:
            return {"qwen": {"windows": qwen_windows(ask([
                find("bl"), "console", "call", "--api", "zeldaHttp.apikeyMgr./tokenplan/personal/api/v2/usage", "--data", "{}",
                "--console-region", region, "--console-site", site, "--output", "json"], "bl auth login --oauth"))}}
        except (ValueError, subprocess.TimeoutExpired) as e:
            error = error or e
    raise error


def qwen_windows(d):
    out = []
    for label, name in (("5h", "per5Hour"), ("7d", "per1Week"), ("mo", "per1Month")):
        row = dig(d, name + "Percentage")
        if row:
            out.append(window(label, float(row[name + "Percentage"]) * 100, row.get(name + "ResetTime")))
    if not out:
        raise ValueError("no token plan, or not signed in (bl auth login --oauth)")
    return out


# ---------- 2. the vendor's own API

def deepseek(k):
    d = get("https://api.deepseek.com/user/balance", bearer(k))["balance_infos"][0]
    return {"balance": money(d["total_balance"], d["currency"])}


def regions(read, *hosts):
    """A key works on its own site only, the Chinese or an international one: ask until one knows it. One that cannot be reached from here may not be the one."""
    away = None
    for host in hosts:
        try:
            return read(host)
        except Refused:
            pass
        except OSError as e:
            if hasattr(e, "code"):  # it did answer
                raise
            away = away or e
    raise away or Refused("key refused by every region")


def moonshot(k):
    """Pay-as-you-go keys of the Kimi platform."""
    return {"balance": regions(lambda host: money(get(f"https://{host}/v1/users/me/balance", bearer(k))["data"]["available_balance"],
                                                  "CNY" if host.endswith(".cn") else "USD"), "api.moonshot.cn", "api.moonshot.ai")}


def kimi(k):
    return {"windows": regions(lambda host: kimi_windows(get(f"https://{host}/coding/v1/usages", bearer(k))), "api.kimi.com", "api.kimi.ai")}


def kimi_windows(d):
    out = {}
    for name, label in (("limit_5h", "5h"), ("limit_7d", "7d"), ("limit_month_total", "mo")):
        w = (d.get("usages") or {}).get(name)
        if w and w.get("used_ratio") is not None:
            out[label] = window(label, float(w["used_ratio"]) * 100, w.get("reset_time"))

    def counted(label, row):
        limit = float(row.get("limit") or 0)
        if limit <= 0 or label in out:
            return
        used = float(row["used"]) if row.get("used") is not None else limit - float(row.get("remaining") or 0)
        out[label] = window(label, used / limit * 100, next((row[n] for n in ("reset_at", "resetAt", "reset_time", "resetTime") if row.get(n)), None))
    units = {"TIME_UNIT_MINUTE": 1, "TIME_UNIT_HOUR": 60, "TIME_UNIT_DAY": 1440}
    for item in d.get("limits") or []:
        w = item.get("window") or {}
        counted(span(float(w.get("duration") or 0) * units.get(w.get("timeUnit"), 1)) or "5h", item.get("detail") or item)
    if d.get("usage"):
        counted("7d", d["usage"])
    if not out:
        raise ValueError("no windows")
    return sorted(out.values(), key=lambda w: ["5h", "7d", "mo"].index(w["label"]) if w["label"] in ("5h", "7d", "mo") else 9)


def glm(k):
    return {"windows": regions(lambda host: glm_windows(get(f"https://{host}/api/monitor/usage/quota/limit", {"Authorization": k, "Accept-Language": "en-US,en"})),
                               "open.bigmodel.cn", "api.z.ai")}


def glm_windows(d):
    """unit 3 = the 5-hour window, unit 6 = the week; TIME_LIMIT is the monthly tool allowance."""
    out = []
    if not d.get("data"):  # a key it does not know: status 200, and the reason in the answer
        raise (Refused if d.get("code") in (401, 1000) else ValueError)(d.get("msg") or "no limits")
    for row in d["data"]["limits"]:
        kind = str(row.get("type", "")).upper()
        if row.get("percentage") is None:
            continue
        if kind == "TOKENS_LIMIT":
            label = {3: "5h", 6: "7d"}.get(row.get("unit"), "5h")
        elif kind == "TIME_LIMIT":
            label = "mcp"
        else:
            continue
        if label not in [w["label"] for w in out]:
            out.append(window(label, row["percentage"], row.get("nextResetTime")))
    if not out:
        raise ValueError("no limits")
    return sorted(out, key=lambda w: ["5h", "7d", "mcp"].index(w["label"]))


def minimax(k):
    return {"windows": regions(lambda host: minimax_windows(get(f"https://{host}/backend/account/token_plan/remains_percent", bearer(k))),
                               "api.minimax.cn", "api.minimax.io")}


def minimax_windows(d):
    rows = d.get("model_remains") or []
    row = next((r for r in rows if r.get("model_name") == "general"), rows[0] if rows else None)
    if not row:
        said = d.get("base_resp") or {}  # the status is 200 even for a key it does not know
        raise (Refused if said.get("status_code") in (1004, 1016) else ValueError)(said.get("status_msg") or "no limits")
    out = []
    for label, name, end in (("5h", "current_interval", "end_time"), ("7d", "current_weekly", "weekly_end_time")):
        if row.get(name + "_used_percent") is not None and row.get(name + "_status") != 3:  # 3 = no limit
            out.append(window(label, row[name + "_used_percent"], row.get(end)))
    return out


def mimo(k):
    d = regions(lambda host: get(f"https://token-plan-{host}.xiaomimimo.com/v1/platform/token_plan", bearer(k)), "cn", "sgp", "ams")
    q = d["quota"]
    return {"windows": [window("mo", q["used_credits"] / q["total_credits"] * 100, (d.get("period") or {}).get("end_at"))]}


def openrouter(k):
    d = get("https://openrouter.ai/api/v1/key", bearer(k))["data"]
    if d.get("limit"):
        label = {"daily": "1d", "weekly": "7d", "monthly": "mo"}.get(d.get("limit_reset"), "cap")
        return {"windows": [window(label, (d["limit"] - d["limit_remaining"]) / d["limit"] * 100, (d.get("effective_budget") or {}).get("resets_at"))]}
    c = get("https://openrouter.ai/api/v1/credits", bearer(k))["data"]
    return {"balance": money(c["total_credits"] - c["total_usage"])}


def qwen_coding(k):
    """Coding Plan of Alibaba Model Studio. Some mainland accounts are only answered in the console, not to a key."""
    error = None
    for host, region, code in (("bailian.console.aliyun.com", "cn-beijing", "cn"), ("modelstudio.console.alibabacloud.com", "ap-southeast-1", "intl")):
        url = (f"https://{host}/data/api.json?action=zeldaEasy.broadscope-bailian.codingPlan.queryCodingPlanInstanceInfoV2"
               f"&product=broadscope-bailian&api=queryCodingPlanInstanceInfoV2&currentRegionId={region}")
        try:
            return {"windows": qwen_coding_windows(get(url, {**bearer(k), "x-api-key": k, "X-DashScope-API-Key": k},
                                                       {"queryCodingPlanInstanceInfoRequest": {"commodityCode": f"sfm_codingplan_public_{code}"}}))}
        except (Refused, ValueError) as e:
            error = error or e
    raise error


def qwen_coding_windows(d):
    out = []
    for label, name in (("5h", "per5Hour"), ("7d", "perWeek"), ("mo", "perBillMonth")):
        row = dig(d, name + "TotalQuota")
        if row and float(row[name + "TotalQuota"]) > 0 and row.get(name + "UsedQuota") is not None:
            out.append(window(label, float(row[name + "UsedQuota"]) / float(row[name + "TotalQuota"]) * 100, row.get(name + "QuotaNextRefreshTime")))
    if not out:
        raise ValueError("no coding plan in the answer: " + str(d.get("message") or d.get("code") or "")[:80])
    return out


def cookie(text, name=None):
    """What was pasted → a Cookie header; with `name`, that one cookie and nothing else that came along."""
    text = re.sub(r"^cookie:\s*", "", text.strip(), flags=re.I)
    if not name:
        return text
    found = re.search(rf"(?:^|;)\s*{name}=([^;\s]+)", text)
    if not found and re.search(r"[=;\s]", text):  # cookies of some other site: they are not for this one
        raise ValueError(f"no {name} in it")
    return f"{name}={found[1] if found else text}"


def qoder(k, host="qoder.com"):
    """Qoder has no keys: the number behind its usage page, asked with the login cookie you pasted."""
    return {"windows": qoder_windows(get(f"https://{host}/api/v2/me/usages/big_model_credits", {
        "Cookie": cookie(k), "Origin": f"https://{host}", "Referer": f"https://{host}/account/usage", "X-Requested-With": "XMLHttpRequest"}))}


def qoder_cn(k):
    return qoder(k, "qoder.com.cn")


def qoder_windows(d):
    """Your credits and those shared with you, as one number."""
    used = limit = 0
    for name in ("totalQuota", "sharedQuota"):
        row = (d.get(name) or {}).get("quotaSummary") or {}
        used, limit = used + (row.get("usedValue") or 0), limit + (row.get("limitValue") or 0)
    if not limit:
        raise ValueError("no credits")
    return [window("mo", used / limit * 100, d.get("nextResetAt"))]


SESSION = {"cursor": "WorkosCursorSessionToken"}  # the one cookie that is needed; the rest is neither sent nor kept


def cursor(k):
    """Cursor has no keys for this: the number behind cursor.com's dashboard, asked with the login cookie you pasted."""
    return {"windows": cursor_windows(get("https://cursor.com/api/usage-summary", {"Cookie": cookie(k, SESSION["cursor"])}))}


def cursor_windows(d):
    mine, team = d.get("individualUsage") or {}, d.get("teamUsage") or {}
    plan = mine.get("plan") or {}
    used = plan.get("totalPercentUsed")
    if used is None:
        row = next((r for r in (plan, mine.get("overall") or {}, team.get("pooled") or {}) if r.get("limit")), None)
        if not row:
            raise ValueError("no limits")
        used = (row.get("used") or 0) / row["limit"] * 100
    return [window("mo", used, d.get("billingCycleEnd"))]


# plan: (reader, environment names, where to get the key)
API = {
    "glm": (glm, ("ZHIPU_API_KEY", "ZHIPUAI_API_KEY", "BIGMODEL_API_KEY", "GLM_API_KEY", "Z_AI_API_KEY", "ZAI_API_KEY"), "https://bigmodel.cn/usercenter/proj-mgmt/apikeys"),
    "kimi": (kimi, ("KIMI_CODE_API_KEY",), "https://www.kimi.com/code/console"),
    "deepseek": (deepseek, ("DEEPSEEK_API_KEY",), "https://platform.deepseek.com/api_keys"),
    "minimax": (minimax, ("MINIMAX_CODING_API_KEY",), "https://platform.minimax.cn"),
    "mimo": (mimo, ("MIMO_TOKEN_PLAN_KEY",), "https://mimo.mi.com"),
    "moonshot": (moonshot, ("MOONSHOT_API_KEY",), "https://platform.kimi.com/console/api-keys"),
    "openrouter": (openrouter, ("OPENROUTER_API_KEY",), "https://openrouter.ai/settings/keys"),
    "qwen": (qwen_coding, ("BAILIAN_CODING_PLAN_API_KEY", "ALIBABA_CODING_PLAN_API_KEY"), "https://bailian.console.aliyun.com"),
    "cursor": (cursor, ("CURSOR_COOKIE",), "https://cursor.com/dashboard"),
    "qoder": (qoder, ("QODER_COOKIE",), "https://qoder.com/account/usage"),
    "qoder-cn": (qoder_cn, ("QODER_CN_COOKIE",), "https://qoder.com.cn/account/usage"),
}
COOKIES = ("cursor", "qoder", "qoder-cn")  # no keys there: these take the login cookie of the page above


# ---------- 3. tools you already run

def codexbar():
    """CodexBar's CLI: every provider you enabled there."""
    return codexbar_readings(json.loads(run([find("codexbar"), "usage", "--format", "json"], wait=90)))


def codexbar_readings(rows):
    out = {}
    for row in rows if isinstance(rows, list) else [rows]:
        usage, plan = row.get("usage") or {}, known(row.get("provider", ""))
        labels, windows = usage.get("rateWindowLabels") or {}, []
        for slot in ("primary", "secondary", "tertiary"):
            w = usage.get(slot)
            if w and w.get("usedPercent") is not None:
                windows.append(window(span(w.get("windowMinutes")) or str(labels.get(slot) or "mo")[:5], w["usedPercent"], w.get("resetsAt")))
        for extra in usage.get("extraRateWindows") or []:
            w = extra.get("window") or {}
            if w.get("usedPercent") is not None:
                windows.append(window(str(extra.get("title") or "")[:5].strip() or span(w.get("windowMinutes")), w["usedPercent"], w.get("resetsAt"), extra.get("id")))
        cost = usage.get("providerCost") or {}
        reading = {"windows": windows[:4]}
        if not windows and cost.get("balance") is not None:
            reading["balance"] = money(cost["balance"], cost.get("currencyCode"))
        if windows or "balance" in reading:
            out.setdefault(plan, {**reading, "at": when(usage.get("updatedAt"))})
    return out


def openusage():
    """OpenUsage prints what its app last fetched; asking costs nothing."""
    return openusage_readings(json.loads(run([find("openusage")])))


def openusage_readings(d):
    out = {}
    for name, p in (d.get("providers") or {}).items():
        windows, balance = [], None
        for id, r in (p.get("resources") or {}).items():
            if r.get("kind") == "balance" and r.get("unit") in ("usd", "eur", "cny"):
                balance = balance or money(r["available"], r["unit"])
            elif r.get("kind") == "consumption" and r.get("utilization") is not None:
                minutes = (r.get("windowSeconds") or 0) / 60
                label = {"session": "5h", "weekly": "7d", "monthly": "mo"}.get(id) or (id[:5] if id not in ("totalUsage", "premiumCredits") else span(minutes) or "mo")
                windows.append(window(label, r["utilization"] * 100, r.get("resetsAt"), id))
        if windows or balance:
            out.setdefault(known(name.split("@")[0]), {"windows": windows[:4], **({} if windows else {"balance": balance}), "at": when(p.get("fetchedAt"))})
    return out


def command(plan, spec):
    d = json.loads(run(spec["command"], shell=True))
    windows = [window(str(w["label"])[:5], w["used"], w.get("reset")) for w in d.get("windows") or []][:4]
    reading = {"windows": windows}
    if d.get("balance"):
        reading["balance"] = money(d["balance"]["amount"], d["balance"].get("currency"))
    return {plan: reading}


# ---------- running them

CLIS = {"claude": claude, "codex": codex, "agy": agy, "grok": grok, "copilot": copilot, "doubao": doubao, "qwen": qwen}
NEEDS = {"copilot": "gh", "doubao": "arkcli", "qwen": "bl"}
TOOLS = {"codexbar": codexbar, "openusage": openusage}
EVERY = {"claude": 300, "codex": 60, "agy": 60, "copilot": 600, "codexbar": 600, "openusage": 120}  # seconds; the rest 300


def jobs(config):
    """[(name, every, call)] for whatever this machine has. Direct readers come first and win over tools."""
    on = config["sources"]
    out = []
    for name, call in CLIS.items():
        if name in API and key(name):
            continue  # Qwen: you gave us the key of one plan, so that is the one to show
        if on.get(name, True) and name not in config["hide"] and find(NEEDS.get(name, name)):
            if name == "claude":
                for label, folder in store.claude_accounts(config).items():
                    plan = store.claude_plan(label)
                    out.append((plan, EVERY[name], lambda p=plan, f=folder: claude(p, f)))
                continue
            at_rest = name == "agy" and not speeds.running(name)  # its CLI takes four seconds and 250 MB to say that nothing changed
            out.append((name, 300 if at_rest else EVERY.get(name, 300), call))
    for name, (call, _, _) in API.items():
        if on.get(name, True) and name not in config["hide"] and key(name):
            out.append((name, 300, lambda n=name, c=call: {n: c(key(n))}))
    for name, spec in config["commands"].items():
        if spec.get("command"):
            out.append((name, max(30, spec.get("every", 300)), lambda n=name, s=spec: command(n, s)))
    for name, call in TOOLS.items():
        if on.get(name, True) and find(name):
            out.append((name, EVERY[name], call))
    return out


def due(config):
    """Cheap enough to ask on every draw: at most one look every 20 seconds."""
    if store.age("looked") < 20:
        return False
    os.makedirs(store.CACHE, exist_ok=True)
    open(os.path.join(store.CACHE, "looked"), "w").close()
    return any(store.age("tried-" + store.safe(name)) >= every for name, every, _ in jobs(config))


def refresh(config, force=False, only=None):
    """Read what is due. Returns {source: None or the error}. One run at a time, across all windows."""
    import fcntl
    os.makedirs(store.CACHE, exist_ok=True)
    with open(os.path.join(store.CACHE, "lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if force else fcntl.LOCK_NB))
        except OSError:
            return {}
        return read_due(config, force, only)


def read_due(config, force, only):
    todo = [j for j in jobs(config) if (not only or j[0] in only) and (force or store.age("tried-" + store.safe(j[0])) >= j[1])]
    direct = {j[0].split("@")[0] for j in jobs(config)} - set(TOOLS)
    results = {}

    def one(name, call):
        try:
            for plan, reading in call().items():
                if name in TOOLS and plan in direct:
                    continue
                if reading.get("windows") or reading.get("balance"):
                    with store.alone():
                        store.save(plan, reading)
            results[name] = None
        except Exception as e:  # signed out, offline, a changed format: the last reading stays
            results[name] = said(e)
    for name, _, _ in todo:
        open(os.path.join(store.CACHE, "tried-" + store.safe(name)), "w").close()
    store.sweep("seen", 2 * 86400)
    threads = [threading.Thread(target=one, args=(n, c), daemon=True) for n, _, c in todo]
    for t in threads:
        t.start()
    for t in threads:
        t.join(100)
    return results
