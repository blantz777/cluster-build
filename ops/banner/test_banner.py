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


def test_a_card_is_the_small_form_with_one_line():
    spec = {**SPEC, "card": "One line for the row & no figure."}
    text = banner.compact(spec)
    xml.dom.minidom.parseString(text.encode("utf-8"))
    assert 'viewBox="0 0 640 200"' in text and "One line for the row &amp; no figure." in text
    assert "three" not in text  # the figure's words are not on a card
    assert banner.card_problems("x", SPEC) == ["x: no 'card' line"]
    assert banner.card_problems("x", {**SPEC, "card": "w" * 80}) == [f"x: too long a card line: {'w' * 80!r}"]
    assert banner.card_problems("x", spec) == []


def test_cards_are_written_beside_the_banner_and_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(banner, "WORKSPACE", tmp_path / "ws")
    shown = {**SPEC, "card": "Shown on the row."}
    front = {**SPEC, "dir": "../elsewhere/front", "cards": ["shown"]}
    specs = {"shown": shown, "front": front}
    place = tmp_path / "elsewhere" / "front"
    place.mkdir(parents=True)
    assert banner.home("front", front) == place.resolve() and banner.home("shown", shown) == tmp_path / "ws" / "shown"
    assert banner.write_cards("front", {**front, "cards": ["nobody"]}, specs) == [
        "front: a card for 'nobody', which has no spec"
    ]
    assert banner.write_cards("front", front, {"shown": SPEC, "front": front}) == ["shown: no 'card' line"]
    assert banner.check(specs) == ["front: no docs/banner.svg", "front: docs/cards/shown.svg is missing or stale (banner.py write front)"]
    assert banner.write_cards("front", front, specs) == []
    banner.target("front", front).write_text(banner.draw("front", front), encoding="utf-8")
    assert (place / "docs" / "cards" / "shown.svg").read_text(encoding="utf-8") == banner.compact(shown)
    assert banner.check(specs) == []


def test_a_family_without_a_licence_gets_no_notice():
    assert "SPDX" in banner.draw("x", SPEC)
    assert "SPDX" not in banner.draw("x", {**SPEC, "family": "profile"})
