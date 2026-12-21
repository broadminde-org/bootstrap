import { spawnSync } from 'node:child_process';
import { isIP } from 'node:net';
import { validateConfig } from './config.mjs';
import { userInfo } from 'node:os';
import { join } from 'node:path';

function inspect(app) {
  const result = spawnSync('/usr/local/sbin/firewall-rule', ['inspect', app, '--json'], {
    timeout: 5000, maxBuffer: 65536, encoding: 'utf8',
    env: { PATH: '/usr/bin:/bin', LANG: 'C' },
  });
  if (result.error || result.status !== 0 || result.signal) {
    throw new Error('Live firewall inspector unavailable');
  }
  return JSON.parse(result.stdout);
}

function inspectCaddy() {
  const home = userInfo().homedir;
  const result = spawnSync('/usr/local/bin/caddy-route', ['list', '--json'], {
    timeout: 5000, maxBuffer: 1048576, encoding: 'utf8',
    env: { HOME: home, PATH: '/usr/local/bin:/usr/bin:/bin', LANG: 'C' },
  });
  if (result.error || result.status !== 0 || result.signal) throw new Error('Live Caddy inspector unavailable');
  return JSON.parse(result.stdout);
}

export function validateCaddyRoutes(config, report) {
  if (report?.status !== 'effective' || report.pending_recovery !== false ||
      report.pending_provision !== false || !Array.isArray(report.routes)) {
    throw new Error('Effective private Caddy routes unavailable or pending recovery; startup refused');
  }
  const expected = [
    [config.frontendCaddyApp, config.hostname, config.frontendPort],
    [config.apiCaddyApp, config.apiHostname, config.apiPort],
  ];
  const peers = [];
  for (const [app, hostname, port] of expected) {
    const rows = report.routes.filter(row => row?.app === app);
    const row = rows[0];
    if (rows.length !== 1 || row.intent !== 'private' || row.hostname !== hostname ||
        row.version !== 1 || row.upstream?.transport !== 'host_tcp' ||
        row.upstream.host !== config.bind || row.upstream.port !== port ||
        !Array.isArray(row.allowed_sources) || !row.allowed_sources.length ||
        !row.allowed_sources.every(value => typeof value === 'string' && value.length > 0) ||
        new Set(row.allowed_sources).size !== row.allowed_sources.length) {
      throw new Error('Exact private hostname/app/host-TCP port reservation missing; startup refused');
    }
    peers.push([...row.allowed_sources].sort());
  }
  if (JSON.stringify(peers[0]) !== JSON.stringify(peers[1])) {
    throw new Error('Frontend/API private route peer allowlists differ; startup refused');
  }
}

// Injection is for source-owned unit tests only; runtime always uses the fixed CLI.
export async function validateStartup(env, inspector = inspect, caddyInspector = inspectCaddy) {
  const config = validateConfig(env);
  if (!config.requiresInspection) return config;
  const requestedAt = Math.floor(Date.now() / 1000);
  let reports;
  try {
    reports = await Promise.all([inspector(config.frontendApp), inspector(config.apiApp)]);
  } catch {
    throw new Error('Live firewall inspection failed; startup refused');
  }
  const now = Math.floor(Date.now() / 1000);
  const apps = [config.frontendApp, config.apiApp];
  const ports = [config.frontendPort, config.apiPort];
  for (const [index, report] of reports.entries()) {
    const policy = report?.policy;
    const caller = report?.caller_identity;
    if (report?.version !== 1 || report.app !== apps[index] || report.status !== 'protected' ||
        report.authoritative !== true || report.tombstone !== false || report.pending_journal !== false ||
        !Number.isSafeInteger(report.observed_at) || report.observed_at < requestedAt ||
        report.observed_at > now + 1 || now - report.observed_at > 5 ||
        policy?.purpose !== 'caddy_host_backend' || policy.protocol !== 'tcp' || policy.port !== ports[index] ||
        typeof policy.ingress_interface !== 'string' || !policy.ingress_interface ||
        !Array.isArray(policy.allowed_sources) || !policy.allowed_sources.length ||
        !policy.allowed_sources.every(source => typeof source === 'string' && source.length > 0) ||
        !caller || typeof caller.address !== 'string' || !isIP(caller.address) ||
        ['0.0.0.0', '::'].includes(caller.address) || typeof caller.interface !== 'string' || !caller.interface) {
      throw new Error('Missing fresh authoritative exact-port Caddy protection; startup refused');
    }
  }
  if (reports[0].caller_identity.address !== reports[1].caller_identity.address ||
      reports[0].caller_identity.interface !== reports[1].caller_identity.interface) {
    throw new Error('Frontend/API root-reserved caller identity mismatch; startup refused');
  }
  let caddyReport;
  try { caddyReport = await caddyInspector(); }
  catch { throw new Error('Live private Caddy inspection failed; startup refused'); }
  validateCaddyRoutes(config, caddyReport);
  if (reports.some(report => Math.floor(Date.now() / 1000) - report.observed_at > 5)) {
    throw new Error('Firewall inspection expired during Caddy inspection; startup refused');
  }
  // Point-in-time inspection only: no promise of continuous protection after startup.
  return config;
}
