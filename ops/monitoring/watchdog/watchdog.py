#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Asks the monitoring stack whether it is alive, from outside it, and mails when it is not.

    ops/monitoring/watchdog/watchdog.py            one round (install.sh runs it every 5 minutes)
    ops/monitoring/watchdog/watchdog.py --print    the checks and what each answers, no mail, no state

Why it exists (docs/Container_Hosts_Plan.md, phase 8): Grafana evaluates every alert rule, so when
the host that runs Grafana is down no rule is evaluated and no mail is sent. This runs on defiant,
away from it, and asks Grafana, Loki, Tempo and Prometheus for their health pages (the addresses
are the `cluster.<name>.url` lines of ~/ai-env/cluster/cluster.properties, so it follows the
stack when it moves). A check that fails twice in a row mails once ("down"); the first answer
after that mails once ("back"). Mail goes through the router's mailer settings
(~/ai-env/router/smtp.properties), as Grafana's own does. State: ~/ai-env/monitoring-watchdog/state.json.
"""

import json
import os
import smtplib
import sys
import time
import urllib.request
from email.message import EmailMessage
from pathlib import Path

HOME = Path.home()
CLUSTER = Path(os.environ.get("CLUSTER_PROPERTIES", HOME / "ai-env/cluster/cluster.properties"))
SMTP = Path(os.environ.get("MAILER_SETTINGS", HOME / "ai-env/router/smtp.properties"))
STATE = Path(os.environ.get("WATCHDOG_STATE", HOME / "ai-env/monitoring-watchdog/state.json"))

# (name, the cluster.properties key holding its address, the health page under it)
CHECKS = [
    ("grafana", "cluster.grafana.url", "/api/health"),
    ("loki", "cluster.loki.url", "/ready"),
    ("tempo", "cluster.tempo.url", "/ready"),
    ("prometheus", "cluster.prometheus.url", "/-/ready"),
]
FAILS_BEFORE_MAIL = 2
TIMEOUT = 10


def read_properties(path):
    """The key=value lines of a .properties file, comments and blanks left out."""
    props = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            props[key.strip()] = value.strip()
    return props


def urls(props):
    """{name: health URL} for every check whose address is in the properties."""
    return {
        name: props[key].rstrip("/") + path for name, key, path in CHECKS if props.get(key)
    }


def fetch(url):
    """True when the page answers 200 within TIMEOUT seconds."""
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as response:  # noqa: S310
            return response.status == 200
    except OSError:
        return False


def step(state, results):
    """The new state and the mails to send, given each check's latest answer.

    state is {name: {"fails": n, "down": bool}}; results is {name: bool}.
    """
    new, events = {}, []
    for name, ok in results.items():
        old = state.get(name, {"fails": 0, "down": False})
        if ok:
            if old["down"]:
                events.append((name, "back"))
            new[name] = {"fails": 0, "down": False}
        else:
            fails = old["fails"] + 1
            down = old["down"]
            if fails >= FAILS_BEFORE_MAIL and not down:
                events.append((name, "down"))
                down = True
            new[name] = {"fails": fails, "down": down}
    return new, events


def mail(subject, body, settings_path=SMTP):
    """Sends one message with the router's mailer settings; returns False if it can't."""
    try:
        cfg = read_properties(settings_path)
        message = EmailMessage()
        message["From"] = cfg["from"]
        message["To"] = cfg["to"]
        message["Subject"] = subject
        message.set_content(body)
        password = Path(os.path.expanduser(cfg["password-file"])).read_text().strip()
        with smtplib.SMTP(cfg["host"], int(cfg.get("port", "587")), timeout=30) as server:
            if cfg.get("starttls", "true").lower() == "true":
                server.starttls()
            server.login(cfg["username"], password)
            server.send_message(message)
        return True
    except (OSError, KeyError, smtplib.SMTPException) as error:
        print(f"watchdog: mail failed: {error}", file=sys.stderr)
        return False


def load_state(path=STATE):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def save_state(state, path=STATE):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(state))


def main(argv):
    checks = urls(read_properties(CLUSTER))
    results = {name: fetch(url) for name, url in checks.items()}
    if argv == ["--print"]:
        for name, url in checks.items():
            print(f"{'up  ' if results[name] else 'DOWN'} {name:<11} {url}")
        return 0
    state, events = step(load_state(), results)
    for name, what in events:
        line = f"{name} {'does not answer' if what == 'down' else 'answers again'}: {checks[name]}"
        sent = mail(
            f"Monitoring: {name} {what}",
            f"{line}\n\nAsked from defiant at {time.strftime('%Y-%m-%d %H:%M')} by "
            "ops/monitoring/watchdog/watchdog.py. While Grafana is down no alert rule is "
            "evaluated, so this is the only mail you will get.\n",
        )
        if not sent:
            # Keep the event for the next round: forget that we mailed.
            state[name]["down"] = what != "down"
        print(f"{time.strftime('%F %T')} {line} (mail {'sent' if sent else 'FAILED'})")
    save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
