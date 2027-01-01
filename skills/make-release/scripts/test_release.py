#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for release.py: python3 test_release.py (run by ops/lint/lint.sh)."""

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import release

JAR = b"jar bytes"


class Fake:
    """A Forgejo that knows one tag (v1.0.0), with or without a release page."""

    def __init__(self, page=None, ci="success"):
        self.page_of = page
        self.ci = ci
        self.sent = []

    def get_or_none(self, path):
        if "/status" in path:
            return {"state": self.ci}
        if "/releases/tags/" in path:
            return self.page_of if path.endswith("/v1.0.0") else None
        if "/tags/" in path:
            return {"name": "v1.0.0"} if path.endswith("/v1.0.0") else None
        raise AssertionError(path)

    def call(self, method, path, body=None):
        self.sent.append((method, path, body))
        return {"id": 5, "html_url": "http://x/releases/v1.0.0"}

    def upload(self, repo, release_id, path):
        self.sent.append(("UPLOAD", repo, release_id, path.name))

    def send(self, method, path, data=None, content_type=None):
        return self.page_of["files"][path]


def refused(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except release.Refused as e:
        return str(e)
    raise AssertionError("not refused")


def files(tmp):
    jar, notes = Path(tmp, "a.jar"), Path(tmp, "SHA256SUMS")
    jar.write_bytes(JAR)
    notes.write_text(release.sums_text([jar]))
    return [jar, notes]


def test_sums_are_shasum_lines_and_parse_back():
    with tempfile.TemporaryDirectory() as tmp:
        jar = files(tmp)[0]
        text = release.sums_text([jar])
        assert text == f"{release.sha256(JAR)}  a.jar\n"
        assert release.parse_sums(text) == {"a.jar": release.sha256(JAR)}
        assert release.parse_sums("not a sum\n\n") == {}
        Path(tmp, "d").mkdir()
        twin = Path(tmp, "d", "a.jar")
        twin.write_bytes(b"x")
        assert "same name" in refused(release.sums_text, [jar, twin])


def test_page_creates_then_attaches():
    with tempfile.TemporaryDirectory() as tmp:
        f, said = Fake(), []
        release.page(f, "r", "v1.0.0", "r 1.0.0", "notes", files(tmp), out=said.append)
        assert f.sent == [
            ("POST", "/repos/ai/r/releases",
             {"tag_name": "v1.0.0", "name": "r 1.0.0", "body": "notes", "prerelease": False}),
            ("UPLOAD", "r", 5, "a.jar"), ("UPLOAD", "r", 5, "SHA256SUMS")]
        assert said[0] == "release page http://x/releases/v1.0.0"


def test_page_dry_run_sends_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        f, said = Fake(), []
        assert release.page(f, "r", "v1.0.0", "t", "n", files(tmp), prerelease=True, dry_run=True,
                            out=said.append) is None
        assert f.sent == []
        assert said[0].endswith("(pre-release)")
        assert release.sha256(JAR) in said[1]


def test_page_refuses_what_is_not_ready():
    with tempfile.TemporaryDirectory() as tmp:
        a = files(tmp)
        f = Fake()
        assert "notes are empty" in refused(release.page, f, "r", "v1.0.0", "t", " ", a)
        assert "no such file" in refused(release.page, f, "r", "v1.0.0", "t", "n", [Path(tmp, "no")])
        assert "needs its files" in refused(release.page, f, "r", "v1.0.0", "t", "n", [])
        assert "push the tag first" in refused(release.page, f, "r", "v9.9.9", "t", "n", a)
        assert "already" in refused(release.page, Fake(page={"id": 1}), "r", "v1.0.0", "t", "n", a)
        assert f.sent == []


def page_with(named):
    return {"assets": [{"name": n, "browser_download_url": n} for n in named], "files": named}


def test_verify_compares_with_the_pages_checksums():
    good = f"{release.sha256(JAR)}  a.jar\n".encode()
    said = []
    assert release.verify(Fake(page_with({"a.jar": JAR, "SHA256SUMS": good})), "r", "v1.0.0",
                          said.append) == 2
    assert said == ["  ok           a.jar"]
    assert release.verify(Fake(page_with({"a.jar": JAR, "a.jar.sha256": good})), "r", "v1.0.0",
                          lambda s: None) == 2
    bare = release.sha256(JAR).encode()
    assert release.verify(Fake(page_with({"a.jar": JAR, "a.jar.sha256": bare})), "r", "v1.0.0",
                          lambda s: None) == 2


def test_verify_refuses_a_page_that_does_not_check_out():
    good = f"{release.sha256(JAR)}  a.jar\n".encode()
    said = []
    assert "1 file(s)" in refused(release.verify, Fake(page_with(
        {"a.jar": b"other", "SHA256SUMS": good})), "r", "v1.0.0", said.append)
    assert said == ["  MISMATCH     a.jar"]
    said.clear()
    assert "2 file(s)" in refused(release.verify, Fake(page_with(
        {"b.jar": JAR, "SHA256SUMS": good})), "r", "v1.0.0", said.append)
    assert said == ["  NO CHECKSUM  b.jar", "  MISSING      a.jar"]
    assert "no SHA256SUMS" in refused(release.verify, Fake(page_with({})), "r", "v1.0.0")
    assert "no release page" in refused(release.verify, Fake(), "r", "v1.0.0")


def repo(tmp):
    """A checkout on master whose origin (a bare repo named thing.git) has the same commit."""
    def sh(*args, cwd):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                       cwd=cwd, check=True, capture_output=True)

    origin, work = Path(tmp, "thing.git"), Path(tmp, "work")
    sh("init", "--bare", "-b", "master", str(origin), cwd=tmp)
    sh("clone", str(origin), str(work), cwd=tmp)
    (work / "f").write_text("1")
    sh("add", "f", cwd=work)
    sh("commit", "-m", "one", cwd=work)
    sh("push", "origin", "HEAD:master", cwd=work)
    return work, sh


def test_preflight():
    with tempfile.TemporaryDirectory() as tmp:
        work, sh = repo(tmp)
        said = []
        assert release.preflight(work, "v1.0.0", Fake(), out=said.append) == []
        assert said[0].startswith("ai/thing at ")
        assert said[1] == "  ready to tag (the first tag)"

        assert release.preflight(work, "v1.0.0", Fake(ci="failure"), out=lambda s: None) == [
            f"CI for {release.git(work, 'rev-parse', 'HEAD')[:7]} is 'failure', not success"]

        sh("tag", "-a", "v1.0.0", "-m", "x", cwd=work)
        (work / "f").write_text("2")
        problems = release.preflight(work, "v1.0.0", Fake(), out=lambda s: None)
        assert problems == ["the checkout has uncommitted changes",
                            "the tag v1.0.0 exists already"]

        sh("commit", "-am", "two", cwd=work)
        sh("checkout", "-b", "side", cwd=work)
        problems = release.preflight(work, "1.1", Fake(), out=lambda s: None)
        assert problems == ["the tag '1.1' is not v<version>",
                            "the checkout is on 'side', not master",
                            "HEAD is not what origin/master has (push, or pull, first)"]
        assert "failed" in refused(release.git, work, "no-such-command")


def test_read_token_names_the_file_not_the_token():
    assert "cannot read the token file" in refused(release.read_token, "/no/such/token")


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {e!r}")
    sys.exit(1 if failed else 0)
