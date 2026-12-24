# BigManAI Omarchy Plugin (`bigmanai.monitor`)

A consolidated **BigManAI Status Dashboard** for the [Omarchy](https://omarchy.org/) bar, plus the runnable TypeScript dashboard module (`BigManaiPlugin.ts`).

Click the dashboard icon in the right section of the bar to open a themed popup showing:

- **Server Health** — live `https://bigmanai.com/api/public-health` status (with home-page fallback for older builds), HTTP status code, which host is serving the site (**This PC** vs **Fallback / remote**), local `bigmanai.service` and `bigmanai-tunnel.service` systemd states, local service uptime, and whether the local preview server on `:8898` is running.
- **Weather** — current temperature, condition, and wind speed for Melbourne (default) from [Open-Meteo](https://open-meteo.com/) — **no API key required**.
- **GitHub** — GitHub's platform status (`githubstatus.com`) alongside a repository's state (`active`, `archived`, `disabled`, last push time). Defaults to `bigman121-stack/bigmanai`.
- **Logs Summary** — last 15 minutes of `journalctl --user -u bigmanai.service`: HTTP 5xx response count, Python tracebacks, journal warnings, and the last log timestamp.

### Controls

| Input | Action |
|---|---|
| **Left click** | Open the dashboard popup (refreshes on open) |
| **Right click** | Open the control hub directly — the local preview hub (`http://localhost:8898/hub.html`) when the preview is running, otherwise the live hub (`https://bigmanai.com/hub.html`) |
| **Middle click** | Refresh now |
| **Popup buttons** | Refresh, open live control hub, open preview/local hub (when running), open the repo on GitHub, open live logs in a terminal |

---

## Installation on Omarchy

Omarchy shell plugins run inside Quickshell (`omarchy-shell`) and are written in **QML + `manifest.json`**, not TypeScript/HTML. This repository is laid out as a native Omarchy plugin at its root so Omarchy's plugin manager installs and updates it directly.

### Option 1 — Install from GitHub (recommended)

```bash
omarchy plugin add https://github.com/bigman121-stack/bigmanai-omarchy.git --enable --yes
# Place it on the right section of the bar (if not already placed):
omarchy bar put bigmanai.monitor --section right
```

To update later:

```bash
omarchy plugin update bigmanai.monitor
```

### Option 2 — Install manually from a local clone

```bash
git clone https://github.com/bigman121-stack/bigmanai-omarchy.git
mkdir -p ~/.config/omarchy/plugins/bigmanai.monitor
cp -r bigmanai-omarchy/. ~/.config/omarchy/plugins/bigmanai.monitor/
rm -rf ~/.config/omarchy/plugins/bigmanai.monitor/.git
omarchy plugin validate ~/.config/omarchy/plugins/bigmanai.monitor
omarchy bar put bigmanai.monitor --section right
```

Omarchy hot-reloads plugin files saved under `~/.config/omarchy/plugins/<id>/`.

---

## Settings

Widget settings live in `~/.config/omarchy/shell.json` under `bar.layout.right` (or your configured section):

| Key | Default | Description |
|---|---|---|
| `monitoringEnabled` | `true` | Periodic background checks. Turn off to stop all periodic network/subprocess activity; manual refresh in the popup still works. |
| `refreshIntervalSec` | `60` | Refresh interval in seconds (30–300). Timer runs only while the widget is visible. |
| `githubRepo` | `bigman121-stack/bigmanai` | Repository in `owner/repo` form to check next to GitHub platform status. |
| `weatherLatitude` | `-37.8136` | Weather latitude (set with `omarchy bar set bigmanai.monitor weatherLatitude <lat>`). |
| `weatherLongitude` | `144.9631` | Weather longitude (set with `omarchy bar set bigmanai.monitor weatherLongitude <lon>`). |

Private repositories return HTTP 404 to anonymous GitHub API calls. When that happens and `gh` (GitHub CLI) is installed, the probe calls `gh api repos/<owner>/<repo>` with a fixed argument list so it uses your existing local GitHub sign-in — **no token is ever read, stored, or logged by this plugin**. Public repositories work over the anonymous HTTPS API alone.

---

## `BigManaiPlugin.ts` (standalone TypeScript module)

The original `BigManaiPlugin.ts` template in this repo was a draft: it had escaped backticks (`\``), placeholder URLs/keys, a nonexistent GitHub `state` field, and returned a broken JSON string instead of a valid object.

It has been rewritten as a working TypeScript module that runs directly on **Node.js 22.6+ / 26** (native TypeScript type stripping, no build step or packages):

```bash
node BigManaiPlugin.ts
```

It runs the same four checks in parallel (`fetchServerStatus`, `fetchWeather`, `checkGithubStatus`, `fetchLogSummary`) and exports `buildDashboardData()` plus a default `buildPanel()` that returns a proper `{ type: "panel", title, content }` object with HTML-escaped values.

Optional environment overrides:

| Variable | Default |
|---|---|
| `BIGMANAI_STATUS_URL` | `https://bigmanai.com/api/public-health` |
| `BIGMANAI_STATUS_API_KEY` | *(empty — only sent as `Authorization: Bearer` when set)* |
| `WEATHER_SERVICE_URL` | Open-Meteo Melbourne forecast URL (OpenWeatherMap-style payloads also supported) |
| `WEATHER_API_KEY` | *(empty — only sent as `API-Key` when set)* |
| `GITHUB_REPO_ENDPOINT` | `https://api.github.com/repos/bigman121-stack/bigmanai-omarchy` |
| `LOG_SUMMARY_ENDPOINT` | *(empty — uses local `journalctl` on `LOG_JOURNAL_UNIT` when unset)* |
| `LOG_JOURNAL_UNIT` | `bigmanai.service` |

> Note: `BigManaiPlugin.ts` is **not** loaded by Omarchy's shell. Use it for Node scripts or other TypeScript runtimes; the Omarchy bar plugin is `manifest.json` + `BarWidget.qml` + `status_probe.py`.

---

## Privacy and security

- **No API keys or credentials required** for any default check. The widget never asks for your BigmanAI PIN and never reads `config.json`, cookies, or browser data.
- **Fixed HTTPS hosts, no redirects, hard timeouts and byte limits** in `status_probe.py`. Redirects off the configured URL are refused.
- **Local loopback probes only** for `127.0.0.1:8898` (preview) and `127.0.0.1:8899` (local server).
- **Plain-text rendering everywhere.** Every dynamic `Text` in `BarWidget.qml` sets `textFormat: Text.PlainText` (including `Button` labels and the bar tooltip), so markup-shaped network input cannot load images or render rich text.
- **Raw remote text and log messages are never displayed.** The probe emits only whitelisted enum strings, bounded numbers, and timestamps it formats itself from journal metadata. All `Text` sinks also guard against markup.
- **No shell command strings.** Subprocesses (`systemctl`, `journalctl`, `gh`) run with fixed argument arrays and timeouts; `githubRepo` is strictly validated as `owner/repo` before use.

---

## Tests

```bash
# Python probe, network-safety, markup-injection, and i18n/manifest tests
python3 -m unittest discover -s tests -p "test_*.py" -v

# Node/TypeScript dashboard tests (Node 22.6+ / 26)
node --test tests/*.test.mjs

# Omarchy manifest validation and bar widget render check
omarchy plugin validate .
omarchy agent look plugin .
```

## Repository layout

| File | Purpose |
|---|---|
| `manifest.json` | Omarchy plugin manifest (`id: "bigmanai.monitor"`, kind `bar-widget`, settings schema) |
| `BarWidget.qml` | Bar icon/button and themed `PopupCard` dashboard |
| `status_probe.py` | Bounded Python status collector (stdlib only, runs the 4 checks in parallel) |
| `i18n/en.json` | English string catalog (falls back cleanly; other languages can be added alongside it) |
| `BigManaiPlugin.ts` | Standalone, runnable TypeScript version of the dashboard logic |
| `tests/` | Python and Node test suites |
