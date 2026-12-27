# Omnigent server/runner identity isolation

Disposition: historical

Successor execution queue: [Omnigent Shared Runtime Migration](1798355704094-omnigent-shared-runtime-migration.md).
This record is not executable. Its per-identity invocation of user steps 20/35,
nvm runtime and repository/helper access assumptions are superseded by immutable
root runtimes and installed helpers. The successor preserves the security decisions
and authentic receipts below. Shared-runtime source/offline completion is recorded
in the successor; neither record qualifies current-host services or live isolation.

## Objective and current state

Change only bootstrap root step 63 and directly related helpers/templates/tests/docs so new or rebuilt installations run the production Omnigent server as `omnigent` and its persistent connected host, session runners, and harness children as `omnigent-runner`, with separate supported configuration, credentials, runtime, and data paths.

Historical implementation and regressions were committed as `27596f1` (`feat: isolate Omnigent server and runner service identities`); the successor also names `239712b` as baseline. Root-only preflight, real `.service` staging, non-admin invite enrollment and lossless provider handoff remain security decisions, not proof of the new runtime integration. The operator subsequently reported exit 126 invoking step 20 through the private `/home/luke` path: the historical mocked checks did not qualify this access boundary. Current accounts, data, services and reported prior cleanup remain unqualified. Do not infer a clean host or execute the implementation scope below.

The installed Omnigent 0.27.0 source confirms:

- `OMNIGENT_CONFIG_HOME` selects `config.yaml`; `OMNIGENT_DATA_DIR` selects databases, artifacts, tokens, and other runtime data.
- Ordinary persistent hosts authenticate with a user JWT/refresh grant and belong to that application user.
- Host listing, filesystem access, and runner launches enforce exact application-user ownership, including for administrators.
- `OMNIGENT_HOST_TOKEN` is for server-managed sandbox registrations, not a supported ordinary persistent-host credential.

## Decisions and boundaries

- Use a dedicated **non-admin Omnigent application account**, also named `omnigent-runner`, for the local host. The human administrator will not own or see this host; runner-owned workflows must authenticate as the runner application identity. Do not weaken this boundary by retaining the human admin token.
- Use root-owned system units with explicit `User=`/`Group=`, not two lingering user managers. The runner service supervises children, which therefore inherit the `omnigent-runner` Linux identity.
- This is not per-agent isolation and not a claim that tmux, worktrees, sessions, or Bubblewrap provide Linux account isolation. The connected-host protocol intentionally permits code execution with all of `omnigent-runner`'s OS permissions.
- No `omni-factory` account, per-agent accounts, Factory source/configuration changes, automatic Factory runs, agent execution, provider semantic changes, model-allowlist changes, vendor edits, or Omnigent sandbox-policy changes.
- New/rebuilt installations only. Never adopt/copy/chown/move/delete/repair `/home/luke/.omnigent`, legacy user units, an existing production database, or host registrations. Existing installations require a separately reviewed migration plan; conflicts fail without stopping legacy services.

## Target identity, service, and state map

Create identities using the `65-bmcluster` conventions: `useradd --system --user-group --no-create-home --shell /usr/sbin/nologin`, explicit directory creation, and `usermod --lock`. Existing accounts are accepted only with nonzero system UID, exact home/shell/private primary group, and no supplementary groups. Refuse unexpected identities rather than adopting them. Add no sudoers entries or `sudo`, `admins`, `docker`, or shared state group membership.

| Concern | Server | Connected host/runner |
|---|---|---|
| Linux account/group | `omnigent:omnigent` | `omnigent-runner:omnigent-runner` |
| System unit | `/etc/systemd/system/omnigent.service` | `/etc/systemd/system/omnigent-host.service` |
| Home/tool installation | `/var/lib/omnigent`, `0700` | `/var/lib/omnigent-runner`, `0700` |
| `OMNIGENT_CONFIG_HOME` | `/var/lib/omnigent/config`, `0700` | `/var/lib/omnigent-runner/config`, `0700` |
| `OMNIGENT_DATA_DIR` | `/var/lib/omnigent/data`, `0700` | `/var/lib/omnigent-runner/data`, `0700` |
| Runtime/scratch | `/run/omnigent`, `0700` | `/run/omnigent-runner`, `0700` |
| Administrative/application credential | Existing human admin seed used only inside the server bootstrap/invite boundary | Dedicated `omnigent-runner`, verified `is_admin == false` |

Each home is owned by its own account/private group. Managed config, env, token, and ownership-state files are `0600`; runner workspaces remain beneath its home. Use systemd `RuntimeDirectory=` and `UMask=0077`. Unit files contain no credentials and are root-owned `0644`.

Both units set the supported Omnigent config/data variables and explicit `HOME`, `TMPDIR`, and tool `PATH`. Use `ProtectHome=true`, `NoNewPrivileges=true`, `PrivateTmp=true`, `ProtectSystem=strict`, and `ReadWritePaths=` limited to the owning service's home/runtime; do not grant access to human homes, server state, human GitHub/SSH credentials, or unrelated infrastructure credentials. Human administration is through `sudo`, `sudo -u`, and root service management, not shared read groups.

Keep `/var/lib/bootstrap-omnigent` root-owned `0700` for existing route/firewall policy artifacts; it is not application state.

## Superseded Implementation Scope (Not Executable)

1. **Refactor identity and directory orchestration in `init.d/63-omnigent/run.sh`.**
   - Add strict, idempotent account validation/creation and top-level directory ownership/mode checks; never recursively chown existing data.
   - Replace deploy-user linger/user-bus setup with scrubbed `runuser` boundaries parameterized for `omnigent` and `omnigent-runner`. Reuse existing user steps 20 and 35 separately for each service home so uv, managed Python, nvm, tools, and harnesses are not shared writable state.
   - Preserve endpoint selection, root-owned policy artifacts, exact listener checks, and firewall -> private route -> fresh gate -> activation ordering. Refuse foreign system units/drop-ins/listeners and legacy endpoint collisions before account/unit/service mutation.

2. **Split `user-run.sh` into server and runner phases without duplicating tool/provider logic.**
   - Server phase: install/upgrade Omnigent, render the existing server providers and admin seed only beneath `/var/lib/omnigent`, and stage the server unit.
   - Runner phase: install its own tool/harnesses and render only runner config/provider state beneath `/var/lib/omnigent-runner`; it must never read the pinned adjacent `.env` or server files.
   - Root owns compare-before-write installation into `/etc/systemd/system`, daemon reload, enable/start/restart decisions, health/listener checks, and rerun idempotence. No service account can reload or manage its own system unit.

3. **Render two system units from step-owned templates.**
   - `omnigent.service`: main process `User=omnigent`, `Group=omnigent`, existing `omni server --host ... --port ...` entry point and protected server `EnvironmentFile=`.
   - `omnigent-host.service`: `User=omnigent-runner`, `Group=omnigent-runner`, native `python -P -m omnigent.host.service_entry --server ...` entry point and protected runner-only `EnvironmentFile=`.
   - For integrated server startup, retain the fresh Caddy/firewall gate as root using systemd's per-command `+` privilege prefix (or an equivalently explicit root-only prestart). Do not add either service account to `admins`; standalone omits this gate. `ExecStart` remains the unprivileged service identity.
   - `enroll_host.py` no longer installs or controls user units. Native worker execution is supervised only by the root-owned host unit.

4. **Mediate runner provider secrets without exposing admin/unrelated `.env` values.**
   - Add a bootstrap-renderer export mode that resolves the same declared provider inputs but emits only their required provider env mapping, with no config/state mutation. It runs as `omnigent` against the pinned adjacent `.env`; reject any provider reference to the admin-seed names rather than exporting administrator credentials.
   - Root redirects the JSON provider mapping into a pre-created transient `0600` file owned by `omnigent-runner` beneath its config directory, never into logs, command arguments, unit files, or root environment. The runner renderer consumes that file through `--provider-input` and writes its normal runner-only `0600` env. Remove the transient input via trap on success/failure; user dotenv parsing remains unchanged.
   - Reuse the existing parser, deep-merge, validation, optional-provider, and harness-readiness behavior for both identities. Do not create another provider schema or persist human admin credentials in runner state.

5. **Replace admin worker enrollment with standard non-admin invite enrollment in `enroll_host.py`.**
   - Reuse valid existing runner JWT/refresh state first and require `/auth/me` to identify `omnigent-runner` with `is_admin is False`; no new invite on an ordinary rerun.
   - When enrollment is required, the server-side helper authenticates as the existing admin solely within the server boundary and calls `POST /auth/invite` with `is_admin: false`. Return only the single-use invite to the runner through a protected handoff, never through logs or persistent server-readable runner files.
   - The runner generates a high-entropy one-time password, consumes the invite at `POST /auth/register`, verifies non-admin identity, then logs in with `issue_refresh: true` and stores the resulting ordinary non-admin JWT/refresh grant in its private `OMNIGENT_DATA_DIR/auth_tokens.json` (`0600`). Discard the password; do not reset accounts, mint admin invites, or reuse admin credentials for recovery.
   - Preserve the generated runner host ID and server endpoint across reruns. Start the host only after server health and runner authentication, then verify the runner-owned host is online using only runner credentials. If account creation succeeded but usable runner auth was not persisted, stop with an operator-review error instead of resetting accounts or editing host records.

6. **Update directly related regression coverage and concise documentation.**
   - Extend `tests/mock`, `test-provisioning.sh`, and `test_regressions.py` for the new orchestration, renderer secret boundary, and invite/login/token-reuse flows; keep existing unrelated scenarios intact.
   - Update `omnigent/linux-deployment.md`, `omnigent/host-model.md`, and affected README/AGENTS/codemap/config comments that currently mandate deploy-user user units, shared state, or admin worker ownership. Record the non-admin UI ownership limitation and the separate-migration requirement. Do not rewrite unrelated deployment docs.

## Failure and rerun requirements

- Existing unexpected account, group, directory, unit, listener, route/firewall state, or legacy deployment conflicts fail before mutation where practical; never kill/adopt a foreign process or repair production state.
- An unchanged rerun creates no new accounts/invites, does not rewrite files, and does not restart either service. A tool/provider/unit change affects only the owning service; a failed runner enrollment leaves server state intact and never falls back to admin worker auth.
- Provider secret export and admin invite handoff must be absent from command output and test logs. Tests use synthetic values and assert they occur only in their intended protected artifacts/pipes.
- The runner cannot read the server database, server admin seed/env/token files, daemon-registration state, or `/home/luke`; this follows from distinct UIDs, `0700` homes/config/data, `0600` files, no shared group, and `ProtectHome=true`, not from sandbox terminology.

## Completed implementation evidence (2026-12-27)

`bash init.d/63-omnigent/tests/test-provisioning.sh` passes 122 isolated scenarios, including 34 Python regressions. The suite now exercises the production unit-rendering path with the actual `/usr/bin/systemd-analyze verify` for both units in standalone and integrated modes, with existing synthetic executables and no expected-error allowance. It also refuses non-root preflight/root tool provisioning, enforces root-only mocked Caddy topology access, and checks that service provisioning does not invoke infrastructure CLIs. Retained final suite artifacts: `/home/luke/.tmpdir/omnigent-tests.hHfedV`.

Changed shell scripts pass `bash -n` and ShellCheck. Python `ruff check --no-cache --select E9,F` and `git diff --check` pass. Full configured Ruff still reports 17 diagnostics in preexisting, untouched code; the targeted check is not a claim of full Ruff cleanliness. The earlier 117-scenario result and permissive systemd/API mocks are superseded by this evidence.

No live service, production state, current-host account, account utility, service control, model call, Factory run or agent execution was performed. Live step 63, an idempotent live rerun, service/child identity and packet-path/reboot behavior remain operator acceptance on a disposable/rebuilt host.

## Offline validation and acceptance

Run only non-production checks from the repository root:

1. `bash init.d/63-omnigent/tests/test-provisioning.sh`.
2. New/updated mocked assertions for exact account -> unit -> child identity mapping, locked nologin/no-supplementary-group accounts, path ownership/modes, absence of `/home/luke`, non-admin enrollment, token/host-ID reuse, no admin/unrelated secret handoff, idempotent unchanged reruns, and safe refusal of legacy/foreign conflicts.
3. `bash -n` on every changed shell script; run ShellCheck only if already installed.
4. Render both units with synthetic safe endpoints/paths and run `systemd-analyze verify` where available; assert integrated prestart is root-only and `ExecStart` identities are correct.
5. Use the existing scratch/mock harness only. Do not provision a VM/container for this task or execute step 63, account utilities, service control, `omni run`, Factory, or an agent against this host/production.

Implementation acceptance requires the relevant existing and new offline tests to pass and a final report listing changed files, the exact account/service map, per-identity paths/modes, runner non-admin authentication and server-state denial, limitations, checks/results, and explicit confirmation that no live service, production state, or current-host account changed. Live service behavior, UI access under the runner application account, model calls, Caddy packet paths, and reboot persistence remain separate operator acceptance on a disposable/rebuilt host.
