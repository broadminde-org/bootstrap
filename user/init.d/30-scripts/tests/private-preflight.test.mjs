import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { preflight } from '../scripts/dev.d/private-preflight.mjs';

const scratch = path.join(os.homedir(), '.tmpdir');
mkdirSync(scratch, { recursive: true, mode: 0o700 });
const project = mkdtempSync(path.join(scratch, 'private-preflight-'));
const env = {
  DEV_PRIVATE_TRANSPORT: 'host_tcp', DEV_PRIVATE_HOSTNAME: 'fixture.invalid',
  FRONTEND_DEV_HOST: '192.0.2.10', FRONTEND_PORT: '5173', DEV_PRIVATE_FIREWALL_APP: 'fixture-web',
  DEV_PRIVATE_ROUTE_APP: 'fixture-web',
};
const routes = {
  status: 'effective', pending_recovery: false, pending_provision: false,
  routes: [{ version: 1, app: 'fixture-web', intent: 'private', hostname: 'fixture.invalid',
    allowed_sources: ['100.64.0.0/10'], upstream: { transport: 'host_tcp', host: '192.0.2.10', port: 5173 } }],
};
const report = {
  version: 1, get observed_at() { return Math.floor(Date.now() / 1000); },
  app: 'fixture-web', status: 'protected', authoritative: true, tombstone: false, pending_journal: false,
  policy: { purpose: 'caddy_host_backend', protocol: 'tcp', port: 5173 },
  caller_identity: { address: '192.0.2.20', interface: 'fixture-bridge' },
};

test('requires exact live protection, not a cached or caller assertion', () => {
  assert.equal(preflight(env, project, () => report, () => routes).port, 5173);
  for (const changed of [
    { status: 'drift' }, { status: 'unavailable' }, { authoritative: false },
    { tombstone: true }, { pending_journal: true }, { pending_journal: undefined }, { caller_identity: null },
    { version: undefined }, { version: 2 }, { observed_at: undefined },
    { observed_at: Math.floor(Date.now() / 1000) - 10 },
    { observed_at: Math.floor(Date.now() / 1000) + 10 },
    { policy: { ...report.policy, port: 5174 } },
  ]) assert.throws(() => preflight(env, project, () => ({ ...report, ...changed }), () => routes));
});
test('effective private route identity and upstream are mandatory', () => {
  for (const changed of [{ status: 'drift' }, { pending_provision: true }, { pending_recovery: true },
    { pending_provision: undefined }, { pending_recovery: null },
    { routes: [routes.routes[0], routes.routes[0]] },
    { routes: [{ ...routes.routes[0], version: undefined }] },
    { routes: [{ ...routes.routes[0], intent: 'public' }] },
    { routes: [{ ...routes.routes[0], allowed_sources: [] }] },
    { routes: [{ ...routes.routes[0], allowed_sources: ['10.0.0.9/32'] }] },
    { routes: [{ ...routes.routes[0], allowed_sources: ['100.64.0.0/11', '192.168.1.0/24'] }] },
    { routes: [{ ...routes.routes[0], upstream: { ...routes.routes[0].upstream, port: 5174 } }] }]) {
    assert.throws(() => preflight(env, project, () => report, () => ({ ...routes, ...changed })));
  }
});
test('full-overlay ingress permits additional LAN sources', () => {
  const route = { ...routes.routes[0], allowed_sources: ['192.168.1.0/24', '100.64.0.0/10'] };
  assert.equal(preflight(env, project, () => report,
    () => ({ ...routes, routes: [route] })).port, 5173);
});
test('numeric IP hostnames fail before inspection', () => {
  for (const hostname of ['192.0.2.20', '2001:db8::1']) {
    assert.throws(() => preflight({ ...env, DEV_PRIVATE_HOSTNAME: hostname }, project,
      () => { throw new Error('must not inspect'); }), /canonical DEV_PRIVATE_HOSTNAME/);
  }
});
test('firewall observation must remain fresh after Caddy inspection', () => {
  const original = Date.now;
  let clock = 100000;
  Date.now = () => clock;
  try {
    assert.throws(() => preflight(env, project, () => ({ ...report, observed_at: 100 }), () => {
      clock += 6000;
      return routes;
    }), /expired/);
  } finally {
    Date.now = original;
  }
});
test('unsupported transport and broad binds fail before inspection', () => {
  for (const changed of [{ DEV_PRIVATE_TRANSPORT: 'socket' }, { FRONTEND_DEV_HOST: '0.0.0.0' },
    { FRONTEND_PORT: '0' }, { DEV_PRIVATE_FIREWALL_APP: '../escape' }]) {
    assert.throws(() => preflight({ ...env, ...changed }, project, () => { throw new Error('must not inspect'); }));
  }
});
test('generic backend and infrastructure startup are not silently made private', () => {
  assert.throws(() => preflight({ ...env, DEV_INFRA_SERVICES: 'database' }, project, () => report));
  assert.throws(() => preflight({ ...env, DEV_BACKEND_CMD: 'uncontrolled' }, project, () => report));
  writeFileSync(path.join(project, '.air.toml'), '');
  assert.throws(() => preflight(env, project, () => report));
});
