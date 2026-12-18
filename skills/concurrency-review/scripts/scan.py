#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Lists the places in a repo's Java sources where a concurrency bug could be, by pattern.

    scan.py <repo or folder> [--only pattern,pattern] [--tests]

A candidate is a place to read, not a finding: each comes with the question that decides it.
The patterns (SKILL.md has the reasoning and the fix for each):

    check-then-act   containsKey/get-null/isEmpty on a collection, then a write to it, with no
                     lock around both
    shared-field     a field of a singleton (Spring bean, static holder) that is written after
                     construction and is neither final, volatile nor an atomic/concurrent type
    unsafe-collection a HashMap, ArrayList, HashSet... (or SimpleDateFormat) held in a static or
                     a singleton's field
    static-mutable   a static field that is not final
    compound-volatile ++, --, += on a volatile field: read-modify-write is not atomic
    lazy-init        `if (x == null) x = ...` on a field: double creation, unsafe publication
    scheduled        @Scheduled methods: what they share with request threads, and overlap
    threadlocal      a ThreadLocal that is set and never removed
    executor         an executor created and never shut down; runAsync/supplyAsync or
                     parallelStream on the common pool
    sleep-wait       Thread.sleep or a bare wait()/notify() in main code: timing in place of a
                     signal
    synchronized     every synchronized block or method: what it guards, and I/O held under it

Test sources are skipped unless --tests. Exit 0 always (2 for usage).
"""

import argparse
import os
import re
import sys
from collections import OrderedDict
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = Path(os.environ.get("AI_WORKSPACE", HERE.parents[3]))

SINGLETON = re.compile(r"@(Component|Service|Repository|Controller|RestController|Configuration"
                       r"|ControllerAdvice|RestControllerAdvice)\b")
SAFE_TYPES = re.compile(r"\b(Atomic\w+|Concurrent\w+|CopyOnWrite\w+|LongAdder|DoubleAdder"
                        r"|\w*BlockingQueue|\w*BlockingDeque|ReentrantLock|ReadWriteLock"
                        r"|Semaphore|CountDownLatch|ThreadLocal|Logger|Log)\b")
UNSAFE_TYPES = re.compile(r"\b(HashMap|LinkedHashMap|TreeMap|ArrayList|LinkedList|HashSet"
                          r"|LinkedHashSet|TreeSet|ArrayDeque|SimpleDateFormat|StringBuilder"
                          r"|IdentityHashMap|WeakHashMap|EnumMap|BitSet)\b")
FIELD = re.compile(r"^\s*(?P<mods>(?:(?:private|protected|public|static|final|volatile|transient)"
                   r"\s+)*)(?P<type>[\w.<>\[\], ?]+?)\s+(?P<name>\w+)\s*(?:=[^=].*)?;\s*(//.*)?$")
KEYWORDS = {"return", "throw", "new", "import", "package", "break", "continue", "else", "assert",
            "yield", "var"}

QUESTIONS = OrderedDict([
    ("check-then-act", "Can two threads both pass the check before either writes? Use one "
     "atomic call: computeIfAbsent, putIfAbsent, compute, merge, or hold one lock for both."),
    ("shared-field", "Which threads write it and which read it? If more than one, make it "
     "final, volatile (single writes) or atomic, or guard every access with the same lock."),
    ("unsafe-collection", "Is it ever changed after construction while another thread reads? "
     "Then a concurrent type, an immutable copy swapped in a volatile, or a lock."),
    ("static-mutable", "A static is shared by every thread and every test. Make it final, or "
     "an instance field, or volatile/atomic if it must change."),
    ("compound-volatile", "volatile makes the read and the write visible, not atomic "
     "together: two threads lose an update. AtomicInteger/LongAdder, or a lock."),
    ("lazy-init", "Two threads can both see null and both create; a reader can see a half "
     "built object unless the field is volatile or final. Create it in the constructor, or use "
     "a holder class, or volatile with a lock (double-checked)."),
    ("scheduled", "What does it share with request threads (a field, a file, a folder)? Can a "
     "run outlast its period (fixedRate queues up, cron skips)? Does it hold a lock while "
     "doing I/O?"),
    ("threadlocal", "Is remove() called in a finally on every path? Pooled threads keep the "
     "value for the next request; with virtual threads a ThreadLocal per thread is a leak "
     "of its own (prefer a parameter or ScopedValue)."),
    ("executor", "Who shuts it down (a bean's destroy method, try-with-resources)? The common "
     "pool is shared by the whole JVM: blocking I/O in runAsync or parallelStream starves it."),
    ("sleep-wait", "Is a sleep standing in for an event? Wait on the event (latch, future, "
     "condition) with a limit. A bare wait() needs a loop on its condition."),
    ("synchronized", "What state does it guard, and is every access to that state under the "
     "same lock? Is slow I/O done while holding it (every other caller queues behind)?"),
])


def strip_comments(text):
    """Blanks out comments and string contents, keeping line numbers and columns."""
    out, i, n = [], 0, len(text)
    while i < n:
        two = text[i:i + 2]
        if two == "//":
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif two == "/*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("".join(c if c == "\n" else " " for c in text[i:j]))
            i = j
        elif text[i] == "'":  # a char literal: '"' must not open a string
            j = i + 1
            while j < n and text[j] != "'" and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            j = min(j + 1, n)
            out.append("'" + " " * (j - i - 2) + "'" if j - i >= 2 else text[i:j])
            i = j
        elif text[i] == '"':
            if text[i:i + 3] == '"""':
                j = text.find('"""', i + 3)
                j = n if j < 0 else j + 3
            else:
                j = i + 1
                while j < n and text[j] != '"' and text[j] != "\n":
                    j += 2 if text[j] == "\\" else 1
                j = min(j + 1, n)
            body = "".join(c if c == "\n" else " " for c in text[i + 1:j - 1])
            out.append('"' + body + '"' if j - i >= 2 else text[i:j])
            i = j
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


# A declaration, not the word: `record` is also a common variable name, `.class` a literal.
TYPE_WORD = re.compile(r"(?<![.\w])(class|interface|enum|record)\s+[A-Z]\w*\s*[<({\s]|"
                       r"(?<![.\w])(class|interface|enum|record)\s+[A-Z]\w*$")


def fields(lines):
    """Field declarations: (line number, mods set, type, name). A line counts only when the
    innermost open brace is a type's body (class, interface, enum, record), so locals in
    methods, initializers and lambdas are left out, however the signature is wrapped."""
    out, stack, pending = [], [], ""
    for n, line in enumerate(lines, 1):
        if stack and stack[-1] == "type":
            m = FIELD.match(line)
            first = (m.group("type").split() or [""])[0] if m else ""
            if m and first and first not in KEYWORDS and m.group("name") not in KEYWORDS:
                out.append((n, set(m.group("mods").split()), m.group("type").strip(),
                            m.group("name")))
        for ch in line:
            if ch == "{":
                # What stands before the brace since the last statement says what it opens.
                is_type = bool(TYPE_WORD.search(pending.strip())) and "=" not in pending
                stack.append("type" if is_type else "block")
                pending = ""
            elif ch == "}":
                if stack:
                    stack.pop()
                pending = ""
            elif ch == ";":
                pending = ""
            else:
                pending += ch
        pending += " "
    return out


def one_argument(text, call):
    """Whether the first call matching `call` (a regex ending at its open bracket) is given one
    argument only: no comma at the call's own level. runAsync(task) uses the common pool;
    runAsync(task, executor) does not."""
    m = re.search(call, text)
    if not m:
        return False
    depth = 1
    for ch in text[m.end():]:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                return True
        elif ch == "," and depth == 1:
            return False
    return True


def scan_file(text, is_singleton_hint=None):
    """[(pattern, line number, line text)] for one Java source."""
    code = strip_comments(text)
    lines = code.splitlines()
    raw = text.splitlines()
    hits = []

    def hit(pattern, n):
        hits.append((pattern, n, raw[n - 1].strip()[:140]))

    singleton = bool(SINGLETON.search(code)) if is_singleton_hint is None else is_singleton_hint
    # Settings classes are filled once at start by Spring's binder and only read afterwards.
    settings = "@ConfigurationProperties" in code
    decl = fields(lines)
    names = {name: (mods, typ) for _, mods, typ, name in decl}
    for n, mods, _typ, name in decl:
        whole = lines[n - 1]  # the declared type and what it is set to (Map = new HashMap)
        safe = bool(SAFE_TYPES.search(whole))
        if "static" in mods and "final" not in mods and "volatile" not in mods and not safe:
            hit("static-mutable", n)
        if UNSAFE_TYPES.search(whole) and not safe and ("static" in mods or singleton):
            hit("unsafe-collection", n)
        elif (singleton and not settings and "static" not in mods and "final" not in mods
              and "volatile" not in mods and not safe):
            # Written anywhere but its declaration? (An injected or constructor-set field that
            # merely lacks `final` shows here too: the answer is to add final.)
            if re.search(rf"\b(this\.)?{re.escape(name)}\s*(=[^=]|\+\+|--|[-+*/|&]=)", "\n".join(
                    ln for i, ln in enumerate(lines, 1) if i != n)):
                hit("shared-field", n)
    for n, line in enumerate(lines, 1):
        s = line.strip()
        m = re.search(r"\b(?:this\.)?(\w+)\s*(\+\+|--|[-+*/]=)|(\+\+|--)\s*(?:this\.)?(\w+)", s)
        if m:
            name = m.group(1) or m.group(4)
            if name in names and "volatile" in names[name][0]:
                hit("compound-volatile", n)
        m = re.search(r"if\s*\(\s*!?\s*(\w+(?:\.\w+)*)\.(containsKey|contains|isEmpty)\s*\(", s) \
            or re.search(r"if\s*\(\s*(\w+(?:\.\w+)*)\.get\s*\([^)]*\)\s*[!=]=\s*null", s)
        # Only a field can be shared: a local collection belongs to one thread.
        if m and m.group(1).replace("this.", "").split(".")[0] in names:
            recv = re.escape(m.group(1))
            window = "\n".join(lines[n - 1:n + 6])
            if re.search(rf"\b{recv}\.(put|add|remove|putAll|addAll|clear|set)\s*\(", window):
                hit("check-then-act", n)
        m = re.search(r"if\s*\(\s*(?:this\.)?(\w+)\s*==\s*null\s*\)", s)
        if m and m.group(1) in names:
            window = "\n".join(lines[n - 1:n + 4])
            if re.search(rf"\b(this\.)?{re.escape(m.group(1))}\s*=[^=]", window):
                hit("lazy-init", n)
        if re.search(r"@Scheduled\b", s):
            hit("scheduled", n)
        if re.search(r"\bnew\s+ThreadLocal\b|ThreadLocal\.withInitial\b", s) \
                and not re.search(r"\.remove\s*\(\s*\)", code):
            hit("threadlocal", n)
        if re.search(r"\bExecutors\.new\w+\s*\(|new\s+ThreadPoolExecutor\s*\(", s) \
                and not re.search(r"\.(shutdown|shutdownNow|close)\s*\(\s*\)", code) \
                and not re.search(r"try\s*\(.*Executors\.new", s):
            hit("executor", n)
        if one_argument(" ".join(lines[n - 1:n + 8]), r"\.(runAsync|supplyAsync)\s*\(") \
                and re.search(r"\.(runAsync|supplyAsync)\s*\(", s) \
                or re.search(r"\.parallelStream\s*\(\s*\)|\.parallel\s*\(\s*\)", s):
            hit("executor", n)
        if re.search(r"\bThread\.sleep\s*\(|(?<![\w.])(wait|notify|notifyAll)\s*\(\s*\)\s*;", s):
            hit("sleep-wait", n)
        if re.search(r"\bsynchronized\b", s):
            hit("synchronized", n)
    return hits


def scan(root, tests=False):
    """{pattern: [(file relative to root, line number, text)]} over a folder's Java sources."""
    out = {p: [] for p in QUESTIONS}
    for path in sorted(root.rglob("*.java")):
        rel = path.relative_to(root)
        parts = rel.parts
        if "build" in parts or ".gradle" in parts or "node_modules" in parts:
            continue
        if not tests and "test" in parts:
            continue
        for pattern, n, line in scan_file(path.read_text(errors="replace")):
            out[pattern].append((str(rel), n, line))
    return out


def render(found, only=None):
    lines = []
    for pattern, question in QUESTIONS.items():
        hits = found.get(pattern, [])
        if only and pattern not in only:
            continue
        if not hits:
            continue
        lines.append(f"{pattern} ({len(hits)})")
        lines.append(f"  ask: {question}")
        lines += [f"  {f}:{n}: {text}" for f, n, text in hits]
    return lines or ["no candidates"]


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("target")
    ap.add_argument("--only")
    ap.add_argument("--tests", action="store_true")
    args = ap.parse_args(argv)
    root = Path(args.target)
    if not root.is_dir():
        root = WORKSPACE / args.target
    only = [p for p in (args.only or "").split(",") if p]
    if not root.is_dir() or any(p not in QUESTIONS for p in only):
        print(f"scan: no folder {args.target}; patterns: {', '.join(QUESTIONS)}", file=sys.stderr)
        return 2
    found = scan(root, args.tests)
    total = sum(len(v) for v in found.values())
    print(f"{root}: {total} candidate(s) to read")
    print("\n".join(render(found, only)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
