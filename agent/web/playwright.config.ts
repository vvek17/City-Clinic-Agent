import { defineConfig, devices } from "@playwright/test";

// Starts the real Python server in demo mode on its own port. The tests share one
// in-memory store, so they run one at a time.
export default defineConfig({
  testDir: "./tests",
  workers: 1,
  fullyParallel: false,
  reporter: "list",
  use: { baseURL: "http://127.0.0.1:8765", trace: "retain-on-failure" },
  webServer: {
    command: "python3 -m api --port 8765",
    cwd: "..",
    url: "http://127.0.0.1:8765/api/config",
    reuseExistingServer: false,
    timeout: 120_000,
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] }, testIgnore: /screenshots/ },
    { name: "phone", use: { ...devices["Pixel 7"] }, testIgnore: /screenshots/ },
    { name: "screenshots", testMatch: /screenshots/ },
  ],
});
