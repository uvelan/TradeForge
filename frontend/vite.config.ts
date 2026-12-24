import { defineConfig, type Plugin } from "vite";
import {readFile} from "node:fs/promises";
import {resolve} from "node:path";
import {journalControls} from "./scripts/journal-vite.mjs";

// Keep the recorder running during an in-session desktop API upgrade. Only the
// worker's public projection is available, never a caller-selected file.
function comparisonPanel():Plugin {
  return {
    name:"tradeforge-local-comparison",
    apply:"serve",
    configureServer(server){
      const storage=process.env.TRADEFORGE_STORAGE || resolve(server.config.root,"../storage");
      const data=process.env.TRADEFORGE_DATA_DIR || resolve(storage,"research");
      const panel=resolve(data,"market/ai-data/fx-comparison/panel.json");
      const rejected=resolve(data,"market/ai-data/fx-comparison/rejected-panel.json");
      server.middlewares.use(async(req,res,next)=>{
        if(req.url!=="/__fx-comparison"&&req.url!=="/__fx-rejected")return next();
        const host=req.headers.host??"";
        if(req.method!=="GET"||!["127.0.0.1","::1","::ffff:127.0.0.1"].includes(req.socket.remoteAddress??"")||
          !/^(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$/.test(host)||
          req.headers["sec-fetch-site"]!=="same-origin"||
          (req.headers.origin && req.headers.origin!=="http://"+host)){
          res.writeHead(403).end();
          return;
        }
        try{
          const json=await readFile(req.url==="/__fx-comparison"?panel:rejected,"utf8");
          res.writeHead(200,{"Content-Type":"application/json","Cache-Control":"no-store",
            "Cross-Origin-Resource-Policy":"same-origin","X-Content-Type-Options":"nosniff"}).end(json);
        }catch{res.writeHead(404).end()}
      });
    },
  };
}

export default defineConfig({
  plugins: [journalControls(),comparisonPanel()],
  server: {
    headers: { "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY" },
    port: 4180,
    proxy: { "/api": "http://127.0.0.1:8000", "/research/api": "http://127.0.0.1:8000" },
  },
  build: { rolldownOptions: { input: { terminal: "index.html", catalog: "catalog.html" } } },
});
