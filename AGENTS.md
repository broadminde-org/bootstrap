# AGENTS.md — bootstrap

Host provisioning for fresh Debian/Ubuntu cloud VPSes. Two tiers, each an
`init.sh` + `init.d/` numbered-step system:

| Tier | Runs as | Runner | Purpose |
|------|---------|--------|---------|
| root | root (via `sudo`) | `./init.sh` | Host provisioning: apt, packages, deploy user, groups, sudo, SSH hardening, ufw, fail2ban, Docker, KVM, CrowdSec |
| user | deploy user (NOT root) | `./user/init.sh` | Per-user tooling into `$HOME`: uv/Python, Go, Node, kilo CLI, direnv, scripts, Caddy context |

Privilege separation is strict and enforced: the root runner refuses non-root,
the user runner refuses root. A step that needs root belongs in `init.d/`;
a step that touches `$HOME` belongs in `user/init.d/`. Never mix.

Chat LLM sessions must never execute privilege escalation, including `sudo`
or an equivalent direct or indirect mechanism. Root-tier commands in this
document are manual operator commands. When root access is required, give the
user exact commands to run, their working directory, expected result, and
non-privileged verification steps where possible.

## Step format (`init.d/`)

```
init.d/
  NN-name.sh            # flat-file step (rare — only for single self-contained scripts)
  NN-name/              # directory step (the norm)
    run.sh              # entry point — REQUIRED
    .requires           # optional: one capability per line (see below)
    packages.txt        # supporting files: templates, lists, snippets, assets
    ...
  NN-name.disabled/     # .disabled suffix → always skipped by the runner
  lib/                  # shared helpers — NOT a step (no numeric prefix)
    conf.sh             #   unified config reader (both tiers source this)
    common.sh           #   root check + DEBIAN_FRONTEND/NEEDRESTART exports
                        #   + env_file_value (parsed repo-root .env reads)
    env.sh              #   EE_ROOT + toolchain version pins
    user.sh             #   require_deploy_user: DEPLOY_USER resolution for
                        #   steps that act on the deploy account
```

Rules:

- **Numeric prefix `NN-`** determines execution order. Leave gaps (01, 05, 10,
  20…) for future insertion.
- Directory steps run with `cd` into their own directory — reference
  supporting files via `"$(dirname "$0")/..."` or relative paths.
- Every step: `#!/usr/bin/env bash`, `set -euo pipefail`, **idempotent**,
  **non-interactive**. Root-tier steps source `../lib/common.sh` (enforces
  root + apt non-interactive); user-tier steps source `../lib/common.sh`
  (enforces non-root + loads config + exports version pins).
- Fail loudly: non-zero exit on error. The root runner stops at the first
  failed step; the user runner collects failures and reports them at the end.

## `.requires` and `bootstrap.conf.yml`

Capabilities gate **provisioning, not runtime state** — disabling a
capability stops its steps from running but never uninstalls anything.

- A step with **no `.requires`** always runs.
- A step with `.requires` (one capability name per line, `#` comments and
  blank lines OK) runs only when **every** listed capability is `true`.
  For multiple entries, put prerequisites first and the selecting feature
  last (`docker`, then `caddy`); an enabled feature with a missing prerequisite
  fails preflight.
- Capabilities are defined in the `capabilities:` section of the conf file:

```yaml
# bootstrap.conf.yml  (gitignored — copy from example.bootstrap.conf.yml)
capabilities:
  docker: true      # 50-docker, 55-lazydocker
  caddy: true       # root 60-caddy + user 60-caddy-context (both also require docker)
  kvm: false        # 57-kvm
  dev: false        # 06-playwright-deps + user/22-python-dev, user/25-go, user/39-playwright,
                    # user/97-gh-auth-instructions, user/98-npm-shared, user/99-go-shared
  public: false     # 54-crowdsec (internet-facing hosts only)
  cluster: false    # 65-bmcluster (signed prebuilt release; no auto-activation)
```

- **Unlisted capabilities are disabled** (allowlist gating). Host confs may
  omit disabled features; `example.bootstrap.conf.yml` is the canonical list of
  valid names. Both runners fail before any step on a missing config or
  `capabilities:` block, malformed/unknown/duplicate capability entries, or
  unknown active `.requires` names. Other config sections remain optional.
- Config resolution: `<hostname>.conf.yml` (repo root) takes precedence over
  `bootstrap.conf.yml`. Both runners resolve the file the same way and export
  it as `BOOTSTRAP_CONFIG_FILE`, so step subshells that re-source `conf.sh`
  evaluate the identical capability set.

Current capability map (verify against `*/.requires` files before editing):

| Capability | Gated steps |
|---|---|
| `docker` | `init.d/50-docker`, `init.d/55-lazydocker`, `init.d/60-caddy`, `user/init.d/60-caddy-context` |
| `caddy` | `init.d/60-caddy`, `user/init.d/60-caddy-context` (with `docker`) |
| `kvm` | `init.d/57-kvm` |
| `dev` | `init.d/06-playwright-deps`, `user/init.d/22-python-dev`, `user/init.d/25-go`, `user/init.d/39-playwright`, `user/init.d/97-gh-auth-instructions`, `user/init.d/98-npm-shared`, `user/init.d/99-go-shared` |
| `public` | `init.d/54-crowdsec` |
| `cluster` | `init.d/65-bmcluster` (independent of `docker` and `dev`) |
| `omnigent` | root `init.d/15-python-runtime`, `init.d/25-node-runtime`, `init.d/63-omnigent` (independent runtime selection, then isolated application provisioning and integrated registration) |
| `woodpecker` | RETIRED — `init.d/45-woodpecker-local.disabled`; the local backend agent runs as the deploy user via a user systemd unit provisioned by the ci repo's `init.d/20-agent-local` |

Optional `host.hostname` is applied by root `01-hostname` before
`02-apt-update-upgrade`. Empty/omitted leaves identity unchanged; configured
values must be lowercase short DNS labels (1-63 characters, not all numeric).
The step reconciles `/etc/hosts` and tells installed cloud-init to preserve the
hostname. The runner pins its config for this run; rename hostname-specific
config files to match the new name before the next run, or use `bootstrap.conf.yml`.

The conf file also has `versions:` (toolchain pins: uv, python, kilo, go,
node, caddy — `"latest"` or exact versions; partial versions for python/go/node;
bmcluster requires an exact release tag), `skills:` (npx skills
agent targets), `caddy:` (wildcard zone config + `acme_email` for the ACME
account, rendered into the Caddyfile by root/60-caddy), `ufw:` (required
`mgmt_ssh_cidr` for step 52), `github:` (host credential
role for the access walk), and `portal:` (`mode: dev | image`, published to
`central.json` for app deployment steps), and `cluster:` (release trust and
private-interface binding; required only when `cluster` is enabled).
See `example.bootstrap.conf.yml` for the annotated template.

Step 52 takes its SSH source policy only from `ufw.mgmt_ssh_cidr`, not the old
`MGMT_SSH_CIDR` environment/.env key. Missing/empty/invalid values fail before
mutations. All-source CIDRs must be explicit and rely on trusted upstream
firewall access control; adding a new allowance never removes existing SSH rules.

### Python tooling

- `user/init.d/20-python` is unconditional: install/update uv under its existing
  version policy, then ensure uv-managed CPython. Python accepts numeric major,
  major.minor, or exact requests; reuse a matching managed interpreter without
  a patch upgrade. System Python cannot satisfy this check. Resolve `latest`
  from the selected uv's stable CPython catalog only after uv installation;
  fail if no candidate is available, with no hardcoded fallback.
- `user/init.d/22-python-dev` requires only `dev` and provisions only Ruff.
  Use `uv tool install --upgrade --python "$managed_python" --no-python-downloads ruff`
  with an explicit existing managed interpreter matching the Python request
  (installed managed CPython discovery for `latest`). Do not download Python,
  fall back to system Python, invoke step 20, or use `--force`. Missing uv or
  managed Python must fail with guidance to run `./user/init.sh 20-python`.
- Ruff is unpinned: uv resolves the latest compatible release on each enabled
  run, without unnecessarily reinstalling an already-current tool. Add no Ruff
  version key or pin. Registry, installation, and executable-collision failures
  remain nonzero. Disabling or omitting `dev` skips provisioning but leaves
  existing tools installed.
- Tool environments stay isolated under the deploy user's home. mypy, pytest,
  coverage, and project dependencies remain project-owned; do not modify
  project environments or lockfiles, or prune older managed interpreters.

## Configuration & secrets

- Project-specific parameters come from **`.env`** at the repo root
  (gitignored). Nothing host-specific is
  hardcoded in steps.
- **`.env` never stores tokens or PATs.** The GitHub classic PATs live in
  `~/.config/gh/broadminde-*.token` (0600), managed by `github-access` — see
  `docs/adr/0001-github-pat-storage.md`.
- Required bootstrap-time parameters come from the environment or the
  repo-root `.env` (parsed via `env_file_value` in `init.d/lib/common.sh` —
  never shell-sourced). Putting them in `.env` instead of on the command
  line keeps secrets like `BOOTSTRAP_PASSWORD` out of the root shell
  history.
- No step currently generates host secret files; if one ever does, generate
  it in-step, write it outside the repo or under a gitignored `secrets/`
  (0700/0600), and never commit it.

### Shared project scripts

The shared `dev` and `build` commands source a project's root `.env` as trusted
Bash. Docker Compose reads `.env` using dotenv interpolation rules instead;
Compose values must not rely on Bash expansion, command substitution, or other
shell syntax. Keep shared values in syntax accepted by both consumers. `stack`
must not introduce another incompatible `.env` parser. Never print secrets or
copy secret values into logs, generated reports, or other result artifacts.
In `build`, explicit caller environment wins over `.env` for the `IMAGE_*`
family (`IMAGE_REGISTRY`, `IMAGE_NAME`, `IMAGE_TAG`, `IMAGE_ALIAS_TAGS`), so a
throwaway-registry test can override `IMAGE_REGISTRY` without editing `.env`.

The shared script configuration variables below are optional. Unset values
retain the pre-migration behavior; examples are illustrative and belong in a
project's local `.env` (not this repository):

| Variable | Default and behavior | Example |
|---|---|---|
| `FRONTEND_DEV_HOST` | `::`; dual-stack Vite bind default (pre-existing behavior) | `127.0.0.1` |
| `FRONTEND_PORT` | Unset; Vite auto-selects a port and shared `dev` parses/exports it. When set, Vite uses that strict port. | `5173` |
| `FRONTEND_HMR_HOST` | Unset; preserves the project's existing HMR behavior | `portal.dev.example.net` |
| `FRONTEND_HMR_PROTOCOL` | Unset; preserves the project's existing HMR behavior | `wss` |
| `FRONTEND_HMR_CLIENT_PORT` | Unset; preserves the project's existing HMR behavior | `443` |
| `DEV_CADDY_HOST_PREFIX` | Unset; no central-Caddy discovery. When set, derives `FRONTEND_HMR_HOST` from `central.json` unless the host is explicit. | `portal.dev` |
| `CI_TEST_GO_DIR` | `.`; root-level Go detection | `backend` |
| `CI_TEST_NODE_DIR` | `.`; root-level Node detection | `frontend` |
| `CI_TEST_PYTHON_DIR` | `.`; root-level Python detection | `python` |
| `CI_TEST_NODE_CHECK_SCRIPT` | `check`; default Node check script | `lint` |
| `CI_TEST_NODE_BUILD_SCRIPT` | `build`; default Node build script | `build:ci` |
| `CI_TEST_NODE_E2E_SCRIPT` | `test:e2e`; default Node E2E script | `test:browser` |
| `BUILD_SWAG_VERSION` | Unset; preserves existing Swagger executable selection | `v1.16.4` |
| `BUILD_SWAG_DIR` | `backend`; Swagger working directory | `api` |
| `BUILD_SWAG_MAIN` | `main.go`; Swagger entry point | `cmd/server.go` |
| `BUILD_SWAG_OUTPUT` | `docs/swagger`; generated output directory | `api/openapi` |
| `BUILD_SWAG_PARSE_DEPENDENCY` | `true`; preserves existing dependency parsing | `false` |
| `BUILD_SWAG_PARSE_INTERNAL` | `true`; preserves existing internal parsing | `false` |
| `BUILD_SWAG_REQUIRED_PATHS` | Empty; no additional required path checks. Separate multiple exact paths with commas. | `/api/health,/api/config` |
| `BUILD_GENERATE_STRICT` | `false`; generation failures retain compatibility behavior | `true` |
| `IMAGE_ALIAS_TAGS` | Empty; no extra image aliases. Separate aliases with commas. | `main,stable` |

`stack config` prints Docker Compose's effective configuration using the
resolved project files and profiles, and accepts Compose config flags. Treat
its output as potentially sensitive because Compose interpolation can include
secret values; do not capture or publish it in result artifacts.

## Omnigent Runtime Policy

Root `15-python-runtime` and `25-node-runtime` each require `omnigent` and
install immutable, root-owned uv/managed CPython and official Node distributions
under `/opt/bootstrap/runtimes`. They atomically publish root-owned `0644`
`python.json` and `node.json` selection records after validation; records are
data, never shell-sourced. Version requests use real environment overrides
(`EE_UV_VERSION`, `EE_PYTHON_VERSION`, `EE_NODE_VERSION`) before the runner-selected
config, then `latest`. Python accepts major/minor/exact requests, reuses matching
managed CPython without incidental patch upgrades, and resolves `latest` from the
selected uv's stable catalog. Shared Node `latest` selects the newest stable
release actually marked LTS in the official index; exact/partial pins remain
supported. Valid prerelease index entries are skipped for every request; malformed
entries still fail and prereleases are never selected. There is no guessed fallback,
OS Python replacement, global PATH change, or shared writable application environment.

Step 15 prepares only uv's empty, root-owned, single-link `python/.lock` as `0644`,
preserving its inode; uv-created `0666`/older `0777` modes are normalized after
no-follow metadata validation. Foreign/linked/nonempty/unsupported lock state
refuses, never broad permission repair. Managed minor-version aliases resolve to
validated canonical CPython trees; selection records never retain alias paths.

These runtime steps never control services. Step 63 requires an existing validated
selection, independently enforces CPython 3.12+, and never installs runtimes or
executes another numbered step, directly or through a runner. Deploy-user steps
20/35, Ruff, nvm, developer npm tools, profiles, projects and lockfiles are unchanged.
The full root run orders 15 before 25 before 63. A resume from 25 does not run 15;
a single 63 selector does not run either prerequisite.

All commands below are manual operator actions, working directory repository root:

```bash
sudo apt-get install -y python3-yaml
sudo ./init.sh 15-python-runtime
sudo ./init.sh 25-node-runtime
sudo ./init.sh 63-omnigent
```

Trusted system Python/PyYAML is required for root configuration/input preflight;
if absent, step 63 currently fails with guidance before account/application
mutation. Root `05-packages` owns the `python3-yaml` dependency; the explicit apt
command above is an independent manual prerequisite alternative. Never install it
from a user/service phase. Review fresh/partial layout,
ownership, listeners and backups before rollout; see `omnigent/linux-deployment.md`.
Runtime-only changes leave active services untouched until explicit step 63.
Keep old runtimes, private environments and CLI trees for reviewed rollback;
no automatic cleanup, account reset, database move or route deregistration.

## Omnigent Service Policy

Omnigent's independent root step `63-omnigent` creates or strictly validates locked,
nologin system accounts `omnigent` and `omnigent-runner`, each with a private
primary group and no supplementary groups. It snapshots the validated shared
runtime selection and uses scrubbed `runuser` phases with absolute runtime paths.
Root owns account/system-unit changes, bubblewrap, infrastructure registration and
policy artifacts. Each identity owns `HOME/tools/python-FULL` (with private `bin`)
and `HOME/cli/node-vFULL` for its unpinned uv tool/native CLIs, copy link mode,
no Python downloads or force. `UV_TOOL_DIR`, `UV_TOOL_BIN_DIR` and uv/npm caches
are private; `npm_config_prefix` is the private CLI prefix. Unit PATH is private
CLI bin, private tool bin, immutable Node bin, immutable uv bin, then system bins.
Helpers are installed compare-before-write under root-owned
`/usr/local/lib/bootstrap/omnigent`; no service needs the repository or human homes.
Root enables `/etc/systemd/system/omnigent.service` as `User=omnigent` and
`omnigent-host.service` as `User=omnigent-runner`; no lingering user manager is
used. Their `0700` homes are `/var/lib/omnigent` and `/var/lib/omnigent-runner`,
with separate `config`/`data` subdirectories, protected `config/env`, and runtime
directories `/run/omnigent` and `/run/omnigent-runner`. Both units set supported
`OMNIGENT_CONFIG_HOME`/`OMNIGENT_DATA_DIR`, explicit `HOME`/`TMPDIR`/tool `PATH`,
`ProtectHome=true`, `NoNewPrivileges=true`, `PrivateTmp=true`,
`ProtectSystem=strict`, `UMask=0077` and own-path-only `ReadWritePaths=`.
This isolates server and runner OS state; it is not per-agent Linux isolation.
New/rebuilt installations only: deploy-user `~/.omnigent` state or legacy user
units conflict and refuse without reading, stopping, adopting or repairing old
state. Foreign system units/drop-ins/listeners also refuse. Reruns preserve new-layout
runner tokens and host ID, reload only on unit changes, restart only the service
whose selected runtime/tool/provider/unit/helper or root-projected environment
changed, and do not restart or create invites on an unchanged health-qualified
rerun. Missing/mismatched activation receipts may require recovery restart even
without current-run installation changes. Runtime-only selection changes do not restart them.
Root-owned per-service `server.applied.sha256`/`runner.applied.sha256` under
`/var/lib/bootstrap-omnigent` retain health-qualified activation intent across
interrupted updates; unit `.reload-pending` markers retain daemon-reload intent.
These receipts are not live acceptance evidence and must not be deleted to force
a no-op result.
Standalone defaults to `127.0.0.1:6767`, performs no registration, and refuses
legacy wildcard/LAN binds. `omnigent.caddy.mode` is `auto|disabled|required`.
Integrated mode requires an explicit FQDN, fresh sanitized `caddy-route topology`
verification of the Docker default-bridge gateway/interface and static Caddy
caller on its separately derived edge-bridge interface. Root validates and
registers exact Caddy-only app-firewall protection and a narrow marked UFW
Caddy-to-backend allowance before one private route with no Caddy source-IP gate,
then requires a fresh gate before tool/provider/unit mutation and immediately
before server restart. Integrated `ExecStartPre` uses systemd's root-only `+`
prefix for the app-firewall/route gate. Integrated runs print the exact public
DNS-01 CNAME and existing acme-dns target, verify it through a public resolver,
and warn on missing or unverifiable delegation without exposing credentials or
blocking the private service; Caddy owns certificate acquisition. Existing
listeners and activated sockets must match the selected numeric address and port
exactly. Partial registrations are preserved without automatic
deny/deregister/rollback. Tombstones and active bind/port changes are refused;
staged migration uses new identities. Runtime/application switches require explicit
step 63, retain old private trees, and require application/schema rollback review.
The step declaratively provisions model providers from nested `omnigent.providers`
(and `omnigent.inference`) separately into each identity's `config/config.yaml`,
validated with Omnigent's parser and using its `0600` `config/env`. Root's trusted
system Python/PyYAML projects only those sections and whitelisted resolved inputs
from the pinned config and adjacent `.env` into private `0600`
`config/.bootstrap-input.json` snapshots. Server input alone may contain the two
existing admin-seed keys; runner input contains only provider values and rejects
direct/aliased admin references. Neither service receives the host config path,
ambient secrets or full `.env`. The runner never reads the adjacent `.env` or server
files. Its enrollment helper alone may read a separate root-projected human
username/password handoff, not its provider snapshot. Dropping a provider removes the owned entry on the next run;
kinds are `key|gateway|local` and `api_key_ref` must be `env:VAR`.
Snapshots and enrollment credential handoffs are transient with inode-bound exit cleanup;
unexpected leftover handoffs require operator review, not overwrite/adoption.
Root environment files and application config/token state persist separately.
System-unit `EnvironmentFile=` uses root-owned `0600`
`/var/lib/bootstrap-omnigent/server.environment`/`runner.environment`, projected
from the same trusted root inputs, never from service-writable snapshots or
`config/env`. The integrated root `+ExecStartPre` uses isolated system Python
(`-I`) and must not inherit service-controlled environment files.
After server readiness, root projects only existing
`OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME` and `OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD`
into a separate runner-owned non-linked `0600` enrollment handoff. The intended
human application account (operator-selected `luke`) logs in through `/auth/login`
with `issue_refresh: true`; no invite or account registration occurs. The password
is transient, never argv/logs, provider configuration or native-child environment.
The runner persistently retains that human account's JWT/refresh grant and admin
authority in private `data/auth_tokens.json`, expressly approved by the user.
This supersedes the previous blanket prohibition on human admin grants in runner
state; it is intentional human authentication, not an admin fallback. Linux
service/session/child identity remains `omnigent-runner`. Matching grants and host
ID are reused; cross-account grants and inaccessible existing host registrations
refuse pending reviewed operator migration. Never automatically reset/delete
passwords, accounts, tokens, host IDs or registrations. Follow
`omnigent/host-model.md#host-access-contract` for human UI acceptance, which remains
operator-only and unproven by offline tests or helper connection checks.
Each service phase provisions its own private-prefix Codex CLI through Omnigent's
`harness_cli_installed('openai')` / `try_install_harness_cli('openai')` APIs,
retaining compatible installs and freshly rechecking version constraints. Foreign
binaries/npm prefixes refuse. The native worker uses only its narrow provider env,
never inline credentials, admin/unrelated secrets or global Codex config. Fresh
Codex compatibility is distinct from connectivity and does not prove a model call.
Optional provider `optional: true` metadata is stripped before native parsing.
Missing/empty referenced inputs skip the provider and harness; invalid present
configuration fails. Skipped owned providers/env refs are removed, CLIs retained.
The renderer's readiness decision drives per-identity private-prefix Pi provisioning
for Azure_Kimi and emits `claude-native` for ready Azure_Claude. The helper validates
the owned tool-bundled Claude SDK executable by explicit-path version probe, then
exposes a symlink at that identity's private CLI `bin/claude`. Foreign managed-slot
occupants or selected-executable shadowing refuse; unrelated lower-priority CLIs
are retained. Absent/incompatible bundles fail. No vendor/global install runs.
Private-prefix `.claude-exposure.json` records exact target/pending SDK exposure
for interrupted or Python-only switches; only the recorded validated old/new
service-owned SDK links are eligible, not arbitrary same-home executables.
Server and runner do not share PATH or tool state. Native generic anthropic
providers set `base_url` and `apiKeyHelper` in protected invocation settings, never
global credential config. The credential-ready configured path needs no first-party
login; live Azure auth headers and model compatibility are unproven. Approved scoped
defaults: Azure_AI remains `true`, Azure_Claude is `anthropic`, Azure_Kimi is `pi`;
Pi must not fall back to Claude. The main native Claude picker is distinct from the
`claude-sdk` agent. New runner-owned sessions explicitly select Azure_Claude/model
or the Pi Kimi shortlist. Codex is unchanged.
Agents run only offline tests; live service, native harness, cloud firewall and
reboot acceptance remain operator work. See `omnigent/linux-deployment.md` and
`omnigent/provider-provisioning.md`. Agents must never execute privileged
provisioning. Worker validation uses the existing regression suite plus syntax/lint
offline; live step 63, an idempotent rerun, stable host identity, connection and
visibility/selectability for the intended human UI account are operator checks,
not proven acceptance. Runner-only verification cannot qualify human UI access.

### Mandatory Omnigent Sandbox

Step 63's fixed server-wide baseline is owned by `init.d/63-omnigent/server-config.yaml`
and loaded/merged by its sibling `render_config.py`:
`policies.admin__bootstrap_sandbox` calls built-in `enforce_sandbox` with
`linux_bwrap`, `allow_network: true`, persistent `write_paths: ['.']`, and explicit
empty `read_paths`/`env_passthrough`. Preserve unrelated config/providers/policies;
write server config even without providers. The server unit explicitly passes
the rendered `--config` file. Never move this to agent-only or runner-local policy.
The upstream merge retains other options (including `write_files`/egress rules);
adapters add internal grants. Supervisor/in-process MCP execution is not
automatically contained, and network allowance does not promise direct access in
every adapter. Installed 0.27.0 semantics are offline-verified only; recheck after
upgrades. See `omnigent/linux-deployment.md#mandatory-server-sandbox-baseline` for
operator-only native Claude/Codex/Pi and failure-path acceptance. Never claim live
enforcement from offline tests or execute privileged/live harness checks.

## SSH Server Policy

Root step 51 owns `/etc/ssh/sshd_config.d/00-bootstrap-sshd.conf` from its
single tracked template. SSH is key-only from the outset: password and
keyboard-interactive authentication and root login are disabled. Step 10's
optional account password remains for sudo/console, not a step-51 prerequisite.
Fresh-host hardening requires `BOOTSTRAP_SSH_PUBKEY` unless a usable key is
already enrolled. Adopting the invoking account can skip step-10 enrollment;
set `BOOTSTRAP_USER` explicitly when enrollment is needed. Step 51 checks actual
enrollment and safe ownership/permissions without writing the deploy home.

Only marked legacy `60-auth.conf`, `61-hardening.conf`,
`00-bootstrap-auth.conf`, and `01-bootstrap-hardening.conf` are migrated;
edits in marked files are bootstrap-owned and may be replaced/removed.
Unmarked `10-userlimit.conf` and `20-hardening.conf` require operator review,
backup, and manual cleanup. Never rewrite the base config or unrelated Match
blocks to resolve a conflict. Step 65's restricted `Match User bmcluster`
policy remains separate and must be preserved byte-for-byte.

Validate merged syntax and effective deploy/root contexts before activation;
retain rollback through changed-only reload and service-health verification.
Automatic contexts use numeric addresses and refuse `UseDNS yes`; hostname-based
Match qualification is operator-only rather than inferred from numeric contexts.
Offline tests and retained SSH sessions do not prove a fresh key login; Match
contexts are not exhaustively qualified and multi-file migration is not
crash-proof. README's SSH rollout documents operator-only backup, acceptance,
cleanup, and console recovery. Agents must never execute these privileged steps.

## Runner CLI (both tiers, identical)

```bash
./init.sh              # all steps in numeric order
./init.sh --from 25    # step 25 onward
./init.sh 25           # only step 25   (also accepts "50-docker")
./init.sh --help
```

Selector semantics: numbers are compared numerically (`5` matches `05-…`);
a bare selector that matches no step is a hard error (a typo must never
become a full run or a silent no-op), as is any unrecognized argument or
a missing/non-numeric `--from` operand.

## Adding a new step

1. Pick the next free number; leave gaps.
2. Use the **directory format** (`NN-name/run.sh`) as soon as the step needs
   any supporting file — flat files only for truly self-contained scripts.
3. Write it idempotent and non-interactive; `set -euo pipefail`; fail loudly.
4. Root tier → `init.d/`, user tier → `user/init.d/`. If it needs root it's
   root-tier; if it touches `$HOME` it's user-tier. No exceptions.
5. Read parameters from the environment or repo-root `.env` (parsed via
   `env_file_value`); steps acting on the deploy account resolve it via
   `require_deploy_user` from `init.d/lib/user.sh`, never raw `SUDO_USER`.
6. Add `.requires` only if the step depends on an optional capability; add
   the capability flag to `example.bootstrap.conf.yml`, this file's table,
   **and every host conf** — an unlisted capability is disabled, so a new
   capability activates nowhere until each host opts in.

## Testing

Focused source-owned regression tests exist; see README and adjacent `tests/`
directories. Offline tests do not prove live firewall or packet-path behavior.
Verify provisioning on a disposable VM as a manual operator action.
Every step must be safe to re-run. The operator manually tests both selectors:

```bash
sudo ./init.sh 50-docker     # single step
sudo ./init.sh --from 50     # resume from a point
```

For Python, manually run as the non-root deploy user from the repository root
on a disposable development host with `dev: true`:

```bash
./user/init.sh 20-python
./user/init.sh 22-python-dev
uv python list --only-installed --managed-python
uv tool list
ruff --version
ruff check --help
ruff format --help
./user/init.sh 20-python
./user/init.sh 22-python-dev
uv python list --only-installed --managed-python
uv tool list
ruff --version
```

Compare inventories and Ruff's version between runs: an already-current rerun
should retain the version. With an isolated config where `dev` is false or
omitted, verify step 22 is skipped and the existing Ruff still appears in the
inventory and runs. Verify tools through their CLI and uv inventory, not Python
imports or an `uv run` command that could create a project environment.

## Conventions

- Central Caddy is root-tier `60-caddy`: one host Compose project `infra` at
  `/opt/infra/compose.yaml`, Caddy files `/opt/infra/caddy`, assets `/opt/infra/www`.
  User `60-caddy-context` installs skills/docs only. Root never touches `$HOME`.
  `admins` are fully trusted host operators; Docker authorization is explicitly
  root-equivalent. Enroll trusted accounts in both `admins` and `docker`.
  Shared directories are setgid `2770`, atomic state/locks and secrets `0660`;
  never make secrets world-readable or shared state root-only `0600`.
  Enrollment requires a new login to activate both groups; plain child bash
  inherits old groups. `newgrp admins` can activate admins when docker is already
  active. Verify process membership with `id -nG`, not `id -nG ACCOUNT`.
  See `docs/central-caddy.md` for manual clean deployment and volume restoration.

- Docker step `50-docker` owns creation and validation of `edge` after the daemon
  is running: retain the former step 60 random non-overlapping `/16` allocator
  within `172.16.0.0/12`, and validate rather than replace an existing network.
  Step 54 only discovers Docker's default-bridge IPv4 gateway as the LAPI
  destination and edge's actual bridge interface/subnet as permitted sources;
  no manual `CROWDSEC_LAPI_HOST_IPV4` configuration key is supported. Step 60
  consumes edge and preserves Caddy's subnet-plus-two reservation. Caddy remains
  edge-only with `host.docker.internal:host-gateway`; unsupported host-gateway
  overrides are rejected. The endpoint-specific nftables INPUT guard permits
  loopback and all edge callers only to the discovered gateway on TCP 8080,
  with a narrow UFW allowance. There is no localhost translation. Redeployment
  and packet-path acceptance are manual operator root-shell actions, never agent
  actions; see `docs/central-caddy.md#manual-lapi-redeployment-and-acceptance`.

- Private dev routing: see `docs/private-dev-routing.md` and its linked acceptance
  record. Caddy ingress always allows the entire overlay; NetBird ACLs own peer
  authorization, and open-LAN source-CIDR restrictions are optional. Native
  backend caller protection remains separate and Caddy-only.
  Shared ingress requires a Caddy connection-source IP gate; DNS,
  certificates and backend firewall rules alone do not make a hostname private.

  Do not trust forwarded headers without explicit approval and observed evidence.
  Unsupported private transports must fail before backend startup.
- App firewall tooling lives in root-tier `62-firewall-rule`; it owns only its
  dedicated nftables app table, never Docker/UFW/NetBird tables. Exact known
  NetBird `wt0` INPUT/FORWARD compatibility ACCEPTs are tolerated with variable
  counters under the operator-accepted NetBird-ACL trust model; the broad wt0
  INPUT accept bypasses app denies and is not independently verified isolation.
  Other foreign table drift refuses. With running
  central Caddy or an existing registry, the step derives/preserves the Caddy
  caller identity, initializes only a fresh complete-absent registry, reconciles
  owned state, enables the reconciliation timer/status socket and verifies
  convergence. Fresh non-Caddy hosts defer activation rather than sealing an
  absent caller identity. A legacy sealed null-config registry may adopt the
  current Caddy identity through the executor only with no pending journal;
  applications and tombstones are preserved. Changed non-null identities and
  incomplete state refuse.
  Installing the CLI, converged registry or desired-policy listing does not prove
  effective per-app protection. Mutations remain operator-only; agents must not
  execute sudo or use Docker as escalation.

- Steps and libs carry `shellcheck` annotations; keep them clean.
- Compare-before-write for any managed file (sudoers, profile blocks,
  Caddyfile); validate before activating (`visudo -c`, `sshd -t`).
- Supporting data files (`packages.txt`, `groups.txt`, `commands.txt`) are
  one-entry-per-line with `#` comments — prefer editing the data file over
  editing the script.
- The user tier's `lib/common.sh` provides `sync_dir_preserve()` for
  deploying file trees into `$HOME` without deleting user extras.
- `README.md` documents the system for humans; `docs/codemap.md` is a deeper
  architecture map. Keep both in sync when adding/removing steps or
  capabilities.
