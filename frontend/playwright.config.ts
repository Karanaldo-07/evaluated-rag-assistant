import { defineConfig } from "@playwright/test";
import { resolve } from "node:path";

const frontend = "http://127.0.0.1:3300";
const api = "http://127.0.0.1:8300";

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  workers: 1,
  use: {
    baseURL: frontend,
    browserName: "chromium",
    launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE },
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "python -m uvicorn app.main:app --host 127.0.0.1 --port 8300",
      cwd: resolve(process.cwd(), "../backend"),
      url: `${api}/health`,
      env: {
        AUTO_MIGRATE: "true",
        FRONTEND_URL: frontend,
        GEMINI_API_KEY: "",
      },
    },
    {
      command: "node node_modules/next/dist/bin/next dev --hostname 127.0.0.1 --port 3300",
      url: frontend,
      env: { NEXT_PUBLIC_API_URL: api },
    },
  ],
});
