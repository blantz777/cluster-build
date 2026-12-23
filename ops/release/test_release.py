# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for release.py: python3 -m pytest ops/release (or run this file)."""

import subprocess
import sys
import tempfile
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release  # noqa: E402

BUILD = """plugins { id 'java-library' }
group = 'net.blantz'
version = '2.1.1-SNAPSHOT'
dependencies {
    api 'net.blantz:mcp-api:1.0.1-SNAPSHOT'
    api "com.fasterxml.jackson.core:jackson-databind:${jacksonVersion}"
    implementation "net.blantz:cloud-chat:1.0.0"
}
"""


def test_version_of_and_set_version():
    assert release.version_of(BUILD) == "2.1.1-SNAPSHOT"
    assert release.version_of("group = 'x'") is None
    changed = release.set_version(BUILD, "2.1.1")
    assert "version = '2.1.1'\n" in changed and "SNAPSHOT'\ndependencies" not in changed
    assert changed.count("net.blantz:mcp-api:1.0.1-SNAPSHOT") == 1  # dependencies are left alone
    for bad in ("group = 'x'", BUILD + "version = '3'\n"):
        try:
            release.set_version(bad, "1.0.0")
            raise AssertionError("expected a ValueError")
        except ValueError:
            pass


def test_versions():
    assert release.is_release("1.0.1") and not release.is_release("1.0.1-SNAPSHOT")
    assert not release.is_release("1.0") and not release.is_release("") and not release.is_release(None)
    assert release.next_snapshot("1.0.1") == "1.0.2-SNAPSHOT"
    assert release.next_snapshot("2.9.9-SNAPSHOT") == "2.9.10-SNAPSHOT"
    assert release.numbers("1.10.0") > release.numbers("1.9.3-SNAPSHOT")


def test_blantz_deps():
    assert release.blantz_deps(BUILD) == [("cloud-chat", "1.0.0"), ("mcp-api", "1.0.1-SNAPSHOT")]
    assert release.blantz_deps("api 'org.x:y:1'") == []


class Answer:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_on_central():
    asked = []

    def found(req, timeout):
        asked.append((req.full_url, req.get_method()))
        return Answer(200)

    def missing(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)

    def broken(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 503, "Unavailable", {}, None)

    assert release.on_central("mcp-api", "1.0.1", found)
    assert asked == [(release.CENTRAL + "/net/blantz/mcp-api/1.0.1/mcp-api-1.0.1.pom", "HEAD")]
    assert not release.on_central("mcp-api", "1.0.1", missing)
    try:  # an outage is not "not there"
        release.on_central("mcp-api", "1.0.1", broken)
        raise AssertionError("expected the 503 to be raised")
    except urllib.error.HTTPError:
        pass


def test_passed():
    log = ("2026-12-23 12:00:00\tmcp-api\tabc1234\tFAIL rc=1\t9s\n"
           "2026-12-23 12:05:00\tmcp-api\tabc1234\tpass\t9s\n"
           "2026-12-23 12:06:00\tmcpserver\tdef5678\tpass (no build change)\t0s\n"
           "2026-12-23 12:07:00\tmcp-api\t9999999\tpublished\n")
    assert release.passed("mcp-api", "abc1234ffff", log)
    assert release.passed("mcpserver", "def5678", log)
    assert not release.passed("mcpserver", "abc1234", log)
    assert not release.passed("mcp-api", "9999999", log)
    assert not release.passed("mcp-api", "abc1234", "")


def ready(**changes):
    args = dict(repo="mcpserver", version="2.1.1", tag="v2.1.1", on_master=True, ci_passed=True,
                deps=[("mcp-api", "1.0.1")], central=lambda a, v: a == "mcp-api", previous="v2.1.0")
    args.update(changes)
    return release.problems(**args)


def test_problems():
    assert ready() == []
    assert ready(previous=None) == []
    assert "doesn't match" in ready(tag="v2.1.2")[0]
    assert "not a release" in ready(version="2.1.1-SNAPSHOT", tag="v2.1.1-SNAPSHOT")[0]
    assert ready(on_master=False) == ["the tagged commit is not on origin/master"]
    assert ready(ci_passed=False) == ["CI has no passing check for the tagged commit"]
    assert ready(deps=[("mcp-api", "1.0.1-SNAPSHOT")]) == [
        "depends on the snapshot net.blantz:mcp-api:1.0.1-SNAPSHOT"]
    assert ready(central=lambda a, v: False) == ["net.blantz:mcp-api:1.0.1 is not on Maven Central"]
    assert "not above the last release v2.1.1" in ready(previous="v2.1.1")[0]
    assert "not above" in ready(previous="v3.0.0")[0]
    assert "already" in ready(central=lambda a, v: True)[0]
    assert len(ready(version="2.1.1-SNAPSHOT", on_master=False, ci_passed=False)) == 4


def test_verdict():
    assert release.verdict("PENDING", {}) == (False, False, [])
    assert release.verdict("VALIDATING", {}) == (False, False, [])
    for state in ("VALIDATED", "PUBLISHING", "PUBLISHED"):
        assert release.verdict(state, {}) == (True, True, [f"the Central Portal says {state}"])
    done, ok, lines = release.verdict("FAILED", {"pkg:b": ["no key"], "pkg:a": ["x", "y"]})
    assert (done, ok) == (True, False)
    assert lines == ["the Central Portal says FAILED", "  pkg:a: x", "  pkg:a: y", "  pkg:b: no key"]
    assert release.verdict("UNKNOWN", {}) == (True, False, ["the Central Portal says UNKNOWN"])


def test_await_deployment():
    answers = [("PENDING", {}), ("VALIDATING", {}), ("VALIDATED", {})]
    pauses = []
    assert release.await_deployment("d1", lambda d: answers.pop(0), pause=pauses.append) == 0
    assert pauses == [15, 15] and not answers
    assert release.await_deployment("d1", lambda d: ("FAILED", {"p": ["no key"]}), pause=pauses.append) == 1
    asked = []
    assert release.await_deployment("d1", lambda d: asked.append(d) or ("PENDING", {}), tries=3,
                                    pause=pauses.append) == 1
    assert asked == ["d1"] * 3


def test_deployment_state():
    import tempfile as tf
    with tf.TemporaryDirectory() as tmp:
        old, release.SECRETS = release.SECRETS, Path(tmp)
        (Path(tmp) / "central.username").write_text("user\n")
        (Path(tmp) / "central.password").write_text("pass\n")
        seen = []

        class Body(Answer):
            def read(self):
                return b'{"deploymentState": "FAILED", "errors": {"p": ["no key"]}}'

        def opener(req, timeout):
            seen.append((req.full_url, req.get_method(), req.get_header("Authorization")))
            return Body(200)
        def gone(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
        try:
            assert release.deployment_state("abc", opener) == ("FAILED", {"p": ["no key"]})
            assert release.deployment_state("abc", gone) == ("HTTP 404", {})
            assert release.verdict("HTTP 404", {}) == (True, False, ["the Central Portal says HTTP 404"])
        finally:
            release.SECRETS = old
        assert seen == [(release.PORTAL + "/status?id=abc", "POST", "Bearer dXNlcjpwYXNz")]


def test_due():
    assert release.due("mcp-api", None, 0, 0, True, []) == ["Never released to Maven Central."]
    assert release.due("mcp-api", "v1.0.1", 0, 0, True, []) == []
    assert release.due("mcp-api", "v1.0.1", 3, release.STALE_DAYS - 1, True, []) == []
    stale = release.due("mcp-api", "v1.0.1", 3, release.STALE_DAYS, True, [])
    assert stale == ["3 commit(s) to its main code since v1.0.1, the oldest 28 days ago: a release is due."]
    assert "not on Maven Central" in release.due("mcp-api", "v1.0.1", 0, 0, False, [])[0]
    assert release.due("mcp-api", "v1.0.1", 0, 0, True, [("git-agent", "1.0.0")]) == [
        "git-agent builds against 1.0.0, older than v1.0.1."]


def test_due_vulnerabilities_and_dependencies():
    fixed = release.due("mcpserver", "v2.1.2", 0, 0, True, [], fixed=["CVE-1", "CVE-2"])
    assert fixed == ["v2.1.2 has CVE-1, CVE-2, fixed on master since: a patch release is due now."]
    still = release.due("mcpserver", "v2.1.2", 0, 0, True, [], still=["CVE-3"])
    assert len(still) == 1 and "not fixed on master yet" in still[0] and "CVE-3" in still[0]
    assert release.due("mcpserver", None, 0, 0, True, [], fixed=["CVE-1"]) == [
        "Never released to Maven Central."]
    # a dependency change alone waits like any other work, and isn't said twice
    assert release.due("x", "v1.0.0", 0, release.STALE_DAYS - 1, True, [], dependencies_changed=True) == []
    late = release.due("x", "v1.0.0", 0, release.STALE_DAYS, True, [], dependencies_changed=True)
    assert late == ["Its dependencies changed since v1.0.0, 28 days ago: a release is due."]
    both = release.due("x", "v1.0.0", 2, 40, True, [], dependencies_changed=True)
    assert len(both) == 1 and "2 commit(s)" in both[0]
    assert len(release.due("x", "v1.0.0", 0, 40, True, [], fixed=["CVE-1"], dependencies_changed=True)) == 1


def test_scan_history_and_vulnerable():
    with tempfile.TemporaryDirectory() as tmp:
        scans = Path(tmp)
        runs = {"20261201-043005": {"mcpserver": {"found": [{"id": "CVE-0"}]}},
                "20261224-043005": {"mcpserver": {"found": [{"id": "CVE-2"}, {"id": "CVE-1"}, {"id": "CVE-1"}]}},
                "20261225-043005": {"mcpserver": {"found": [{"id": "CVE-2"}]}, "mcp-api": {"found": []}},
                "not-a-run": {"mcpserver": {"found": [{"id": "CVE-9"}]}}}
        for name, summary in runs.items():
            (scans / name).mkdir()
            (scans / name / "summary.json").write_text(release.json.dumps(summary))
        (scans / "20261226-043005").mkdir()  # a run that wrote no summary
        since = release.time.mktime(release.time.strptime("20261223-120000", "%Y%m%d-%H%M%S"))
        history = release.scan_history("mcpserver", since, scans)
        assert history == [("20261224-043005", ["CVE-1", "CVE-2"]), ("20261225-043005", ["CVE-2"])]
        assert release.vulnerable(history) == (["CVE-2"], ["CVE-1"])
        assert release.scan_history("mcp-api", since, scans) == [
            ("20261224-043005", []), ("20261225-043005", [])]
        assert release.scan_history("mcpserver", since, scans / "none") == []
    assert release.vulnerable([]) == ([], [])
    assert release.vulnerable([("a", ["CVE-1"])]) == (["CVE-1"], [])
    assert release.vulnerable([("a", ["CVE-1"]), ("b", [])]) == ([], ["CVE-1"])
    assert release.vulnerable([("a", []), ("b", [])]) == ([], [])


def test_dependency_lines_and_cluster_repos():
    build = BUILD + "ext {\n    jacksonVersion = '2.21.8'\n}\n// api 'a:b:1'\n"
    assert release.dependency_lines(build) == sorted([
        "api 'net.blantz:mcp-api:1.0.1-SNAPSHOT'", 'implementation "net.blantz:cloud-chat:1.0.0"',
        'api "com.fasterxml.jackson.core:jackson-databind:${jacksonVersion}"',
        "jacksonVersion = '2.21.8'"])
    assert release.dependency_lines(build) == release.dependency_lines(
        build.replace("version = '2.1.1-SNAPSHOT'", "version = '2.1.2'"))
    assert release.dependency_lines(build) != release.dependency_lines(build.replace("2.21.8", "2.21.9"))
    settings = "rootProject.name = 'x'\n['mcp-api', 'Ai-router',\n 'forgejo-mcp'].each { dir ->\n}\n"
    assert release.cluster_repos(settings) == ["mcp-api", "Ai-router", "forgejo-mcp"]
    assert release.cluster_repos("nothing here") == []


def test_users_keeps_to_the_cluster():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        for repo in ("a", "stray"):
            (ws / repo).mkdir()
            (ws / repo / "build.gradle").write_text("api 'net.blantz:mcp-api:1.0.0'\n")
        (ws / "cluster-build").mkdir()
        (ws / "cluster-build" / "settings.gradle").write_text("['a', 'mcp-api'].each { dir ->\n}\n")
        assert release.users("mcp-api", "v1.0.1", ws) == [("a", "1.0.0")]


def test_bumped():
    text = ("api 'net.blantz:mcp-api:1.0.1-SNAPSHOT'\napi 'net.blantz:mcp-api:1.0.0'\n"
            "api 'net.blantz:mcp-api:1.0.3-SNAPSHOT'\napi 'net.blantz:mcp-api:1.0.2'\n"
            "api 'net.blantz:mcpserver:1.0.0'\napi 'net.blantz:mcp-api-extra:1.0.0'\n")
    assert release.bumped(text, "mcp-api", "1.0.2") == (
        "api 'net.blantz:mcp-api:1.0.2'\napi 'net.blantz:mcp-api:1.0.2'\n"
        "api 'net.blantz:mcp-api:1.0.3-SNAPSHOT'\napi 'net.blantz:mcp-api:1.0.2'\n"
        "api 'net.blantz:mcpserver:1.0.0'\napi 'net.blantz:mcp-api-extra:1.0.0'\n")


def test_notes_text():
    text = release.notes_text("mcpserver", "v2.1.2", "v2.1.1", [
        "Compile for Java 17, against mcp-api 1.0.2 (cluster-build#88)", "Fix a thing (#12, mcpserver#3)",
        "Release mcpserver 2.1.2", "Back to snapshots: 2.1.2-SNAPSHOT", "Releases are fine (really)"], "17")
    assert text.startswith("`net.blantz:mcpserver:2.1.2` on Maven Central, for Java 17 and newer.\n")
    assert "implementation 'net.blantz:mcpserver:2.1.2'" in text
    assert text.endswith("Changes since v2.1.1:\n- Compile for Java 17, against mcp-api 1.0.2\n"
                         "- Fix a thing\n- Releases are fine (really)\n")
    first = release.notes_text("mcp-api", "v1.0.1", None, [], None)
    assert first.startswith("`net.blantz:mcp-api:1.0.1` on Maven Central.\n") and first.endswith("First release.\n")
    assert release.notes_text("x", "v1.0.1", "v1.0.0", ["Release x 1.0.1"], "17").endswith(
        "Changes since v1.0.0:\n- none in the code\n")


def test_announce_one():
    def mirror(has_tag, has_release):
        calls = []

        def call(method, path, data=None):
            calls.append((method, path, data))
            if path.endswith("/git/ref/tags/v1.0.2"):
                return (200 if has_tag else 404), None
            if path.endswith("/releases/tags/v1.0.2"):
                return (200 if has_release else 404), None
            return 201, None
        return call, calls

    call, calls = mirror(True, False)
    assert release.announce_one("mcp-api", "v1.0.2", "notes", False, call) == "not on Maven Central yet"
    assert calls == []
    assert release.announce_one("mcp-api", "v1.0.2", "notes", True, call, dry_run=True) == "would post"
    assert all(c[0] == "GET" for c in calls)
    assert release.announce_one("mcp-api", "v1.0.2", "notes", True, call) == "posted"
    assert calls[-1] == ("POST", "/mcp-api/releases",
                         {"tag_name": "v1.0.2", "name": "mcp-api 1.0.2", "body": "notes"})
    call, calls = mirror(False, False)
    assert release.announce_one("mcp-api", "v1.0.2", "notes", True, call) == "the mirror doesn't have the tag yet"
    assert len(calls) == 1
    call, calls = mirror(True, True)
    assert release.announce_one("mcp-api", "v1.0.2", "notes", True, call) == "already there"
    assert all(c[0] == "GET" for c in calls)


def test_users():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        for repo, dep in (("a", "1.0.0"), ("b", "1.0.1"), ("c", "1.0.1-SNAPSHOT"), ("d", "1.0.0-SNAPSHOT")):
            (ws / repo).mkdir()
            (ws / repo / "build.gradle").write_text(f"api 'net.blantz:mcp-api:{dep}'\n")
        assert release.users("mcp-api", "v1.0.1", ws) == [
            ("a", "1.0.0"), ("c", "1.0.1-SNAPSHOT"), ("d", "1.0.0-SNAPSHOT")]
        assert release.older("1.0.1-SNAPSHOT", "1.0.1") and not release.older("1.0.1", "1.0.1")
        assert not release.older("1.0.2-SNAPSHOT", "1.0.1") and release.older("0.9.9", "1.0.1")
        assert release.users("mcp-api", None, ws) == []
        assert release.users("mcpserver", "v9.0.0", ws) == []


def test_file_issue():
    def forgejo(open_issues):
        calls = []

        def call(method, path, data=None):
            calls.append((method, path.split("?")[0], data))
            return open_issues if method == "GET" else None
        return call, calls

    call, calls = forgejo([])
    assert release.file_issue("mcp-api", ["A release is due."], call) == "opened"
    assert calls[1][0] == "POST" and calls[1][1] == "/repos/ai/mcp-api/issues"
    assert calls[1][2]["title"] == release.TITLE and "- A release is due." in calls[1][2]["body"]
    body = calls[1][2]["body"]

    call, calls = forgejo([{"number": 7, "title": release.TITLE, "body": body}])
    assert release.file_issue("mcp-api", ["A release is due."], call) == "unchanged"
    assert len(calls) == 1
    assert release.file_issue("mcp-api", ["Something else."], call) == "updated"
    assert calls[-1][:2] == ("PATCH", "/repos/ai/mcp-api/issues/7")
    assert release.file_issue("mcp-api", [], call) == "closed"
    assert calls[-1] == ("PATCH", "/repos/ai/mcp-api/issues/7", {"state": "closed"})

    call, calls = forgejo([{"number": 8, "title": "Release due soon", "body": ""}])  # another title
    assert release.file_issue("mcp-api", [], call) == "nothing due"
    assert len(calls) == 1


def git(d, *args):
    subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    *args], check=True, capture_output=True)


def test_prepare_and_next_on_a_scratch_repo():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        origin, lib = ws / "origin.git", ws / "mcp-api"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(origin), str(lib)], check=True, capture_output=True)
        git(lib, "config", "user.name", "t")
        git(lib, "config", "user.email", "t@example.invalid")
        git(lib, "checkout", "-q", "-b", "master")
        (lib / "build.gradle").write_text("version = '1.0.1-SNAPSHOT'\n")
        git(lib, "add", "build.gradle")
        git(lib, "commit", "-q", "-m", "first")
        git(lib, "push", "-q", "origin", "master")
        old = release.WORKSPACE
        release.WORKSPACE = ws
        try:
            assert release.prepare("mcp-api", "1.0.1-SNAPSHOT") == 1
            assert release.to_next("mcp-api") == 1  # still a snapshot
            (lib / "note").write_text("x")
            assert release.prepare("mcp-api", "1.0.1") == 1  # uncommitted work
            (lib / "note").unlink()
            assert release.prepare("mcp-api", "1.0.1") == 0
            assert (lib / "build.gradle").read_text() == "version = '1.0.1'\n"
            assert release.git(lib, "tag", "--list") == "v1.0.1"
            assert release.git(lib, "log", "-1", "--format=%s") == "Release mcp-api 1.0.1"
            assert release.git(origin, "rev-parse", "master") != release.git(lib, "rev-parse", "HEAD")
            assert release.to_next("mcp-api") == 1  # the release commit isn't pushed yet
            git(lib, "push", "-q", "origin", "master")
            assert release.prepare("mcp-api", "1.0.1") == 1  # the tag exists
            assert release.to_next("mcp-api") == 0
            assert (lib / "build.gradle").read_text() == "version = '1.0.2-SNAPSHOT'\n"
            assert release.last_tag(lib, "HEAD") == "v1.0.1"
            (lib / "build.gradle").write_text("version = '1.0.2-SNAPSHOT'\napi 'net.blantz:x:1-SNAPSHOT'\n")
            git(lib, "commit", "-q", "-am", "dep")
            git(lib, "push", "-q", "origin", "master")
            assert release.prepare("mcp-api", "1.0.2") == 1  # a snapshot dependency
        finally:
            release.WORKSPACE = old


def test_main_usage():
    assert release.main([]) == 2
    assert release.main(["prepare", "not-a-library", "1.0.0"]) == 2
    assert release.main(["watch", "--nope"]) == 2


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ok")
