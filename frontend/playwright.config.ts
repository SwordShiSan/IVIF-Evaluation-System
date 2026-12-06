import { defineConfig } from '@playwright/test'

const username = process.env.IVIF_E2E_USERNAME
const password = process.env.IVIF_E2E_PASSWORD

export default defineConfig({
  testDir: './tests',
  testMatch: 'workbench.spec.ts',
  timeout: 150_000,
  workers: 1,
  use: {
    baseURL: process.env.IVIF_E2E_URL || 'http://127.0.0.1:5015',
    httpCredentials: username && password ? { username, password } : undefined,
    viewport: { width: 1440, height: 960 },
    launchOptions: process.env.IVIF_TEST_CHROMIUM
      ? { executablePath: process.env.IVIF_TEST_CHROMIUM }
      : undefined,
    trace: 'retain-on-failure',
  },
})
