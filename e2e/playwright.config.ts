import { defineConfig, devices } from "@playwright/test";

// No `webServer` block: compose already runs the stack, and `make test-e2e`
// brings it up. Letting Playwright start its own server would mean testing a
// different topology from the one we ship.
export default defineConfig({
  testDir: "./tests",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  reporter: process.env.CI ? "github" : "list",
  timeout: 30_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL: process.env.WEB_URL ?? "http://localhost:3000",
    trace: "on-first-retry",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    // Persona Priya submits at 9pm on a phone (knowledge/target-users.md), so
    // the public form is exercised at mobile width from chunk 6 onward.
    { name: "mobile", use: { ...devices["Pixel 7"] } },
  ],
});
