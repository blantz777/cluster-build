# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import watchdog


class UrlsTest(unittest.TestCase):
    def test_follows_the_cluster_addresses_and_skips_missing_ones(self):
        props = {
            "cluster.grafana.url": "http://10.0.1.253:3340/",
            "cluster.loki.url": "http://10.0.1.253:3100",
        }
        self.assertEqual(
            {
                "grafana": "http://10.0.1.253:3340/api/health",
                "loki": "http://10.0.1.253:3100/ready",
            },
            watchdog.urls(props),
        )

    def test_reads_properties_without_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "p.properties")
            path.write_text("# c\n\na = 1\nb=x=y\n")
            self.assertEqual({"a": "1", "b": "x=y"}, watchdog.read_properties(path))


class StepTest(unittest.TestCase):
    def test_one_failure_is_not_mailed(self):
        state, events = watchdog.step({}, {"grafana": False})
        self.assertEqual([], events)
        self.assertEqual({"fails": 1, "down": False}, state["grafana"])

    def test_the_second_failure_mails_once(self):
        state, _ = watchdog.step({}, {"grafana": False})
        state, events = watchdog.step(state, {"grafana": False})
        self.assertEqual([("grafana", "down")], events)
        state, events = watchdog.step(state, {"grafana": False})
        self.assertEqual([], events)
        self.assertTrue(state["grafana"]["down"])

    def test_an_answer_after_down_mails_back_once(self):
        state = {"loki": {"fails": 5, "down": True}}
        state, events = watchdog.step(state, {"loki": True})
        self.assertEqual([("loki", "back")], events)
        self.assertEqual({"fails": 0, "down": False}, state["loki"])
        _, events = watchdog.step(state, {"loki": True})
        self.assertEqual([], events)

    def test_a_blip_between_answers_never_mails(self):
        state, _ = watchdog.step({}, {"tempo": False})
        state, events = watchdog.step(state, {"tempo": True})
        self.assertEqual([], events)
        state, events = watchdog.step(state, {"tempo": False})
        self.assertEqual([], events)


class FetchTest(unittest.TestCase):
    def test_a_200_is_up(self):
        response = mock.MagicMock()
        response.status = 200
        response.__enter__.return_value = response
        with mock.patch("urllib.request.urlopen", return_value=response):
            self.assertTrue(watchdog.fetch("http://x/ready"))

    def test_an_error_is_down(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("refused")):
            self.assertFalse(watchdog.fetch("http://x/ready"))


class StateTest(unittest.TestCase):
    def test_round_trip_and_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "sub", "state.json")
            self.assertEqual({}, watchdog.load_state(path))
            watchdog.save_state({"a": {"fails": 1, "down": False}}, path)
            self.assertEqual({"a": {"fails": 1, "down": False}}, watchdog.load_state(path))


class MailTest(unittest.TestCase):
    def test_a_tilde_in_the_password_file_is_the_home_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "token").write_text("secret\n")
            settings = Path(tmp, "smtp.properties")
            settings.write_text(
                "host=smtp.example\nport=587\nstarttls=true\nusername=u\nfrom=a@b\nto=c@d\n"
                "password-file=~/token\n"
            )
            server = mock.MagicMock()
            server.__enter__.return_value = server
            with mock.patch.dict("os.environ", {"HOME": tmp}), mock.patch(
                "smtplib.SMTP", return_value=server
            ):
                self.assertTrue(watchdog.mail("s", "b", settings))
            server.login.assert_called_once_with("u", "secret")

    def test_missing_settings_is_a_failure_not_a_crash(self):
        self.assertFalse(watchdog.mail("s", "b", Path("/nonexistent/smtp.properties")))


if __name__ == "__main__":
    unittest.main()
