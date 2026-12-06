import base from './playwright.config';
import { defineConfig } from 'playwright/test';
export default defineConfig({ ...base, testMatch: '**/cv-customization.spec.ts', use: { ...base.use, baseURL: 'http://127.0.0.1:4194' }, webServer: { ...base.webServer, url: 'http://127.0.0.1:4194', reuseExistingServer: false, env: { ...process.env, RUNR_E2E_PORT: '4194' } } });
