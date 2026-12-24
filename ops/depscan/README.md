# Nightly dependency scan (cluster-build#8, step 2)

`nightly.sh` runs at 04:30 on defiant (login agent `net.blantz.depscan-nightly`, installed by
`install.sh`; the evals run at 02:00 and the Qdrant backup at 03:30). It is a launchd agent rather
than a Forgejo scheduled workflow: the runner runs one job at a time (a scan would hold up CI) and
CI's environment has no NVD key.

Each run:

1. brings clones of the ai repos to `origin/master` in `~/ai-env/depscan/src` (never `~/git/ai`);
2. runs OWASP dependency-check (`dependencyCheckAnalyze`, CVSS 7 or more fails the task) on every
   Gradle build through that copy of cluster-build, one at a time (the scanner's database can't be
   shared by parallel scans): the six apps (`net.blantz.app-conventions` in build-logic) and the six
   libraries (their own block in `build.gradle`);
3. runs `npm audit --omit=dev` in `spock/frontend` and `mealie-helper/frontend`, with the Node
   Gradle downloads (`~/.gradle/nodejs`);
4. runs `pip-audit` (2.9.0, in `~/ai-env/depscan/venv`) on reranker's `requirements.lock` and
   evals' `requirements-dev.txt`;
5. writes `summary.md` and `summary.json` (`summarize.py`) and one line to
   `~/ai-env/depscan/results.log`: `clean`, or `findings` with the count per repo.

Reports are in `~/ai-env/depscan/reports/<run>/` (the newest 14 runs). "High+" is CVSS 7 or more
(dependency-check), severity high or critical (npm), or any known vulnerability (pip-audit, whose
JSON has no score). Suppressed findings are listed but not counted.

```bash
~/git/ai/cluster-build/ops/depscan/install.sh                  # install or update the agent
launchctl kickstart gui/$(id -u)/net.blantz.depscan-nightly     # run it now
~/git/ai/cluster-build/ops/depscan/nightly.sh ai-router        # by hand: only these Gradle builds
tail ~/ai-env/depscan/results.log
```

Compiler-only configurations (`errorprone`, `annotationProcessor`, `testAnnotationProcessor`) are
skipped (`skipConfigurations`, 2026-12-04): Error Prone's dataflow jar shades an old Guava, and its
protobuf matched CVE-2026-0994, but neither ships.

False positives go in a suppressions file with why and when: build-logic's
`src/main/resources/dependency-check-suppressions.xml` for the apps, a library's own
`config/dependency-check-suppressions.xml` for a library (rag-common has one). For a Python repo
(pip-audit) it is `depscan-suppressions.tsv` at the top of the repo: one line per advisory, the
package, the id (the GHSA or PYSEC id the scan reports, or its CVE) and why and when, separated
by tabs; `#` starts a comment. A line names one advisory of one package, so it allows nothing
else, and it needs its reason to count (reranker has one, reranker#7).

First run, 2026-11-22: clean. The only finding at CVSS 7+ is CVE-2026-0994 on protobuf-java, a
Python-only bug matched by name, suppressed in build-logic and rag-common. Spock's npm audit has
one low-severity finding.

**Issues** (step 3, `file_issues.py`, run by `nightly.sh` after the summary): each repo with
findings gets one open issue labelled `bug`, "Vulnerable dependencies (nightly scan)", with the
findings and the run. A later run with different findings updates its body and comments with what
is new and what is gone; the same findings write nothing; a clean scan of that repo closes it. It
uses the issues token (`~/.config/forgejo/issues-token`). `file_issues.py <run> --dry-run` prints
what it would do; `DEPSCAN_NO_ISSUES=1 nightly.sh …` skips it. Tests:
`python3 ops/depscan/test_file_issues.py` (a fake Forgejo).

**Triage** (cluster-build#14, `triage.py`, after the issues): each finding not judged before gets,
in one comment per repo on its scan issue:
- the fixed version: for Maven, the newest in the package's major line and overall, from the
  repository's own `maven-metadata.xml` (Maven Central's search index lags); npm audit and
  pip-audit name their own;
- whether it is being exploited (cluster-build#79, `exploited.py`): whether the CVE is on CISA's
  Known Exploited Vulnerabilities list and since when, and FIRST's EPSS probability that it is
  exploited in the next 30 days. The two facts as they are, never a blended score. Both feeds are
  public and need no key; each is fetched once per run, and only advisory ids are sent. An
  advisory with no CVE id (npm's GHSA, pip-audit's PYSEC) is mapped to its CVE through OSV. A
  finding on the list comes first in the comment, under a headline, and its issue is labelled
  `needs-you`. Findings judged on earlier nights are looked up again every run, and one that has
  been listed since gets a comment then, once. The model is not shown these facts: its verdict is
  about whether our code reaches the flaw. `exploited.py <id>…` looks ids up by hand;
- the closest code in that repo (the router's `/api/code/search`, allowed from defiant);
- gpt-oss's verdict, through the router's node gate at background priority: **LIKELY USED**,
  **LIKELY NOT USED** or **CAN'T TELL**, and why. The advisory and the code are data in its
  prompt; it holds no tool.

A failed step says so in the comment. Judged findings are kept in `~/ai-env/depscan/triaged.json`
(a finding with no open issue to comment on is tried again next run). `triage.py <run> --dry-run`
prints the comments. Tests: `python3 ops/depscan/test_triage.py` and
`python3 ops/depscan/test_exploited.py`. Checked 2026-11-22 on a made-up
Tomcat RewriteValve finding: 11.0.29 found as the fix, the router's Tomcat config as the closest
code, verdict CAN'T TELL with the right reason, 11 s.

Not done here: Renovate (step 5 of cluster-build#8), moved to its own issue.
