# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests summarize.py's pip-audit suppressions: python3 ops/depscan/test_summarize.py"""
import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import summarize as su

run = Path(tempfile.mkdtemp()) / "20261224-043005"; run.mkdir()
report = {"dependencies": [
    {"name": "Transformers", "version": "5.22.1", "vulns": [
        {"id": "GHSA-p9cj-vqc4-6qf6", "aliases": ["CVE-2026-145808"], "fix_versions": ["5.25.0"]},
        {"id": "GHSA-other", "aliases": [], "fix_versions": []}]},
    {"name": "torch", "version": "2.15.0", "vulns": [
        {"id": "GHSA-p9cj-vqc4-6qf6", "fix_versions": ["2.16.0"]}]},
    {"name": "numpy", "version": "2.0", "vulns": []}]}
(run / "pip-reranker.json").write_text(json.dumps(report))

# 1. No suppressions file: everything counts.
found, suppressed = su.pip_audit(run / "pip-reranker.json")
assert [f["id"] for f in found] == ["GHSA-p9cj-vqc4-6qf6", "GHSA-other", "GHSA-p9cj-vqc4-6qf6"], found
assert suppressed == []
assert found[1]["score"] == "fix: none" and found[0]["score"] == "fix: 5.25.0"

# 2. A line allows one advisory of one package (any case), not the same id in another package,
#    nor another advisory of the same package. Comments, blank lines and a line with no reason
#    allow nothing.
(run / "pip-reranker.suppressions").write_text(
    "# package\tid\twhy and when\n\n"
    "transformers\tghsa-P9CJ-vqc4-6qf6\tthe serve command never runs here, 2026-12-24\n"
    "transformers\tGHSA-other\n"
    "transformers\tGHSA-other\t \n"
    "#torch\tGHSA-p9cj-vqc4-6qf6\tcommented out\n")
found, suppressed = su.pip_audit(run / "pip-reranker.json")
assert [(f["package"], f["id"]) for f in found] == [
    ("Transformers 5.22.1", "GHSA-other"), ("torch 2.15.0", "GHSA-p9cj-vqc4-6qf6")], found
assert suppressed == [{"package": "Transformers 5.22.1", "id": "GHSA-p9cj-vqc4-6qf6"}], suppressed

# 3. An alias (the CVE) names the advisory too.
(run / "pip-reranker.suppressions").write_text("transformers\tCVE-2026-145808\tnot used\n")
found, suppressed = su.pip_audit(run / "pip-reranker.json")
assert [s["id"] for s in suppressed] == ["GHSA-p9cj-vqc4-6qf6"] and len(found) == 2

# 4. The summary lists it apart and doesn't count it; another repo's file is not read.
(run / "pip-evals.json").write_text(json.dumps(report))
repos = su.summarize(run)
assert len(repos["reranker"]["found"]) == 2 and len(repos["reranker"]["suppressed"]) == 1
assert len(repos["evals"]["found"]) == 3 and repos["evals"]["suppressed"] == []
text = su.markdown(run.name, repos)
assert "- suppressed: Transformers 5.22.1: GHSA-p9cj-vqc4-6qf6" in text, text
assert "## reranker (pip): 2" in text

print("ok")
