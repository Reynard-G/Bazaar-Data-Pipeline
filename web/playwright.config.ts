import { defineConfig } from "@playwright/test";

const url = "http://localhost:4173";

export default defineConfig({
  testDir: "checks",
  // Not .test or .spec, which Vitest would pick up too.
  testMatch: "*.check.ts",
  fullyParallel: true,
  workers: "100%",
  forbidOnly: !!process.env.CI,
  expect: { timeout: 3000 },
  use: { baseURL: url, actionTimeout: 3000, screenshot: "only-on-failure" },
  // Always builds first, so the checks can't pass on an old build.
  webServer: { command: "npx vite build && npx vite preview --port 4173 --strictPort", url },
  projects: [
    { name: "wide", use: { viewport: { width: 1440, height: 900 } } },
    { name: "mid", use: { viewport: { width: 1000, height: 900 } } },
    { name: "phone", use: { viewport: { width: 390, height: 844 }, hasTouch: true } },
    // Only colors differ from "wide", so this runs just the tests that scan them.
    { name: "dark", use: { viewport: { width: 1440, height: 900 }, colorScheme: "dark" }, grep: /@look/ },
  ],
});
