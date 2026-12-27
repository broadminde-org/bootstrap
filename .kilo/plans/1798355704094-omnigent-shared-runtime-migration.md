# Omnigent Shared Runtime Migration

Disposition: completed (source/offline qualified; installation success operator-reported)
Executor: GPT-6.1 Sol in an implementation-capable Kilo session with bounded subagents. Inherit actual model/provider/tool permissions; do not change models or invent runtime controls.

## Objective And Current State

Independent root steps provision immutable uv/CPython/Node runtimes; step 63 consumes them for isolated Omnigent server/runner environments without executing other steps or accessing human homes. Preserve identities, non-admin runner authentication, providers, infrastructure gates and private state. Deliver source, regressions, documentation and operator acceptance commands. Agent execution is offline only.

Baseline: commits `27596f1`/`239712b` and `.kilo/plans/1798341694286-omnigent-service-identity-isolation.md`. Its completed runtime assumptions are superseded, not executable. The 122 mocked scenarios/34 Python regressions missed the operator's exit-126 failure calling step 20 through `/home/luke` (`0700`). Helpers/config have the same access problem; native installers conflate nvm runtime and npm prefix. Legacy files were reportedly cleared; current accounts/data/services and cleanup remain unqualified. Do not infer a clean host.

Required contracts: repository `AGENTS.md`, loaded Plan Lifecycle, Config Hygiene, Execution Focus, Workspace Temp, and applicable Python/init-d skills. The user's explicit prohibition on step-to-step execution supersedes the earlier plan/AGENTS instructions to invoke steps 20/35. Update that instruction owner rather than adding a competing rule.

Migration implementation: root defaults removed; independent runtime installers
and import-safe validator implemented; step 63 consumes validated selections,
private inputs and installed helpers. Read-only admission, inode-bound handoffs,
atomic unit/picker publication, reload-intent markers, health-qualified activation
receipts, protected token reuse and recorded Claude exposure migration are covered
offline. PyYAML belongs to step 05. Systemd uses root-owned `0600`
`server.environment` / `runner.environment` projected from trusted pinned inputs,
never service snapshots; private `config/env` remains application-owned and root
prestart uses isolated system Python. Node normalizes restrictive umask and rejects
ambient download proxy inheritance.

Documentation and instruction owners are reconciled against final source. The
historical plan retains its original receipts and explicitly superseded scope.
The operator's step-15 run downloaded CPython 3.13.18 but refused uv's root-owned,
empty, single-link `0666` `python/.lock`. Non-privileged metadata confirmed that
lock and a canonical managed minor-version alias; uv 0.14.0 source confirms its
deliberate lock mode overrides umask. Earlier mocks omitted both artifacts.
Step 15 now prepares the exact validated lock as `0644` without replacing its
inode, rejects foreign/linked/nonempty/unsupported lock state, and resolves
managed aliases before tree inspection. Shared runtime validation is unchanged.
The Python correction's 156-test qualification and independent review remain
authentic prior evidence. The operator's step-25 failure at 2026-12-27T12:24:45Z
exposed valid `v27.0.0-alpha.0.5.0` entries in the official Node index that the
stable selector incorrectly rejected. Step 25 now validates and skips supported
prerelease entries, never selects them, and still rejects malformed input.
Focused 22-test Node suite and changed-file lint/format pass. Read-only selection
against the current official index succeeds for x64/arm64 (`26.15.1` for `latest`);
no runtime artifact was downloaded. Final combined qualification and doc/evidence
reconciliation are complete: 158 tests passed with zero skips. No remaining agent
execution queue or unresolved user decision.
Operator output at 2026-12-27T12:18:28Z confirms corrected step 15 selected uv
0.14.0 and CPython 3.13.18 successfully, with root-owned `0644`, single-link lock
and selection record. At 2026-12-27T12:43:24Z the operator reported all installation
steps finished successfully. Detailed step-25/63 output was not supplied; this is
operator-reported installation completion, not independent service qualification.
Current-host accounts/data/services, live isolation, native/model calls, network
paths and reboot remain unqualified operator work. Source inspection is not acceptance.

## Latest Node Correction Evidence (2026-12-27)

- Source correction commit: `aff1df7` (`fix: skip prereleases in the official Node index`).
- A mixed-index regression reproduced the exact pre-fix error before correction.
  Valid alpha/RC entries are now skipped for all requests; stable-only/LTS selection
  and malformed version/platform/LTS refusal remain. No fallback or new pin.
- Final combined command `bash init.d/63-omnigent/tests/test-provisioning.sh`:
  completed monitor `bgp_2b77745270018UqlrQzD7Bhvf0`, exit 0; **158 passed, zero
  skips** (Python 34, Node 22, regressions 35, picker 8, inputs 24, native 18,
  orchestration 17), including real unit verification. Changed Node source/tests
  pass full Ruff and formatting; final critical lint and whitespace checks pass.
- Read-only pure selection against https://nodejs.org/dist/index.json succeeded
  for x64/arm64, returning stable LTS `26.15.1` for `latest` at check time. This is
  live index compatibility, not runtime installation or a hardcoded deployment pin.
- Runtime/deployment docs are reconciled; host config, shared validator and
  deploy-user tooling are unchanged. No agent executed privileged provisioning.
  The operator reported all installation steps successful at 2026-12-27T12:43:24Z;
  detailed step-25/63 receipts and unchanged-rerun/service acceptance are absent.

## Correction Evidence (2026-12-27)

- Source correction commit: `bb59c86` (`fix: handle uv Python locks and managed aliases`).
- Before the fix, a realistic uv lock/alias fixture reproduced the operator's
  exact `.lock` rejection. The earlier 152-test result did not cover these artifacts.
- Final combined command: `bash init.d/63-omnigent/tests/test-provisioning.sh`.
  Receipt: completed monitor `bgp_2b768da5a001LjIPqPnBlqKx2e`, exit 0.
  **156 tests passed, zero skips**: Python 34, Node 20, existing regressions 35,
  picker 8, private inputs 24, native 18, orchestration 17, including real unit
  verification. Fresh/partial recovery, inode preservation, no-install reruns,
  unsafe lock refusal and managed-alias containment are exercised offline.
- Full Ruff and formatting pass for changed installer/tests; shared validator and
  shell wrappers are unchanged. Prior baseline lint qualifications below remain.
- Independent review `ses_d4897415bffeEXKhvWLr40v087` reported no findings in the
  correction against the unchanged runtime validator. It was source-only.
- Exact live metadata observed non-privileged: `python/.lock` root:root, regular,
  empty, mode `0666`, one link; minor alias points to canonical CPython 3.13.18.
  Version-matched uv source:
  https://github.com/astral-sh/uv/blob/0.14.0/crates/uv-fs/src/locked_file.rs#L298-L338
  confirms deliberate `0666` creation and existing-file reuse. Initial broader
  uv filesystem-module fetches included unrelated utilities; only lock creation
  informed the fix. No agent modified `/opt` or ran privileged provisioning.
- AGENTS/README/codemap/deployment docs describe the narrow lock preparation,
  canonical aliases and operator retry. Final whitespace/status checks retain
  host inputs and user tooling. The operator explicitly requested the remaining
  correction/documentation commits at 2026-12-27T12:43:24Z; no push was requested.
- Operator receipt, supplied in this session at 2026-12-27T12:18:28Z:
  `/usr/bin/python3 -c 'import yaml'` succeeded; step 05 reported python3-yaml
  already current and no package changes. After the earlier failed attempt,
  corrected `sudo ./init.sh 15` succeeded with `uv 0.14.0, CPython 3.13.18 selected`.
  The operator's `stat` reported root:root `644`, one link each for
  `/opt/bootstrap/runtimes/python/.lock` and `python.json`. This qualifies step-15
  recovery and published metadata only, not service activation or broad isolation.

No executable agent queue remains. Operator step-15 recovery is verified and all
installation steps are reported successful. Broader live acceptance below remains
separate; installation success does not prove model calls, access isolation,
unchanged reruns, packet paths or reboot persistence. The explicit commit request
at 2026-12-27T12:43:24Z supplies authority for these corrections; push and further
deployment require separate requests.

## Settled Decisions

- Omnigent first: leave deploy-user steps 20/35, Ruff, nvm, developer npm tools, profiles, projects and lockfiles unchanged. Shared runtimes do not replace those installations in this workstream.
- Directory steps `init.d/15-python-runtime` and `init.d/25-node-runtime`, each `.requires: omnigent`, use independent available step numbers. Reuse the existing capability and version keys; no new capability or host configuration schema.
- uv/CPython and Node are root-owned, versioned, readable/executable by service users but never service-writable. No replacement of OS Python, alternatives changes, application packages in distro Python, shared writable app environments, or global shell/PATH changes.
- Side-by-side upgrades: runtime steps install/validate and atomically publish selections, never control services. Step 63 snapshots the validated selection, provisions private environments for it, and restarts only affected services. Keep old runtimes, tool environments and CLI prefixes; no automatic pruning.
- Python retains numeric major/minor/exact requests, managed-only matching reuse without incidental patch upgrades, and `latest` resolution from the selected uv's stable catalog. Omnigent independently requires CPython 3.12+. Node exact/partial requests remain supported; shared Node `latest` means the newest stable release actually marked LTS in the official index. No guessed versions or silent fallback. The unchanged user Node installer retains its current behavior.
- Root reads only the runner-selected host config and its adjacent `.env`, using supported parsing, and projects whitelisted private service inputs. Server receives provider inputs plus the two existing admin-seed keys; runner receives provider inputs only. Never copy the entire `.env`, expose unrelated secrets, widen `/home/luke` permissions, or put secrets in argv, logs, manifests, unit files or root ambient environment.
- Preserve `/var/lib/omnigent` and `/var/lib/omnigent-runner` (`0700`), separate config/data, credential files (`0600`), system units with the same User/Group, runtime directories, hardening, host ID and valid non-admin JWT/refresh state. Human legacy deployments remain refused, not adopted.

## Runtime And Input Contracts

Use `/opt/bootstrap/runtimes` as the managed root-owned store. A small library under `init.d/lib/` owns selection metadata validation and version-request handling; it is sourceable and has no provisioning on import. Do not introduce a generic installer framework.

Python owns versioned uv/managed CPython and `python.json`; Node owns versioned official distributions and `node.json`. Records are root-owned `0644`, with schema/version/request and canonical executable/bin paths only; publish atomically after verification with component locks. Freeze directory/record contracts before parallel work. Never shell-source records. Reject foreign ownership, writable/unsafe paths, dangling links, escape, wrong versions or missing artifacts. Do not adopt foreign `/opt` contents or overwrite `/usr/local/bin` executables.

Pass absolute uv/CPython/Node-bin and private tool-root/bin/CLI-prefix inputs. Use version-qualified collections such as `$HOME/tools/python-<full-version>` and `$HOME/cli/node-v<full-version>`. Set `UV_TOOL_DIR`, `UV_TOOL_BIN_DIR`, private uv/npm caches, `npm_config_prefix` and disabled Python downloads. Unit PATH contains selected private CLI/tool and immutable Node/uv bins, not nvm or another identity's paths. Install environments at final paths; do not relocate virtual environments.

Install immutable helper code compare-before-write beneath `/usr/local/lib/bootstrap/omnigent`, with safe readable paths and no tests/secrets/full-repo copy. Service phases and integrated prestart use it, never human-home paths. Root preflight precedes service/account mutation; service phases do not source root provisioning or numbered user steps.

Root projects only `omnigent.providers`/`omnigent.inference` plus whitelisted credentials into transient private snapshots/JSON. Renderer dotenv/reference rules, server-only JSON input, provider-only runner validation and server-input invitation preserve optional providers, alias rejection and lossless escaping. Use immutable helper code and trusted system Python/PyYAML (`python3-yaml` is owned by step 05 and required by step-63 preflight), never service-writable Python/modules as root. No secret reverse-import into tracked files.

## Prior Migration Evidence (2026-12-27)

- Final combined command: `bash init.d/63-omnigent/tests/test-provisioning.sh`.
  Receipt: completed monitor process `bgp_2b7243591001iRMWS7w3Yx3Cus`, exit 0.
  **152 tests passed, zero skips**: Python runtime 30, Node runtime 20, existing
  regressions 35, picker 8, private inputs 24, native helpers 18, orchestration 17.
  Real copied orchestration exercises installed service helpers and both identities
  behind fail-closed privilege/network mocks; actual `systemd-analyze verify`
  accepts both real unit templates in standalone/integrated cases.
- Bash syntax passes for every changed/new Bash script, individually checked.
  ShellCheck passes with `-x -P SCRIPTDIR` for runtime runners, root/service
  orchestration, shell test entry point and changed common/env libraries.
  `tests/mock` is Python, checked with Ruff, not ShellCheck.
- `ruff check --no-cache --select E9,F` passes across all runtime/step-63 Python.
  Full Ruff passes on new runtime code, input projector, enrollment, picker and
  new/updated focused tests including the Python mock. Full step-63 Ruff retains
  **24 baseline diagnostics**: acme_dns 2, caddy_preflight 3, provision_codex 3,
  provision_optional 2, render_config 7, test_regressions 7. Each retained category
  was compared against `git show HEAD:PATH` through Ruff's stdin interface; no
  new diagnostics are hidden by a blanket waiver. This is not full Ruff cleanliness.
- Independent bounded reviews reported no remaining root-boundary findings
  (`ses_d4902b2f7ffeQh23N2vl5JTNrX`, final review;
  `board_296f5f44-bdbd-49d5-89f4-b8e3d7210c26`) after admission, handoff,
  publication and environment corrections. Runtime review's restrictive-umask
  finding was fixed; the final combined suite includes that regression and the
  subsequent Node proxy-inheritance regression. Reviews are source evidence,
  not live acceptance. Prior implementation transcript:
  `ses_d491cd442fferL6X822NgNl9G4`.
- Documentation: `AGENTS.md`, `README.md`, `docs/codemap.md`,
  `example.bootstrap.conf.yml`, `omnigent/{linux-deployment,host-model,provider-provisioning}.md`
  and the historical identity-isolation plan now describe independent selectors,
  private runtime/CLI ownership, transient handoffs, trusted root environments,
  receipts, operator backups/rollback and unchanged user tooling. Source inventory
  is 24 active root steps and 17 user steps, excluding disabled root 45.
- Independent documentation review `ses_d48d03b3fffeEw8Kdp1HDDgwfm` identified
  incomplete restart-trigger wording, real-host DNS examples, prospective provider
  schema language and hardcoded firewall identity verification. All four were
  corrected: helpers/root environments and receipt-driven recovery are explicit;
  DNS uses a synthetic example; provider behavior is current; verification selects
  the configured firewall app. Final `git diff --check` passes; status inspection
  confirms no host-input, staged-state or deploy-user-tooling changes.

No privileged provisioning, current-host account/service changes, runtime downloads,
live model calls, firewall mutation or reboot acceptance occurred. Host confs and
secrets were preserved. Commit, push, publication and deployment remain separate
explicit authorization gates. These prior receipts do not qualify the current correction.

## Delegation And Authority

Coordinator owns shared contracts/harnesses, integration and completion. Give children exact files, evidence and stop conditions; no concurrent writers to shared files/records/library. Docs may proceed after interfaces settle, not certify unintegrated claims. Board messages report material interfaces/blockers/results, not polling or authority. No model overrides or scope expansion by peers.

Agents edit specified source/tests/docs/plans and run offline checks under actual permissions. No real sudo/runuser transitions, apt/account utilities, provisioning, service control, Docker escalation, native/model calls, cleanup or reboot. Mock downloads; live installs are operator-only. Scratch uses `$HOME/.tmpdir`; no secret discovery/captures. Commit/push/deploy/publication need separate requests. No compatibility shim restoring step calls/nvm; retain old owned environments unused.

## Acceptance And Evidence

- Independent selectors for steps 15, 25 and 63; missing runtimes make 63 fail before mutations with actionable guidance. No step executes any numbered step, directly or through a runner.
- Runtime tests establish actual-LTS/partial/exact/latest handling, selected-config/real-env precedence, canonical immutable artifacts, component-specific publication, no service controls, unchanged reruns and older-version retention. OS Python and user tooling remain unchanged.
- Private-input tests establish selected-file pinning, narrow configuration, optional providers, direct/aliased admin exclusion, lossless JSON, protected destinations/cleanup and zero admin/unrelated inputs delivered to runner. No service needs human-home access. Ownership tests simulate distinct UIDs; they are not live filesystem-isolation proof.
- Native tests establish split runtime/prefix success, wrong runtime ownership/writability, prefix mismatch, symlink/escape/shadowing refusal, fresh compatibility probes, private Claude SDK/picker mutation, and existing provider/model semantics.
- Existing and new regression suites pass, including `test_regressions.py` and `test_picker.py`; `bash -n`/ShellCheck cover every changed/new shell script; configured Python lint applies to changed code, with preexisting failures explicitly identified rather than waived. Run `git diff --check` and inspect the final status/diff for unintended writes/secrets.
- Render both real unit templates with synthetic executable paths and use real `systemd-analyze verify` in standalone/integrated modes. Assert correct User/Group, hardened paths, root-only integrated prestart, explicit runtime/CLI/tool PATH and changed-only service actions. No expected-error allowance substitutes for a valid unit.
- Report exact changed artifacts, runtime/CLI/state ownership, usable selectors, results/receipt locations and limitations. Mark source/offline completion only after required checks; preserve genuine blockers rather than declaring live readiness. No current-host account/service/production state changes by agents.

## Operator Rollout Gate

Not executable by agents and not authorized by plan approval. The documentation must give exact commands from the repository root for `sudo ./init.sh 15-python-runtime`, `sudo ./init.sh 25-node-runtime`, then `sudo ./init.sh 63-omnigent`; selectors are independent and do not install prerequisites implicitly. Also document normal full-run/resume behavior. On a disposable/rebuilt host, or the operator-reviewed partial new layout, establish backups and exact ownership/listener/unit state first; do not assume prior cleanup is sufficient.

Operator checks: fresh standalone/integrated setup, unchanged rerun/no restarts/invites/host-ID change, service/child UIDs, denial of runtime writes/cross-service/human-home access, runner ownership/connectivity, harness/model calls, HTTPS/firewall paths and reboot. Runtime-only upgrade must not touch active services before explicit step 63. Rollback retains old runtimes/private environments/unit backups and requires application/schema compatibility review. Never reset accounts/host IDs, move databases, deregister routes or delete old installs automatically; preserve active state where possible and stop with operator guidance on failure.

## Implementation Interfaces

Frozen interface: `init.d/lib/runtime.py` is a standard-library-only, import-safe
validator/version library. Records at `/opt/bootstrap/runtimes/python.json` and
`node.json` use `schema: 1`, `request`, `version`, with Python `uv_version`,
`uv`, `python`, `install_dir`, and Node `node_bin`. Paths are absolute canonical
paths beneath the store. `python3 runtime.py validate --root ROOT --python-request
REQUEST --node-request REQUEST --uv-request REQUEST` emits only validated
`OMNIGENT_UV`, `OMNIGENT_PYTHON`, `OMNIGENT_PYTHON_VERSION`,
`OMNIGENT_NODE_BIN`, `OMNIGENT_NODE_VERSION`, `OMNIGENT_PYTHON_INSTALL_DIR` lines.
Native helpers require separate `--node-bin` and `--cli-prefix`; picker retains
its interpreter-anchored boundary. Private tools use `$HOME/tools/python-VERSION`
and `$HOME/tools/python-VERSION/bin`; npm uses `$HOME/cli/node-vVERSION`.
Service inputs use transient private `config/.bootstrap-input.json` snapshots containing
only projected configuration and role-appropriate resolved environment values.
Services receive neither the host config path nor ambient credential inputs.

## Remaining Gates

No agent implementation or documentation actions remain. The operator supplies
reviewed fresh/partial host state, coherent backup receipts and privileged execution
for the rollout gate above. Offline selected-uv capability tests are not proof of
live official-artifact installation; incompatible installed CLI behavior or foreign
production state must stop the dependent operator action without permission
widening or fallback. Installation success is operator-reported; independent
service qualification, unchanged rerun, service-user access denial, runner ownership/
connectivity, model/native calls, HTTPS/firewall paths and reboot remain required.
