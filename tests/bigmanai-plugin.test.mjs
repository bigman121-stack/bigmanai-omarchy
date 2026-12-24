import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import buildPanel, {
  buildDashboardData,
  fetchServerStatus,
  fetchWeather,
  checkGithubStatus,
  fetchLogSummary,
} from "../BigManaiPlugin.ts";

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
});

function mockFetchByUrl(handler) {
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push({ url: String(url), options });
    const result = handler(String(url));
    return new Response(JSON.stringify(result.body), {
      status: result.status ?? 200,
      headers: { "Content-Type": "application/json" },
    });
  };
  return calls;
}

test("server status handles public health contract", async () => {
  mockFetchByUrl(() => ({ body: { status: "ok" } }));
  const result = await fetchServerStatus();
  assert.equal(result.status, "🟢 UP");
});

test("server status handles legacy health/uptime contract and sends bearer only when set", async () => {
  const calls = mockFetchByUrl(() => ({
    body: { health: { status: "DEGRADED" }, metrics: { uptime: "2d 4h" } },
  }));
  const result = await fetchServerStatus();
  assert.equal(result.status, "🟡 WARNING");
  assert.match(result.message, /DEGRADED/);
  assert.equal(calls[0].options.headers.Authorization, undefined);
});

test("weather parses Open-Meteo and OpenWeatherMap shapes", async () => {
  mockFetchByUrl(() => ({ body: { current: { temperature_2m: 21.26, weather_code: 1 } } }));
  const om = await fetchWeather();
  assert.match(om.message, /Mainly clear, 21\.3°C/);

  mockFetchByUrl(() => ({ body: { main: { temp: 18 }, weather: [{ description: "Clear" }] } }));
  const owm = await fetchWeather();
  assert.match(owm.message, /Clear, 18\.0°C/);
});

test("github status maps archived and platform indicator without relying on nonexistent state field", async () => {
  mockFetchByUrl((url) => {
    if (url.includes("githubstatus.com")) return { body: { status: { indicator: "none" } } };
    return { body: { archived: true, disabled: false, state: "unexpected" } };
  });
  const archived = await checkGithubStatus();
  assert.match(archived.status, /ARCHIVED/);

  mockFetchByUrl((url) => {
    if (url.includes("githubstatus.com")) return { body: { status: { indicator: "major" } } };
    return { body: { archived: false, disabled: false } };
  });
  const degraded = await checkGithubStatus();
  assert.match(degraded.status, /OUTAGE/);
});

test("buildDashboardData and buildPanel return structured safe output", async () => {
  mockFetchByUrl((url) => {
    if (url.includes("githubstatus.com")) return { body: { status: { indicator: "none" } } };
    if (url.includes("api.github.com")) return { body: { archived: false, disabled: false, pushed_at: "2026-12-24T00:00:00Z" } };
    if (url.includes("open-meteo")) return { body: { current: { temperature_2m: 15.5, weather_code: 0 } } };
    return { body: { status: "ok", evil: "<script>alert(1)</script>" } };
  });
  const data = await buildDashboardData();
  assert.ok(data.status && data.weather && data.github && data.logs);

  const panel = await buildPanel();
  assert.equal(panel.type, "panel");
  assert.equal(panel.title, "BigManai Monitor");
  assert.equal(typeof panel.content, "string");
  assert.ok(panel.content.includes("BigManai Status Dashboard"));
  assert.ok(!panel.content.includes("<script>"));
});
