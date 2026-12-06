import {defineConfig} from '@playwright/test';
export default defineConfig({testDir:'./midnight-evidence',testMatch:['manual.spec.ts','calendar.capture.ts','calendar.spec.ts'],workers:1,
  use:{baseURL:process.env.MIDNIGHT_BROWSER_URL}});
