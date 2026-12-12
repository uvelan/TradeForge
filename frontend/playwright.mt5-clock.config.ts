import {browserConfig} from './playwright.config';
export default {...browserConfig('research_backend.tests.mt5_clock_browser_app:app'),testDir:'./mt5-clock-e2e',outputDir:'./test-results/mt5-clock'};
