import {defineConfig} from '@playwright/test';
import {browserConfig} from './playwright.config';
export default defineConfig({...browserConfig('tradeforge.api:app'),testDir:'./midnight-evidence',testMatch:'*.spec.ts',workers:1});
