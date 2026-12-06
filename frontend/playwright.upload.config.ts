import base from './playwright.config';
import { defineConfig } from 'playwright/test';
export default defineConfig({ ...base, testMatch: '**/resume-upload.spec.ts', use: { ...base.use, baseURL: 'http://127.0.0.1:4193' }, webServer: { ...base.webServer, url: 'http://127.0.0.1:4193', reuseExistingServer: false, env: { ...process.env, RUNR_E2E_PORT: '4193' } } });
