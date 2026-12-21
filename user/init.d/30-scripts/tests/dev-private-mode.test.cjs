// Offline source-owned checks. No live routes, firewall, Docker, or services.
// Run only when execution is permitted: node --test dev-private-mode.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const test = require('node:test');

const scripts = path.resolve(__dirname, '../scripts');
const source = fs.readFileSync(path.join(scripts, 'dev'), 'utf8');

test('private refusal precedes startup hooks, steps, and port cleanup', () => {
  const refusal = source.indexOf('case "${DEV_PRIVATE_MODE:-}" in');
  assert.ok(refusal > source.indexOf('source "$PROJECT_DIR/.env"'));
  for (const operation of [
    'mkdir -p "$DEV_DIR"',
    'rm -f "$BACKEND_PORT_FILE"',
    'bash -c "$DEV_PRE_UP_CMD"',
    'bash "$DEVD_DIR/${step}.sh" up',
  ]) {
    assert.ok(source.indexOf(operation) > refusal, operation);
  }
});

test('up refuses before process dispatch, even with asserted preflight', () => {
  // Leave scratch to the host's user tmpfiles policy; never use global /tmp.
  const scratch = fs.mkdtempSync(path.join(os.homedir(), '.tmpdir/dev-private-test-'));
  const project = path.join(scratch, 'project');
  const bin = path.join(scratch, 'bin');
  fs.mkdirSync(project);
  fs.mkdirSync(bin);
  fs.writeFileSync(path.join(project, '.air.toml'), '');
  fs.mkdirSync(path.join(project, '.dev'));
  fs.writeFileSync(path.join(project, '.dev/backend.port'), '12345\n');
  fs.writeFileSync(path.join(project, '.dev/frontend.port'), '12346\n');
  const calls = path.join(scratch, 'calls');
  for (const command of ['bash', 'docker', 'pm2', 'npm', 'caddy-route', 'firewall-rule']) {
    fs.writeFileSync(path.join(bin, command), '#!/bin/sh\nprintf "%s\\n" "$0" >> "$TEST_CALLS"\nexit 99\n', { mode: 0o700 });
  }
  for (const action of ['up']) {
    for (const mode of ['1', 'true', 'invalid']) {
      // Exercise trusted project configuration overriding an inherited legacy
      // setting. Sourcing .env can execute commands; this guard is not a sandbox.
      fs.writeFileSync(path.join(project, '.env'), `DEV_PRIVATE_MODE=${mode}\nDEV_PRE_UP_CMD='pm2 start forbidden'\nDEV_PRIVATE_PREFLIGHT_OK=1\n`);
      const result = spawnSync('/bin/bash', [path.join(scripts, 'dev'), action], {
        cwd: project,
        encoding: 'utf8',
        env: { PATH: `${bin}:/usr/bin:/bin`, HOME: os.homedir(), TEST_CALLS: calls, DEV_PRIVATE_MODE: '0' },
      });
      assert.ifError(result.error);
      assert.equal(result.status, 1, result.stderr);
      assert.match(result.stderr, /private transport.*continuous backend protection/);
      assert.match(result.stderr, /preflight assertions cannot authorize startup/);
      assert.equal(fs.existsSync(calls), false);
      assert.equal(fs.readFileSync(path.join(project, '.dev/backend.port'), 'utf8'), '12345\n');
      assert.equal(fs.readFileSync(path.join(project, '.dev/frontend.port'), 'utf8'), '12346\n');
    }
  }
});

test('inherited private mode refuses up without project .env', () => {
  const scratch = fs.mkdtempSync(path.join(os.homedir(), '.tmpdir/dev-private-inherited-'));
  const project = path.join(scratch, 'project');
  const bin = path.join(scratch, 'bin');
  fs.mkdirSync(project);
  fs.mkdirSync(bin);
  fs.writeFileSync(path.join(project, '.air.toml'), '');
  const calls = path.join(scratch, 'calls');
  for (const command of ['bash', 'docker', 'pm2', 'npm', 'caddy-route', 'firewall-rule']) {
    fs.writeFileSync(path.join(bin, command), '#!/bin/sh\nprintf "%s\\n" "$0" >> "$TEST_CALLS"\nexit 99\n', { mode: 0o700 });
  }
  assert.equal(fs.existsSync(path.join(project, '.env')), false);
  for (const action of ['up']) {
    for (const mode of ['1', 'true', 'invalid']) {
      const result = spawnSync('/bin/bash', [path.join(scripts, 'dev'), action], {
        cwd: project,
        encoding: 'utf8',
        env: {
          PATH: `${bin}:/usr/bin:/bin`, HOME: os.homedir(), TEST_CALLS: calls,
          DEV_PRIVATE_MODE: mode, DEV_PRIVATE_PREFLIGHT_OK: '1',
          DEV_PRE_UP_CMD: 'pm2 start forbidden',
        },
      });
      assert.ifError(result.error);
      assert.equal(result.status, 1, result.stderr);
      assert.match(result.stderr, /private transport.*continuous backend protection/);
      assert.match(result.stderr, /preflight assertions cannot authorize startup/);
      assert.equal(fs.existsSync(calls), false);
      assert.equal(fs.existsSync(path.join(project, '.dev')), false);
    }
  }
});

test('legacy unset, 0, and false dispatch startup only to isolated stubs', () => {
  const scratch = fs.mkdtempSync(path.join(os.homedir(), '.tmpdir/dev-legacy-dispatch-'));
  const isolatedScripts = path.join(scratch, 'scripts');
  const bin = path.join(scratch, 'bin');
  fs.mkdirSync(path.join(isolatedScripts, 'dev.d'), { recursive: true });
  fs.mkdirSync(bin);
  // Copy only the runner. No real startup step or shared helper is available.
  fs.writeFileSync(path.join(isolatedScripts, 'dev'), source);
  fs.writeFileSync(path.join(isolatedScripts, 'dev.d/common.sh'),
    'log() { :; }\nfail() { printf "%s\\n" "$*" >&2; }\nhas_compose() { return 1; }\n');
  fs.writeFileSync(path.join(bin, 'bash'),
    '#!/bin/sh\nprintf "%s %s\\n" "${1##*/}" "${2:-}" >> "$TEST_CALLS"\n', { mode: 0o700 });
  fs.writeFileSync(path.join(bin, 'hostname'), '#!/bin/sh\nprintf "fixture\\n"\n', { mode: 0o700 });
  for (const command of ['docker', 'pm2', 'npm', 'caddy-route', 'firewall-rule', 'iptables', 'ip6tables', 'nft', 'ufw', 'firewall-cmd']) {
    fs.writeFileSync(path.join(bin, command),
      '#!/bin/sh\nprintf "%s\\n" "$0" >> "$TEST_FORBIDDEN"\nexit 99\n', { mode: 0o700 });
  }
  for (const action of ['up']) {
    for (const mode of [undefined, '0', 'false']) {
      const project = path.join(scratch, `${action}-${mode ?? 'unset'}`);
      fs.mkdirSync(project);
      fs.writeFileSync(path.join(project, '.air.toml'), '');
      const calls = path.join(project, 'calls');
      const forbidden = path.join(project, 'forbidden');
      const env = {
        PATH: `${bin}:/usr/bin:/bin`, HOME: scratch,
        TEST_CALLS: calls, TEST_FORBIDDEN: forbidden,
        DEV_PRE_UP_CMD: 'fixture-pre-up',
      };
      if (mode !== undefined) env.DEV_PRIVATE_MODE = mode;
      const result = spawnSync('/bin/bash', [path.join(isolatedScripts, 'dev'), action], {
        cwd: project, encoding: 'utf8', env,
      });
      assert.ifError(result.error);
      assert.equal(result.status, 0, result.stderr);
      assert.doesNotMatch(result.stderr, /DEV_PRIVATE_MODE startup is unsupported/);
      assert.equal(fs.readFileSync(calls, 'utf8'), [
        '-c fixture-pre-up',
        `10-infra.sh ${action}`,
        '40-air.sh up', '42-uv.sh up', '45-backend.sh up', '50-vite.sh up', '',
      ].join('\n'));
      assert.equal(fs.existsSync(forbidden), false);
    }
  }
});

test('Linux project detection honors configured frontend and custom backend', () => {
  const start = source.indexOf('if [[ -f "$PROJECT_DIR/.env" ]]');
  const end = source.indexOf('# Refuse before hooks');
  assert.ok(start > 0 && end > start);
  const scratch = fs.mkdtempSync(path.join(os.homedir(), '.tmpdir/dev-detection-'));
  for (const kind of ['relative-frontend', 'absolute-frontend', 'custom-backend']) {
    const project = path.join(scratch, kind);
    fs.mkdirSync(project);
    if (kind === 'custom-backend') {
      fs.writeFileSync(path.join(project, '.env'), 'DEV_BACKEND_CMD=fixture-backend\n');
    } else {
      const frontend = path.join(project, 'ui');
      fs.mkdirSync(frontend);
      fs.writeFileSync(path.join(frontend, 'package.json'), '{}');
      fs.writeFileSync(path.join(project, '.env'), `FRONTEND_DIR='${kind === 'absolute-frontend' ? frontend : 'ui'}'\n`);
    }
    const result = spawnSync('/bin/bash', ['-c', source.slice(start, end)], {
      encoding: 'utf8', env: { PATH: '/usr/bin:/bin', PROJECT_DIR: project },
    });
    assert.ifError(result.error);
    assert.equal(result.status, 0, result.stderr);
  }
});

test('legacy startup has an explicit bypass and no route/firewall mutation commands', () => {
  assert.match(source, /""\|0\|false\) ;;/);
  // Inspect every dispatched source step without executing ordinary startup.
  const files = ['dev', ...['10-infra', '40-air', '42-uv', '45-backend', '50-vite'].map(name => `dev.d/${name}.sh`)];
  for (const file of files) {
    const executableLines = fs.readFileSync(path.join(scripts, file), 'utf8')
      .split('\n').filter(line => !/^\s*#/.test(line)).join('\n');
    assert.doesNotMatch(executableLines, /\b(?:caddy-route|firewall-rule|iptables|ip6tables|nft|ufw|firewall-cmd)\b/, file);
  }
});

test('status probes the configured frontend bind with safe positional arguments', () => {
  const scratch = fs.mkdtempSync(path.join(os.homedir(), '.tmpdir/dev-status-'));
  const bin = path.join(scratch, 'bin');
  fs.mkdirSync(bin);
  const calls = path.join(scratch, 'calls');
  fs.writeFileSync(path.join(bin, 'bash'),
    '#!/bin/sh\nprintf "%s:%s\\n" "$4" "$5" >> "$TEST_CALLS"\n', { mode: 0o700 });
  const start = source.indexOf('  vite_probe_host=');
  const end = source.indexOf('\n\n', start);
  assert.ok(start > 0 && end > start);
  for (const [bind, expected] of [['192.0.2.10', '192.0.2.10'], ['::', 'localhost'], ['0.0.0.0', 'localhost']]) {
    const result = spawnSync('/bin/bash', ['-c', `vite_port=5173; ${source.slice(start, end)}; $vite_up`], {
      encoding: 'utf8', env: { PATH: `${bin}:/usr/bin:/bin`, FRONTEND_DEV_HOST: bind, TEST_CALLS: calls },
    });
    assert.equal(result.status, 0, result.stderr);
    assert.equal(fs.readFileSync(calls, 'utf8').trim().split('\n').at(-1), `${expected}:5173`);
  }
});
