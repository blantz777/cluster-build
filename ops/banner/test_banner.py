# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2027 Brian Lantz
"""Tests of banner.py: every spec is sound, a banner is well-formed, a README gets its line once."""

import xml.dom.minidom
from pathlib import Path

import banner

SPEC = {
    "family": "app",
    "label": "A label",
    "title": "A Title",
    "lines": ["The first line,", "and the second."],
    "alt": "A Title: what the picture shows",
    "figure": {"kind": "flow", "steps": ["one", "two", "three"], "note": "a note & more"},
}


def test_the_shipped_specs_are_sound():
    specs = banner.load()
    assert len(specs) > 30
    assert [p for repo, spec in specs.items() for p in banner.problems(repo, spec)] == []


def test_every_kind_of_figure_draws_well_formed_svg():
    for figure in (
        SPEC["figure"],
        {"kind": "chips", "chips": ["a<b", "c"]},
        {"kind": "card", "rows": [["word", "meaning"], ["a plain line"]]},
    ):
        text = banner.draw("x", {**SPEC, "figure": figure})
        xml.dom.minidom.parseString(text.encode("utf-8"))
        assert banner.ACCENTS["app"] in text and "A Title" in text
    assert "a note &amp; more" in banner.draw("x", SPEC)  # text is escaped


def test_a_long_title_is_set_smaller():
    long = banner.draw("x", {**SPEC, "title": "a-rather-long-repo-name"})
    assert 'font-size="58" font-weight="700"' in banner.draw("x", SPEC)
    assert 'font-size="58" font-weight="700"' not in long


def test_problems_name_what_does_not_fit():
    assert banner.problems("x", {"family": "app"})[0] == "x: no 'label'"
    found = banner.problems("x", {**SPEC, "lines": ["one " * 40, "two"]})
    assert found == [f"x: too long a line: {'one ' * 40!r}"]
    assert banner.problems("x", {**SPEC, "figure": {"kind": "flow", "steps": ["a", "b"]}}) == [
        "x: 3 or 4 steps in a flow, not 2"
    ]
    assert banner.problems("x", {**SPEC, "figure": {"kind": "spiral"}}) == ["x: unknown kind of figure 'spiral'"]
    assert banner.problems("x", {**SPEC, "by_hand": True, "figure": {"kind": "by hand"}}) == []


def test_the_readme_gets_the_line_once(tmp_path, monkeypatch):
    monkeypatch.setattr(banner, "WORKSPACE", tmp_path)
    repo = tmp_path / "x"
    repo.mkdir()
    assert banner.add_to_readme("x", SPEC) == "no README.md"
    readme = repo / "README.md"
    readme.write_text("<!-- a header -->\n# X\nWhat it is.\n", encoding="utf-8")
    assert banner.add_to_readme("x", SPEC) == "added"
    assert readme.read_text(encoding="utf-8") == (
        "<!-- a header -->\n# X\n\n![A Title: what the picture shows](docs/banner.svg)\n\nWhat it is.\n"
    )
    assert banner.add_to_readme("x", SPEC) == "already there"
    readme.write_text("no heading\n", encoding="utf-8")
    assert banner.add_to_readme("x", SPEC) == "no heading to put it under"


def test_check_finds_a_missing_and_a_stale_banner(tmp_path, monkeypatch):
    monkeypatch.setattr(banner, "WORKSPACE", tmp_path)
    (tmp_path / "x").mkdir()
    assert banner.check({"x": SPEC, "elsewhere": SPEC}) == ["x: no docs/banner.svg"]
    file = Path(banner.target("x"))
    file.parent.mkdir()
    file.write_text("old", encoding="utf-8")
    assert "is not what banners.json draws" in banner.check({"x": SPEC})[0]
    file.write_text(banner.draw("x", SPEC), encoding="utf-8")
    assert banner.check({"x": SPEC}) == []
