import { defineConfig } from "@playwright/test";

// Runs against an already-running stack (see README → "End-to-end demo test").
// Set PW_CHROMIUM_PATH to use a pre-installed Chromium instead of `npx playwright install chromium`.
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [...(process.env.GITHUB_ACTIONS ? [["github"] as const] : []), ["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    viewport: { width: 1600, height: 1000 },
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
    launchOptions: process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {},
  },
});
