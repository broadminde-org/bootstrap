# Omnigent Host Model

How machines attach to an omnigent deployment. Ground truth: installed
package 0.26.0 under
`~/.local/share/uv/tools/omnigent/lib/python3.13/site-packages/omnigent/`;
verified 2026-12-22 against the running deployment on bm1.

## Topology

Strictly star-shaped: web UI clients → **one server** → many **hosts**.
A machine attached to a server is a *host* (worker), never another server.
Server-to-server federation does not exist in 0.26.0 (only a "deferred
until federation" comment in `runtime/harnesses/process_manager.py:120`).
Two machines each running `omnigent server` are independent deployments,
logged into separately.

## Host registration

The server bind address alone does not register a worker. Root step 63 now
provisions the local worker automatically through its existing deploy-user
boundary after server readiness. It authenticates with the existing admin seed
credentials in the pinned config's adjacent `.env`, which must match the live
account, preserves tokens and host ID, enables the native `omnigent-host` user
service for the validated integrated HTTPS endpoint or standalone endpoint, and
verifies the worker is connected. This contract is not live acceptance evidence;
see `linux-deployment.md` for operator step/rerun and UI confirmation.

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
- Step 63's local worker belongs to the **Omnigent admin account** used for
  authentication, while its service and coding processes run as the **Linux
  deploy user**, never root. These are separate application and OS identities.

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
- `server: http://localhost:6767` is set in `~/.omnigent/config.yaml`
  (2026-12-22). `render_config.py` owns only the `providers:` key and
  preserves other top-level keys, so this survives provisioning runs.
- Local host registration was not done in this historical snapshot. Step 63's
  current automatic local worker contract supersedes manual enrollment for that
  entry point; current runtime connection has not been reverified.
