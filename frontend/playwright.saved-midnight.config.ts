import {mkdtempSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {defineConfig} from '@playwright/test';

export default defineConfig({
  testDir:'./saved-midnight-e2e',outputDir:mkdtempSync(join(tmpdir(),'saved-midnight-ui-')),workers:1,timeout:90_000,retries:0,
  use:{viewport:{width:1440,height:1000},trace:'retain-on-failure'},
  projects:[
    {name:'historical',testMatch:['historical.spec.ts','coverage.spec.ts'],use:{baseURL:process.env.MIDNIGHT_BROWSER_URL}},
    {name:'fixture',testMatch:'fixture.spec.ts',use:{baseURL:process.env.MIDNIGHT_FIXTURE_BROWSER_URL}},
    {name:'history',testMatch:'history.spec.ts',use:{baseURL:process.env.MIDNIGHT_BROWSER_URL}},
    {name:'relocated',testMatch:'relocated.spec.ts',use:{baseURL:process.env.MIDNIGHT_BROWSER_URL}},
    {name:'unrecognized',testMatch:'fixture.spec.ts',use:{baseURL:process.env.MIDNIGHT_FIXTURE_BROWSER_URL}},
    {name:'reopen',testMatch:'reopen.spec.ts',use:{baseURL:process.env.MIDNIGHT_FIXTURE_BROWSER_URL}},
  ],
});
