import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  timeout: 150_000,
  workers: 1,
  use: {
    baseURL: process.env.IVIF_E2E_URL || 'http://127.0.0.1:5015',
    viewport: { width: 1440, height: 960 },
    launchOptions: process.env.IVIF_TEST_CHROMIUM
      ? { executablePath: process.env.IVIF_TEST_CHROMIUM }
      : undefined,
    trace: 'retain-on-failure',
  },
})
