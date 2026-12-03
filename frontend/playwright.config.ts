import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  reporter: "list",
  use: {
    baseURL: process.env.EHR_E2E_URL ?? (process.env.EHR_E2E_COMPOSE === "1"
      ? "http://127.0.0.1:" + (process.env.EHR_FRONTEND_PORT || "8081")
      : "http://127.0.0.1:5173"),
    channel: process.env.EHR_E2E_BROWSER || undefined,
    trace: "off",
  },
});
