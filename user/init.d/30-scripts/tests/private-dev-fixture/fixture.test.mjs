// Source/config checks only. These do not establish browser, HMR or packet-path acceptance.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fixtureEnvironment, validateConfig, viteOptions } from './config.mjs';
import { parseProbe, evaluateOutcome, counterKeys } from './probe-contract.mjs';
import { frontendCountersPlugin } from './frontend-counters.mjs';
import { EventEmitter } from 'node:events';
import { validateStartup, validateCaddyRoutes } from './firewall-preflight.mjs';

const root = new URL('./', import.meta.url);
const source = name => readFileSync(new URL(name, root), 'utf8');
const example = Object.fromEntries(source('.env.example').split('\n')
  .filter(line => line && !line.startsWith('#')).map(line => {
    const index = line.indexOf('=');
    return [line.slice(0, index), line.slice(index + 1)];
  }));

test('example config drives strict ports, explicit host, HMR and both proxies', () => {
  const config = validateConfig(example);
  const { server } = viteOptions(config);
  assert.equal(server.host, example.BIND_ADDRESS);
  assert.equal(server.port, Number(example.FRONTEND_PORT));
  assert.equal(server.strictPort, true);
  assert.deepEqual(server.allowedHosts, [example.PRIVATE_DEV_HOSTNAME]);
  assert.deepEqual(server.hmr, { protocol: 'wss', host: example.PRIVATE_DEV_HOSTNAME, clientPort: 443 });
  assert.equal(server.proxy['/api'].ws, true);
  assert.equal(server.proxy['/healthz'].target, server.proxy['/api'].target);
  assert.equal(new URL(server.proxy['/api'].target).port, example.API_PORT);
});

test('default local transport refuses non-loopback binds, even with caller assertions', () => {
  for (const bind of ['0.0.0.0', '::', '192.0.2.1', '100.64.0.1', 'localhost', '::ffff:127.0.0.1']) {
    assert.throws(() => validateConfig({ ...example, BIND_ADDRESS: bind,
      DEV_PRIVATE_PREFLIGHT_OK: '1', FIREWALL_VERIFIED: 'true' }), /Non-loopback startup unsupported/);
  }
  for (const bind of ['127.0.0.1', '127.0.0.2', '::1']) {
    assert.equal(validateConfig({ ...example, BIND_ADDRESS: bind }).bind, bind);
  }
  const { BIND_ADDRESS, ...withoutBind } = example;
  assert.equal(validateConfig(withoutBind).bind, '127.0.0.1');
});

test('malformed host, ports and incompatible HMR fail before startup', () => {
  for (const hostname of ['', '.example', 'EXAMPLE.invalid', 'a/b', 'a:443', '*.invalid', 'a.invalid.']) {
    assert.throws(() => validateConfig({ ...example, PRIVATE_DEV_HOSTNAME: hostname }));
  }
  for (const value of ['', '0', '65536', '1.5', ' 5173', 'auto']) {
    assert.throws(() => validateConfig({ ...example, API_PORT: value }));
  }
  assert.throws(() => validateConfig({ ...example, API_PORT: example.FRONTEND_PORT }));
  assert.throws(() => validateConfig({ ...example, HMR_PROTOCOL: 'ws' }));
  assert.throws(() => validateConfig({ ...example, HMR_CLIENT_PORT: example.API_PORT }));
  const ipv6 = viteOptions(validateConfig({ ...example, BIND_ADDRESS: '::1' }));
  assert.equal(new URL(ipv6.server.proxy['/api'].target).hostname, '[::1]');
});

test('manifest exact direct pins and fixture wiring are source owned', () => {
  const manifest = JSON.parse(source('package.json'));
  assert.equal(manifest.dependencies.ws, '8.23.2');
  assert.equal(manifest.devDependencies.vite, '8.4.2');
  const lock = JSON.parse(source('package-lock.json'));
  assert.equal(lock.lockfileVersion, 3);
  assert.deepEqual(lock.packages[''].dependencies, manifest.dependencies);
  assert.deepEqual(lock.packages[''].devDependencies, manifest.devDependencies);
  assert.equal(lock.packages['node_modules/vite'].version, '8.4.2');
  assert.equal(lock.packages['node_modules/ws'].version, '8.23.2');
  assert.match(source('vite.config.mjs'), /fixtureEnvironment\(loadEnv/);
  assert.match(source('api.mjs'), /await validateStartup\(process.env\)/);
  assert.match(source('api.mjs'), /WebSocketServer/);
  for (const endpoint of ['/healthz', '/api/counters', '/api/test', '/api/ws']) {
    assert.ok(source('api.mjs').includes(endpoint));
  }
  assert.match(source('frontend.js'), /import.meta.hot.accept/);
  assert.match(source('acceptance-probe.mjs'), /before, after, evidence/);
  assert.match(source('acceptance-probe.mjs'), /operator-supplied-not-verified/);
});

test('local startup does not inspect; unsupported transports/wildcards/public addresses refuse', async () => {
  await validateStartup(example, () => assert.fail('local-only must not inspect'),
    () => assert.fail('local-only must not inspect Caddy'));
  for (const transport of ['socket', 'published', 'unix']) {
    await assert.rejects(validateStartup({ ...example, PRIVATE_DEV_TRANSPORT: transport }));
  }
  for (const bind of ['0.0.0.0', '::', '192.0.2.1', 'localhost', '::ffff:10.0.0.1']) {
    await assert.rejects(validateStartup({ ...example, BIND_ADDRESS: bind, PRIVATE_DEV_TRANSPORT: 'host_tcp' }));
  }
});

const hostEnvironment = () => ({ ...example, BIND_ADDRESS: '10.0.0.2', PRIVATE_DEV_TRANSPORT: 'host_tcp',
  PRIVATE_DEV_FRONTEND_APP: 'fixture-frontend', PRIVATE_DEV_API_APP: 'fixture-api',
  FRONTEND_CADDY_APP: 'fixture-frontend', API_CADDY_APP: 'fixture-api', PRIVATE_DEV_API_HOSTNAME: 'fixture-api.invalid' });
const caddyProtection = (bind = hostEnvironment().BIND_ADDRESS) => ({
  status: 'effective', pending_recovery: false, pending_provision: false,
  routes: [
    ['fixture-frontend', example.PRIVATE_DEV_HOSTNAME, example.FRONTEND_PORT],
    ['fixture-api', 'fixture-api.invalid', example.API_PORT],
  ].map(([app, hostname, port]) => ({ app, hostname, version: 1, intent: 'private',
    upstream: { transport: 'host_tcp', host: bind, port: Number(port) }, allowed_sources: ['100.64.0.0/10'] })),
});
const protection = app => ({ version: 1, app, status: 'protected', authoritative: true,
  observed_at: Math.floor(Date.now() / 1000), tombstone: false, pending_journal: false,
  policy: { purpose: 'caddy_host_backend', protocol: 'tcp',
    port: Number(app === 'fixture-frontend' ? example.FRONTEND_PORT : example.API_PORT),
    ingress_interface: 'fixture-overlay', allowed_sources: ['10.0.0.3/32'] },
  caller_identity: { address: '10.0.0.4', interface: 'fixture-bridge' } });

test('every startup inspects both exact endpoints and same root-reserved caller', async () => {
  const calls = [];
  const inspector = async app => { calls.push(app); return protection(app); };
  let routeChecks = 0;
  const caddyInspector = () => { routeChecks++; return caddyProtection(); };
  for (let attempt = 0; attempt < 2; attempt++) {
    const config = await validateStartup(hostEnvironment(), inspector, caddyInspector);
    assert.equal(config.requiresInspection, true);
  }
  assert.deepEqual(calls, ['fixture-frontend', 'fixture-api', 'fixture-frontend', 'fixture-api']);
  assert.equal(routeChecks, 2);
  for (const bind of ['100.64.0.2', '172.16.0.2', '192.168.0.2', 'fd00::2']) {
    assert.equal((await validateStartup({ ...hostEnvironment(), BIND_ADDRESS: bind }, inspector,
      () => caddyProtection(bind))).bind, bind);
  }
});

test('full-overlay plus LAN ingress is accepted for both protected endpoints', async () => {
  const routes = caddyProtection();
  routes.routes[0].allowed_sources = ['192.168.1.0/24', '100.64.0.0/10'];
  routes.routes[1].allowed_sources = ['100.64.0.0/10', '192.168.1.0/24'];
  const config = await validateStartup(hostEnvironment(), async app => protection(app), () => routes);
  assert.equal(config.requiresInspection, true);
});

test('both private effective route identities are required; public/recovery/missing/wrong routes refuse', async () => {
  const config = validateConfig(hostEnvironment());
  validateCaddyRoutes(config, caddyProtection());
  for (const flag of ['pending_recovery', 'pending_provision']) {
    assert.throws(() => validateCaddyRoutes(config, { ...caddyProtection(), [flag]: true }));
    const missing = caddyProtection();
    delete missing[flag];
    assert.throws(() => validateCaddyRoutes(config, missing));
  }
  for (const status of ['drift', 'unavailable']) {
    assert.throws(() => validateCaddyRoutes(config, { ...caddyProtection(), status }));
  }
  for (const mutate of [
    row => ({ ...row, intent: 'public' }), row => ({ ...row, app: 'other' }),
    row => ({ ...row, hostname: 'other.invalid' }), row => ({ ...row, version: 2 }),
    row => ({ ...row, upstream: { ...row.upstream, port: row.upstream.port + 1 } }),
    row => ({ ...row, upstream: { ...row.upstream, host: '10.0.0.9' } }),
    row => ({ ...row, upstream: { ...row.upstream, transport: 'edge_tcp' } }),
    row => ({ ...row, allowed_sources: [] }),
    row => ({ ...row, allowed_sources: ['10.0.0.9/32'] }),
    row => ({ ...row, allowed_sources: ['100.64.0.0/11', '192.168.1.0/24'] }),
  ]) {
    const report = caddyProtection();
    report.routes[1] = mutate(report.routes[1]);
    assert.throws(() => validateCaddyRoutes(config, report));
  }
  const duplicate = caddyProtection();
  duplicate.routes.push(duplicate.routes[0]);
  assert.throws(() => validateCaddyRoutes(config, duplicate));
  await assert.rejects(validateStartup(hostEnvironment(), async app => protection(app),
    async () => { throw new Error('Caddy unavailable'); }));
  await assert.rejects(validateStartup(hostEnvironment(), async app => protection(app), () => undefined));
  assert.throws(() => validateConfig({ ...hostEnvironment(), API_CADDY_APP: '' }));
  assert.throws(() => validateConfig({ ...hostEnvironment(), PRIVATE_DEV_API_HOSTNAME: example.PRIVATE_DEV_HOSTNAME }));
  assert.match(source('firewall-preflight.mjs'), /spawnSync\('\/usr\/local\/bin\/caddy-route', \['list', '--json'\]/);
});

test('inspection absence, drift, stale data, wrong ports and identities all refuse', async () => {
  const mutations = [
    report => ({ ...report, version: 2 }), report => ({ ...report, app: 'other' }),
    report => ({ ...report, status: 'drift' }), report => ({ ...report, status: 'unavailable' }),
    report => ({ ...report, authoritative: false }), report => ({ ...report, tombstone: true }),
    report => ({ ...report, pending_journal: true }),
    report => ({ ...report, observed_at: report.observed_at - 10 }),
    report => ({ ...report, observed_at: report.observed_at + 10 }),
    report => ({ ...report, policy: { ...report.policy, port: report.policy.port + 1 } }),
    report => ({ ...report, policy: { ...report.policy, purpose: 'overlay' } }),
    report => ({ ...report, policy: { ...report.policy, protocol: 'udp' } }),
    report => ({ ...report, policy: { ...report.policy, allowed_sources: [] } }),
    report => ({ ...report, caller_identity: null }),
    report => ({ ...report, caller_identity: { address: '10.0.0.5', interface: 'fixture-bridge' } }),
    report => ({ ...report, caller_identity: { address: '10.0.0.4', interface: 'other' } }),
  ];
  for (const mutate of mutations) {
    await assert.rejects(validateStartup(hostEnvironment(), async app => {
      const report = protection(app);
      return app === 'fixture-api' ? mutate(report) : report;
    }));
  }
  await assert.rejects(validateStartup(hostEnvironment(), async () => { throw new Error('CLI unavailable'); }));
  await assert.rejects(validateStartup(hostEnvironment(), async () => undefined));
  await assert.rejects(validateStartup({ ...hostEnvironment(), PRIVATE_DEV_API_APP: 'fixture-frontend' }));
  assert.match(source('firewall-preflight.mjs'), /spawnSync\('\/usr\/local\/sbin\/firewall-rule'/);
  assert.match(source('vite.config.mjs'), /await validateStartup/);
  assert.ok(source('api.mjs').indexOf('await validateStartup') < source('api.mjs').indexOf('createServer(('));
});

test('unrelated inherited HOSTNAME cannot override fixture hostname; explicit namespace wins', () => {
  const inherited = { HOSTNAME: 'unrelated-machine' };
  assert.equal(validateConfig(fixtureEnvironment(example, inherited)).hostname, example.PRIVATE_DEV_HOSTNAME);
  const explicit = { ...inherited, PRIVATE_DEV_HOSTNAME: 'override.invalid' };
  const nodeEnvironment = { ...example, ...explicit };
  assert.deepEqual(validateConfig(fixtureEnvironment(example, explicit)), validateConfig(nodeEnvironment));
  const { PRIVATE_DEV_HOSTNAME, ...missing } = example;
  assert.throws(() => validateConfig(fixtureEnvironment(missing, inherited)), /PRIVATE_DEV_HOSTNAME/);
});

const probeExample = Object.fromEntries(source('.probe.env.example').split('\n')
  .filter(line => line && !line.startsWith('#')).map(line => {
    const index = line.indexOf('=');
    return [line.slice(0, index), line.slice(index + 1)];
  }));

test('pure probe parser requires both observers, exact WS status and safe inputs', () => {
  assert.equal(parseProbe(probeExample).wsStatus, 101);
  for (const [key, value] of [
    ['FRONTEND_COUNTERS_BASE_URL', ''], ['COUNTERS_BASE_URL', ''],
    ['EXPECTED_WS_STATUS', ''], ['EXPECTED_WS_STATUS', '999'],
    ['PROBE_BASE_URL', 'https://user:password@fixture.invalid'],
    ['PROBE_BASE_URL', 'https://other.invalid'], ['PROBE_HTTP_PATHS', '//other.invalid'],
    ['PROBE_HTTP_STATUSES', '200'], ['PROBE_TIMEOUT_MS', '-1'],
    ['PROBE_HEADERS_JSON', '{"x-test":"bad\\r\\nheader"}'],
    ['PROBE_SOURCE_FAMILY', 'automatic'], ['PROBE_HTTP_UPSTREAM', 'ignored'],
  ]) assert.throws(() => parseProbe({ ...probeExample, [key]: value }), key);
});

const snapshot = (kind, instance = 'instance-a') => ({ instance,
  ...Object.fromEntries(counterKeys[kind].map(key => [key, 0])) });
const observations = () => ({ api: snapshot('api'), frontend: snapshot('frontend') });
const negative = (before, after, observed = { outcome: 'rejected', status: 403 }) => evaluateOutcome({
  kind: 'ws', expected: 'rejected', wsStatus: 403, observed, upstreamExpected: 'unchanged', before, after,
});

test('negative evidence requires unchanged independent API AND frontend observations', () => {
  assert.equal(negative(observations(), observations()).matches, true);
  for (const label of ['api', 'frontend']) {
    for (const bad of [undefined, { unavailable: true }, snapshot(label, 'restarted')]) {
      const after = { ...observations(), [label]: bad };
      assert.equal(negative(observations(), after).matches, false);
      assert.equal(negative(observations(), after).upstream, 'unknown');
    }
  }
  const after = observations();
  after.frontend.http++;
  const blind = negative(observations(), after);
  assert.equal(blind.evidence.api.upstream, 'unchanged');
  assert.equal(blind.evidence.frontend.upstream, 'invoked');
  assert.equal(blind.matches, false);
  const before = observations();
  before.frontend.upgrades = 1;
  assert.equal(negative(before, observations()).upstream, 'unknown');
  for (const status of [301, 404, 500]) {
    assert.equal(negative(observations(), observations(), { outcome: 'rejected', status }).matches, false);
  }
  assert.equal(negative(observations(), observations(), { outcome: 'transport-error' }).matches, false);
});

test('Vite instrumentation observes HTML/static/error HTTP and HMR upgrades without counting observations', () => {
  const httpServer = new EventEmitter();
  let middleware;
  frontendCountersPlugin().configureServer({ httpServer, middlewares: {
    use(handler) { middleware = handler; },
  } });
  let dispatched = 0;
  for (const url of ['/', '/frontend.js', '/not-found', '/api/test']) {
    middleware({ method: 'GET', url }, {}, () => { dispatched++; });
  }
  httpServer.emit('upgrade', { url: '/hmr' });
  const responses = [];
  for (let index = 0; index < 2; index++) {
    middleware({ method: 'GET', url: '/__fixture/frontend-counters' }, {
      writeHead(status) { assert.equal(status, 200); },
      end(body) { responses.push(JSON.parse(body)); },
    }, () => assert.fail('counter observer must terminate'));
  }
  assert.equal(dispatched, 4);
  assert.equal(responses[0].http, 4);
  assert.equal(responses[0].upgrades, 1);
  assert.deepEqual(responses[0], responses[1]);
  httpServer.emit('close');
  assert.equal(httpServer.listenerCount('upgrade'), 0);
});
