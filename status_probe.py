#!/usr/bin/env python3
"""Bounded status probe for the BigManAI Omarchy bar widget (bigmanai.monitor).

Runs four checks in parallel and prints one single-line JSON object:
  - server:  bigmanai.com public health, local systemd service/tunnel state,
             local preview and local server reachability, service uptime.
  - weather: Open-Meteo current temperature, wind, and WMO weather code
             (no API key required).
  - github:  GitHub platform status plus a repository's state (private repos
             fall back to the user's local `gh api` sign-in).
  - logs:    systemd journal summary for bigmanai.service over the last
             15 minutes (HTTP 5xx count, tracebacks, journal warnings, last
             entry timestamp).

Only fixed enums, bounded numbers, and self-formatted timestamps are printed.
Raw remote text, log messages, credentials, and PINs are never emitted.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime

PUBLIC_BASE_URL = "https://bigmanai.com"
PUBLIC_HEALTH_URL = PUBLIC_BASE_URL + "/api/public-health"
PUBLIC_SITE_URL = PUBLIC_BASE_URL + "/"
LOCAL_SERVER_URL = "http://127.0.0.1:8899/api/public-health"
LOCAL_PREVIEW_URL = "http://127.0.0.1:8898/api/public-health"
GITHUB_STATUS_URL = "https://www.githubstatus.com/api/v2/status.json"
GITHUB_API_ROOT = "https://api.github.com/repos/"

DEFAULT_LAT = -37.8136  # Melbourne, Australia
DEFAULT_LON = 144.9631
DEFAULT_REPO = "bigman121-stack/bigmanai"
LOG_WINDOW_MINUTES = 15

TIMEOUT_SECONDS = 5.0
LOCAL_TIMEOUT_SECONDS = 1.5
GITHUB_TIMEOUT_SECONDS = 6.0
CMD_TIMEOUT_SECONDS = 4.0
OVERALL_BUDGET_SECONDS = 11.0

MAX_HEALTH_BYTES = 16_384
MAX_SITE_BYTES = 65_536
MAX_WEATHER_BYTES = 65_536
MAX_STATUS_BYTES = 16_384
MAX_REPO_BYTES = 262_144

MAX_UPTIME_SECONDS = 10 * 365 * 24 * 3600

USER_AGENT = "Omarchy-BigManAI-Monitor/1.0"

SERVICE_STATE_WHITELIST = {"active", "inactive", "failed", "activating", "deactivating"}
GITHUB_INDICATOR_WHITELIST = {"none", "minor", "major", "critical"}
REPO_STATE_WHITELIST = {"active", "archived", "disabled", "not-found", "unavailable"}

LOG_WINDOW_ARG = f"-{LOG_WINDOW_MINUTES}min"
HTTP_STATUS_RE = re.compile(r'"\s+(\d{3})\s+-\s*$')
LOG_TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}):\d{2}")
ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")


class ProbeError(Exception):
    """A response or command result cannot be trusted."""


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """Never follow redirects away from the explicitly configured URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(NoRedirects)


def default_fetch(
    url: str,
    limit: int,
    timeout: float = TIMEOUT_SECONDS,
    headers: dict[str, str] | None = None,
) -> tuple[int, bytes]:
    """Fetch one fixed URL without redirects and with a hard byte cap.

    Returns (http_status, body) for non-redirect HTTP responses, including
    4xx/5xx (with an empty body for error statuses). Raises ProbeError on
    network failure, redirect, or oversized payload.
    """
    all_headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if headers:
        all_headers.update(headers)
    req = urllib.request.Request(url, headers=all_headers)
    try:
        with _OPENER.open(req, timeout=timeout) as response:
            status = int(response.status)
            if 300 <= status < 400:
                raise ProbeError("Redirect refused")
            if status < 200 or status >= 300:
                return status, b""
            length = response.headers.get("Content-Length", "")
            if length.isdigit() and int(length) > limit:
                raise ProbeError("Response too large")
            body = response.read(limit + 1)
            if len(body) > limit:
                raise ProbeError("Response too large")
            return status, body
    except urllib.error.HTTPError as exc:
        code = int(exc.code)
        exc.close()
        if 300 <= code < 400:
            raise ProbeError("Redirect refused") from exc
        return code, b""
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise ProbeError("Request failed") from exc


def default_run(argv: list[str], timeout: float = CMD_TIMEOUT_SECONDS) -> tuple[int, str]:
    """Run a fixed argv list (never a shell string) with a timeout and size cap."""
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    try:
        proc = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProbeError("Command failed") from exc
    raw = proc.stdout[:1_000_000]
    return int(proc.returncode), raw.decode("utf-8", errors="replace")


def fetch_json_dict(
    fetch,
    url: str,
    limit: int,
    timeout: float = TIMEOUT_SECONDS,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict | None]:
    status, body = fetch(url, limit, timeout, headers)
    if status != 200:
        return status, None
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ProbeError("Invalid JSON") from exc
    if not isinstance(payload, dict):
        raise ProbeError("Expected JSON object")
    return status, payload


def clamp_float(value, low: float, high: float, fallback: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    number = float(value)
    if not math.isfinite(number) or number < low or number > high:
        return fallback
    return number


def clamp_int(value, low: int, high: int, fallback: int) -> int:
    number = clamp_float(value, low, high, float("nan"))
    if math.isnan(number):
        return fallback
    return int(round(number))


def valid_repo_name(repo: str) -> bool:
    if not isinstance(repo, str) or len(repo) > 201:
        return False
    parts = repo.split("/")
    if len(parts) != 2:
        return False
    for part in parts:
        if not part or part in (".", "..") or ".." in part:
            return False
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", part):
            return False
    return True


def service_state(unit: str, run) -> str:
    try:
        _, out = run(["systemctl", "--user", "is-active", unit], CMD_TIMEOUT_SECONDS)
    except ProbeError:
        return "unknown"
    text = out.strip().splitlines()[0].strip() if out.strip() else ""
    return text if text in SERVICE_STATE_WHITELIST else ("inactive" if text == "inactive" else "unknown")


def service_uptime_seconds(unit: str, run, monotonic=None) -> int:
    if monotonic is None:
        monotonic = time.monotonic
    try:
        rc, out = run(
            ["systemctl", "--user", "show", unit, "--property=ActiveEnterTimestampMonotonic", "--value"],
            CMD_TIMEOUT_SECONDS,
        )
        if rc != 0:
            return -1
        us = int(out.strip())
        if us <= 0:
            return -1
        seconds = int(monotonic() - us / 1_000_000.0)
        return max(0, min(MAX_UPTIME_SECONDS, seconds))
    except (ProbeError, ValueError):
        return -1


def health_endpoint_state(fetch, url: str, timeout: float) -> str:
    """Return 'ok', 'degraded', or 'down' for a BigManAI health endpoint."""
    try:
        status, payload = fetch_json_dict(fetch, url, MAX_HEALTH_BYTES, timeout)
        if status != 200 or not isinstance(payload, dict):
            return "down"
        value = payload.get("status")
        if value == "ok":
            return "ok"
        if value == "degraded":
            return "degraded"
        return "down"
    except ProbeError:
        return "down"


def check_server(fetch=None, run=None) -> dict:
    fetch = fetch or default_fetch
    run = run or default_run

    local_service = service_state("bigmanai.service", run)
    tunnel_service = service_state("bigmanai-tunnel.service", run)
    uptime_seconds = service_uptime_seconds("bigmanai.service", run) if local_service == "active" else -1

    local_server = "running" if health_endpoint_state(fetch, LOCAL_SERVER_URL, LOCAL_TIMEOUT_SECONDS) in ("ok", "degraded") else "stopped"
    preview_state = "running" if health_endpoint_state(fetch, LOCAL_PREVIEW_URL, LOCAL_TIMEOUT_SECONDS) == "ok" else "stopped"

    try:
        status, payload = fetch_json_dict(fetch, PUBLIC_HEALTH_URL, MAX_HEALTH_BYTES, TIMEOUT_SECONDS)
        public_ok = status == 200 and payload is not None and payload.get("status") == "ok"
        public_degraded = status == 200 and payload is not None and payload.get("status") == "degraded"
        http_status = status if 100 <= status <= 599 else 0
    except ProbeError:
        public_ok = False
        public_degraded = False
        http_status = 0

    if not public_ok and not public_degraded:
        # Older live builds may not expose /api/public-health; a reachable
        # home page still proves the public site responds.
        try:
            site_status, _ = fetch(PUBLIC_SITE_URL, MAX_SITE_BYTES, TIMEOUT_SECONDS, {"Accept": "text/html"})
            if 200 <= site_status < 300:
                public_ok = True
                http_status = site_status
        except ProbeError:
            pass

    local_failing = local_service == "failed" or tunnel_service == "failed"
    if public_ok and not public_degraded and not local_failing:
        state = "online"
    elif public_ok or public_degraded or local_server == "running":
        state = "degraded"
    else:
        state = "offline"

    if local_service == "active" or local_server == "running":
        serving_from = "this-pc"
    elif public_ok or public_degraded:
        serving_from = "remote"
    else:
        serving_from = "offline"

    return {
        "state": state,
        "httpStatus": http_status,
        "publicOk": public_ok,
        "localService": local_service,
        "tunnelService": tunnel_service,
        "localServer": local_server,
        "preview": preview_state,
        "servingFrom": serving_from,
        "uptimeSeconds": uptime_seconds,
    }


def open_meteo_url(lat: float, lon: float) -> str:
    safe_lat = clamp_float(lat, -90.0, 90.0, DEFAULT_LAT)
    safe_lon = clamp_float(lon, -180.0, 180.0, DEFAULT_LON)
    return (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={safe_lat:.4f}&longitude={safe_lon:.4f}"
        "&current=temperature_2m,weather_code,wind_speed_10m&timezone=auto"
    )


def check_weather(fetch=None, lat: float = DEFAULT_LAT, lon: float = DEFAULT_LON) -> dict:
    fetch = fetch or default_fetch
    fallback = {"state": "error", "tempC": 0.0, "windKmh": 0.0, "code": -1}
    try:
        status, payload = fetch_json_dict(fetch, open_meteo_url(lat, lon), MAX_WEATHER_BYTES, TIMEOUT_SECONDS)
        if status != 200 or not isinstance(payload, dict):
            return fallback
        current = payload.get("current")
        if not isinstance(current, dict):
            return fallback
        temp_raw = current.get("temperature_2m")
        wind_raw = current.get("wind_speed_10m")
        code_raw = current.get("weather_code")
        if isinstance(temp_raw, bool) or not isinstance(temp_raw, (int, float)):
            return fallback
        temp = float(temp_raw)
        if not math.isfinite(temp) or temp < -100 or temp > 70:
            return fallback
        wind = clamp_float(wind_raw, 0.0, 600.0, 0.0)
        code = clamp_int(code_raw, 0, 99, -1) if code_raw is not None else -1
        if code == -1 and code_raw != 0:
            code = 0 if code_raw == 0 else -1
        return {"state": "ok", "tempC": round(temp, 1), "windKmh": round(wind, 1), "code": code}
    except ProbeError:
        return fallback


def format_iso_local(value) -> str:
    if not isinstance(value, str) or len(value) > 32 or not ISO_UTC_RE.match(value):
        return ""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return ""


def repo_payload_to_result(payload: dict, http_status: int) -> dict:
    archived = payload.get("archived") is True
    disabled = payload.get("disabled") is True
    if disabled:
        repo_state = "disabled"
    elif archived:
        repo_state = "archived"
    else:
        repo_state = "active"
    pushed_at = format_iso_local(payload.get("pushed_at"))
    return {
        "repoState": repo_state if repo_state in REPO_STATE_WHITELIST else "unavailable",
        "repoHttpStatus": http_status if 100 <= http_status <= 599 else 200,
        "repoPushedAt": pushed_at,
        "openIssues": clamp_int(payload.get("open_issues_count"), 0, 1_000_000, 0),
    }


def check_repo(repo: str, fetch, run) -> dict:
    missing = {
        "repoState": "unavailable",
        "repoHttpStatus": 0,
        "repoPushedAt": "",
        "openIssues": 0,
    }
    if not valid_repo_name(repo):
        missing["repoState"] = "unavailable"
        return missing

    api_url = GITHUB_API_ROOT + repo
    gh_headers = {"Accept": "application/vnd.github+json"}
    status = 0
    try:
        status, payload = fetch_json_dict(fetch, api_url, MAX_REPO_BYTES, TIMEOUT_SECONDS, gh_headers)
        if status == 200 and payload is not None:
            return repo_payload_to_result(payload, status)
    except ProbeError:
        pass

    # Private repositories return 404 without authentication. Use the local
    # GitHub CLI sign-in if present (fixed argv, never a shell string).
    if shutil.which("gh"):
        try:
            rc, out = run(["gh", "api", f"repos/{repo}"], GITHUB_TIMEOUT_SECONDS)
            if rc == 0:
                parsed = json.loads(out[:MAX_REPO_BYTES])
                if isinstance(parsed, dict):
                    return repo_payload_to_result(parsed, 200)
        except (ProbeError, ValueError):
            pass

    if status == 404:
        missing["repoHttpStatus"] = 404
        missing["repoState"] = "not-found"
    return missing


def check_github(fetch=None, run=None, repo: str = DEFAULT_REPO) -> dict:
    fetch = fetch or default_fetch
    run = run or default_run

    indicator = ""
    try:
        status, payload = fetch_json_dict(fetch, GITHUB_STATUS_URL, MAX_STATUS_BYTES, TIMEOUT_SECONDS)
        if status == 200 and payload is not None:
            status_obj = payload.get("status")
            if isinstance(status_obj, dict):
                raw_ind = status_obj.get("indicator")
                if isinstance(raw_ind, str) and raw_ind in GITHUB_INDICATOR_WHITELIST:
                    indicator = raw_ind
    except ProbeError:
        indicator = ""

    repo_info = check_repo(repo, fetch, run)

    if indicator == "critical":
        state = "outage"
    elif indicator in ("minor", "major"):
        state = "degraded"
    elif repo_info["repoState"] in ("archived", "disabled"):
        state = "degraded"
    elif indicator == "none" and repo_info["repoState"] == "active":
        state = "operational"
    elif repo_info["repoState"] == "active" and indicator == "":
        state = "operational"
    else:
        state = "error"

    return {
        "state": state,
        "indicator": indicator or "unknown",
        **repo_info,
    }


def parse_journal_lines(lines: list[str]) -> tuple[int, str]:
    """Count HTTP 5xx responses and tracebacks; extract last timestamp."""
    errors = 0
    last_ts = ""
    for raw in lines[-500:]:
        line = raw[:2000]
        match = HTTP_STATUS_RE.search(line)
        if match and 500 <= int(match.group(1)) <= 599:
            errors += 1
        if "Traceback (most recent call last)" in line:
            errors += 1
        ts_match = LOG_TS_RE.match(line)
        if ts_match:
            last_ts = f"{ts_match.group(1)} {ts_match.group(2)}"
    return min(errors, 100_000), last_ts


def check_logs(run=None) -> dict:
    run = run or default_run
    local_service = service_state("bigmanai.service", run)
    service_active = local_service == "active"
    try:
        rc, out = run(
            [
                "journalctl",
                "--user",
                "-u",
                "bigmanai.service",
                f"--since={LOG_WINDOW_ARG}",
                "--no-pager",
                "-q",
                "-o",
                "short-iso",
                "-n",
                "500",
            ],
            CMD_TIMEOUT_SECONDS,
        )
        if rc != 0:
            return {
                "state": "unavailable",
                "errors": 0,
                "warnings": 0,
                "lastEntry": "",
                "windowMinutes": LOG_WINDOW_MINUTES,
                "serviceActive": service_active,
            }
        lines = out.splitlines()
        errors, last_entry = parse_journal_lines(lines)
    except ProbeError:
        return {
            "state": "unavailable",
            "errors": 0,
            "warnings": 0,
            "lastEntry": "",
            "windowMinutes": LOG_WINDOW_MINUTES,
            "serviceActive": service_active,
        }

    warnings = 0
    try:
        w_rc, w_out = run(
            [
                "journalctl",
                "--user",
                "-u",
                "bigmanai.service",
                f"--since={LOG_WINDOW_ARG}",
                "--no-pager",
                "-q",
                "-p",
                "warning",
                "-n",
                "200",
            ],
            CMD_TIMEOUT_SECONDS,
        )
        if w_rc == 0:
            warnings = sum(1 for line in w_out.splitlines() if line.strip())
    except ProbeError:
        warnings = 0

    if errors > 0:
        state = "errors"
    elif warnings > 0:
        state = "warning"
    elif not service_active:
        state = "stopped"
    else:
        state = "ok"

    return {
        "state": state,
        "errors": min(errors, 100_000),
        "warnings": min(warnings, 100_000),
        "lastEntry": last_entry,
        "windowMinutes": LOG_WINDOW_MINUTES,
        "serviceActive": service_active,
    }


def run_all(repo: str = DEFAULT_REPO, lat: float = DEFAULT_LAT, lon: float = DEFAULT_LON) -> dict:
    defaults = {
        "server": {
            "state": "offline",
            "httpStatus": 0,
            "publicOk": False,
            "localService": "unknown",
            "tunnelService": "unknown",
            "localServer": "stopped",
            "preview": "stopped",
            "servingFrom": "offline",
            "uptimeSeconds": -1,
        },
        "weather": {"state": "error", "tempC": 0.0, "windKmh": 0.0, "code": -1},
        "github": {
            "state": "error",
            "indicator": "unknown",
            "repoState": "unavailable",
            "repoHttpStatus": 0,
            "repoPushedAt": "",
            "openIssues": 0,
        },
        "logs": {
            "state": "unavailable",
            "errors": 0,
            "warnings": 0,
            "lastEntry": "",
            "windowMinutes": LOG_WINDOW_MINUTES,
            "serviceActive": False,
        },
    }
    tasks = {
        "server": lambda: check_server(),
        "weather": lambda: check_weather(lat=lat, lon=lon),
        "github": lambda: check_github(repo=repo),
        "logs": lambda: check_logs(),
    }
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {key: pool.submit(fn) for key, fn in tasks.items()}
        for key, future in futures.items():
            try:
                value = future.result(timeout=OVERALL_BUDGET_SECONDS)
                if isinstance(value, dict):
                    defaults[key] = value
            except Exception:
                # Keep the bounded fallback for any unexpected error.
                pass
    return defaults


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=DEFAULT_REPO, help="GitHub repository in owner/repo form")
    parser.add_argument("--lat", type=float, default=DEFAULT_LAT, help="Weather latitude")
    parser.add_argument("--lon", type=float, default=DEFAULT_LON, help="Weather longitude")
    args = parser.parse_args()
    print(json.dumps(run_all(repo=args.repo, lat=args.lat, lon=args.lon), separators=(",", ":")))


if __name__ == "__main__":
    main()
