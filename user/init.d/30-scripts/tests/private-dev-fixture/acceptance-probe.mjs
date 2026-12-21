import WebSocket from 'ws';
import { parseProbe, evaluateOutcome, counterKeys } from './probe-contract.mjs';
const { target, observer, frontendObserver, vantage, source, family, timeout,
  paths, statuses, httpUpstream, wsPath, wsExpected, wsStatus, upstreamExpected, headers } = parseProbe(process.env);

async function counterSnapshot(kind, base, endpoint) {
  try {
    const response = await fetch(new URL(endpoint, base), {
      redirect: 'manual', signal: AbortSignal.timeout(timeout),
    });
    if (response.status !== 200) return { unavailable: true, status: response.status };
    const value = await response.json();
    const keys = counterKeys[kind];
    if (typeof value.instance !== 'string' || !keys.every(key => Number.isSafeInteger(value[key]) && value[key] >= 0)) {
      return { unavailable: true, error: 'invalid-counter-schema' };
    }
    return value;
  } catch { return { unavailable: true, error: 'counter-observation-failed' }; }
}
async function counters() {
  const [api, frontend] = await Promise.all([
    counterSnapshot('api', observer, '/api/counters'),
    counterSnapshot('frontend', frontendObserver, '/__fixture/frontend-counters'),
  ]);
  return { api, frontend };
}
function websocket() {
  return new Promise(resolve => {
    const url = new URL(wsPath, target);
    url.protocol = target.protocol === 'https:' ? 'wss:' : 'ws:';
    const socket = new WebSocket(url, { headers, handshakeTimeout: timeout, maxPayload: 65536 });
    let done = false;
    const finish = outcome => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      socket.terminate();
      resolve(outcome);
    };
    const timer = setTimeout(() => finish({ outcome: 'timeout' }), timeout);
    socket.on('open', () => socket.send('acceptance-counter'));
    socket.on('message', () => finish({ outcome: 'message', status: 101 }));
    socket.on('unexpected-response', (_request, response) => {
      response.resume();
      finish({ outcome: 'rejected', status: response.statusCode });
    });
    socket.on('error', () => finish({ outcome: 'transport-error' }));
    socket.on('close', () => finish({ outcome: 'closed-without-message' }));
  });
}
async function record(kind, requestPath, expected, upstreamExpected, operation) {
  const before = await counters();
  const timestamp = new Date().toISOString();
  const observed = await operation();
  const after = await counters();
  const { evidence, upstream, matches } = evaluateOutcome({ kind, expected, wsStatus,
    observed, upstreamExpected, before, after });
  console.log(JSON.stringify({ timestamp, completed: new Date().toISOString(), vantage,
    source, family, identityEvidence: 'operator-supplied-not-verified', kind, path: requestPath,
    expected, expectedWsStatus: kind === 'ws' ? wsStatus : undefined,
    observed, upstreamExpected, upstream, before, after, evidence, matches,
    isolationRequired: 'No concurrent requests or instance restart during observation' }));
  if (!matches) process.exitCode = 1;
}
for (const [index, requestPath] of paths.entries()) {
  await record('http', requestPath, statuses[index], httpUpstream[index], async () => {
    try {
      const response = await fetch(new URL(requestPath, target), {
        headers, redirect: 'manual', signal: AbortSignal.timeout(timeout),
      });
      await response.body?.cancel();
      return { status: response.status };
    } catch { return { outcome: 'transport-error' }; }
  });
}
await record('ws', wsPath, wsExpected, upstreamExpected, websocket);
