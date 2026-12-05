import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  use: { baseURL: "http://127.0.0.1:3000", ...devices["Desktop Chrome"] },
  webServer: {
    command: "npm run dev",
    url: "http://127.0.0.1:3000",
    reuseExistingServer: !process.env.CI,
    timeout: 120000,
    env: {
      APP_ORIGIN: "http://127.0.0.1:3000",
      SUPABASE_URL: "http://127.0.0.1:8001",
      SUPABASE_PUBLISHABLE_KEY: "sb_publishable_synthetic_browser_fixture",
    },
  },
});
