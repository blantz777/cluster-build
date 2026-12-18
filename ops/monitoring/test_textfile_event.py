# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""ops/monitoring/textfile_event.py: python3 -m pytest ops/monitoring"""

import textfile_event


def test_records_outcomes_keeps_the_others_and_counts(tmp_path):
    textfile_event.record(["ci_check", "repo=Ai-router", "pass", "312"], now=1000, directory=tmp_path)
    textfile_event.record(["ci_check", "repo=Ai-router", "fail", "40.5"], now=2000, directory=tmp_path)
    textfile_event.record(["ci_check", "repo=Ai-router", "pass", "300"], now=3000, directory=tmp_path)
    text = (tmp_path / "ci_check-Ai-router.prom").read_text()
    assert text == (
        "# HELP ci_check_last_timestamp_seconds When each outcome last happened (Unix time)\n"
        "# TYPE ci_check_last_timestamp_seconds gauge\n"
        'ci_check_last_timestamp_seconds{repo="Ai-router",outcome="fail"} 2000\n'
        'ci_check_last_timestamp_seconds{repo="Ai-router",outcome="pass"} 3000\n'
        "# HELP ci_check_total How many of each outcome\n"
        "# TYPE ci_check_total counter\n"
        'ci_check_total{repo="Ai-router",outcome="fail"} 1\n'
        'ci_check_total{repo="Ai-router",outcome="pass"} 2\n'
        "# HELP ci_check_duration_seconds How long the last one took\n"
        "# TYPE ci_check_duration_seconds gauge\n"
        'ci_check_duration_seconds{repo="Ai-router"} 300.0\n'
    )
    assert [p.name for p in tmp_path.iterdir()] == ["ci_check-Ai-router.prom"]


def test_without_a_duration_and_per_value_files(tmp_path):
    textfile_event.record(["deploy", "service=router", "rolled-back"], now=5, directory=tmp_path)
    textfile_event.record(["deploy", "service=spock", "ok"], now=6, directory=tmp_path)
    router = (tmp_path / "deploy-router.prom").read_text()
    assert 'deploy_total{service="router",outcome="rolled-back"} 1' in router
    assert "duration" not in router
    assert (tmp_path / "deploy-spock.prom").exists()


def test_no_directory_writes_nothing(tmp_path):
    assert textfile_event.record(["deploy", "service=x", "ok"], directory=tmp_path / "none") is None


def test_bad_arguments_never_fail_the_caller(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("TEXTFILE_DIR", str(tmp_path))
    assert textfile_event.main(["deploy"]) == 0
    assert textfile_event.main(["deploy", "service=a b", "ok"]) == 0
    assert textfile_event.main(["Deploy", "service=x", "ok"]) == 0
    assert "usage" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []
    assert textfile_event.main(["deploy", "service=x", "ok"]) == 0
    assert (tmp_path / "deploy-x.prom").exists()
