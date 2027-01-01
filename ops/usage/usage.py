#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2027 Brian Lantz
"""A daily usage report for a public app, by mail: who came, what they did, and whether it was up.

    usage.py                    yesterday's report for every app below, mailed
    usage.py --print            the same, printed: no mail, nothing kept
    usage.py --day 2027-01-01   another day (as far back as the web server keeps its logs)
    usage.py --log FILE         read access-log lines from a file (or - for stdin), not the server

Where the numbers come from:
  * the web server's access log (the lines of the app's path, fetched over ssh): visitors, quizzes
    started and finished, what was chosen, the busiest hour, refusals. A visitor is an address that
    loaded the page; addresses are counted and then forgotten, never written down or mailed.
    Requests from the home network are counted apart. Where the log carries them (the "combined"
    format), also where visitors came from and how many were phones; without them a crawler cannot
    be told from a person, and the report says so.
  * Prometheus: how much of the day the app answered its health probe.
Each day's counts are appended to ~/ai-env/usage/<app>.jsonl, so the week's table does not depend on
how long the web server keeps its logs. Mail goes through the router's mailer settings, as the
monitoring watchdog's does.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "monitoring" / "watchdog"))
import watchdog  # noqa: E402  (its mail(): the router's mailer settings)

HOME = Path.home()
KEPT = Path(os.environ.get("USAGE_HOME", HOME / "ai-env" / "usage"))
PROMETHEUS = os.environ.get("PROMETHEUS_URL", "http://10.0.1.248:9090")
WEB_HOST = os.environ.get("USAGE_WEB_HOST", "webserver")
LOGS = "/var/log/httpd/ssl_access_log"
SITE = os.environ.get("USAGE_SITE", "www.blantz.net")

# An app: its name, its path on the site, its Prometheus service label, and which requests mean what.
APPS = {
    "code-quiz": {
        "title": "Code Quiz",
        "path": "/codequiz/",
        "service": "code-quiz",
        "started": ("GET", "/api/quiz"),
        "finished": ("POST", "/api/results"),
        "choices": ("language", "version", "level", "length"),
    },
}

LINE = re.compile(
    r'^(?P<addr>\S+) \S+ \S+ \[(?P<day>\d{2}/\w{3}/\d{4}):(?P<hour>\d{2}):\d{2}:\d{2} [^\]]+\] '
    r'"(?P<method>[A-Z]+) (?P<target>\S+)[^"]*" (?P<status>\d{3}) \S+'
    r'(?: "(?P<referer>[^"]*)" "(?P<agent>[^"]*)")?'
)
BOT = re.compile(r"bot|crawl|spider|slurp|preview|monitor|curl|wget|python|java/|headless", re.I)
PHONE = re.compile(r"iphone|android.+mobile|mobile safari", re.I)
HOME_NET = re.compile(r"^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|127\.|::1$|f[cd])")


def parse(line):
    """One access-log line as a dict, or None when it is not one."""
    found = LINE.match(line)
    if not found:
        return None
    hit = found.groupdict()
    hit["path"], _, query = hit["target"].partition("?")
    hit["query"] = dict(urllib.parse.parse_qsl(query))
    hit["status"] = int(hit["status"])
    return hit


def who(address):
    """An address as a short mark, so that it can be counted without being kept."""
    return hashlib.sha256(address.encode()).hexdigest()[:16]


def home_addresses():
    """Public addresses that are the home itself: the site is served from the home's own address,
    so a request from inside the house to the site's name arrives from that address."""
    given = os.environ.get("USAGE_HOME_ADDRESSES")
    if given is not None:
        return set(given.split())
    try:
        return {info[4][0] for info in socket.getaddrinfo(SITE, 443, proto=socket.IPPROTO_TCP)}
    except OSError:
        return set()


def count(lines, app, day, home=frozenset()):
    """The day's numbers for one app from access-log lines. `day` is a date; `home` holds the
    public addresses that count as the home network."""
    stamp = day.strftime("%d/%b/%Y")
    prefix = app["path"]
    seen = {"outside": set(), "home": set(), "crawlers": set()}
    out = {
        "day": day.isoformat(), "requests": 0, "started": 0, "finished": 0, "refused": 0, "errors": 0,
        "home_requests": 0, "hours": Counter(), "from": Counter(), "phones": 0, "agents": False,
    }
    picks = {name: Counter() for name in app["choices"]}
    phones = set()
    for line in lines:
        hit = parse(line)
        if not hit or hit["day"] != stamp or not hit["path"].startswith(prefix):
            continue
        inside = "/" + hit["path"][len(prefix):]
        mark = who(hit["addr"])
        agent = hit["agent"]
        if agent is not None:
            out["agents"] = True
        if agent and BOT.search(agent):
            seen["crawlers"].add(mark)
            continue
        if HOME_NET.match(hit["addr"]) or hit["addr"] in home:
            out["home_requests"] += 1
            if inside == "/":
                seen["home"].add(mark)
            continue
        out["requests"] += 1
        out["hours"][hit["hour"]] += 1
        if hit["status"] == 429:
            out["refused"] += 1
        elif hit["status"] >= 500:
            out["errors"] += 1
        if inside == "/" and hit["status"] < 400:
            seen["outside"].add(mark)
            if agent and PHONE.search(agent):
                phones.add(mark)
            source = urllib.parse.urlsplit(hit["referer"] or "").hostname
            if source and not source.endswith("blantz.net"):
                out["from"][source.removeprefix("www.")] += 1
        if (hit["method"], inside) == app["started"] and hit["status"] == 200:
            out["started"] += 1
            for name in app["choices"]:
                if hit["query"].get(name):
                    picks[name][hit["query"][name]] += 1
        if (hit["method"], inside) == app["finished"] and hit["status"] < 300:
            out["finished"] += 1
    out["visitors"] = len(seen["outside"])
    out["home_visitors"] = len(seen["home"])
    out["crawlers"] = len(seen["crawlers"])
    out["phones"] = len(phones)
    out["picks"] = {name: dict(chosen.most_common()) for name, chosen in picks.items()}
    out["hours"] = dict(out["hours"])
    out["from"] = dict(out["from"].most_common(8))
    return out


def fetch_log(app):
    """The app's lines from the web server's access logs, the rotated ones included."""
    wanted = " " + app["path"].rstrip("/")
    command = f"sudo sh -c 'cat {LOGS}-* {LOGS} 2>/dev/null' | grep -F -- {quote(wanted)} || true"
    done = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", WEB_HOST, command],
                          capture_output=True, text=True, timeout=120, check=False)
    if done.returncode != 0:
        raise OSError(f"could not read the access log on {WEB_HOST}: {done.stderr.strip()[-200:]}")
    return done.stdout.splitlines()


def quote(text):
    return "'" + text.replace("'", "'\\''") + "'"


def availability(service, day):
    """The share of the day the service answered its health probe, or None when Prometheus can't say."""
    end = datetime.datetime.combine(day + datetime.timedelta(days=1), datetime.time()).astimezone()
    query = urllib.parse.urlencode({
        "query": f'avg_over_time(probe_success{{service="{service}"}}[24h])', "time": f"{end.timestamp():.0f}"})
    try:
        with urllib.request.urlopen(f"{PROMETHEUS}/api/v1/query?{query}", timeout=15) as answer:
            result = json.load(answer)["data"]["result"]
        return float(result[0]["value"][1]) if result else None
    except (OSError, ValueError, KeyError, IndexError):
        return None


def history(name, today, path=None):
    """Earlier days' counts, oldest first, without the day being reported."""
    file = (path or KEPT) / f"{name}.jsonl"
    try:
        rows = [json.loads(line) for line in file.read_text().splitlines() if line.strip()]
    except (OSError, ValueError):
        return []
    days = {row["day"]: row for row in rows if row.get("day") != today["day"]}
    return [days[key] for key in sorted(days)]


def keep(name, today, path=None):
    folder = path or KEPT
    folder.mkdir(parents=True, exist_ok=True)
    rows = history(name, today, folder) + [today]
    (folder / f"{name}.jsonl").write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows[-400:]))


def most(chosen, top=6):
    return ", ".join(f"{what} {n}" for what, n in list(chosen.items())[:top]) or "none"


def render(app, today, earlier, up):
    """The report as plain text: the headline first, then the detail."""
    day = datetime.date.fromisoformat(today["day"])
    lines = [
        f"{app['title']} on {day.strftime('%A %-d %B %Y')}",
        "",
        f"Visitors from outside: {today['visitors']}",
        f"Quizzes started: {today['started']}    finished: {today['finished']}",
    ]
    if today["started"]:
        lines.append(f"Finished {100 * today['finished'] // today['started']}% of those started, "
                     f"{today['started'] / max(1, today['visitors']):.1f} quizzes a visitor.")
    lines.append("")
    for name in app["choices"]:
        lines.append(f"By {name}: {most(today['picks'].get(name, {}))}")
    lines.append("")
    if today["hours"]:
        hour, hits = max(today["hours"].items(), key=lambda item: (item[1], item[0]))
        lines.append(f"Busiest hour: {hour}:00, with {hits} of the day's {today['requests']} requests.")
    if today["agents"]:
        lines.append(f"Came from: {most(today['from'])}")
        lines.append(f"On a phone: {today['phones']} of {today['visitors']} visitors. Crawlers left out: {today['crawlers']}.")
    else:
        lines.append("Where visitors came from is not known: the web server's log for this site does not record")
        lines.append("the referring page or the browser, so crawlers are counted as visitors too.")
    lines.append(f"Turned away for asking too fast: {today['refused']}. Server errors: {today['errors']}.")
    lines.append(f"From the home network (not counted above): {today['home_visitors']} visitors, "
                 f"{today['home_requests']} requests.")
    lines.append("Up: " + ("not known (Prometheus did not answer)" if up is None else f"{100 * up:.1f}% of the day"))
    week = (earlier + [today])[-7:]
    if len(week) > 1:
        lines += ["", "The last days:", f"{'day':<12}{'visitors':>9}{'started':>9}{'finished':>10}"]
        lines += [f"{row['day']:<12}{row['visitors']:>9}{row['started']:>9}{row['finished']:>10}" for row in week]
        lines.append(f"{'total':<12}{sum(r['visitors'] for r in week):>9}{sum(r['started'] for r in week):>9}"
                     f"{sum(r['finished'] for r in week):>10}   (a visitor on two days is counted twice)")
    return "\n".join(lines) + "\n"


def subject(app, today):
    return f"{app['title']} {today['day']}: {today['visitors']} visitors, {today['started']} quizzes"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--print", action="store_true", dest="show")
    parser.add_argument("--day")
    parser.add_argument("--log")
    args = parser.parse_args(argv)
    day = datetime.date.fromisoformat(args.day) if args.day else datetime.date.today() - datetime.timedelta(days=1)
    failed = False
    for name, app in APPS.items():
        try:
            if args.log:
                lines = (sys.stdin if args.log == "-" else open(args.log, encoding="utf-8", errors="replace")).read().splitlines()
            else:
                lines = fetch_log(app)
        except (OSError, subprocess.SubprocessError) as error:
            print(f"usage: {name}: {error}", file=sys.stderr)
            failed = True
            continue
        today = count(lines, app, day, home_addresses())
        text = render(app, today, history(name, today), availability(app["service"], day))
        if args.show:
            print(subject(app, today) + "\n\n" + text)
            continue
        keep(name, today)
        if not watchdog.mail(subject(app, today), text):
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
