# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""ops/qdrant/declared.py: python3 -m pytest ops/qdrant"""

import declared

TEXT = """
# a comment
cluster.qdrant.host=10.0.0.1
cluster.rag.collections.reference.version = 2
cluster.rag.collections.reference.model=Qwen3-Embedding-0.6B
cluster.rag.collections.reference.dimension=1024
cluster.rag.collections.notes.version=1
cluster.rag.collections.notes.model=all-MiniLM-L6-v2
cluster.rag.collections.notes.dimension=384
cluster.rag.collections.notes.distance=dot
cluster.rag.collections.notes.chunk-size=1000
cluster.rag.sources.python-peps=reference
cluster.rag.sources.openjdk-jeps = reference
cluster.rag.sources.my-notes=notes
cluster.rag.sources.npr=documents
"""


def test_parse_reads_each_declaration_with_its_sources():
    d = declared.parse(TEXT)
    assert list(d) == ["notes", "reference"]
    ref = d["reference"]
    assert (ref.collection, ref.model, ref.dimension, ref.distance) == (
        "reference_v2",
        "Qwen3-Embedding-0.6B",
        1024,
        "Cosine",
    )
    assert ref.sources == ["openjdk-jeps", "python-peps"]
    assert (d["notes"].collection, d["notes"].distance, d["notes"].sources) == ("notes_v1", "Dot", ["my-notes"])


def test_nothing_declared_is_an_empty_list():
    assert declared.parse("cluster.qdrant.host=x\n") == {}


def exits(what) -> bool:
    try:
        what()
    except SystemExit:
        return True
    return False


def test_an_incomplete_or_misnamed_declaration_is_an_error_not_a_guess():
    prefix = "cluster.rag.collections.reference."
    for text in (
        f"{prefix}model=m\n{prefix}dimension=8\n",
        f"{prefix}version=one\n{prefix}model=m\n{prefix}dimension=8\n",
        f"{prefix}version=1\n{prefix}dimension=8\n",
        f"{prefix}version=1\n{prefix}model=m\n{prefix}dimension=wide\n",
        "cluster.rag.collections.Bad-Name.version=1\n",
    ):
        assert exits(lambda text=text: declared.parse(text)), text


def test_of_collection_finds_the_declaration_of_any_version():
    d = declared.parse(TEXT)
    assert declared.of_collection("reference_v2", d).name == "reference"
    assert declared.of_collection("reference_v7", d).name == "reference"
    assert declared.of_collection("documents_v4", d) is None
    assert declared.of_collection("reference", d) is None
    assert declared.of_collection("documents_bge_v1", d) is None


def test_the_commands_print_what_the_backup_reads(tmp_path, monkeypatch, capsys):
    path = tmp_path / "cluster.properties"
    path.write_text(TEXT)
    monkeypatch.setenv("CLUSTER_PROPERTIES", str(path))
    assert declared.main(["collections"]) == 0
    assert capsys.readouterr().out == "notes_v1\nreference_v2\n"
    assert declared.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "reference: reference_v2, Qwen3-Embedding-0.6B, 1024 dims, Cosine; sources: openjdk-jeps, python-peps" in out
    assert declared.main([]) == 2
    monkeypatch.setenv("CLUSTER_PROPERTIES", str(tmp_path / "missing"))
    assert exits(declared.load)


def test_the_repositorys_own_cluster_file_declares_reference_with_every_mapped_source(monkeypatch):
    from pathlib import Path

    monkeypatch.setenv("CLUSTER_PROPERTIES", str(Path(__file__).resolve().parents[2] / "config" / "cluster.properties"))
    d = declared.load()
    assert d["reference"].collection == "reference_v1"
    assert (d["reference"].model, d["reference"].dimension) == ("Qwen3-Embedding-0.6B", 1024)
    assert "openjdk-jeps" in d["reference"].sources and "mdn-javascript" in d["reference"].sources


def test_ingest_watchers_built_in_copy_declares_the_same(monkeypatch):
    """The writer's jar carries a copy of the declarations and the source map (its fallback when
    mini3's cluster file is missing or old). The two must say the same. Skipped where the
    ingest-watcher checkout is not beside this one."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    copy = root / "ingest-watcher" / "src" / "main" / "resources" / "application.properties"
    if not copy.exists():
        return
    ours = declared.parse((root / "cluster-build" / "config" / "cluster.properties").read_text())
    assert declared.parse(copy.read_text()) == ours
