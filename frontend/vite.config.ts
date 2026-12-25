import { defineConfig, type Plugin } from "vite";
import { constants } from "node:fs";
import { lstat, open, realpath } from "node:fs/promises";
import { isAbsolute, relative, resolve } from "node:path";
import {journalControls} from "./scripts/journal-vite.mjs";

const MAX_PANEL_BYTES = 2 * 1024 * 1024;
const PANEL_OPEN_FLAGS = constants.O_RDONLY | (constants.O_NOFOLLOW ?? 0);

function isContained(root: string, candidate: string): boolean {
  const rel = relative(root, candidate);
  return rel !== "" && !rel.startsWith("..") && !isAbsolute(rel);
}

async function readSafePanel(baseDir: string, target: string): Promise<string> {
  const realRoot = await realpath(baseDir);
  const info = await lstat(target, { bigint: true });
  if (
    !info.isFile() ||
    info.isSymbolicLink() ||
    info.nlink !== 1n ||
    info.size > BigInt(MAX_PANEL_BYTES)
  ) {
    throw new Error("Unsafe panel file");
  }
  const realTarget = await realpath(target);
  if (!isContained(realRoot, realTarget)) {
    throw new Error("Panel path escapes data directory");
  }
  const handle = await open(realTarget, PANEL_OPEN_FLAGS);
  try {
    const opened = await handle.stat({ bigint: true });
    if (
      !opened.isFile() ||
      opened.nlink !== 1n ||
      opened.size > BigInt(MAX_PANEL_BYTES) ||
      opened.dev !== info.dev ||
      opened.ino !== info.ino
    ) {
      throw new Error("Panel file changed");
    }
    const buf = Buffer.allocUnsafe(MAX_PANEL_BYTES + 1);
    let total = 0;
    while (total <= MAX_PANEL_BYTES) {
      const { bytesRead } = await handle.read(buf, total, buf.length - total, null);
      if (bytesRead === 0) break;
      total += bytesRead;
    }
    if (total > MAX_PANEL_BYTES) {
      throw new Error("Panel file exceeds size cap");
    }
    return buf.subarray(0, total).toString("utf8");
  } finally {
    await handle.close();
  }
}

// Keep the recorder running during an in-session desktop API upgrade. Only the
// worker's public projection is available, never a caller-selected file.
function comparisonPanel():Plugin {
  return {
    name:"tradeforge-local-comparison",
    apply:"serve",
    configureServer(server){
      const storage=process.env.TRADEFORGE_STORAGE || resolve(server.config.root,"../storage");
      const data=process.env.TRADEFORGE_DATA_DIR || resolve(storage,"research");
      const baseDir=resolve(data,"market/ai-data/fx-comparison");
      const panel=resolve(baseDir,"panel.json");
      const rejected=resolve(baseDir,"rejected-panel.json");
      server.middlewares.use(async(req,res,next)=>{
        if(req.url!=="/__fx-comparison"&&req.url!=="/__fx-rejected")return next();
        const host=req.headers.host??"";
        if(req.method!=="GET"||!["127.0.0.1","::1","::ffff:127.0.0.1"].includes(req.socket.remoteAddress??"")||
          !/^(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$/.test(host)||
          req.headers["sec-fetch-site"]!=="same-origin"||
          (req.headers.origin && req.headers.origin!=="http://"+host)){
          res.writeHead(403,{"X-Content-Type-Options":"nosniff"}).end();
          return;
        }
        try{
          const json=await readSafePanel(baseDir, req.url==="/__fx-comparison"?panel:rejected);
          res.writeHead(200,{"Content-Type":"application/json","Cache-Control":"no-store",
            "Cross-Origin-Resource-Policy":"same-origin","X-Content-Type-Options":"nosniff"}).end(json);
        }catch{res.writeHead(404,{"X-Content-Type-Options":"nosniff"}).end()}
      });
    },
  };
}

export default defineConfig({
  plugins: [journalControls(),comparisonPanel()],
  server: {
    host: "127.0.0.1",
    headers: {
      "Referrer-Policy": "no-referrer",
      "X-Frame-Options": "DENY",
      "X-Content-Type-Options": "nosniff",
    },
    port: 4180,
    proxy: { "/api": "http://127.0.0.1:8000", "/research/api": "http://127.0.0.1:8000", "/research/docs": "http://127.0.0.1:8000" },
  },
  build: { rolldownOptions: { input: { terminal: "index.html", catalog: "catalog.html" } } },
});
