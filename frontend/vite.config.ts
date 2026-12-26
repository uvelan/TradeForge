import { defineConfig } from "vite";
import {journalControls} from "./scripts/journal-vite.mjs";

export default defineConfig({
  plugins: [journalControls()],
  server: {
    host: "127.0.0.1",
    headers: {
      "Referrer-Policy": "no-referrer",
      "X-Frame-Options": "DENY",
      "X-Content-Type-Options": "nosniff",
    },
    port: 4180,
    proxy: {
      ...(process.env.TRADEFORGE_INDIA_PAPER_SIDECAR === "1"
        ? {"^/research/api/markets/agents/india-paper/(NSE|BSE)$": "http://127.0.0.1:8477"} : {}),
      "/api": "http://127.0.0.1:8000", "/research/api": "http://127.0.0.1:8000",
      "/research/docs": "http://127.0.0.1:8000"
    },
  },
  build: { rolldownOptions: { input: { terminal: "index.html", catalog: "catalog.html" } } },
});
