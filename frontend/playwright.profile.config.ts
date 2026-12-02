import base from './playwright.config';
import { defineConfig } from 'playwright/test';
export default defineConfig({ ...base, testMatch: ['**/profile-overview.spec.ts', '**/profile-job-matching.spec.ts'], grepInvert: /cards open a profile-scored detail/, use: { ...base.use, baseURL: 'http://127.0.0.1:4187' }, webServer: { ...base.webServer, command: 'node scripts/serve-production-e2e.mjs', url: 'http://127.0.0.1:4187', reuseExistingServer: false, env: { ...process.env, RUNR_E2E_PORT: '4187' } } });
