import { createServer } from 'node:http';
import { randomUUID } from 'node:crypto';
import { WebSocketServer } from 'ws';
import { validateStartup } from './firewall-preflight.mjs';

const config = await validateStartup(process.env);
const counters = {
  instance: randomUUID(), health: 0, test: 0, rejectedHttp: 0,
  upgrades: 0, rejectedUpgrades: 0, connections: 0, messages: 0,
};
const server = createServer((request, response) => {
  const path = request.url?.split('?')[0];
  let status = 200;
  let body;
  if (request.method === 'GET' && path === '/api/counters') {
    // Observation itself must not contaminate request counters.
    body = { ...counters };
  } else if (request.method === 'GET' && path === '/healthz') {
    counters.health++;
    body = { status: 'ok', instance: counters.instance };
  } else if (request.method === 'GET' && path === '/api/test') {
    counters.test++;
    body = { ...counters };
  } else {
    counters.rejectedHttp++;
    status = 404;
    body = { error: 'fixture route not found' };
  }
  response.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store' });
  response.end(JSON.stringify(body));
});
const sockets = new WebSocketServer({ noServer: true, maxPayload: 1024 });
server.on('upgrade', (request, socket, head) => {
  counters.upgrades++;
  socket.on('error', () => {});
  if (request.url?.split('?')[0] !== '/api/ws') {
    counters.rejectedUpgrades++;
    socket.end('HTTP/1.1 404 Not Found\r\nConnection: close\r\nContent-Length: 0\r\n\r\n');
    return;
  }
  sockets.handleUpgrade(request, socket, head, connection => {
    counters.connections++;
    connection.on('error', () => {});
    connection.on('message', () => {
      counters.messages++;
      connection.send(JSON.stringify({ ...counters }));
    });
  });
});
server.on('error', error => {
  console.error(`API startup/listener failure: ${error.code ?? 'unknown'}`);
  process.exitCode = 1;
});
server.listen(config.apiPort, config.bind);
for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => {
    for (const client of sockets.clients) client.terminate();
    sockets.close();
    server.close();
  });
}
