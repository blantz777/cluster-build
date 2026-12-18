# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests triage.py against fakes: python3 ops/depscan/test_triage.py"""

import io
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
state_dir = Path(tempfile.mkdtemp())
os.environ["DEPSCAN_TRIAGED"] = str(state_dir / "triaged.json")
sys.path.insert(0, str(HERE))
import triage  # noqa: E402

run = Path(tempfile.mkdtemp()) / "20261123-043000"
run.mkdir()
(run / "dc-ai-router.json").write_text(json.dumps({"dependencies": [
    {"fileName": "tomcat-embed-core-11.0.27.jar",
     "packages": [{"id": "pkg:maven/org.apache.tomcat.embed/tomcat-embed-core@11.0.27"}],
     "vulnerabilities": [
         {"name": "CVE-1", "cvssv3": {"baseScore": 9.1}, "description": "RewriteValve escape."},
         {"name": "CVE-low", "cvssv3": {"baseScore": 5.0}, "description": "minor"}]},
    {"fileName": "x.jar", "packages": [],
     "vulnerabilities": [{"name": "CVE-2", "cvssv2": {"score": 7.5}, "description": None}]},
    {"fileName": "y.jar", "vulnerabilities": [{"name": "CVE-3", "description": "no score"}]}]}))
(run / "npm-spock.json").write_text(json.dumps({"vulnerabilities": {
    "vite": {"severity": "high", "via": [{"url": "GHSA-1", "title": "path traversal"}, "esbuild"],
             "fixAvailable": {"name": "vite", "version": "8.4.0"}},
    "lodash": {"severity": "critical", "via": [], "fixAvailable": True},
    "left-pad": {"severity": "high", "via": ["x"], "fixAvailable": False},
    "small": {"severity": "low", "via": []}}}))
(run / "pip-reranker.json").write_text(json.dumps({"dependencies": [
    {"name": "torch", "version": "2.0", "vulns": [{"id": "PYSEC-1", "fix_versions": ["2.1"]}]},
    {"name": "x", "version": "1", "vulns": [{"id": "PYSEC-2", "fix_versions": []}]}]}))
(run / "bad.json").write_text("not json")
(run / "summary.json").write_text("{}")

META = ("<metadata><versioning><versions><version>11.0.27</version><version>11.0.29</version>"
        "<version>12.0.0-M1</version><version>12.0.1</version></versions></versioning></metadata>")
calls = []


def fake(method, url, body=None, headers=None, timeout=60, raw=False):
    calls.append((method, url, body, headers))
    if "maven-metadata" in url:
        return META
    if "/api/code/search" in url:
        return [{"repo": "Ai-router", "path": "a/B.java", "symbol": "B.c()", "score": 0.5,
                 "summary": "does c"}, {"repo": "Ai-router", "path": "a/B.java", "symbol": "B.c()",
                                        "score": 0.5, "summary": "does c"},
                {"repo": "Ai-router", "path": "x.md", "score": 0.4}]
    if "/api/chat" in url:
        return {"message": {"content": "LIKELY NOT USED\nNo RewriteValve is configured."}}
    raise AssertionError(url)


found = triage.findings(run)
assert [f["id"] for f in found["Ai-router"]] == ["CVE-1", "CVE-2"]
assert {f["package"] for f in found["spock"]} == {"vite", "lodash", "left-pad"}
assert {f["fix"] for f in found["spock"]} == {"vite 8.4.0", "npm audit fix", "none known"}
assert {f["fix"] for f in found["reranker"]} == {"2.1", "none known"}

text = triage.triage("Ai-router", found["Ai-router"][0], fake)
assert "Fixed version: 11.0.29 (newest in the 11.x line; newest overall 12.0.1)" in text, text
assert "Closest code: `Ai-router/a/B.java`; `Ai-router/x.md`" in text
assert "Verdict: **LIKELY NOT USED** No RewriteValve is configured." in text
chat = [c for c in calls if "/api/chat" in c[1]][0]
assert chat[3] == {"X-Cluster-Priority": "background"} and chat[2]["model"] == "gpt-oss:120b"
assert "RewriteValve escape." in chat[2]["messages"][1]["content"]

# Maven: newest only in another line, nothing newer, nothing at all, no purl
assert triage.maven_fix("pkg:maven/g/a@10.1", fake) == "none in the 10.x line; newest overall 12.0.1"
assert triage.maven_fix("pkg:maven/g/a@12.0.1", fake) == "none newer than 12.0.1"
assert triage.maven_fix("pkg:maven/g/a@1", lambda *a, **k: "<x/>") == "no release found for g:a"
assert triage.maven_fix("", fake) is None


def failing(method, url, body=None, headers=None, timeout=60, raw=False):
    raise OSError("down")


text = triage.triage("Ai-router", found["Ai-router"][0], failing)
assert "couldn't check Maven Central (down)" in text
assert "Code search failed (down)" in text
assert "**CAN'T TELL** The model couldn't be asked (down)." in text
text = triage.triage("x", {"package": "p", "id": "i", "score": 1, "description": "d"},
                     lambda *a, **k: [] if "search" in a[1] else {"message": {"content": ""}})
assert "Fixed version: unknown" in text and "**CAN'T TELL**" in text


class Forgejo:
    def __init__(self, issues):
        self.issues = issues
        self.calls = []

    def __call__(self, req):
        m, url = req.get_method(), req.full_url[len(triage.issues.API):]
        self.calls.append((m, url, json.loads(req.data) if req.data else None))
        data = self.issues.get(url.split("/")[3], []) if m == "GET" else {}
        return io.BytesIO(json.dumps(data).encode())


token = state_dir / "token"
token.write_text("t\n")
triage.issues.TOKEN_FILE = str(token)
fj = Forgejo({"Ai-router": [{"number": 5, "title": triage.issues.TITLE}],
              "spock": [{"number": 6, "title": triage.issues.TITLE}]})
assert triage.main(["x", str(run)], fake, fj) == 0
posts = [c for c in fj.calls if c[0] == "POST"]
assert {c[1] for c in posts} == {"/repos/ai/Ai-router/issues/5/comments",
                                 "/repos/ai/spock/issues/6/comments"}
assert "Triage of the nightly scan `20261123-043000`" in posts[0][2]["body"]
done = json.loads((state_dir / "triaged.json").read_text())
assert "Ai-router tomcat-embed-core-11.0.27.jar: CVE-1" in done
assert not any(k.startswith("reranker ") for k in done)  # no issue there: tried again next run

fj = Forgejo({})
assert triage.main(["x", str(run)], fake, fj) == 0  # only reranker is new; it has no issue
assert not [c for c in fj.calls if c[0] == "POST"]
out = io.StringIO()
sys.stdout, saved = out, sys.stdout
try:
    assert triage.main(["x", str(run), "--dry-run"], fake) == 0
    empty = Path(tempfile.mkdtemp()) / "r"
    empty.mkdir()
    assert triage.main(["x", str(empty)], fake) == 0
    assert triage.main(["x"], fake) == 2
finally:
    sys.stdout = saved
assert "--- reranker" in out.getvalue() and "triage: nothing new" in out.getvalue()
print("ok")
