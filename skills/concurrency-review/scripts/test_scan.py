#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for scan.py: python3 test_scan.py (run by ops/lint/lint.sh)."""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import scan

BEAN = '''package a;

import java.util.HashMap;
import java.util.Map;

/** A bean. if (cache.containsKey(k)) cache.put(k, v); in a comment is not code. */
@Service
public class Jobs {
  private static final Logger log = LoggerFactory.getLogger(Jobs.class);
  private static int started;
  private static volatile int seen;
  private final Map<String, String> cache = new HashMap<>();
  private final Map<String, String> safe = new ConcurrentHashMap<>();
  private final AtomicInteger made = new AtomicInteger();
  private volatile int hits;
  private String last;
  private final String name;
  private Thing lazy;
  private Clock clock;

  public Jobs(
      final String name,
      final Clock clock)
      throws IOException {
    this.name = name;
    this.clock = clock;
    int local = 0;
    String text = "if (cache.containsKey(k)) cache.put(k, v);";
  }

  String get(String k) {
    if (!cache.containsKey(k)) {
      cache.put(k, load(k));
    }
    List<String> lines = new ArrayList<>();
    if (!lines.isEmpty()) lines.add("");
    hits++;
    last = k;
    if (lazy == null) {
      lazy = new Thing();
    }
    return cache.get(k);
  }

  @Scheduled(fixedDelayString = "PT1H")
  synchronized void sweep() throws Exception {
    Thread.sleep(10);
    CompletableFuture.runAsync(() -> work());
    CompletableFuture.runAsync(() -> work(), pool);
    items.parallelStream().forEach(this::one);
  }

  record Pair(String a, String b) {}
}
'''

PLAIN = '''package a;
public class Holder {
  private String last;
  private final ThreadLocal<String> who = new ThreadLocal<>();
  private final ExecutorService pool = Executors.newFixedThreadPool(2);
  void set(String s) { last = s; who.set(s); }
}
'''


def by_pattern(text):
    out = {}
    for pattern, n, line in scan.scan_file(text):
        out.setdefault(pattern, []).append((n, line))
    return out


def test_a_bean_with_every_fault():
    found = by_pattern(BEAN)
    lines = BEAN.splitlines()

    def at(pattern):
        return [lines[n - 1].strip() for n, _ in found.get(pattern, [])]

    assert at("static-mutable") == ["private static int started;"]
    assert at("unsafe-collection") == ["private final Map<String, String> cache = new HashMap<>();"]
    assert at("shared-field") == ["private String last;", "private Thing lazy;", "private Clock clock;"]
    assert at("compound-volatile") == ["hits++;"]
    assert at("check-then-act") == ["if (!cache.containsKey(k)) {"]  # not the local list, not the string
    assert at("lazy-init") == ["if (lazy == null) {"]
    assert at("scheduled") == ['@Scheduled(fixedDelayString = "PT1H")']
    assert at("synchronized") == ["synchronized void sweep() throws Exception {"]
    assert at("sleep-wait") == ["Thread.sleep(10);"]
    assert at("executor") == ["CompletableFuture.runAsync(() -> work());",
                              "items.parallelStream().forEach(this::one);"]
    assert "threadlocal" not in found
    settings = by_pattern(BEAN.replace("@Service", "@Configuration\n@ConfigurationProperties"))
    assert "shared-field" not in settings and "unsafe-collection" in settings


def test_not_a_singleton_and_leaks():
    found = by_pattern(PLAIN)
    assert "shared-field" not in found  # no bean annotation: one per caller, as far as we know
    assert [n for n, _ in found["threadlocal"]] == [4]
    assert [n for n, _ in found["executor"]] == [5]
    cleaned = PLAIN.replace("who.set(s); }", "who.set(s); who.remove(); pool.shutdown(); }")
    again = by_pattern(cleaned)
    assert "threadlocal" not in again and "executor" not in again


def test_comments_and_strings_are_blanked_in_place():
    text = 'a /* x\ny */ b // c\n"q{" + \'"\' d """t\n{""" e'
    out = scan.strip_comments(text)
    assert len(out) == len(text) and out.count("\n") == text.count("\n")
    assert "x" not in out and "c" not in out and "q{" not in out and "t" not in out
    assert out.startswith("a ") and " b " in out and out.endswith(" e")


def test_fields_are_not_locals():
    names = [name for _, _, _, name in scan.fields(scan.strip_comments(BEAN).splitlines())]
    assert names == ["log", "started", "seen", "cache", "safe", "made", "hits", "last", "name",
                     "lazy", "clock"]


def test_folder_scan_and_report():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in (("src/main/java/a/Jobs.java", BEAN), ("src/test/java/a/JobsTest.java", BEAN),
                          ("build/gen/a/Gen.java", BEAN)):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        found = scan.scan(root)
        assert {f for hits in found.values() for f, _, _ in hits} == {"src/main/java/a/Jobs.java"}
        both = scan.scan(root, tests=True)
        assert len(both["scheduled"]) == 2
        lines = scan.render(found)
        assert lines[0].startswith("check-then-act (1)") and lines[1].startswith("  ask: ")
        assert lines[2].startswith("  src/main/java/a/Jobs.java:")
        assert lines[2].endswith(": if (!cache.containsKey(k)) {")
        assert scan.render(found, only=["scheduled"])[0] == "scheduled (1)"
        assert scan.render({}) == ["no candidates"]
        assert scan.main([tmp]) == 0 and scan.main([tmp, "--only", "moon"]) == 2
        assert scan.main([str(root / "nope")]) == 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
