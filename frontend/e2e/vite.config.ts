import {realpathSync} from "node:fs";
import {resolve} from "node:path";
import {defineConfig} from "vite";
import {journalControls} from "../scripts/journal-vite.mjs";

const apiPort = Number(process.env.TRADEFORGE_E2E_API_PORT ?? "8000");
const uiPort = Number(process.env.TRADEFORGE_E2E_UI_PORT ?? "4180");
const testUI = new URL(`http://127.0.0.1:${uiPort}`).origin;
const target = `http://127.0.0.1:${apiPort}`;

export default defineConfig({
  cacheDir: resolve("node_modules/.vite", "e2e-"+uiPort),
  plugins:[journalControls(),{name:"workspace-lifecycle-probe",enforce:"pre",transform(code,id){
    if(id.endsWith("/src/components.tsx"))return code.replace("const chart=createChart(",
      "const chart=(window.workspaceProbe?.chart(createChart) ?? createChart)(");
  }}],
  server:{headers:{"Referrer-Policy":"no-referrer","X-Frame-Options":"DENY"},fs:{allow:[resolve("."),realpathSync("node_modules/@fontsource-variable")]},proxy:Object.fromEntries(["/api","/research/api"].map(path=>[path,{
    target,
    configure(proxy){
      // Only the explicitly isolated development origin uses the standard local API origin.
      proxy.on("proxyReq",(outgoing,incoming)=>{
        if(incoming.headers.origin===testUI)outgoing.setHeader("origin","http://127.0.0.1:4180");
      });
    },
  }]))},
});
