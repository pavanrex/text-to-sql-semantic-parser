import { defineConfig } from '@playwright/test'

const baseURL = 'http://127.0.0.1:4173'

export default defineConfig({
  testDir: './tests',
  outputDir: 'test-results',
  reporter: 'list',
  workers: 2,
  use: {
    baseURL,
    channel: process.env.PW_CHANNEL || (process.platform === 'win32' ? 'msedge' : undefined),
    viewport: { width: 1366, height: 900 },
  },
  webServer: {
    command: 'npm run dev -- --mode test --host 127.0.0.1 --port 4173 --strictPort',
    url: baseURL,
    env: { VITE_API_BASE_URL: '/mock-api/' },
    reuseExistingServer: false,
  },
})
