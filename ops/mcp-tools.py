#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Print the names of the tools an MCP server (Streamable HTTP) lists, one per line. Used by smoke.sh.

usage: mcp-tools.py URL
"""
import json
import sys
import urllib.request

URL = sys.argv[1]
session = None


def post(msg):
    global session
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if session:
        headers["Mcp-Session-Id"] = session
    with urllib.request.urlopen(urllib.request.Request(URL, json.dumps(msg).encode(), headers),
                                timeout=30) as r:
        session = r.headers.get("Mcp-Session-Id", session)
        body = r.read().decode()
        if not body:
            return None
        if "text/event-stream" in (r.headers.get("Content-Type") or ""):
            result = None
            for line in body.splitlines():
                if line.startswith("data:"):
                    data = json.loads(line[5:])
                    if "id" in data:
                        result = data
            return result
        return json.loads(body)


post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {},
    "clientInfo": {"name": "smoke", "version": "1"}}})
post({"jsonrpc": "2.0", "method": "notifications/initialized"})
res = post({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
if not res or "error" in res:
    sys.exit("tools/list failed: %s" % (res and res.get("error")))
for tool in res["result"]["tools"]:
    print(tool["name"])
