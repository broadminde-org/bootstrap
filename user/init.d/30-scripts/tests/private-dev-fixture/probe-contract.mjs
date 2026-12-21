export const counterKeys = {
  api: ['health', 'test', 'rejectedHttp', 'upgrades', 'rejectedUpgrades', 'connections', 'messages'],
  frontend: ['http', 'upgrades'],
};

export function parseProbe(env) {
  const required = name => {
    if (typeof env[name] !== 'string' || !env[name]) throw new Error(`${name} required`);
    return env[name];
  };
  const base = name => {
    const url = new URL(required(name));
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password ||
        url.pathname !== '/' || url.search || url.hash) throw new Error(`Invalid ${name}`);
    return url;
  };
  const path = value => {
    if (!value.startsWith('/') || value.startsWith('//') || value.includes('\\') ||
        /[\r\n#]/.test(value)) throw new Error('Invalid probe path');
    return value;
  };
  const status = value => {
    if (!/^[1-5]\d\d$/.test(value)) throw new Error('Invalid expected status');
    return Number(value);
  };
  const target = base('PROBE_BASE_URL');
  if (target.hostname !== required('PRIVATE_DEV_HOSTNAME')) throw new Error('Probe hostname mismatch');
  const observer = base('COUNTERS_BASE_URL');
  const frontendObserver = base('FRONTEND_COUNTERS_BASE_URL');
  const vantage = required('PROBE_VANTAGE');
  const source = required('PROBE_SOURCE');
  const family = required('PROBE_SOURCE_FAMILY');
  if (!['ipv4', 'ipv6'].includes(family)) throw new Error('Invalid source family');
  const timeoutValue = required('PROBE_TIMEOUT_MS');
  const timeout = Number(timeoutValue);
  if (!/^[1-9]\d*$/.test(timeoutValue) || timeout > 60000) throw new Error('Invalid timeout');
  const paths = required('PROBE_HTTP_PATHS').split(',').map(path);
  const statuses = required('PROBE_HTTP_STATUSES').split(',').map(status);
  const httpUpstream = required('PROBE_HTTP_UPSTREAM').split(',');
  const wsPath = path(required('PROBE_WS_PATH'));
  const wsExpected = required('PROBE_WS_EXPECT');
  const wsStatus = status(required('EXPECTED_WS_STATUS'));
  const upstreamExpected = required('PROBE_EXPECT_UPSTREAM');
  if (paths.length !== statuses.length || paths.length !== httpUpstream.length ||
      ![...httpUpstream, upstreamExpected].every(value => ['unchanged', 'invoked'].includes(value)) ||
      !['message', 'rejected'].includes(wsExpected) ||
      (wsExpected === 'message' ? wsStatus !== 101 : wsStatus === 101)) throw new Error('Invalid expected outcome');
  const headers = JSON.parse(required('PROBE_HEADERS_JSON'));
  if (!headers || Array.isArray(headers) || typeof headers !== 'object' ||
      !Object.entries(headers).every(([key, value]) => /^[!#$%&'*+.^_`|~\w-]+$/.test(key) &&
        typeof value === 'string' && !/[\r\n]/.test(value))) throw new Error('Invalid headers');
  return { target, observer, frontendObserver, vantage, source, family, timeout,
    paths, statuses, httpUpstream, wsPath, wsExpected, wsStatus, upstreamExpected, headers };
}

export function counterEvidence(kind, before, after) {
  const keys = counterKeys[kind];
  const valid = snapshot => snapshot && !snapshot.unavailable &&
    typeof snapshot.instance === 'string' && snapshot.instance.length > 0 &&
    keys.every(key => Number.isSafeInteger(snapshot[key]) && snapshot[key] >= 0);
  if (!valid(before) || !valid(after) || before.instance !== after.instance) {
    return { upstream: 'unknown', delta: null };
  }
  const delta = Object.fromEntries(keys.map(key => [key, after[key] - before[key]]));
  const values = Object.values(delta);
  return { delta, upstream: values.some(n => n < 0) ? 'unknown'
    : values.some(n => n > 0) ? 'invoked' : 'unchanged' };
}

export function evaluateOutcome({ kind, expected, wsStatus, observed, upstreamExpected, before, after }) {
  const evidence = Object.fromEntries(Object.keys(counterKeys).map(label =>
    [label, counterEvidence(label, before?.[label], after?.[label])]));
  const states = Object.values(evidence).map(value => value.upstream);
  const upstream = states.includes('unknown') ? 'unknown' : states.includes('invoked') ? 'invoked' : 'unchanged';
  const outcomeMatches = kind === 'http' ? observed.status === expected
    : observed.outcome === expected && observed.status === wsStatus;
  return { evidence, upstream, matches: outcomeMatches && upstream === upstreamExpected };
}
