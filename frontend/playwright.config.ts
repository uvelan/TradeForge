import { defineConfig } from "@playwright/test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

function port(value: string){
  if(!/^\d{1,5}$/.test(value)||Number(value)<1||Number(value)>65535)throw Error("Invalid test port");
  return Number(value);
}
const apiPort=port(process.env.TRADEFORGE_E2E_API_PORT??"8000");
const uiPort=port(process.env.TRADEFORGE_E2E_UI_PORT??"4180");

const baseURL=`http://127.0.0.1:${uiPort}`;
const python=process.env.TRADEFORGE_E2E_PYTHON??'.venv\\Scripts\\python.exe';

export function browserConfig(app: string, testStorage=mkdtempSync(join(tmpdir(), "tradeforge-e2e-")), bundled=false) {
  return defineConfig({
  use:{baseURL,trace:"retain-on-failure",screenshot:"only-on-failure",video:"retain-on-failure"},
  workers:1, // Suites share one isolated server and may write the same drawing scope.
  testDir: "./e2e",
  webServer: [
    {
      command: `"${python}" -m uvicorn ${app} --host 127.0.0.1 --port ${apiPort}`,
      cwd: "..",
      env: { TRADEFORGE_STORAGE: testStorage, TRADEFORGE_DATA_DIR: join(testStorage,"research") },
      url: `http://127.0.0.1:${apiPort}/api/health`,
    },
    {command:bundled ? "node e2e/preview.mjs" : `npm run dev -- --config e2e/vite.config.ts --port ${uiPort}`,url:baseURL},
  ],
  });
}

export default browserConfig(process.env.TRADEFORGE_REHEARSAL_DIR
  ? "scripts.paper_viewer:app" : "research_backend.tests.evaluator_browser_app:app");
