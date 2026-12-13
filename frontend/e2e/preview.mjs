// Repeated workspace → blind-review navigation should exercise the bundled application.
// Keep the test chart probe and the API proxy isolated from the production build.
import { build, preview } from 'vite';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const port = Number(process.env.TRADEFORGE_E2E_UI_PORT ?? 4180);
const outDir = await mkdtemp(join(tmpdir(), 'tf-availability-ui-'));
const configFile = 'e2e/vite.config.ts';
const config = { configFile, logLevel: 'error', build: { outDir, emptyOutDir: false } };
try {
  await build(config);
  const server = await preview({ ...config, preview: { port, strictPort: true, host: '127.0.0.1' } });
  const stop = () => server.httpServer.close();
  process.once('SIGINT', stop);
  process.once('SIGTERM', stop);
  await new Promise((resolve) => server.httpServer.once('close', resolve));
} finally {
  await rm(outDir, { recursive: true, force: true });
}
