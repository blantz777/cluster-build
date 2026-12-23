<!-- SPDX-License-Identifier: GPL-3.0-or-later -->
# ops/standalone

Makes an app that builds only inside this workspace build on its own, so it can be published
(first used for api-compat-mcp, cluster-build#81, 2026-12-23).

```bash
ops/standalone/standalone.py ~/git/ai/<repo>                               # prints the plan
ops/standalone/standalone.py ~/git/ai/<repo> --apply                       # writes it
ops/standalone/standalone.py ~/git/ai/<repo> --licence apache-2.0 --apply  # and changes the licence
```

What it does, and what it leaves to you, is in the script's header and printed at the end of every
run. In short: `build.gradle` gets what `net.blantz.app-conventions` did written out (Spotless,
Error Prone + NullAway, PMD, the 95% coverage gate, the Tomcat pin, the licence in the boot jar),
`net.blantz:*` snapshots become the newest releases on Maven Central, `settings.gradle` loses
`../build-logic`, the PMD ruleset is copied in, and the ArchUnit store goes.

Before it:

- Every `net.blantz` library the app uses must have a release on Maven Central (the script refuses
  otherwise). mcp-api and mcpserver have, since 2026-12-23 (built for Java 17 from 1.0.2 and 2.1.2).
- Commit or stash the repo's other work, so `git diff` afterwards shows only this.

After it:

- **Prove it in a copy with no sibling folders** (`./gradlew check bootJar`): inside `~/git/ai` a
  leftover reference to `../build-logic` would still resolve and hide the mistake.
- `--java-release N` (default 27) sets the Java release the class files are for. It cannot be lower
  than the release the libraries were built for: Gradle refuses to resolve them, and the app would
  not start on the older Java anyway. mcp-api 1.0.2 and mcpserver 2.1.2 are built for 17 (1.0.1
  and 2.1.1 were for 27), so an app whose own code allows it can go as low as 17.
- When build-logic's conventions change (a PMD or Spotless version, an Error Prone check), the
  `TAIL` in `standalone.py` is the copy to bring in step; a repo already converted keeps what it
  got.

`python3 test_standalone.py` (run by `ops/lint/lint.sh`).
