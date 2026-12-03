import { defineConfig } from '../../../frontend/node_modules/@playwright/test/index.mjs';
export default defineConfig({testDir:'../../../frontend/e2e',workers:1,use:{baseURL:'http://127.0.0.1:4508',trace:'retain-on-failure',screenshot:'only-on-failure'}});

