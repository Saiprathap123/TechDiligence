import { defineConfig, devices } from "@playwright/test";
import { resolve } from "node:path";

export default defineConfig({
  testDir: "./tests",
  use: { baseURL: "http://127.0.0.1:3000", ...devices["Desktop Chrome"] },
  webServer: [{
    command: `"${resolve("../../backend/.venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python")}" ../../backend/tests/browser_server.py`,
    url: "http://127.0.0.1:8001/healthz",
    reuseExistingServer: false,
    timeout: 60000,
  }, {
    command: "npm run dev",
    url: "http://127.0.0.1:3000",
    reuseExistingServer: false,
    timeout: 120000,
    env: {
      APP_ORIGIN: "http://127.0.0.1:3000",
      SUPABASE_URL: "http://127.0.0.1:8001",
      SUPABASE_PUBLISHABLE_KEY: "sb_publishable_synthetic_browser_fixture",
      INTERNAL_API_ORIGIN: "http://127.0.0.1:8001",
    },
  }],
});
