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
    now = dict(DECLARED)
    DECLARED.clear()
    monkeypatch.setattr(alias.declared, "load", lambda: dict(now))
    return calls


# What cluster.properties declares in a test: declare() before stub(); each test starts with none
# (no pytest import here: CI's lint also runs this file with plain python3).
DECLARED: dict = {}


def declare(name, version, dimension=1024, distance="Cosine"):
    DECLARED[name] = alias.declared.Declared(name, version, "Qwen3-Embedding-0.6B", dimension, distance)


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


def test_status_marks_every_alias_and_reports_declared_collections(monkeypatch, capsys):
    declare("reference", 2)
    declare("notes", 1, 384)
    declare("ghost", 1)
    declare("wrong", 1)
    stub(
        monkeypatch,
        {
            "documents_v4": info(384),
            "reference_v1": info(1024),
            "reference_v2": info(1024, 3),
            "notes_v1": info(384),
            "wrong_v1": info(384),
        },
        {"documents": "documents_v4", "reference": "reference_v1", "wrong": "wrong_v1"},
    )
    assert alias.status() == 1
    out = capsys.readouterr().out
    assert "documents_v4 (live): 10 points" in out and "reference_v1 (live)" in out
    assert "reference_v2: 3 points" in out
    assert "declared reference: the writer fills reference_v2, readers still see reference_v1" in out
    assert "declared notes: notes_v1 has NO ALIAS" in out
    assert "declared ghost: ghost_v1 does NOT EXIST" in out
    assert "declared wrong: wrong_v1 DOES NOT MATCH its declaration (384 dims, expected 1024)" in out


def test_status_is_clean_when_every_declared_collection_is_as_declared(monkeypatch, capsys):
    declare("reference", 1)
    stub(
        monkeypatch,
        {"documents_v4": info(384), "reference_v1": info(1024)},
        {"documents": "documents_v4", "reference": "reference_v1"},
    )
    assert alias.status() == 0
    assert "declared reference: reference_v1, Qwen3-Embedding-0.6B, as declared" in capsys.readouterr().out


def test_point_moves_a_declared_collections_own_alias_and_checks_its_declaration(monkeypatch, capsys):
    declare("reference", 1)
    calls = stub(
        monkeypatch,
        {"reference_v2": info(1024), "reference_v3": info(384), "reference_v4": info(1024, distance="Dot")},
        {"documents": "documents_v4", "reference": "reference_v1"},
    )
    assert alias.point("reference_v2", None) == 0
    assert calls[-1][2]["actions"] == [
        {"delete_alias": {"alias_name": "reference"}},
        {"create_alias": {"collection_name": "reference_v2", "alias_name": "reference"}},
    ]
    assert "alias reference: reference_v1 -> reference_v2" in capsys.readouterr().out
    posts = [c for c in calls if c[0] == "POST"]
    assert alias.point("reference_v3", None) == 1  # the declaration says 1024
    assert alias.point("reference_v4", None) == 1  # the declaration says Cosine
    assert [c for c in calls if c[0] == "POST"] == posts
    err = capsys.readouterr().err
    assert "384 dims, expected 1024; not moving reference" in err
    assert "distance Dot, expected Cosine; not moving reference" in err


def test_point_with_a_declared_distance_other_than_cosine(monkeypatch):
    declare("reference", 1, distance="Dot")
    calls = stub(monkeypatch, {"reference_v1": info(1024, distance="Dot")}, {})
    assert alias.point("reference_v1", None) == 0
    assert calls[-1][2]["actions"] == [{"create_alias": {"collection_name": "reference_v1", "alias_name": "reference"}}]


def test_point_of_an_undeclared_collection_still_moves_documents_and_alias_can_be_named(monkeypatch):
    declare("reference", 1)
    calls = stub(monkeypatch, {"documents_bge_v1": info(384), "reference_v2": info(1024)}, {"documents": "documents_v4"})
    assert alias.point("documents_bge_v1", 384) == 0
    assert calls[-1][2]["actions"][-1] == {"create_alias": {"collection_name": "documents_bge_v1", "alias_name": "documents"}}
    assert alias.point("reference_v2", None, "trial") == 0
    assert calls[-1][2]["actions"] == [{"create_alias": {"collection_name": "reference_v2", "alias_name": "trial"}}]


def test_main_passes_the_alias_option(monkeypatch):
    seen = []
    monkeypatch.setattr(alias, "point", lambda c, d, a=None: seen.append((c, d, a)) or 0)
    assert alias.main(["point", "x_v1", "--alias", "trial", "--dim", "8"]) == 0
    assert alias.main(["point", "x_v1"]) == 0
    assert seen == [("x_v1", 8, "trial"), ("x_v1", None, None)]
