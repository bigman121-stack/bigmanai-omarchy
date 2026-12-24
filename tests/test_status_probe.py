#!/usr/bin/env python3
"""Unit and safety tests for status_probe.py and BarWidget.qml i18n keys."""

from __future__ import annotations

import http.server
import json
import pathlib
import re
import sys
import threading
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import status_probe  # noqa: E402


def make_fetch(routes: dict, calls: list | None = None):
    """Build a fake fetch(url, limit, timeout, headers) from URL -> (status, body|dict)."""

    def fake(url, limit, timeout, headers=None):
        if calls is not None:
            calls.append((url, limit, timeout, headers))
        if url not in routes:
            raise status_probe.ProbeError("unexpected URL")
        value = routes[url]
        status, body = value
        if isinstance(body, dict) or isinstance(body, list):
            body = json.dumps(body).encode("utf-8")
        return status, body

    return fake


def make_run(script: dict, calls: list | None = None):
    """Build a fake run(argv, timeout) matching command prefix tuples."""

    def fake(argv, timeout):
        if calls is not None:
            calls.append(list(argv))
        for prefix, result in script.items():
            if tuple(argv[: len(prefix)]) == prefix:
                if isinstance(result, Exception):
                    raise result
                return result
        return 1, ""

    return fake


class ServerChecksTest(unittest.TestCase):
    def test_online_served_by_remote_when_local_inactive(self):
        fetch = make_fetch({
            status_probe.PUBLIC_HEALTH_URL: (200, {"status": "ok"}),
        })
        # Make local URLs fail as connection-refused ProbeError
        def flaky(url, limit, timeout, headers=None):
            if url.startswith("http://127.0.0.1:"):
                raise status_probe.ProbeError("refused")
            return fetch(url, limit, timeout, headers)

        run = make_run({
            ("systemctl", "--user", "is-active", "bigmanai.service"): (3, "inactive\n"),
            ("systemctl", "--user", "is-active", "bigmanai-tunnel.service"): (3, "inactive\n"),
        })
        res = status_probe.check_server(fetch=flaky, run=run)
        self.assertEqual(res["state"], "online")
        self.assertTrue(res["publicOk"])
        self.assertEqual(res["servingFrom"], "remote")
        self.assertEqual(res["preview"], "stopped")
        self.assertEqual(res["localServer"], "stopped")

    def test_online_served_by_this_pc_with_uptime(self):
        fetch = make_fetch({
            status_probe.PUBLIC_HEALTH_URL: (200, {"status": "ok"}),
            status_probe.LOCAL_SERVER_URL: (200, {"status": "ok"}),
            status_probe.LOCAL_PREVIEW_URL: (200, {"status": "ok"}),
        })
        run = make_run({
            ("systemctl", "--user", "is-active", "bigmanai.service"): (0, "active\n"),
            ("systemctl", "--user", "is-active", "bigmanai-tunnel.service"): (0, "active\n"),
            ("systemctl", "--user", "show", "bigmanai.service"): (0, "1000000\n"),
        })
        with mock.patch.object(status_probe.time, "monotonic", return_value=11.5):
            res = status_probe.check_server(fetch=fetch, run=run)
        self.assertEqual(res["state"], "online")
        self.assertEqual(res["servingFrom"], "this-pc")
        self.assertEqual(res["preview"], "running")
        self.assertEqual(res["localServer"], "running")
        self.assertEqual(res["uptimeSeconds"], 10)

    def test_offline_when_public_and_local_fail(self):
        def always_fail(url, limit, timeout, headers=None):
            raise status_probe.ProbeError("network down")

        run = make_run({})
        res = status_probe.check_server(fetch=always_fail, run=run)
        self.assertEqual(res["state"], "offline")
        self.assertEqual(res["servingFrom"], "offline")
        self.assertFalse(res["publicOk"])

    def test_site_fallback_for_older_live_build(self):
        def fetch(url, limit, timeout, headers=None):
            if url == status_probe.PUBLIC_HEALTH_URL:
                return 404, b"not found"
            if url == status_probe.PUBLIC_SITE_URL:
                return 200, b"<html>ok</html>"
            raise status_probe.ProbeError("local stopped")

        res = status_probe.check_server(fetch=fetch, run=make_run({}))
        self.assertEqual(res["state"], "online")
        self.assertTrue(res["publicOk"])


class WeatherChecksTest(unittest.TestCase):
    def test_open_meteo_shape_parsed(self):
        fetch = make_fetch({
            status_probe.open_meteo_url(status_probe.DEFAULT_LAT, status_probe.DEFAULT_LON): (
                200,
                {"current": {"temperature_2m": 15.34, "weather_code": 51, "wind_speed_10m": 27.2}},
            )
        })
        res = status_probe.check_weather(fetch=fetch)
        self.assertEqual(res, {"state": "ok", "tempC": 15.3, "windKmh": 27.2, "code": 51})

    def test_weather_rejects_nan_and_out_of_range_temp(self):
        for bad_temp in (float("nan"), 999, -500, "20", True, None):
            fetch = make_fetch({
                status_probe.open_meteo_url(status_probe.DEFAULT_LAT, status_probe.DEFAULT_LON): (
                    200,
                    {"current": {"temperature_2m": bad_temp, "weather_code": 1, "wind_speed_10m": 5}},
                )
            })
            self.assertEqual(status_probe.check_weather(fetch=fetch)["state"], "error")

    def test_coordinates_cannot_inject_url_parameters(self):
        calls = []
        fetch = make_fetch({
            status_probe.open_meteo_url(status_probe.DEFAULT_LAT, status_probe.DEFAULT_LON): (
                200,
                {"current": {"temperature_2m": 20, "weather_code": 0, "wind_speed_10m": 5}},
            )
        }, calls)
        res = status_probe.check_weather(fetch=fetch, lat="0&evil=1", lon=None)  # type: ignore[arg-type]
        self.assertEqual(res["state"], "ok")
        self.assertEqual(calls[0][0], status_probe.open_meteo_url(status_probe.DEFAULT_LAT, status_probe.DEFAULT_LON))


class GitHubChecksTest(unittest.TestCase):
    def test_operational_active_repo(self):
        fetch = make_fetch({
            status_probe.GITHUB_STATUS_URL: (200, {"status": {"indicator": "none"}}),
            status_probe.GITHUB_API_ROOT + "bigman121-stack/bigmanai-omarchy": (
                200,
                {"archived": False, "disabled": False, "pushed_at": "2026-12-24T00:03:28Z", "open_issues_count": 2},
            ),
        })
        res = status_probe.check_github(fetch=fetch, run=make_run({}), repo="bigman121-stack/bigmanai-omarchy")
        self.assertEqual(res["state"], "operational")
        self.assertEqual(res["repoState"], "active")
        self.assertEqual(res["openIssues"], 2)
        self.assertRegex(res["repoPushedAt"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")

    def test_platform_major_outage_takes_priority(self):
        fetch = make_fetch({
            status_probe.GITHUB_STATUS_URL: (200, {"status": {"indicator": "major"}}),
            status_probe.GITHUB_API_ROOT + "a/b": (200, {"archived": False, "disabled": False}),
        })
        res = status_probe.check_github(fetch=fetch, run=make_run({}), repo="a/b")
        self.assertEqual(res["state"], "degraded")

    def test_archived_repo_reports_degraded(self):
        fetch = make_fetch({
            status_probe.GITHUB_STATUS_URL: (200, {"status": {"indicator": "none"}}),
            status_probe.GITHUB_API_ROOT + "a/b": (200, {"archived": True, "disabled": False}),
        })
        res = status_probe.check_github(fetch=fetch, run=make_run({}), repo="a/b")
        self.assertEqual(res["repoState"], "archived")
        self.assertEqual(res["state"], "degraded")

    def test_private_repo_falls_back_to_gh_cli(self):
        fetch = make_fetch({
            status_probe.GITHUB_STATUS_URL: (200, {"status": {"indicator": "none"}}),
            status_probe.GITHUB_API_ROOT + "owner/private-repo": (404, b"Not Found"),
        })
        run = make_run({
            ("gh", "api", "repos/owner/private-repo"): (
                0,
                json.dumps({"archived": False, "disabled": False, "pushed_at": "2026-12-24T00:00:00Z", "open_issues_count": 1}),
            )
        })
        with mock.patch.object(status_probe.shutil, "which", return_value="/usr/bin/gh"):
            res = status_probe.check_github(fetch=fetch, run=run, repo="owner/private-repo")
        self.assertEqual(res["repoState"], "active")
        self.assertEqual(res["repoHttpStatus"], 200)

    def test_invalid_repo_names_never_touch_network_or_shell(self):
        calls = []
        bad_names = [
            "owner/repo; touch /tmp/pwn",
            "owner/repo && id",
            "../../etc/passwd",
            "owner/repo?x=1",
            "owner//repo",
            "no-slash",
            "owner/..",
            "..",
            "owner/$(id)",
        ]
        for bad in bad_names:
            res = status_probe.check_github(
                fetch=make_fetch({
                    status_probe.GITHUB_STATUS_URL: (200, {"status": {"indicator": "none"}}),
                }, calls),
                run=make_run({}, calls),
                repo=bad,
            )
            self.assertEqual(res["repoState"], "unavailable")
        # Only the platform status URL may be fetched; never the invalid repo URL, never a subprocess.
        for call in calls:
            self.assertIsInstance(call, tuple, f"subprocess invoked for invalid repo: {call}")
            self.assertEqual(call[0], status_probe.GITHUB_STATUS_URL)


class LogsChecksTest(unittest.TestCase):
    def test_parse_journal_counts_5xx_and_tracebacks_only(self):
        lines = [
            '2026-12-24T11:00:01+11:00 host python3[1]: [phoneai] 127.0.0.1 "GET / HTTP/1.1" 200 -',
            '2026-12-24T11:00:02+11:00 host python3[1]: [phoneai] 127.0.0.1 "POST /api/login HTTP/1.1" 401 -',
            '2026-12-24T11:00:03+11:00 host python3[1]: [phoneai] 127.0.0.1 "GET /api/x HTTP/1.1" 502 -',
            '2026-12-24T11:00:04+11:00 host python3[1]: Traceback (most recent call last):',
            '2026-12-24T11:00:05+11:00 host python3[1]: ValueError: <img src="https://tracker.invalid/pixel">',
            '2026-12-24T11:01:09+11:00 host python3[1]: [phoneai] 127.0.0.1 "GET / HTTP/1.1" 503 -',
        ]
        errors, last_ts = status_probe.parse_journal_lines(lines)
        self.assertEqual(errors, 3)
        self.assertEqual(last_ts, "2026-12-24 11:01")

    def test_markup_in_log_messages_never_reaches_output(self):
        logs_stdout = (
            '2026-12-24T11:00:01+11:00 host python3[1]: <script>alert(1)</script> "GET / HTTP/1.1" 500 -\n'
            '2026-12-24T11:00:09+11:00 host python3[1]: <img src="https://evil.invalid"> last line\n'
        )
        run = make_run({
            ("systemctl", "--user", "is-active", "bigmanai.service"): (0, "active\n"),
            ("journalctl", "--user", "-u", "bigmanai.service", "--since=-15min", "--no-pager", "-q", "-o"): (0, logs_stdout),
            ("journalctl", "--user", "-u", "bigmanai.service", "--since=-15min", "--no-pager", "-q", "-p"): (0, ""),
        })
        res = status_probe.check_logs(run=run)
        serialized = json.dumps(res)
        self.assertNotIn("<script", serialized)
        self.assertNotIn("<img", serialized)
        self.assertEqual(res["errors"], 1)
        self.assertEqual(res["state"], "errors")
        self.assertEqual(res["lastEntry"], "2026-12-24 11:00")

    def test_logs_states_ok_warning_stopped_unavailable(self):
        base_ts = '2026-12-24T11:05:00+11:00 host python3[1]: "GET / HTTP/1.1" 200 -\n'

        def run_for(svc_rc, svc_out, log_rc, log_out, warn_out=""):
            return make_run({
                ("systemctl", "--user", "is-active", "bigmanai.service"): (svc_rc, svc_out),
                ("journalctl", "--user", "-u", "bigmanai.service", "--since=-15min", "--no-pager", "-q", "-o"): (log_rc, log_out),
                ("journalctl", "--user", "-u", "bigmanai.service", "--since=-15min", "--no-pager", "-q", "-p"): (0, warn_out),
            })

        self.assertEqual(status_probe.check_logs(run=run_for(0, "active\n", 0, base_ts))["state"], "ok")
        self.assertEqual(status_probe.check_logs(run=run_for(0, "active\n", 0, base_ts, "warn line\n"))["state"], "warning")
        self.assertEqual(status_probe.check_logs(run=run_for(3, "inactive\n", 0, base_ts))["state"], "stopped")
        self.assertEqual(status_probe.check_logs(run=run_for(0, "active\n", 1, ""))["state"], "unavailable")


class NetworkSafetyTest(unittest.TestCase):
    """Loopback-only integration tests for default_fetch bounds."""

    @classmethod
    def setUpClass(cls):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:1/never")
                    self.end_headers()
                    return
                body = b'{"status": "ok"}' if self.path == "/ok" else b"x" * 5000
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_redirects_are_refused(self):
        with self.assertRaises(status_probe.ProbeError):
            status_probe.default_fetch(f"http://127.0.0.1:{self.port}/redirect", 4096, 2.0)

    def test_oversized_responses_are_rejected(self):
        with self.assertRaises(status_probe.ProbeError):
            status_probe.default_fetch(f"http://127.0.0.1:{self.port}/big", 1024, 2.0)

    def test_bounded_ok_response_succeeds(self):
        status, body = status_probe.default_fetch(f"http://127.0.0.1:{self.port}/ok", 4096, 2.0)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "ok")


class ManifestAndI18nTest(unittest.TestCase):
    def test_manifest_and_i18n_keys_complete(self):
        manifest = json.loads((ROOT / "manifest.json").read_text())
        self.assertEqual(manifest["entryPoints"]["barWidget"], "BarWidget.qml")
        self.assertIn("bar-widget", manifest["kinds"])
        self.assertEqual(manifest["barWidget"]["defaults"]["githubRepo"], "bigman121-stack/bigmanai")

        en = json.loads((ROOT / "i18n" / "en.json").read_text())
        qml = (ROOT / "BarWidget.qml").read_text()
        for match in re.findall(r'strings\.t\("([^"]+)"\)', qml):
            if not match.endswith("."):
                self.assertIn(match, en, f"Missing i18n key: {match}")

        dynamic_expected = {
            "status.": ["online", "degraded", "offline"],
            "servingShort.": ["this-pc", "remote", "offline"],
            "weather.label.": ["clear", "partly", "cloudy", "fog", "drizzle", "rain", "snow", "storm", "unknown"],
            "github.platform.": ["none", "minor", "major", "critical", "unknown"],
            "github.repo.": ["active", "archived", "disabled", "not-found", "unavailable"],
        }
        for prefix, values in dynamic_expected.items():
            for value in values:
                self.assertIn(prefix + value, en, f"Missing dynamic i18n key: {prefix}{value}")

    def test_no_symlinks_in_plugin_tree(self):
        for path in ROOT.rglob("*"):
            if ".git" in path.parts:
                continue
            self.assertFalse(path.is_symlink(), f"Symlink not allowed in plugin folder: {path}")


if __name__ == "__main__":
    unittest.main()
