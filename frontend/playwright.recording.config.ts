import {browserConfig} from './playwright.config';

export default {...browserConfig('research_backend.tests.recording_browser_app:app'),
  testDir:'./recording-e2e',outputDir:'./test-results/recording'};
