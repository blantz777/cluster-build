---
name: api-compat
description: Compare a shared Java library's public API with an earlier commit, sort each difference into binary break, source break, behaviour risk or safe, and list the call sites in the dependent repos that each break would hit. Use before pushing a change to a shared library (app-commons, rag-common, cloud-chat, mcp-api, mcpclient, mcpserver, frontend-protocols), or when a dependent app fails with NoSuchMethodError or IncompatibleClassChangeError.
metadata:
  author: Brian A Lantz
  version: "1.0"
allowed-tools: Bash Read Edit
---

# API compatibility gate for the shared libraries

A library change can compile and pass its own tests and still break an app that was built
against the version before. The rules for which changes do that are not the ones the compiler
teaches: a jar already built links by *name and descriptor*, not by what would compile.

The script is in `scripts/` beside this file (`~/git/ai/cluster-build/skills/api-compat`).

## Rules

- Run it before a library change is pushed. CI builds every dependent from source in the same
  run, so a break that needs the callers edited fails CI anyway; what CI cannot show is a
  dependent *already deployed or published* meeting the new jar, and constants compiled in.
- A break is not forbidden. It needs a decision: change the callers in the same push, keep the
  old member beside the new one for a while, or bump the library's version.
- Don't commit, push or deploy unless asked.

## Steps

1. **Compare.**

   ```bash
   ~/git/ai/cluster-build/skills/api-compat/scripts/apicheck.py <library> [--base <ref>]
   ```

   The base is `origin/master` unless given: what the dependents were last built against. For
   what a release changed, name the commit before it. The base is compiled in a scratch clone
   (`~/ai-env/apicheck`); the current side is the live checkout with its uncommitted work.
   Only public and protected types and members count. `--gate` exits 1 when a break has a call
   site in a dependent (`--all-callers`: when there is any break at all).

2. **Read each break** with its call sites. The call sites are a text search of the dependents'
   sources for the type and the member, so check the ones listed: a same-named method of
   another type can appear, and a use through reflection, a Spring property or a subclass
   outside these repos cannot.

3. **Decide per break** (table below), make the change, and run it again until what is left is
   meant.

4. **Check the dependents**: `cd ~/git/ai/cluster-build && ./check-all.sh <library>` builds and
   tests the library and everything that depends on it.

5. **Report** the breaks that remain, with their call sites and the decision for each, then the
   behaviour risks worth a reader's eye (a constant's value; a method whose callers rely on the
   old result).

## What each class means

| Class | What happens to a dependent | Examples |
|---|---|---|
| binary break | built against the base, it fails at run time on first use, or cannot be rebuilt without edits | a public type or member removed or renamed; a parameter or return type changed, even to a wider one (`String` to `CharSequence`, `int` to `long`, `List` to `Collection`); a method made static or made instance; a class made final or abstract; a class that became an interface; an interface or superclass dropped; less access |
| source break | its built jar keeps working, but it no longer compiles as written | a new abstract method on an interface or abstract class (implementers); a new checked exception; a checked exception dropped (a `catch` of it no longer compiles) |
| behaviour risk | compiles and links, acts differently | a `static final` constant's value: javac copies it into every caller, so an app not rebuilt keeps the old value; a method whose code changed |
| safe | nothing | new types, new methods on classes, new default methods, new constructors beside the old |

Things that look like breaks and are not: adding an overload (unless a caller passes `null` or a
lambda that now fits two); adding a `default` method; making a parameter `final`; renaming a
parameter; changing generics only (`List<String>` to `List<Object>` links, though callers may
not compile: treat a generic change in a signature as a source break and read the callers).

Things the script cannot see: a changed meaning with the same code shape in a callee; a
changed default of a `@Value` property; JSON field names of a record that is serialized (a
renamed component is reported as a removed accessor, which is the hint); annotations.

## Fixing a break without breaking

- **Rename or new signature**: keep the old member, delegating to the new one, marked
  `@Deprecated`; remove it after every dependent has moved.
- **Wider parameter**: add the wider method as an overload, keep the narrow one.
- **New abstract method on an interface**: make it a `default` method with a sensible body.
- **Constant's value**: rebuild and redeploy every dependent in the same change, or replace the
  constant with a method (`static String name()`), which is never compiled into callers.
- **Type moved**: leave a subclass or a forwarding type at the old name for one release.

## Here

- The libraries are `-SNAPSHOT` versions: CI publishes a library's snapshot to the Forgejo
  Maven registry after a green push, and an app built on its own (git-agent's build checks,
  the container images) picks the newest snapshot. So a binary break reaches a standalone
  build of an unchanged app the moment the library is published.
- The dependents come from `cluster-build/check-all.sh` (the `<library>) echo …` line). Keep
  that line right when an app starts using a library.
- The deployed services run jars with the library inside (Spring Boot fat jars), so a running
  app never meets a newer library until it is rebuilt: a break shows at build time, a
  constant's old value never shows at all.
- Auto-configuration is API too: `app-commons` registers `WebGuards` through
  `META-INF/spring/…AutoConfiguration.imports`; a changed bean method there breaks no caller
  the search can find, and still changes every app.
