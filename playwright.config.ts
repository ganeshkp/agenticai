import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/test-results",
  reporter: "list",
  use: { baseURL: "http://localhost:5174" },
  webServer: [
    {
      command: "uv run -m uvicorn backend.main:app --port 8010",
      url: "http://127.0.0.1:8010/api/health",
      reuseExistingServer: false,
      env: {
        DATABASE_URL: "sqlite:///data/e2e-undercover.sqlite",
        UNDERCOVER_AGENT: "http://127.0.0.1:8003",
        UNDERCOVER_RESEED: "true",
      },
    },
    {
      command: "node e2e/agent_stub.mjs",
      url: "http://127.0.0.1:8003/health",
      reuseExistingServer: false,
    },
    {
      command: "npx vite dashboard --port 5174 --strictPort",
      url: "http://localhost:5174",
      reuseExistingServer: false,
      env: { UNDERCOVER_BACKEND: "http://127.0.0.1:8010" },
    },
  ],
});
