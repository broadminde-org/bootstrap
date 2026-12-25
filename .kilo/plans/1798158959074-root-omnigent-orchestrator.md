# Consolidate Omnigent into one root-tier provisioning step

**Disposition:** completed

## Objective

Replace root `08-omnigent-deps` and user `45-omnigent` with root `init.d/63-omnigent`. One operator entry point provisions prerequisites, registers integrated Caddy/firewall policy, installs Omnigent as the deploy user, and activates its systemd user service.

Omnigent, its uv environment, provider files, home-directory writes, systemd unit, and server process never run as root. Root is only the orchestrator and owner of infrastructure mutations.

## Current State

Implemented and offline-qualified. The retired root 08 and user 45 directories are absent. Root `63-omnigent` runs after central Caddy and firewall tooling and remains gated only by `omnigent`.

- Root resolves and validates the deploy account/home/group, installs bubblewrap, invokes existing user steps 20 then 35 with the runner-pinned config through scrubbed `runuser`, enables linger, and verifies the real per-user manager and bus.
- `user-run.sh` performs selection preflight and all uv/provider/unit/listener work as the deploy user. It creates only safe user-owned scratch state and preserves managed CPython 3.12+, default nvm Node, copy link mode, no-download/no-force upgrades, provider convergence and 0600 files.
- Standalone remains loopback-only and never calls registration CLIs.
- Integrated mode freshly validates sanitized topology, generates root-owned 0600 route/firewall policies under `/var/lib/bootstrap-omnigent`, inspects existing registrations, runs validation/preview, registers firewall before route, and requires a fresh gate before the user install phase.
- Registration preflight refuses pending recovery, drift, denied routes and tombstones. Matching or partial matching registrations converge without automatic deny, deregistration or rollback. Registration failure prevents tool/provider/unit/service mutation.
- The complete integrated gate repeats before tool/provider/unit mutation and immediately before every start/restart, and remains in `ExecStartPre`.
- Active endpoint migration, foreign units/drop-ins/listeners and legacy wildcard/LAN binds refuse. The old marked user unit is adopted only at the same endpoint. No-op active reruns do not restart.
- `OMNIGENT_CADDY_PREPARE` and the user-owned preparation artifact are retired. One-time registry initialization, root Caddy caller configuration, central-Caddy startup, DNS/NetBird setup and explicit migration denial remain operator actions.
- `AGENTS.md`, `README.md`, `docs/codemap.md`, `docs/private-dev-routing.md`, `example.bootstrap.conf.yml`, `.env.example`, and current Omnigent deployment/provider/rollout references agree on root 63. Historical plan records are unchanged.
- Independent review fixes are incorporated: legacy Caddy prior/recovery snapshots use non-rejecting DNS-01 normalization while final candidates stay strict; converged unchanged route transactions skip reload without weakening drift recovery; route retry docs distinguish recovery-generated denials requiring new identities.

## Acceptance Evidence

Offline only; no privileged deployment, firewall, route, Docker, service or linger command was executed by the agent.

- `bash -n` on root/user scripts and test shell files: PASS.
- ShellCheck on root/user scripts and test shell files: PASS.
- Python AST syntax checks for preflight, renderer and regression tests: PASS.
- Installed Omnigent tool interpreter `unittest` discovery: PASS, 7 tests.
- `bash init.d/63-omnigent/tests/test-provisioning.sh`: PASS, 109 isolated scenarios. Coverage includes root runner gating/selection, prerequisite order and pinned config, deploy-home propagation, standalone registration absence, firewall/route ordering, fresh and idempotent registration, no-op service rerun, failure short-circuiting, partial registration preservation, tombstone/deny refusal, old-unit adoption, provider rendering, endpoint/listener ownership and activation gates.
- `python3 -m unittest discover -s init.d/60-caddy/tests -p 'test_*.py'`: PASS, 102 tests, including legacy DNS-01 rollout/rollback and converged/drifted unchanged-route transactions.
- `git diff --check`: PASS.
- Current-reference audit: only historical plan records retain retired commands.

## Operator Live Acceptance

Live qualification is not established by source or offline tests. On a disposable host, the operator must still qualify fresh root-only provisioning, idempotent rerun, loopback and integrated listeners, direct-backend denial, Caddy-only access, HTTPS/UI/API/WebSocket behavior, unauthorized overlay/public-source denial, linger/boot persistence, protection loss/recovery, and staged new-identity migration. The usable operator entry point is `sudo ./init.sh 63-omnigent` from the repository root after the documented prerequisites.
