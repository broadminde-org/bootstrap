# Omnigent Host Model

How machines attach to an omnigent deployment. Ground truth: installed
package 0.26.0 under
`~/.local/share/uv/tools/omnigent/lib/python3.13/site-packages/omnigent/`;
historically verified 2026-12-22 against the running deployment on bm1. That package
path is not the current system-service layout or evidence of current host state.

## Topology

Strictly star-shaped: web UI clients → **one server** → many **hosts**.
A machine attached to a server is a *host* (worker), never another server.
Server-to-server federation does not exist in 0.26.0 (only a "deferred
until federation" comment in `runtime/harnesses/process_manager.py:120`).
Two machines each running `omnigent server` are independent deployments,
logged into separately.

## Host registration

The server bind address alone does not register a worker. Root step 63 now
provisions the local worker automatically after server readiness. The server-side
helper uses the existing human admin seed only to create a non-admin invite. The
seed comes only from the server's protected root-projected input, not a service
read of the host config or adjacent `.env`. The
`omnigent-runner` service identity registers the dedicated non-admin application
account of the same name, logs in with a refresh grant, and stores its tokens in
`/var/lib/omnigent-runner/data/auth_tokens.json`. Root enables the native
`omnigent-host` system service for the validated integrated HTTPS endpoint or
standalone endpoint, and the helper verifies connection using only runner
credentials. Existing runner tokens and host ID are reused. The human admin does
not own or see this host. This contract is not live acceptance evidence; see
`linux-deployment.md` for operator step/rerun and ownership/connection checks.

Root `15-python-runtime` and `25-node-runtime` (both `omnigent`-gated) publish
immutable root-owned selections under `/opt/bootstrap/runtimes`; step 63 requires
existing validated records and never installs runtimes or executes user steps 20/35.
Each service owns private `HOME/tools/python-FULL` and `HOME/cli/node-vFULL` trees;
unit PATH is private CLI/tool bins, immutable Node/uv bins, then system bins, with
private `npm_config_prefix`. Root-owned helpers are installed at
`/usr/local/lib/bootstrap/omnigent`. Only server input may contain admin seeds;
runner transient `config/.bootstrap-input.json` contains provider configuration/values only.
No service depends on the repository or human homes. Deploy-user tooling is unchanged.

Manual operator commands from repository root, after fresh/partial layout review,
ownership/listener checks and coherent backups:

```bash
sudo apt-get install -y python3-yaml
sudo ./init.sh 15-python-runtime
sudo ./init.sh 25-node-runtime
sudo ./init.sh 63-omnigent
```

System Python/PyYAML is a root input-preflight prerequisite, never a service-phase
install. Full root runs order 15 before 25 before 63; resume from 25 skips 15 and
single 63 installs no prerequisites. Runtime-only changes do not control services;
explicit 63 switches the application environment. Unchanged reruns must retain
host ID/tokens and create no invites or restarts. Old runtimes/private trees remain
for application/schema-reviewed rollback, never automatic cleanup or host/account
reset. Offline completion evidence is in the
[shared-runtime plan](../.kilo/plans/1798355704094-omnigent-shared-runtime-migration.md);
these operator requirements are not live qualification.

For other machines, registration still requires the host-side CLI:

```bash
omnigent login <server-url>   # accounts mode: username+password prompt,
                              # JWT stored in ~/.omnigent/auth_tokens.json
omnigent host                 # foreground; `omnigent start` = background;
                              # `omnigent host enable` = user system service
```

`server: <url>` in `~/.omnigent/config.yaml` is the default target so bare
`omnigent host`/`omnigent start` need no flag. The web UI's "Connect a
host" dialog only renders this command for copying; there is no
"add host by address" form, and the SPA's SSH-connect option is
desktop-app-only (no SSH endpoint in `server/routes/`).

## Connection

Purely **outbound WebSocket** from host to server,
`WS /v1/hosts/{host_id}/tunnel` (`server/routes/host_tunnel.py`),
authenticated with the host owner's session JWT before the upgrade.
No inbound ports on the host, no server-side pairing. The host daemon
opens no listener and serves no UI — a headless host install is the
normal form: `omnigent` package + the harness runtimes you want
(e.g. Node for codex-native).

The tunnel grants the server full remote coding capability on the host
(frame enum `host/frames.py:280-365`): runner launch/stop (agent
execution), filesystem read/write, git clone/worktree management,
harness install/login, secret storage, workspace RPC, MCP config.

## Identity and ownership

- Host identity is client-side and durable: `host:` section of
  `~/.omnigent/config.yaml` holds one `host_id` (generated on first host
  run; name defaults to the machine hostname).
  `omnigent host reset-id` regenerates it.
- A host is owned by **exactly one server** at a time — single identity,
  single tunnel. Multi-homing is unsupported.
- In accounts mode, hosts are **per-user**: the host registers under the
  account the CLI logged in as; other accounts cannot see it, and
  cross-owner re-registration is refused (HTTP 409) until an admin
  removes the registration or the host id is reset.
- Step 63's local worker belongs to the dedicated **non-admin Omnigent
  `omnigent-runner` application account**. Its service, session runners and coding
  children run as Linux system account **`omnigent-runner`**, with private state
  under `/var/lib/omnigent-runner`; the server separately runs as `omnigent` under
  `/var/lib/omnigent`. Neither runs as root or the deploy user, and the human admin
  cannot see or administer the runner-owned host through ordinary host ownership.

## Multiple servers

`server:` in config.yaml is a single default, not a list.
`auth_tokens.json` is keyed by server URL, so logins to many servers
coexist; `omnigent login <url>` stores that server's token and makes it
the default (last login wins). `--server <url>` overrides per invocation.
Outside step 63's automatic local worker provisioning, the first accounts-mode
login on each machine is interactive
(username+password); unattended fleet enrollment needs a scripted login
or device-grant path — verify against the installed package before
designing cluster-manager auto-enrollment around it.

## Historical Host Snapshot (bm1, 2026-12-22)

- Server: systemd user unit `omnigent.service` →
  `omni server --host 0.0.0.0 --port 6767` in the December 22 snapshot.
  This is a legacy endpoint, not behavior supported by the current
  `init.d/63-omnigent` source, which refuses wildcard binds.
  Current runtime state has not been reverified; endpoint migration and live
  qualification remain operator work under `linux-deployment.md`.
- `server: http://localhost:6767` was set in `~/.omnigent/config.yaml`
  (2026-12-22). This legacy state is historical only: current step 63 refuses it
  without reading or migrating its contents and requires a separately reviewed
  migration plan rather than an in-place rerun.
- Local host registration was not done in this historical snapshot. Current step
  63's non-admin runner enrollment applies only to new/rebuilt installations and
  does not adopt this legacy deployment; current runtime connection has not been
  reverified.
