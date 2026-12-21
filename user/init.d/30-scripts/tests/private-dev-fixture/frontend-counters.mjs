import { randomUUID } from 'node:crypto';

export function frontendCountersPlugin() {
  const counters = { instance: randomUUID(), http: 0, upgrades: 0 };
  return {
    name: 'bootstrap-frontend-counters',
    configureServer(server) {
      // Prepend a listener so every upgrade attempt, including HMR, is observed.
      const upgrade = () => { counters.upgrades++; };
      server.httpServer.prependListener('upgrade', upgrade);
      server.httpServer.once('close', () => server.httpServer.removeListener('upgrade', upgrade));
      // First middleware counts HTML, static, proxy and error paths before dispatch.
      server.middlewares.use((request, response, next) => {
        if (request.method === 'GET' && request.url === '/__fixture/frontend-counters') {
          response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
          response.end(JSON.stringify(counters));
          return;
        }
        counters.http++;
        next();
      });
    },
  };
}
