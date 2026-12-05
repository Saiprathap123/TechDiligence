import { defineConfig, devices } from "@playwright/test";
import { resolve } from "node:path";

const origin = process.env.BROWSER_TEST_ORIGIN ?? "http://127.0.0.1:3000";

export default defineConfig({
  testDir: "./tests",
  use: { baseURL: origin, ...devices["Desktop Chrome"] },
  webServer: [{
    command: `"${resolve("../../backend/.venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python")}" ../../backend/tests/browser_server.py`,
    url: "http://127.0.0.1:8001/healthz",
    reuseExistingServer: false,
    timeout: 60000,
  }, {
    command: `npm run dev -- --port ${new URL(origin).port}`,
    url: origin,
    reuseExistingServer: false,
    timeout: 120000,
    env: {
      APP_ORIGIN: origin,
      SUPABASE_URL: "http://127.0.0.1:8001",
      SUPABASE_PUBLISHABLE_KEY: "sb_publishable_synthetic_browser_fixture",
      INTERNAL_API_ORIGIN: "http://127.0.0.1:8001",
    },
  }],
});
