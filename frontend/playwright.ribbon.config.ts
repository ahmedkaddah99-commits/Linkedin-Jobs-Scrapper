import base from './playwright.sidebar.config';import {defineConfig} from 'playwright/test';
export default defineConfig({...base,testMatch:['**/profile-overview.spec.ts','**/main-sidebar.spec.ts']});
