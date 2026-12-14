import { defineConfig } from '@playwright/test'

const port = Number(process.env.IVIF_SELECTION_TEST_PORT || 5178)

export default defineConfig({
  testDir: './tests',
  testMatch: 'run-selection.spec.ts',
  timeout: 30_000,
  workers: 1,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    viewport: { width: 1440, height: 960 },
    launchOptions: {
      ...(process.env.IVIF_TEST_CHROMIUM
        ? { executablePath: process.env.IVIF_TEST_CHROMIUM }
        : { channel: 'chrome' }),
      // The workstation routes browser traffic through a system proxy. Keep
      // Playwright's local Vite/API mocks on loopback instead of sending them
      // through that proxy.
      args: ['--no-proxy-server'],
    },
    trace: 'retain-on-failure',
  },
  webServer: {
    // Launch Vite directly so Playwright owns the actual long-lived process on
    // Windows as well as Linux; invoking `npm run` can leave its child process
    // behind after the browser assertions have completed.
    command: `node ./node_modules/vite/bin/vite.js --host 127.0.0.1 --port ${port} --strictPort`,
    url: `http://127.0.0.1:${port}`,
    reuseExistingServer: !process.env.CI,
    timeout: 30_000,
  },
})
