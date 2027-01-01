# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2027 Brian Lantz
"""Tests of usage.py: what a day's access-log lines are counted as, and what the report says."""

import datetime

import usage

APP = usage.APPS["code-quiz"]
DAY = datetime.date(2027, 1, 2)


def line(addr, request, status=200, hour="09", day="02/Jan/2027", more=""):
    return f'{addr} - - [{day}:{hour}:15:00 -0500] "{request} HTTP/1.1" {status} 512{more}'


LINES = [
    line("203.0.113.5", "GET /codequiz/"),
    line("203.0.113.5", "GET /codequiz/api/quiz?language=java&version=21&level=easy&length=10"),
    line("203.0.113.5", "POST /codequiz/api/results"),
    line("203.0.113.5", "GET /codequiz/", hour="20"),  # the same visitor again
    line("198.51.100.7", "GET /codequiz/", hour="20"),
    line("198.51.100.7", "GET /codequiz/api/quiz?language=python&version=3.14&level=hard&length=25", hour="20"),
    line("198.51.100.7", "GET /codequiz/api/quiz?language=java&version=8&level=easy&length=10", 429, hour="20"),
    line("198.51.100.7", "GET /codequiz/api/choices", 500, hour="20"),
    line("10.0.0.76", "GET /codequiz/"),  # the home network
    line("192.0.2.1", "GET /codequiz/"),  # the home's own public address
    line("203.0.113.9", "GET /codequiz/", day="01/Jan/2027"),  # another day
    line("203.0.113.9", "GET /trivia/"),  # another app
    "not a log line",
]


def test_a_day_is_counted():
    today = usage.count(LINES, APP, DAY, home={"192.0.2.1"})
    assert today["visitors"] == 2 and today["home_visitors"] == 2 and today["home_requests"] == 2
    assert today["started"] == 2 and today["finished"] == 1
    assert today["refused"] == 1 and today["errors"] == 1 and today["requests"] == 8
    assert today["picks"]["language"] == {"java": 1, "python": 1}
    assert today["picks"]["level"] == {"easy": 1, "hard": 1}
    assert today["hours"] == {"09": 3, "20": 5}
    assert today["agents"] is False and today["crawlers"] == 0


def test_the_combined_format_tells_where_visitors_came_from():
    lines = [
        line("203.0.113.5", "GET /codequiz/", more=' "https://www.linkedin.com/feed/" "Mozilla/5.0 (iPhone; CPU iPhone OS 20_0)"'),
        line("203.0.113.6", "GET /codequiz/", more=' "https://www.blantz.net/" "Mozilla/5.0 (Macintosh)"'),
        line("203.0.113.7", "GET /codequiz/", more=' "-" "Googlebot/2.1"'),
    ]
    today = usage.count(lines, APP, DAY)
    assert today["agents"] is True
    assert today["visitors"] == 2 and today["crawlers"] == 1 and today["phones"] == 1
    assert today["from"] == {"linkedin.com": 1}  # the site's own pages are not a source


def test_no_address_is_kept():
    today = usage.count(LINES, APP, DAY)
    text = usage.render(APP, today, [], 0.995)
    assert "203.0.113" not in text and "198.51.100" not in text and "203.0.113" not in str(today)
    assert usage.who("203.0.113.5") == usage.who("203.0.113.5") != usage.who("203.0.113.6")


def test_the_report_leads_with_the_numbers():
    today = usage.count(LINES, APP, DAY, home={"192.0.2.1"})
    text = usage.render(APP, today, [], 0.995)
    assert text.startswith("Code Quiz on Saturday 2 January 2027\n\nVisitors from outside: 2\n")
    assert "Quizzes started: 2    finished: 1" in text and "Finished 50% of those started" in text
    assert "By language: java 1, python 1" in text
    assert "Busiest hour: 20:00, with 5 of the day's 8 requests." in text
    assert "is not known: the web server's log" in text
    assert "Up: 99.5% of the day" in text
    assert "The last days" not in text  # nothing earlier to compare with
    assert "Up: not known" in usage.render(APP, today, [], None)
    assert usage.subject(APP, today) == "Code Quiz 2027-01-02: 2 visitors, 2 quizzes"


def test_days_are_kept_once_each_and_shown_as_a_week(tmp_path):
    first = usage.count(LINES, APP, datetime.date(2027, 1, 1))
    usage.keep("code-quiz", first, tmp_path)
    today = usage.count(LINES, APP, DAY)
    usage.keep("code-quiz", today, tmp_path)
    usage.keep("code-quiz", today, tmp_path)  # a second run of the same day replaces it
    earlier = usage.history("code-quiz", today, tmp_path)
    assert [row["day"] for row in earlier] == ["2027-01-01"]
    text = usage.render(APP, today, earlier, 1.0)
    assert "The last days:" in text and "2027-01-01" in text and "total" in text
    assert usage.history("code-quiz", today, tmp_path / "nowhere") == []


def test_lines_are_parsed_or_passed_over():
    hit = usage.parse(line("203.0.113.5", "GET /codequiz/api/quiz?language=java&x=%20y"))
    assert hit["path"] == "/codequiz/api/quiz" and hit["query"] == {"language": "java", "x": " y"}
    assert hit["status"] == 200 and hit["agent"] is None
    assert usage.parse("garbage") is None
    assert usage.quote("a'b") == "'a'\\''b'"


def test_the_home_addresses_can_be_given(monkeypatch):
    monkeypatch.setenv("USAGE_HOME_ADDRESSES", "192.0.2.1 192.0.2.2")
    assert usage.home_addresses() == {"192.0.2.1", "192.0.2.2"}
    monkeypatch.setenv("USAGE_HOME_ADDRESSES", "")
    assert usage.home_addresses() == set()
