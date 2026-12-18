#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Compares a library's public API with an earlier commit's and lists who each break would hit.

    apicheck.py <library repo> [--base <ref>] [--gate] [--all-callers]

The base (default origin/master: what the dependents were last built against) is compiled in a
scratch clone ($APICHECK_SCRATCH, default ~/ai-env/apicheck); the current side is the live
checkout's classes, uncommitted work included, compiled through the composite build. Both are
read with the JDK's own `javap` (public and protected members, descriptors, constants, code), so
nothing is downloaded and nothing is added to the build.

Every difference is sorted into:

    binary break    a dependent compiled against the base fails at run time (NoSuchMethodError,
                    IncompatibleClassChangeError, ...) until it is rebuilt, or cannot be rebuilt
    source break    built jars keep working, but a dependent no longer compiles as written
    behaviour risk  same signature, different result: a constant's value (compiled into callers),
                    or a method whose code changed
    safe            additions

For each break the dependents' sources (the repos check-all.sh lists for the library) are
searched for the type and member, so the report names the call sites. --gate exits 1 when a
break has a call site (or any break at all with --all-callers). Exit 2: usage or build failure.
"""

import argparse
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = Path(os.environ.get("AI_WORKSPACE", HERE.parents[3]))
SCRATCH = Path(os.environ.get("APICHECK_SCRATCH", "~/ai-env/apicheck")).expanduser()
CLASSES = "build/classes/java/main"
ACCESS = ("public", "protected")
ORDER = ["binary break", "source break", "behaviour risk", "safe"]


# ---- reading javap -------------------------------------------------------------------------

HEADER = re.compile(r"^(?P<mods>(?:[a-z-]+ )*)(?P<kind>class|interface|enum|@interface) "
                    r"(?P<name>[\w.$]+)(?:<.*?>)?(?P<rest>.*) \{$")
THROWS = re.compile(r"\) throws (.+);$")


def parse(text):
    """javap -protected -s -constants -c output → {class name: info}. Only public and
    protected types are kept. A member's key is `name descriptor`, which is what linking uses."""
    out = {}
    cls = None
    member = None
    code = None
    for raw in text.splitlines():
        line = raw.rstrip()
        m = HEADER.match(line)
        if m and not raw.startswith(" "):
            mods = m.group("mods").split()
            kind = m.group("kind")
            # A record prints as "final class X extends java.lang.Record".
            rest = m.group("rest")
            ext = re.search(r" extends ([\w.$<>, ?]+?)(?: implements|$)", rest)
            imp = re.search(r" implements (.+)$", rest)
            cls = {"kind": "interface" if "interface" in kind else kind, "mods": mods,
                   "extends": split_types(ext.group(1)) if ext else [],
                   "implements": split_types(imp.group(1)) if imp else [], "members": {}}
            if any(a in mods for a in ACCESS):
                out[m.group("name")] = cls
            member = code = None
            continue
        if cls is None:
            continue
        if line == "}":
            cls = member = code = None
            continue
        if raw.startswith("  ") and not raw.startswith("   ") and line.endswith(";"):
            decl = line.strip()
            member = {"decl": decl, "mods": leading_mods(decl), "desc": "", "code": None,
                      "throws": sorted(t.strip() for t in THROWS.search(decl).group(1).split(","))
                      if THROWS.search(decl) else [], "value": constant(decl)}
            code = None
            cls["members"][id(member)] = member
            continue
        if member is None:
            continue
        stripped = line.strip()
        if stripped.startswith("descriptor: "):
            member["desc"] = stripped[len("descriptor: "):]
        elif stripped == "Code:":
            code = []
        elif code is not None and stripped:
            # Constant pool numbers move when anything else in the class changes: drop them.
            code.append(re.sub(r"lambda\$(\w+)\$\d+", r"lambda$\1", re.sub(r"#\d+", "#", stripped)))
            member["code"] = hashlib.sha1("\n".join(code).encode()).hexdigest()[:12]
    for info in out.values():
        keyed = {}
        for m in info["members"].values():
            keyed[f"{member_name(m['decl'])} {m['desc']}"] = m
        info["members"] = keyed
    return out


def split_types(text):
    """`a.B<x.C, d.E>, f.G` → [a.B, f.G] (generics dropped, they do not link)."""
    depth, cur, out = 0, "", []
    for ch in text:
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        elif depth == 0:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def leading_mods(decl):
    words = []
    for w in decl.split():
        if w in ("public", "protected", "static", "final", "abstract", "default", "synchronized",
                 "native", "volatile", "transient", "strictfp"):
            words.append(w)
        else:
            break
    return words


def constant(decl):
    m = re.search(r" = (.+);$", decl)
    return m.group(1) if m else None


def member_name(decl):
    """The member's name: the word before `(` for a method, the last word for a field."""
    head = decl.split(" = ")[0].rstrip(";")
    if "(" in head:
        before = [w for w in head.split("(")[0].split() if w not in leading_mods(decl)]
        # A constructor has no return type: only its (dotted) class name is left.
        return "<init>" if len(before) == 1 else before[-1]
    return head.split()[-1]


# ---- comparing -----------------------------------------------------------------------------

def simple(name):
    return name.rsplit(".", 1)[-1].replace("$", ".")


def diff(old, new):
    """Findings as dicts: level, type (class name), member (name or None), text."""
    out = []

    def add(level, cls, member, text):
        out.append({"level": level, "type": cls, "member": member, "text": text})

    for name, a in sorted(old.items()):
        b = new.get(name)
        if b is None:
            add("binary break", name, None, "type removed, or no longer public")
            continue
        if a["kind"] != b["kind"]:
            add("binary break", name, None, f"was a {a['kind']}, now a {b['kind']}")
        if "final" in b["mods"] and "final" not in a["mods"]:
            add("binary break", name, None, "now final: subclasses no longer load")
        if "abstract" in b["mods"] and "abstract" not in a["mods"] and a["kind"] == "class":
            add("binary break", name, None, "now abstract: `new` fails with InstantiationError")
        if "public" in a["mods"] and "public" not in b["mods"]:
            add("binary break", name, None, "no longer public")
        for gone in sorted(set(a["extends"] + a["implements"]) - set(b["extends"] + b["implements"])):
            add("binary break", name, None, f"no longer extends or implements {gone}: casts "
                "and calls through it fail")
        for key, m in sorted(a["members"].items()):
            mname = key.split(" ")[0]
            n = b["members"].get(key)
            if n is None:
                same = [k for k in b["members"] if k.split(" ")[0] == mname]
                if same:
                    add("binary break", name, mname, f"signature changed: was `{m['decl']}`, "
                        f"now `{b['members'][same[0]]['decl']}` (callers must be rebuilt, "
                        "and may need editing)")
                else:
                    add("binary break", name, mname, f"removed: `{m['decl']}`")
                continue
            compare_member(add, name, mname, m, n)
        for key, n in sorted(b["members"].items()):
            if key in a["members"]:
                continue
            mname = key.split(" ")[0]
            if any(k.split(" ")[0] == mname for k in a["members"]) and not any(
                    k.split(" ")[0] == mname and k in b["members"] for k in a["members"]):
                continue  # reported above as a changed signature
            if "abstract" in n["mods"] and "default" not in n["mods"]:
                who = "implementers" if b["kind"] == "interface" else "subclasses"
                add("source break", name, mname, f"new abstract method `{n['decl']}`: {who} "
                    "no longer compile (and fail with AbstractMethodError when it is called)")
            else:
                add("safe", name, mname, f"added `{n['decl']}`")
    for name in sorted(set(new) - set(old)):
        add("safe", name, None, "type added")
    return out


def compare_member(add, cls, mname, a, b):
    am, bm = a["mods"], b["mods"]
    if "public" in am and "public" not in bm:
        add("binary break", cls, mname, f"less access: `{b['decl']}`")
    if ("static" in am) != ("static" in bm):
        add("binary break", cls, mname, "static changed: callers fail with "
            f"IncompatibleClassChangeError: `{b['decl']}`")
    if "final" in bm and "final" not in am:
        if "(" in a["decl"]:
            add("binary break", cls, mname, f"now final: overriders no longer load: `{b['decl']}`")
        else:
            add("binary break", cls, mname, f"field now final: writers fail: `{b['decl']}`")
    if "abstract" in bm and "abstract" not in am:
        add("binary break", cls, mname, f"now abstract: `{b['decl']}`")
    added = sorted(set(b["throws"]) - set(a["throws"]))
    dropped = sorted(set(a["throws"]) - set(b["throws"]))
    if added:
        add("source break", cls, mname, f"now throws {', '.join(added)}: callers must catch "
            "or declare it (if it is a checked exception)")
    if dropped:
        add("source break", cls, mname, f"no longer throws {', '.join(dropped)}: a caller's "
            "catch of a checked exception nothing throws does not compile")
    if a["value"] != b["value"] and a["value"] is not None:
        add("behaviour risk", cls, mname, f"constant changed from {a['value']} to {b['value']}: "
            "its old value is compiled into every caller until that caller is rebuilt")
    elif a["code"] != b["code"] and a["code"] is not None and b["code"] is not None:
        add("behaviour risk", cls, mname, f"code changed: `{b['decl']}`")


# ---- who uses it ---------------------------------------------------------------------------

def dependents(check_all_text, lib):
    """The repos check-all.sh checks with the library (its dependents), without the library."""
    m = re.search(rf"^\s*{re.escape(lib)}\)\s*echo (.+?) ;;", check_all_text, re.M)
    return [r for r in m.group(1).split() if r.lower() != lib.lower()] if m else []


def find_dir(workspace, repo):
    """check-all.sh uses project names (ai-router); the folder may differ in case (Ai-router)."""
    for d in workspace.iterdir():
        if d.is_dir() and d.name.lower() == repo.lower():
            return d
    return None


def callers(workspace, repos, cls, member):
    """file:line uses of a type (and member) in the dependents' Java sources. A text search:
    the type's simple name must be in the file, and for a member its name must be on the line
    as a call, a method reference or a field read."""
    top = simple(cls).split(".")[0]
    last = simple(cls).split(".")[-1]
    out = []
    for repo in repos:
        root = find_dir(workspace, repo)
        if root is None or not (root / "src").exists():
            continue
        for path in sorted((root / "src").rglob("*.java")):
            text = path.read_text(errors="replace")
            if not re.search(rf"\b{re.escape(top)}\b", text):
                continue
            if member in (None, "<init>"):
                rx = re.compile(rf"\bnew {re.escape(last)}\b|\b{re.escape(last)}::new"
                                if member else rf"\b{re.escape(last)}\b")
            else:
                # A call on anything, a method reference, or the member named through its type.
                rx = re.compile(rf"\.{re.escape(member)}\s*\(|::{re.escape(member)}\b"
                                rf"|\b{re.escape(last)}\.{re.escape(member)}\b")
            for n, line in enumerate(text.splitlines(), 1):
                if line.lstrip().startswith(("import ", "*", "//", "/*")) and member:
                    continue
                if rx.search(line):
                    out.append(f"{path.relative_to(workspace)}:{n}: {line.strip()[:120]}")
    return out


# ---- running -------------------------------------------------------------------------------

def run(cmd, cwd=None, quiet=True):
    return subprocess.run(cmd, cwd=cwd, text=True, check=False,
                          stdout=subprocess.PIPE if quiet else None,
                          stderr=subprocess.STDOUT if quiet else None)


def javap(classes_dir):
    files = sorted(str(p) for p in Path(classes_dir).rglob("*.class")
                   if p.name not in ("module-info.class", "package-info.class"))
    if not files:
        return ""
    text = ""
    for i in range(0, len(files), 200):
        done = run(["javap", "-protected", "-s", "-constants", "-c", *files[i:i + 200]])
        text += done.stdout
    return text


def build_base(lib_dir, ref):
    """Compiles <ref> of the library in a scratch clone; returns its classes folder or None."""
    sha = run(["git", "-C", str(lib_dir), "rev-parse", "--verify", f"{ref}^{{commit}}"])
    if sha.returncode != 0:
        print(f"apicheck: no such commit {ref} in {lib_dir}", file=sys.stderr)
        return None, None
    sha = sha.stdout.strip()
    clone = SCRATCH / lib_dir.name
    if not (clone / ".git").exists():
        SCRATCH.mkdir(parents=True, exist_ok=True)
        if run(["git", "clone", "-q", "--no-hardlinks", str(lib_dir), str(clone)]).returncode:
            return None, None
        run(["git", "-C", str(clone), "remote", "set-url", "--push", "origin", "no-push"])
    run(["git", "-C", str(clone), "fetch", "-q", str(lib_dir), sha])
    if run(["git", "-C", str(clone), "checkout", "-q", "--force", "--detach", sha]).returncode:
        return None, None
    done = run(["./gradlew", "--console=plain", "-q", "classes"], cwd=clone)
    if done.returncode != 0:
        print(done.stdout[-3000:], file=sys.stderr)
        print(f"apicheck: {ref} does not compile on its own in {clone}", file=sys.stderr)
        return None, None
    return clone / CLASSES, sha[:7]


def render(findings, workspace, repos, all_callers=False):
    """(lines, number of breaks that count for the gate)."""
    lines, gate = [], 0
    for level in ORDER:
        mine = [f for f in findings if f["level"] == level]
        if not mine:
            continue
        lines.append(f"{level} ({len(mine)})")
        if level == "safe":
            lines.append("  " + ", ".join(sorted({simple(f["type"]) + (f".{f['member']}" if
                         f["member"] else "") for f in mine}))[:600])
            continue
        for f in mine:
            where = simple(f["type"]) + (f".{f['member']}" if f["member"] else "")
            lines.append(f"  {where}: {f['text']}")
            if level == "behaviour risk" and "constant" not in f["text"]:
                continue
            used = callers(workspace, repos, f["type"], f["member"])
            if level != "behaviour risk" and (used or all_callers):
                gate += 1
            lines += [f"      {u}" for u in used[:12]]
            if len(used) > 12:
                lines.append(f"      ... and {len(used) - 12} more")
            if not used:
                lines.append("      no use found in " + (", ".join(repos) or "any dependent"))
    return lines, gate


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("lib")
    ap.add_argument("--base", default="origin/master")
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--all-callers", action="store_true")
    args = ap.parse_args(argv)
    lib_dir = find_dir(WORKSPACE, args.lib) if WORKSPACE.exists() else None
    if lib_dir is None or not (lib_dir / ".git").exists():
        print(f"apicheck: no repo {args.lib} in {WORKSPACE}", file=sys.stderr)
        return 2
    base_classes, sha = build_base(lib_dir, args.base)
    if base_classes is None:
        return 2
    done = run(["./gradlew", "--console=plain", "-q", f":{args.lib}:classes"],
               cwd=WORKSPACE / "cluster-build")
    if done.returncode != 0:
        print(done.stdout[-3000:], file=sys.stderr)
        print("apicheck: the live checkout does not compile", file=sys.stderr)
        return 2
    findings = diff(parse(javap(base_classes)), parse(javap(lib_dir / CLASSES)))
    check_all = WORKSPACE / "cluster-build" / "check-all.sh"
    repos = dependents(check_all.read_text() if check_all.exists() else "", args.lib)
    print(f"{args.lib}: {args.base} ({sha}) against the live checkout; dependents: "
          f"{', '.join(repos) or 'none listed in check-all.sh'}")
    lines, gate = render(findings, WORKSPACE, repos, args.all_callers)
    print("\n".join(lines) if lines else "no difference in the public API")
    if args.gate and gate:
        print(f"apicheck: {gate} break(s) reach a dependent")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
