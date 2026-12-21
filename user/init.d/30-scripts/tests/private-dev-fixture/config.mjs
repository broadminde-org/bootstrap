import { isIP } from 'node:net';

export function fixtureEnvironment(fileValues, inheritedValues) {
  // Matches Node --env-file: explicit inherited values win; HOSTNAME is unused.
  return { ...fileValues, ...inheritedValues };
}

export function port(value, name) {
  if (!/^[1-9]\d*$/.test(value ?? '') || Number(value) > 65535) {
    throw new Error(`${name} must be an explicit TCP port`);
  }
  return Number(value);
}

export function validateConfig(env) {
  const hostname = env.PRIVATE_DEV_HOSTNAME;
  if (typeof hostname !== 'string' || hostname.length > 253 ||
      !hostname.split('.').every(label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label))) {
    throw new Error('PRIVATE_DEV_HOSTNAME must be an explicit canonical DNS hostname');
  }
  const bind = env.BIND_ADDRESS ?? '127.0.0.1';
  const loopback = bind === '::1' || (isIP(bind) === 4 && bind.startsWith('127.'));
  const octets = bind.split('.').map(Number);
  const privateAddress = isIP(bind) === 4
    ? octets[0] === 10 || (octets[0] === 172 && octets[1] >= 16 && octets[1] <= 31) ||
      (octets[0] === 192 && octets[1] === 168) || (octets[0] === 100 && octets[1] >= 64 && octets[1] <= 127)
    : isIP(bind) === 6 && /^f[cd]/i.test(bind);
  const transport = env.PRIVATE_DEV_TRANSPORT ?? 'local';
  if (!['local', 'host_tcp'].includes(transport)) throw new Error('Unsupported private transport');
  if (!loopback && !(privateAddress && transport === 'host_tcp')) {
    throw new Error('Non-loopback startup unsupported: live verified firewall contract pending');
  }
  const frontendPort = port(env.FRONTEND_PORT, 'FRONTEND_PORT');
  const apiPort = port(env.API_PORT, 'API_PORT');
  if (frontendPort === apiPort) throw new Error('Frontend and API ports must differ');
  const hmrPort = port(env.HMR_CLIENT_PORT, 'HMR_CLIENT_PORT');
  if (env.HMR_PROTOCOL !== 'wss' || hmrPort !== 443) {
    throw new Error('HMR requires explicit wss and client port 443');
  }
  const config = { hostname, bind, frontendPort, apiPort, hmrPort, hmrProtocol: env.HMR_PROTOCOL };
  if (!loopback) {
    const frontendApp = env.PRIVATE_DEV_FRONTEND_APP;
    const apiApp = env.PRIVATE_DEV_API_APP;
    if (![frontendApp, apiApp].every(app => typeof app === 'string' && /^[a-z][a-z0-9-]{0,47}$/.test(app)) ||
        frontendApp === apiApp) throw new Error('Distinct explicit frontend/API policy app IDs required');
    Object.assign(config, { requiresInspection: true, frontendApp, apiApp });
    const frontendCaddyApp = env.FRONTEND_CADDY_APP;
    const apiCaddyApp = env.API_CADDY_APP;
    const apiHostname = env.PRIVATE_DEV_API_HOSTNAME;
    if (![frontendCaddyApp, apiCaddyApp].every(app => typeof app === 'string' && /^[a-z][a-z0-9-]{0,47}$/.test(app)) ||
        frontendCaddyApp === apiCaddyApp) throw new Error('Distinct explicit frontend/API Caddy app IDs required');
    if (typeof apiHostname !== 'string' || apiHostname.length > 253 || apiHostname === hostname ||
        !apiHostname.split('.').every(label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label))) {
      throw new Error('Distinct canonical PRIVATE_DEV_API_HOSTNAME required');
    }
    Object.assign(config, { frontendCaddyApp, apiCaddyApp, apiHostname });
  }
  return config;
}

export function viteOptions(config) {
  const address = config.bind.includes(':') ? `[${config.bind}]` : config.bind;
  const target = `http://${address}:${config.apiPort}`;
  return {
    server: {
      host: config.bind,
      port: config.frontendPort,
      strictPort: true,
      allowedHosts: [config.hostname],
      hmr: { protocol: config.hmrProtocol, host: config.hostname, clientPort: config.hmrPort },
      proxy: {
        '/healthz': { target },
        '/api': { target, ws: true },
      },
    },
  };
}
