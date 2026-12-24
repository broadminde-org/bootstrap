import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import { isIP } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

function liveInspection(app) {
  const result = spawnSync('/usr/local/sbin/firewall-rule', ['inspect', app, '--json'],
    { encoding: 'utf8', timeout: 6000, maxBuffer: 65536 });
  if (result.error?.code === 'ENOENT' || result.error?.code === 'EACCES') {
    throw new Error('firewall-rule must be installed and executable by an operator via root-tier 62-firewall-rule before private startup; installation alone does not prove protection');
  }
  if (result.error || result.status !== 0) throw new Error('live protection inspection unavailable');
  return JSON.parse(result.stdout);
}

function liveRoutes() {
  const result = spawnSync('/usr/local/bin/caddy-route', ['list', '--json'],
    { encoding: 'utf8', timeout: 15000, maxBuffer: 65536 });
  if (result.error || result.status !== 0) throw new Error('effective private Caddy inspection unavailable');
  return JSON.parse(result.stdout);
}

export function preflight(env, project, inspect = liveInspection, routes = liveRoutes) {
  if (env.DEV_PRIVATE_TRANSPORT !== 'host_tcp') throw new Error('unsupported private transport');
  if (env.DEV_INFRA_SERVICES?.trim() || env.DEV_BACKEND_CMD ||
      ['.air.toml', 'backend/.air.toml', 'pyproject.toml', 'backend/pyproject.toml']
        .some(name => fs.existsSync(path.join(project, name)))) {
    throw new Error('private runner supports frontend-only startup; provision API/infra separately');
  }
  const hostname = env.DEV_PRIVATE_HOSTNAME;
  if (!hostname || hostname.length > 253 || isIP(hostname) !== 0 || !hostname.includes('.') ||
      !hostname.split('.').every(label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label))) {
    throw new Error('explicit canonical DEV_PRIVATE_HOSTNAME required');
  }
  const bind = env.FRONTEND_DEV_HOST;
  if (isIP(bind ?? '') !== 4 || bind === '0.0.0.0' || bind.startsWith('127.')) {
    throw new Error('host_tcp requires an explicit non-loopback IPv4 bind; socket/publication unsupported');
  }
  const port = env.FRONTEND_PORT;
  const app = env.DEV_PRIVATE_FIREWALL_APP;
  const routeApp = env.DEV_PRIVATE_ROUTE_APP;
  if (!/^[1-9]\d*$/.test(port ?? '') || Number(port) > 65535 ||
      !/^[a-z][a-z0-9_-]{0,47}$/.test(app ?? '') ||
      !/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$/.test(routeApp ?? '')) {
    throw new Error('explicit pinned frontend port, firewall app and private route app required');
  }
  const requestedAt = Math.floor(Date.now() / 1000);
  const report = inspect(app);
  const now = Math.floor(Date.now() / 1000);
  if (report?.version !== 1 || report.app !== app || report.status !== 'protected' || report.authoritative !== true ||
      report.tombstone !== false || report.pending_journal !== false ||
      !Number.isSafeInteger(report.observed_at) || report.observed_at < requestedAt ||
      report.observed_at > now + 1 || now - report.observed_at > 5 ||
      report.policy?.purpose !== 'caddy_host_backend' || report.policy.protocol !== 'tcp' ||
      report.policy.port !== Number(port) || !report.caller_identity ||
      isIP(report.caller_identity.address ?? '') === 0 || !report.caller_identity.interface) {
    throw new Error('exact live Caddy-only backend protection is absent, drifted or unsupported');
  }
  const config = routes();
  const rows = Array.isArray(config?.routes) ? config.routes.filter(row => row?.app === routeApp) : [];
  const route = rows[0];
  if (config?.status !== 'effective' || config.pending_recovery !== false || config.pending_provision !== false ||
      rows.length !== 1 || route?.version !== 1 || route.intent !== 'private' || route.hostname !== hostname ||
      route.upstream?.transport !== 'host_tcp' || route.upstream.host !== bind ||
      route.upstream.port !== Number(port) || !Array.isArray(route.allowed_sources) ||
      !route.allowed_sources.includes('100.64.0.0/10')) {
    throw new Error('matching effective gated Caddy route must precede backend startup');
  }
  if (Math.floor(Date.now() / 1000) - report.observed_at > 5) {
    throw new Error('firewall inspection expired during Caddy inspection');
  }
  return { hostname, bind, port: Number(port), app };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    preflight(process.env, process.argv[2]);
  } catch (error) {
    console.error(`Error: private transport or continuous backend protection preflight failed: ${error.message}`);
    console.error('Cached status and preflight assertions cannot authorize startup. Operator lifecycle acceptance remains required.');
    process.exitCode = 1;
  }
}
