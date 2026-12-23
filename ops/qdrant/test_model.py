# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""ops/qdrant/model.py with Qdrant's REST calls stubbed: python3 -m pytest ops/qdrant"""

import alias
import model


def stub(monkeypatch, points, page=2, named=None):
    """A collection of {id: model name or None}, scrolled `page` points at a time."""
    calls = []
    ids = sorted(points)

    def call(method, path, body=None):
        calls.append((method, path, body))
        if path == "/aliases":
            return {"aliases": [{"alias_name": a, "collection_name": c} for a, c in (named or {}).items()]}
        if path.endswith("/points/scroll"):
            start = ids.index(body["offset"]) if "offset" in body else 0
            part = ids[start : start + page]
            out = {"points": [{"id": i, "payload": {model.KEY: points[i]} if points[i] else {}} for i in part]}
            if start + page < len(ids):
                out["next_page_offset"] = ids[start + page]
            return out
        if "/points/payload" in path:
            for i in body["points"]:
                points[i] = body["payload"][model.KEY]
            return True
        raise AssertionError(path)

    monkeypatch.setattr(alias, "call", call)
    return calls


def test_status_counts_points_by_model(monkeypatch, capsys):
    stub(monkeypatch, {1: "minilm", 2: None, 3: "minilm", 4: None, 5: None})
    assert model.status("docs") == 0
    out = capsys.readouterr().out
    assert "docs: 5 points" in out and "(no model named): 3" in out and "minilm: 2" in out


def test_status_flags_a_collection_with_two_models(monkeypatch, capsys):
    stub(monkeypatch, {1: "minilm", 2: "qwen3"})
    assert model.status("docs") == 1
    assert "MORE THAN ONE MODEL" in capsys.readouterr().out


def test_backfill_names_only_the_points_that_lack_it(monkeypatch, capsys):
    points = {1: "minilm", 2: None, 3: None, 4: "minilm", 5: None}
    calls = stub(monkeypatch, points)
    pauses = []
    assert model.backfill("docs", "minilm", 0.5, pauses.append) == 0
    assert set(points.values()) == {"minilm"}
    writes = [c for c in calls if "/points/payload" in c[1]]
    assert [w[2]["points"] for w in writes] == [[2], [3], [5]]
    assert all("wait=true" in w[1] and w[2]["payload"] == {"embedding_model": "minilm"} for w in writes)
    assert pauses == [0.5, 0.5, 0.5]
    assert "named minilm on 3 points" in capsys.readouterr().out
    # A second run has nothing left to do.
    assert model.backfill("docs", "minilm", 0.5, pauses.append) == 0
    assert "on 0 points" in capsys.readouterr().out


def test_backfill_leaves_another_models_points_and_says_so(monkeypatch, capsys):
    points = {1: "qwen3", 2: None}
    stub(monkeypatch, points)
    assert model.backfill("docs", "minilm", 0, lambda _s: None) == 1
    assert points == {1: "qwen3", 2: "minilm"}
    assert "1 points already name ANOTHER model" in capsys.readouterr().out


def test_backfill_refuses_an_alias(monkeypatch, capsys):
    calls = stub(monkeypatch, {1: None}, named={"documents": "documents_v4"})
    assert model.backfill("documents", "minilm", 0, lambda _s: None) == 1
    assert "is an alias" in capsys.readouterr().err
    assert not [c for c in calls if "/points/payload" in c[1]]


def test_main_runs_each_command(monkeypatch, capsys):
    stub(monkeypatch, {1: None})
    monkeypatch.setattr(model.time, "sleep", lambda _s: None)
    assert model.main(["backfill", "docs", "minilm", "--pause", "0"]) == 0
    assert model.main(["status", "docs"]) == 0
    assert "minilm: 1" in capsys.readouterr().out
