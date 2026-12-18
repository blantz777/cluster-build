# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""ops/qdrant/alias.py with Qdrant's REST calls stubbed: python3 -m pytest ops/qdrant"""

import alias


def stub(monkeypatch, collections, named):
    calls = []

    def call(method, path, body=None):
        calls.append((method, path, body))
        if path == "/aliases":
            return {"aliases": [{"alias_name": a, "collection_name": c} for a, c in named.items()]}
        if path == "/collections":
            return {"collections": [{"name": n} for n in collections]}
        if path.startswith("/collections/") and method == "GET":
            return collections[path.split("/")[2]]
        return True

    monkeypatch.setattr(alias, "call", call)
    return calls


def info(size, points=10, distance="Cosine"):
    return {"config": {"params": {"vectors": {"size": size, "distance": distance}}}, "points_count": points}


def test_status_lists_aliases_and_collections(monkeypatch, capsys):
    stub(monkeypatch, {"documents_v2": info(384), "code_v1": info(384, 5)}, {"documents": "documents_v2"})
    assert alias.status() == 0
    out = capsys.readouterr().out
    assert "alias documents -> documents_v2" in out and "documents_v2 (live): 10 points" in out


def test_point_moves_atomically_and_refuses_bad_collections(monkeypatch, capsys):
    calls = stub(
        monkeypatch,
        {"new": info(768), "empty": info(384, 0), "euclid": info(384, distance="Euclid")},
        {"documents": "documents_v2"},
    )
    assert alias.point("new", None) == 0
    actions = calls[-1][2]["actions"]
    assert actions == [
        {"delete_alias": {"alias_name": "documents"}},
        {"create_alias": {"collection_name": "new", "alias_name": "documents"}},
    ]
    assert alias.point("new", 384) == 1
    assert alias.point("empty", None) == 1
    assert alias.point("euclid", None) == 1
    stub(monkeypatch, {"new": info(384)}, {})
    assert alias.point("new", 384) == 0
    assert "(none) -> new" in capsys.readouterr().out
