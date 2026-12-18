# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests file_issues.py against a fake Forgejo: python3 ops/depscan/test_file_issues.py"""
import io
import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import file_issues as fi

class Fake:
    def __init__(self, issues):
        self.issues = issues; self.calls = []
    def __call__(self, req):
        m, url = req.get_method(), req.full_url[len(fi.API):]
        body = json.loads(req.data) if req.data else None
        self.calls.append((m, url, body))
        if m == "GET" and "/labels" in url: out = [{"id": 3, "name": "bug"}]
        elif m == "GET": out = [i for i in self.issues.get(url.split("/")[3], [])]
        else: out = {}
        return io.BytesIO(json.dumps(out).encode())

tok = tempfile.NamedTemporaryFile("w", delete=False); tok.write("t\n"); tok.close()
fi.TOKEN_FILE = tok.name
run = Path(tempfile.mkdtemp()) / "20261123-043000"; run.mkdir()
found = {"package": "x.jar", "id": "CVE-1", "score": 9.8}
summary = {"ai-router": {"found": [found], "suppressed": [], "scanned": ["dc"]},
           "spock": {"found": [], "suppressed": [], "scanned": ["dc", "npm"]},
           "evals": {"found": [], "suppressed": [], "scanned": ["pip"]}}
(run / "summary.json").write_text(json.dumps(summary))

# 1. New finding opens an issue in Ai-router; spock's old issue closes; evals untouched.
f = Fake({"spock": [{"number": 4, "title": fi.TITLE, "body": ""}], "Ai-router": [{"number": 9, "title": "other"}]})
assert fi.main(["x", str(run)], f) == 0
posts = [(m, u, b) for m, u, b in f.calls if m != "GET"]
assert ("POST", "/repos/ai/Ai-router/issues") == posts[0][:2] and posts[0][2]["labels"] == [3], posts
assert "CVE-1" in posts[0][2]["body"]
assert ("POST", "/repos/ai/spock/issues/4/comments") == posts[1][:2]
assert ("PATCH", "/repos/ai/spock/issues/4", {"state": "closed"}) == posts[2]
assert len(posts) == 3, posts

# 2. Same findings in an open issue: nothing written.
existing = fi.body("r0", "ai-router", summary["ai-router"])
f = Fake({"Ai-router": [{"number": 7, "title": fi.TITLE, "body": existing}]})
fi.main(["x", str(run)], f)
assert [c for c in f.calls if c[0] != "GET"] == []

# 3. Changed findings: body updated, comment lists new and gone.
summary["ai-router"]["found"] = [{"package": "y.jar", "id": "CVE-2", "score": 7.5}]
(run / "summary.json").write_text(json.dumps(summary))
f = Fake({"Ai-router": [{"number": 7, "title": fi.TITLE, "body": existing}]})
fi.main(["x", str(run)], f)
posts = [c for c in f.calls if c[0] != "GET"]
assert posts[0][0] == "PATCH" and "CVE-2" in posts[0][2]["body"]
assert "new: y.jar: CVE-2" in posts[1][2]["body"] and "gone: x.jar: CVE-1" in posts[1][2]["body"]

# 4. Dry run writes nothing; a failing repo makes the exit 1; paging.
f = Fake({}); assert fi.main(["x", str(run), "--dry-run"], f) == 0
assert [c for c in f.calls if c[0] != "GET"] == []
def broken(req):
    raise fi.urllib.error.URLError("down")
assert fi.main(["x", str(run)], broken) == 1
assert fi.main(["x"], broken) == 2
assert fi.previous_keys("no marker") is None and fi.previous_keys("<!-- depscan-findings: [bad -->") is None
print("ok")
