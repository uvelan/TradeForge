import {browserConfig} from './playwright.config';
export default {...browserConfig('research_backend.tests.smt_recorded_browser_app:app', undefined, true),testDir:'./availability-e2e',outputDir:'./test-results/availability'};
