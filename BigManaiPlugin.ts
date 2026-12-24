/**
 * BigManai Monitor — standalone TypeScript status dashboard module.
 *
 * This module runs directly on Node.js 22.6+ (including Node 26 with native
 * TypeScript type stripping) with NO API keys or npm install required:
 *
 *   node BigManaiPlugin.ts
 *
 * It performs the same four checks as the native Omarchy QML shell plugin
 * (manifest.json + BarWidget.qml + status_probe.py):
 *   1. BigManAI server health / public status
 *   2. Weather (Open-Meteo by default, or OpenWeatherMap via env)
 *   3. GitHub platform status and repository state
 *   4. Logs summary (LOG_ENDPOINT if configured, else local journalctl)
 *
 * Omarchy shell plugins themselves are QML (Quickshell) components, not
 * TypeScript/HTML modules, so the Omarchy-native widget lives beside this
 * file. This file remains a runnable TypeScript implementation of the
 * dashboard logic for Node, scripts, or other TS-capable hosts.
 *
 * Optional environment overrides:
 *   BIGMANAI_STATUS_URL       (default: https://bigmanai.com/api/public-health)
 *   BIGMANAI_STATUS_API_KEY   (sent as Bearer token only when non-empty)
 *   WEATHER_SERVICE_URL       (default: Open-Meteo Melbourne forecast API)
 *   WEATHER_API_KEY           (sent as API-Key only when non-empty)
 *   GITHUB_REPO_ENDPOINT      (default: https://api.github.com/repos/bigman121-stack/bigmanai-omarchy)
 *   LOG_SUMMARY_ENDPOINT      (optional HTTPS URL returning { errors, lastEntry })
 *   LOG_JOURNAL_UNIT          (default: bigmanai.service, used when LOG_SUMMARY_ENDPOINT is unset)
 */

import { execFile } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const CONFIG = {
    STATUS_ENDPOINT: process.env.BIGMANAI_STATUS_URL || "https://bigmanai.com/api/public-health",
    STATUS_API_KEY: process.env.BIGMANAI_STATUS_API_KEY || "",

    WEATHER_ENDPOINT:
        process.env.WEATHER_SERVICE_URL ||
        "https://api.open-meteo.com/v1/forecast?latitude=-37.8136&longitude=144.9631&current=temperature_2m,weather_code,wind_speed_10m&timezone=auto",
    WEATHER_API_KEY: process.env.WEATHER_API_KEY || "",

    GITHUB_CHECKER_ENDPOINT:
        process.env.GITHUB_REPO_ENDPOINT || "https://api.github.com/repos/bigman121-stack/bigmanai-omarchy",
    GITHUB_STATUS_ENDPOINT: "https://www.githubstatus.com/api/v2/status.json",

    LOG_ENDPOINT: process.env.LOG_SUMMARY_ENDPOINT || "",
    LOG_JOURNAL_UNIT: process.env.LOG_JOURNAL_UNIT || "bigmanai.service",

    TIMEOUT_MS: 5000,
};

export interface CheckResult {
    status: string;
    message: string;
}

export interface PanelPayload {
    type: "panel";
    title: string;
    content: string;
}

function hasCustomKey(value: string, placeholder: string): boolean {
    return value.trim().length > 0 && value !== placeholder;
}

async function fetchJson(
    url: string,
    headers: Record<string, string> = {},
): Promise<{ ok: boolean; status: number; data: any }> {
    try {
        const parsed = new URL(url);
        if (parsed.protocol !== "https:") {
            return { ok: false, status: 0, data: null };
        }
    } catch {
        return { ok: false, status: 0, data: null };
    }

    const response = await fetch(url, {
        method: "GET",
        headers: { Accept: "application/json", ...headers },
        signal: AbortSignal.timeout(CONFIG.TIMEOUT_MS),
        redirect: "error",
    });
    if (!response.ok) {
        return { ok: false, status: response.status, data: null };
    }
    const data = await response.json();
    return { ok: true, status: response.status, data };
}

/**
 * Fetches BigManAI server health. Supports both the public health contract
 * ({ "status": "ok" | "degraded" }) and richer { health: { status }, metrics: { uptime } } payloads.
 */
export async function fetchServerStatus(): Promise<CheckResult> {
    try {
        const headers: Record<string, string> = { "Content-Type": "application/json" };
        if (hasCustomKey(CONFIG.STATUS_API_KEY, "YOUR_BIGMANAI_KEY")) {
            headers["Authorization"] = `Bearer ${CONFIG.STATUS_API_KEY}`;
        }
        const { ok, status, data } = await fetchJson(CONFIG.STATUS_ENDPOINT, headers);
        if (!ok) {
            return { status: "🔴 DOWN", message: `HTTP Error: ${status || "unreachable"}` };
        }
        const healthStatus = data?.status || data?.health?.status || "UNKNOWN";
        const uptime = data?.metrics?.uptime ?? "N/A";
        if (healthStatus === "ok" || healthStatus === "OK") {
            return { status: "🟢 UP", message: `Health: ${healthStatus}` };
        }
        return { status: "🟡 WARNING", message: `Health: ${healthStatus}. Uptime: ${uptime}` };
    } catch (error) {
        console.error("Status fetch error:", (error as Error).message);
        return { status: "🔴 ERROR", message: "Could not reach server." };
    }
}

const WMO_CONDITIONS: Record<number, string> = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Rime fog",
    51: "Light drizzle",
    53: "Drizzle",
    55: "Heavy drizzle",
    61: "Light rain",
    63: "Rain",
    65: "Heavy rain",
    80: "Rain showers",
    81: "Rain showers",
    82: "Heavy rain showers",
    95: "Thunderstorm",
};

/**
 * Fetches current weather. Works with Open-Meteo (`current.temperature_2m`,
 * `current.weather_code`) and OpenWeatherMap-style payloads (`main.temp`,
 * `weather[0].description`).
 */
export async function fetchWeather(): Promise<CheckResult> {
    try {
        const headers: Record<string, string> = {};
        if (hasCustomKey(CONFIG.WEATHER_API_KEY, "YOUR_WEATHER_KEY")) {
            headers["API-Key"] = CONFIG.WEATHER_API_KEY;
        }
        const { ok, data } = await fetchJson(CONFIG.WEATHER_ENDPOINT, headers);
        if (!ok) {
            return { status: "🔴 DOWN", message: "Weather service unavailable." };
        }
        if (data?.current && typeof data.current.temperature_2m === "number") {
            const temp = data.current.temperature_2m.toFixed(1);
            const code = Number(data.current.weather_code);
            const condition = WMO_CONDITIONS[code] || "Conditions code " + code;
            return { status: "☀️ OK", message: `${condition}, ${temp}°C` };
        }
        const temp = data?.main?.temp;
        const condition = data?.weather?.[0]?.description || "Unknown";
        if (typeof temp === "number") {
            return { status: "☀️ OK", message: `${condition}, ${temp.toFixed(1)}°C` };
        }
        return { status: "🟡 WARNING", message: "Unexpected weather payload." };
    } catch (error) {
        console.error("Weather fetch error:", (error as Error).message);
        return { status: "🔴 ERROR", message: "Weather service offline." };
    }
}

/**
 * Checks GitHub's platform status and the configured repository state.
 * Repository state is derived from real GitHub fields (archived, disabled),
 * since GitHub repositories do not return a `state` field.
 */
export async function checkGithubStatus(): Promise<CheckResult> {
    try {
        const platform = await fetchJson(CONFIG.GITHUB_STATUS_ENDPOINT);
        const indicator = platform.ok ? String(platform.data?.status?.indicator || "") : "";
        if (indicator === "critical" || indicator === "major") {
            return { status: "🔴 OUTAGE", message: `GitHub platform: ${indicator}` };
        }

        const { ok, status, data } = await fetchJson(CONFIG.GITHUB_CHECKER_ENDPOINT, {
            Accept: "application/vnd.github+json",
        });
        if (status === 404) {
            return { status: "⚫ N/A", message: "Repository not found (or private)." };
        }
        if (!ok || !data) {
            return { status: "🔴 DOWN", message: `GitHub API Error: ${status || "unreachable"}` };
        }

        if (data.archived === true) {
            return { status: "🟠 ARCHIVED", message: "GitHub Status: repository archived" };
        }
        if (data.disabled === true) {
            return { status: "🔴 DISABLED", message: "GitHub Status: repository disabled" };
        }
        if (indicator && indicator !== "none") {
            return { status: "🟡 DEGRADED", message: `GitHub Status: platform ${indicator}` };
        }
        const pushed = data.pushed_at ? new Date(data.pushed_at).toLocaleString() : "unknown";
        return { status: "🟢 ACTIVE", message: `Repository active · last push ${pushed}` };
    } catch (error) {
        console.error("GitHub fetch error:", (error as Error).message);
        return { status: "🔴 ERROR", message: "Could not reach GitHub." };
    }
}

function readJournalSummary(): Promise<{ errors: number; warnings: number; lastEntry: string } | null> {
    return new Promise((resolve) => {
        execFile(
            "journalctl",
            ["--user", "-u", CONFIG.LOG_JOURNAL_UNIT, "--since=-15min", "--no-pager", "-q", "-o", "short-iso", "-n", "500"],
            { timeout: CONFIG.TIMEOUT_MS, maxBuffer: 512 * 1024 },
            (error, stdout) => {
                if (error) {
                    resolve(null);
                    return;
                }
                const lines = String(stdout).split(/\r?\n/).filter(Boolean);
                let errors = 0;
                for (const line of lines) {
                    const m = line.match(/"\s+(\d{3})\s+-\s*$/);
                    if (m && Number(m[1]) >= 500 && Number(m[1]) <= 599) errors++;
                    if (line.includes("Traceback (most recent call last)")) errors++;
                }
                const lastLine = lines[lines.length - 1] || "";
                const ts = lastLine.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}):/);
                resolve({ errors, warnings: 0, lastEntry: ts ? `${ts[1]} ${ts[2]}` : "N/A" });
            },
        );
    });
}

/**
 * Fetches a log summary from LOG_ENDPOINT when configured, otherwise
 * summarizes recent local systemd journal entries for LOG_JOURNAL_UNIT.
 */
export async function fetchLogSummary(): Promise<CheckResult> {
    try {
        if (CONFIG.LOG_ENDPOINT.trim() !== "" && !CONFIG.LOG_ENDPOINT.includes("YOUR_SERVER_LOGS_SUMMARY_URL")) {
            const headers: Record<string, string> = {};
            if (hasCustomKey(CONFIG.STATUS_API_KEY, "YOUR_BIGMANAI_KEY")) {
                headers["Authorization"] = `Bearer ${CONFIG.STATUS_API_KEY}`;
            }
            const { ok, data } = await fetchJson(CONFIG.LOG_ENDPOINT, headers);
            if (!ok || !data) {
                return { status: "🔴 DOWN", message: "Log service unavailable." };
            }
            const errors = Number(data.errors) || 0;
            const lastEntry = String(data.lastEntry || "N/A").slice(0, 32);
            if (errors > 0) {
                return { status: "🟡 WARNING", message: `${errors} recent errors. Last: ${lastEntry}` };
            }
            return { status: "🟢 OK", message: `Logs clear. Last: ${lastEntry}` };
        }

        const summary = await readJournalSummary();
        if (!summary) {
            return { status: "⚫ N/A", message: "Local journal unavailable (not running on systemd)." };
        }
        if (summary.errors > 0) {
            return { status: "🟡 WARNING", message: `${summary.errors} recent HTTP 5xx/tracebacks. Last: ${summary.lastEntry}` };
        }
        return { status: "🟢 OK", message: `Logs clear (0 HTTP 5xx in 15m). Last: ${summary.lastEntry}` };
    } catch (error) {
        console.error("Log fetch error:", (error as Error).message);
        return { status: "🔴 ERROR", message: "Log service offline." };
    }
}

function escapeHtml(value: string): string {
    return value
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

export async function buildDashboardData(): Promise<{
    status: CheckResult;
    weather: CheckResult;
    github: CheckResult;
    logs: CheckResult;
}> {
    const [status, weather, github, logs] = await Promise.all([
        fetchServerStatus(),
        fetchWeather(),
        checkGithubStatus(),
        fetchLogSummary(),
    ]);
    return { status, weather, github, logs };
}

/**
 * Orchestrates all four checks and returns a structured panel payload object.
 */
export default async function buildPanel(): Promise<PanelPayload> {
    const { status, weather, github, logs } = await buildDashboardData();

    const statusColor = status.status.startsWith("🟢")
        ? "#4CAF50"
        : status.status.startsWith("🔴")
          ? "#F44336"
          : "#FFEB3B";

    const contentHTML = `
        <div style="font-family: sans-serif; padding: 10px; color: #E0E0E0; background: rgba(30, 30, 30, 0.85); border-radius: 8px;">
            <h3 style="margin-top: 0; color: #4CAF50; border-bottom: 1px solid #444; padding-bottom: 5px;">BigManai Status Dashboard</h3>

            <div style="margin-bottom: 15px; padding: 8px; border: 1px solid #333; border-radius: 4px; background: #222;">
                <p style="margin: 0; font-weight: bold;">Server Health:</p>
                <p style="margin: 0; color: ${statusColor}; font-size: 1.1em;">${escapeHtml(status.status)} - ${escapeHtml(status.message)}</p>
            </div>

            <div style="display: flex; justify-content: space-between; margin-bottom: 15px;">
                <div style="flex: 1; padding: 5px; border-left: 2px solid #444;">
                    <p style="margin: 0; font-size: 0.9em; color: #AAAAAA;">Weather</p>
                    <p style="margin: 0; font-size: 1em;">${escapeHtml(weather.status)} - ${escapeHtml(weather.message)}</p>
                </div>
                <div style="flex: 1; padding: 5px; border-left: 2px solid #444;">
                    <p style="margin: 0; font-size: 0.9em; color: #AAAAAA;">GitHub</p>
                    <p style="margin: 0; font-size: 1em;">${escapeHtml(github.status)} - ${escapeHtml(github.message)}</p>
                </div>
            </div>

            <div>
                <p style="margin: 0; font-size: 0.9em; color: #AAAAAA;">Logs Summary</p>
                <p style="margin: 0; font-size: 1em;">${escapeHtml(logs.status)} - ${escapeHtml(logs.message)}</p>
            </div>
        </div>
    `;

    return {
        type: "panel",
        title: "BigManai Monitor",
        content: contentHTML,
    };
}

const isDirectRun =
    typeof process !== "undefined" &&
    Array.isArray(process.argv) &&
    process.argv[1] !== undefined &&
    path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);

if (isDirectRun) {
    const data = await buildDashboardData();
    console.log("BigManai Status Dashboard");
    console.log("  Server Health :", `${data.status.status} - ${data.status.message}`);
    console.log("  Weather       :", `${data.weather.status} - ${data.weather.message}`);
    console.log("  GitHub        :", `${data.github.status} - ${data.github.message}`);
    console.log("  Logs Summary  :", `${data.logs.status} - ${data.logs.message}`);
}
