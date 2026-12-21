# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests the doc drift check on throwaway repos, and its issue filer against a fake Forgejo:
python3 ops/docdrift/test_docdrift.py"""

import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check  # noqa: E402
import drift_issues as fi  # noqa: E402


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/opt/homebrew/bin"})


def write(repo, rel, text):
    f = repo / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


ws = Path(tempfile.mkdtemp())
app = ws / "app"
app.mkdir()
git(app, "init", "-q")
write(app, "src/Old.java", "class Old { void gone() {} }")
write(app, "src/Kept.java", "class Kept { void gone() {} void stays() {} }")
write(app, "src/Moved.java", "class Moved {}")
write(app, "app.properties",
      "app.feature.flag=true\napp.feature.kept=1\nqdrant.collection=docs_v2\n")
write(app, "build.gradle", 'mavenBom "dev.langchain4j:langchain4j-bom:1.23.0"\n'
      "id 'org.springframework.boot' version '3.5.16'\n")
write(app, "cluster.properties", "cluster.model.fast=old:8b\ncluster.model.code=gone:1b\n")
git(app, "add", "-A")
git(app, "commit", "-qm", "one")
(app / "src/Old.java").unlink()
git(app, "mv", "src/Moved.java", "src/Renamed.java")
write(app, "src/Renamed.java", "class Renamed {}")
write(app, "src/Kept.java", "class Kept { void stays() {} }")
write(app, "CLAUDE.md", """# App
- `Old` and `src/Old.java`; `Kept` and `Kept.stays()`.



- `Kept.gone()` is called here.



- `Moved.java` was renamed (a past-tense line is skipped).



The `Moved` class.



The key `app.feature.flag`; `app.feature.kept`; `app.feature.never`.



`DefaultMcpClient` (a library class) and `tools/call` and `new/` are not checked.
<!-- docdrift: ignore Ignored -->
`Ignored`

```
`Old` inside a fence is skipped
```
""")
write(app, "build.gradle", 'mavenBom "dev.langchain4j:langchain4j-bom:1.24.1"\n'
      "id 'org.springframework.boot' version '4.2.0'\n")
write(app, "app.properties", "app.feature.kept=1\nqdrant.collection=docs_v3\n")
write(app, "cluster.properties", "cluster.model.fast=new:4b\n")
write(app, "ops/tool/README.md", "Snapshots `docs_v2` nightly.\n")
# A topic file a CLAUDE.md points to is read; a design note beside the folder is not.
write(app, "documentation/reference/topic.md", "# Topic\n\nThe `Old` class routes.\n")
write(app, "documentation/Design.md", "The `Old` class and `Kept.gone()` were the plan.\n\n\n\n`Old`\n")
write(app, "README.md", """# Values
LangChain4j `1.23.0` is pinned; LangChain4j BOM `1.24.1` is right; LangChain4j 0.9.9 is unknown.
The collection is `docs_v2`, read as docs_v2 too; `docs_v3` is live.
The fast model is `old:8b` or `gone:1b`; `new:4b` is right; `other:1b` is unknown.
Spring Boot 3.5.16 runs here.
The build went Spring Boot 3.5.16 → 4.2.0.
`docs_v2` is kept for rollback.
On Boot 3.5.16 since 2026-01-02.
<!-- docdrift: ignore old:8b -->
""")
git(app, "add", "-A")
git(app, "commit", "-qm", "two")
lib = ws / "lib"
lib.mkdir()
git(lib, "init", "-q")
write(lib, "README.md", "Uses `app/src/Old.java` and `Kept`.")
git(lib, "add", "-A")
git(lib, "commit", "-qm", "one")
(ws / "not-a-repo").mkdir()

result = check.check(ws)
found = {(f["name"], f["kind"]) for f in result["app"]}
assert found == {
    ("Old", "type"),
    ("src/Old.java", "path"),
    ("Kept.gone()", "member"),
    ("Moved", "type"),
    ("app.feature.flag", "key"),
    ("1.23.0", "LangChain4j version"),
    ("docs_v2", "collection"),
    ("3.5.16", "Spring Boot version"),
    ("gone:1b", "model"),
}, found
assert {"file": "documentation/reference/topic.md", "line": 3, "name": "Old", "kind": "type"} in result["app"]
assert not [f for f in result["app"] if f["file"] == "documentation/Design.md"]
values = [(f["file"], f["line"], f["name"]) for f in result["app"] if " " in f["kind"]
          or f["kind"] in ("collection", "model")]
assert values == [
    ("README.md", 2, "1.23.0"),
    ("README.md", 3, "docs_v2"),
    ("README.md", 4, "gone:1b"),
    ("README.md", 5, "3.5.16"),
    ("ops/tool/README.md", 1, "docs_v2"),
], values
assert {(f["name"], f["kind"]) for f in result["lib"]} == {("app/src/Old.java", "path")}
assert result["app"][0]["file"] == "CLAUDE.md" and result["app"][0]["line"] == 2

# kind_of edge cases
assert check.kind_of("http://x/y.java") is None
assert check.kind_of("a b") is None
assert check.kind_of("Type#member") == "member"
assert check.kind_of("x.y.z.java") == "path"
assert check.kind_of("no-ext") is None
assert check.kind_of("src/thing") is None or check.kind_of("src/thing") == "path"

# main: text and JSON, and usage
out = io.StringIO()
sys.stdout, saved = out, sys.stdout
try:
    assert check.main(["check.py", str(ws), "--text"]) == 0
    assert check.main(["check.py", str(ws)]) == 0
    assert check.main(["check.py"]) == 2
finally:
    sys.stdout = saved
assert "app/CLAUDE.md:2  type   Old" in out.getvalue()


class Fake:
    def __init__(self, issues):
        self.issues = issues
        self.calls = []

    def __call__(self, req):
        m, url = req.get_method(), req.full_url[len(fi.depscan.API):]
        self.calls.append((m, url, json.loads(req.data) if req.data else None))
        if m == "GET" and "/labels" in url:
            data = [{"id": 3, "name": "bug"}]
        elif m == "GET":
            data = self.issues.get(url.split("/")[3], [])
        else:
            data = {}
        return io.BytesIO(json.dumps(data).encode())


token = Path(tempfile.mkdtemp()) / "token"
token.write_text("t\n")
fi.depscan.TOKEN_FILE = str(token)
run = Path(tempfile.mkdtemp()) / "20261123-060000"
run.mkdir()
(run / "findings.json").write_text(json.dumps(result | {"clean": []}))

f = Fake({"clean": [{"number": 4, "title": fi.TITLE, "body": ""}]})
assert fi.main(["x", str(run)], f) == 0
writes = [c for c in f.calls if c[0] != "GET"]
opened = [c for c in writes if c[1] == "/repos/ai/app/issues"]
assert opened and opened[0][2]["labels"] == [3] and "`Kept.gone()`" in opened[0][2]["body"]
assert ("PATCH", "/repos/ai/clean/issues/4", {"state": "closed"}) in writes

same = fi.body("r0", "app", result["app"])
f = Fake({"app": [{"number": 7, "title": fi.TITLE, "body": same}],
          "lib": [{"number": 8, "title": fi.TITLE, "body": "no marker"}]})
fi.main(["x", str(run)], f)
writes = [c for c in f.calls if c[0] != "GET"]
assert not any("/app/" in c[1] for c in writes), writes
assert any(c[1] == "/repos/ai/lib/issues/8/comments" and "new: README.md: app/src/Old.java"
           in c[2]["body"] for c in writes)

f = Fake({})
assert fi.main(["x", str(run), "--dry-run"], f) == 0
assert [c for c in f.calls if c[0] != "GET"] == []


def broken(req):
    raise fi.urllib.error.URLError("down")


assert fi.main(["x", str(run)], broken) == 1
assert fi.main(["x"], broken) == 2
assert fi.previous("<!-- docdrift-findings: [bad -->") is None
print("ok")
