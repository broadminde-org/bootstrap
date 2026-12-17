import { fileURLToPath } from 'node:url';
import { defineConfig, loadEnv } from 'vite';
import { fixtureEnvironment, viteOptions } from './config.mjs';
import { frontendCountersPlugin } from './frontend-counters.mjs';
import { validateStartup } from './firewall-preflight.mjs';

const root = fileURLToPath(new URL('.', import.meta.url));
export default defineConfig(async ({ mode }) => {
  const config = await validateStartup(fixtureEnvironment(loadEnv(mode, root, ''), process.env));
  return { root, plugins: [frontendCountersPlugin()], ...viteOptions(config) };
});
