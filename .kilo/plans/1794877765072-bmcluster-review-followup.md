# Execution plan: complete bmcluster review follow-up

**Plan ID / version:** bmcluster-review-1794877765072 / 1  
**Date:** 2026-11-17  
**Executor:** a fresh Kilo Code session already configured for **GPT-6.1 Sol** (`gpt-6.1-sol`), with repository file tools and sandboxed non-root shell access  
**Reasoning settings:** medium, standard mode where Kilo Code exposes those controls; do not switch model or reasoning variant mid-session  
**Run boundary:** local validation first, then separately approved disposable-host and two-host stages; no live rollout

This plan is an execution contract, not permission for commits, pushes, host provisioning, activation, or deployment.

## 1. Objective and non-goals

Produce a reviewed bmcluster change set whose documented review findings have current-source regression evidence, followed by operator-executed installation, rollback, firewall, SSH, systemd, and two-host acceptance evidence on disposable hosts. Update `docs/bmcluster-review-followup.md` so every item is accurately marked **passed**, **failed**, or **blocked**, with exact evidence and remaining risks.

The end state is **ready for an independent operator acceptance decision**, not activated or approved for production. The forced SSH deny, disabled/inactive units, deny-only UFW rule, absent activation marker, and absent membership state must remain intact outside explicitly authorized disposable protocol tests.

Non-goals:

- No commit, push, branch operation, stash, reset, rebase, or cleanup of existing work.
- No agent-run `sudo`, root shell, setuid/helper bypass, Docker/socket privilege, privilege-escalating namespace, or mutation of the current host.
- No edits to gitignored host confs, live SSH/UFW/systemd state, existing Caddy/container stacks, or the already committed Sol skill at `f40e490`.
- No `bmcluster init`, `join`, enrollment, SSH activation, discovery enablement, or live rollout except the explicitly gated disposable two-host procedures derived from the separate cluster repository.
- No fixes to the cluster executable in this bootstrap change set; findings there become a separate handoff.
- No unrelated changes to other plan files, `gpt6-research/`, or pre-existing user work.

## 2. Authority, baseline, and artifacts

Instruction precedence is the repository `AGENTS.md`, user rules, this plan, then the reviewed source. Existing uncommitted edits are user work: inspect and preserve them; never discard them to obtain a clean test state.

Baseline inputs:

- `docs/bmcluster-review-followup.md`: findings and required acceptance stages, dated 2026-11-17.
- Current uncommitted `init.d/65-bmcluster/run.sh`, units, `.requires`, `init.d/lib/conf.sh`, `example.bootstrap.conf.yml`, `AGENTS.md`, `README.md`, `docs/codemap.md`, and `docs/cluster.md`.
- `.kilo/plans/1792957086987-broadminde-cluster-foundation.md`: task-6 two-host verification matrix.
- The separate cluster repository and its actual CLI/help only when the operator supplies its checkout and reviewed release correspondence.

The old harness was interrupted and is not an acceptance artifact. Rebuild or recover it under `$HOME/.tmpdir/bmcluster-review-1794877765072/`, then rerun it against the **current** source. Never carry forward a previous pass without new output.

Allowed repository writes, only when needed to fix a demonstrated defect or reconcile documentation:

- `init.d/65-bmcluster/{run.sh,bmcluster.service,bmcluster.socket,.requires}`
- `init.d/lib/conf.sh`
- `example.bootstrap.conf.yml`
- `AGENTS.md`, `README.md`, `docs/codemap.md`, `docs/cluster.md`
- `docs/bmcluster-review-followup.md`

Harnesses, disposable fixtures, command traces, and sanitized logs belong in the named scratch directory. Do not add a generic test framework or production path-configurability solely to make mocking easier. No secret values, private keys, host-conf contents, tokens, or sensitive command output may enter logs, documentation, diffs, or the completion report.

## 3. Ordered execution

### S0 — Freeze the baseline and establish scope

**Depends on:** none  
**Action:** Record `git status --short`, the complete tracked/untracked bmcluster file list, relevant diffs, and `git diff --check`. Confirm the current source still contains the removed in-Match `PermitUserEnvironment` defect fix and that no unrelated edits are mistaken for bmcluster work.  
**Evidence:** A baseline file manifest and source diff in scratch; no source mutation.  
**Failure:** Stop on an unexpected root/privilege requirement, secret exposure, conflicting instructions, or ambiguity over file ownership.

### S1 — Fix only demonstrated current-source defects

**Depends on:** S0  
**Action:** Review the full change set against all ten findings before editing. Reproduce a defect with a focused harness case, make the smallest compatible edit, and rerun the entire harness after every edit. Preserve the closed-host design rather than weakening assertions to obtain a pass.  
**Required source invariants:**

1. SSH candidates are rendered and validated in the same directory, atomically installed, and recoverable through reload/daemon-health failure.
2. Service and socket active/activating or enabled states are rejected both before and after mutations.
3. `DEPLOY_USER=bmcluster` and privileged/out-of-range control ports fail before account mutation.
4. One managed SSH block is first and terminated by `Match all`; it contains no `PermitUserEnvironment`; effective policy denies loopback and representative remote contexts, and globally enabled user-environment settings fail closed.
5. UFW must be active; the current managed deny is first; only bootstrap-owned stale endpoints are removed; exactly one current endpoint remains.
6. HTTPS downloads have connect, total, low-speed, retry-window, redirect-protocol, per-file, and post-download limits, with signed-manifest and checksum verification before host changes.
7. YAML-only exact `versions.bmcluster`, capability gating, account/group behavior, and documentation remain consistent.

**Evidence:** Focused failure before each fix, passing complete harness afterward, and a minimal inspectable diff.  
**Failure:** After two failed attempts at the same defect without a new diagnosis, stop with the failing case and current diff; do not retry by bypassing a guard.

### S2 — Complete the isolated current-source harness retest

**Depends on:** S1  
**Tool scope:** Non-root Bash/Python standard-library fixtures and installed OpenSSH tools in scratch; no network and no writes to real `/etc`, `/usr`, `/var`, `/run`, account databases, systemd, or UFW. Mock privileged commands and redirect any executed test copy into scratch. If extracting functions or transforming paths in a test copy, record the exact extraction/transformation and verify that the production source remains byte-identical except for intentional reviewed edits. Do not present a transformed-copy result as a real-host installation.

**Required cases and independent evidence:**

- **SSHD candidate/rollback:** initial install and idempotent rerender; removal of exactly one old managed block; duplicate/malformed marker rejection; competing `Match` contexts; valid global directives after `Match all`; actual `sshd -t -f` and `sshd -T -f -C` checks for loopback and remote fixtures using disposable host keys. Assert public-key-only authentication, no password/kbdinteractive/TTY/forwarding/X11/user-RC/user-environment, and `ForceCommand /usr/bin/false`. Inject candidate-validation, post-install-validation, reload, and daemon-health failures; verify restoration and rollback reload. Inject restore failure and verify the backup is retained with a loud error. Assert no invalid `PermitUserEnvironment` appears in the managed Match block.
- **Unit guards:** for both service and socket, test inactive/disabled acceptance and active, activating, and enabled rejection; include the explicitly supported failed/masked states. Verify the post-mutation guard is reached and rejects a state change.
- **Account/port preflight:** reject the self-operator account and ports below 1024 or above 65535 before any mocked account/group mutation; accept boundary ports 1024 and 65535 in otherwise valid fixtures.
- **UFW:** inactive rejection; a broad earlier allow; insertion at rule 1; stale old endpoint removal; duplicate IPv4/IPv6 owned rules; preservation of unrelated rules; post-run active assertion; exactly one current managed endpoint. Exercise both `ufw show added` parsing and `ufw status numbered` priority checks.
- **Downloads/trust:** command traces contain every required curl bound and size cap; empty, oversized, stalled/low-speed, retry-exhausted, redirect/downgrade, bad signature, missing/duplicate checksum, and checksum-mismatch cases fail before mocked host mutation. Use synthetic fixtures only; never self-sign a production-looking release to satisfy the trust-anchor prerequisite.
- **Configuration:** `cluster` is the sole `.requires` capability and defaults off; an enabled step requires an exact `vX.Y.Z` YAML pin with no `latest` or environment fallback; cluster scalar parsing and documented fields agree with `conf.sh`.

**Evidence:** A single final harness run with every case explicitly `PASS`; zero `FAIL`, `SKIP`, or unrun required cases. Save the command, sanitized output, source hash, and harness revision in scratch.  
**Failure:** Any failed/missing case leaves local validation incomplete and blocks disposable-host instructions beyond inspection.

### S3 — Run static and documentation checks

**Depends on:** S2  
**Action:** Run `bash -n` on every changed shell file, ShellCheck on `init.d/65-bmcluster/run.sh` and `init.d/lib/conf.sh`, and `git diff --check`. Inspect `.requires`, unit files, capability count/table, version semantics, deploy-account list, and SSH/UFW activation documentation against the code. Validate any bundled skill metadata only if that skill was actually changed; otherwise do not redo or claim the separate Sol skill validation.  
**Evidence:** Exact commands and zero unexpected diagnostics. A local `systemd-analyze verify` diagnostic that `/usr/local/bin/bmcluster` is absent is **not** host validation and must remain listed as a pending host gate.  
**Failure:** Fix in-scope source defects and repeat S2–S3; do not suppress meaningful ShellCheck or sshd diagnostics.

### S4 — Independently review the complete diff

**Depends on:** S3  
**Action:** Give a fresh read-only Kilo Code reviewer the complete current bmcluster diff, untracked step files, follow-up note, harness cases/results, and this plan. The reviewer must inspect the same uncommitted source snapshot, not a clean worktree missing those edits. Require findings by severity covering security boundaries, idempotence, failure/rollback paths, documentation accuracy, and unrelated changes. Serialize reviewer fixes; no concurrent writers.  
**Evidence:** No unresolved critical/high findings; each finding is fixed with S2–S3 rerun or explicitly recorded as an accepted limitation by the operator. A clean review does not substitute for host verification or operator acceptance.  
**Failure:** Stop on disagreement over security behavior or insufficient evidence.

### Gate A — Local evidence and release-trust review

**Depends on:** S4  
**Action:** Update the follow-up note with local results only. Give the operator the complete diff and exact pending gates. Before disposable installation, the operator must supply: two isolated disposable supported Debian/Ubuntu hosts with snapshots/console recovery; an exact signed release; the reviewed release/artifact relationship; an independently established Ed25519 public trust anchor; non-secret host settings; and explicit approval of the generated runbook. Verify key fingerprints through an independent channel without printing private material.  
**Stop condition:** Missing signed release/trust anchor or disposable hosts means the overall objective is **blocked**, not passed. Local completion may be reported, but installation cannot be simulated into acceptance.

### S5 — Produce the disposable-host operator runbook

**Depends on:** Gate A  
**Action:** Generate host-specific commands from operator-approved configuration, without editing host confs. The operator runs all privileged commands manually from the reviewed repository root. Include snapshots/rollback, expected output, negative tests, cleanup, and non-privileged checks. At minimum the core installation sequence is:

```bash
sudo ./init.sh 65-bmcluster
sudo ./init.sh 65-bmcluster   # idempotence
```

Add exact configured `sshd -T -C` contexts, signed-manifest/binary digest comparison, unit state checks, account/group checks, UFW inspection, and marker/state absence checks. Do not invent cluster CLI syntax; derive later commands from the supplied release and cluster repository.

### S6 — Operator executes disposable installation and failure tests

**Depends on:** S5 plus explicit approval of every fault-injection block  
**Action:** The operator runs the runbook on each disposable host; Sol inspects sanitized results and does not execute the privileged commands. Serialize mutations and keep a console/snapshot recovery path. Required evidence:

- Fresh install and second-run idempotence; verified binary and manifest match; expected ownership/modes; locked `bmcluster` account with nologin and no extra groups; only the intended deploy operator in `bmcluster-operators`.
- `bmcluster.service` and `.socket` remain inactive and disabled before/after reruns; `/etc/bmcluster/activated` and membership state are absent; no ingress allow is added.
- `systemd-analyze verify /etc/systemd/system/bmcluster.service /etc/systemd/system/bmcluster.socket` succeeds on the host with the reviewed `/usr/local/bin/bmcluster` installed; any warning is recorded and resolved or accepted explicitly.
- Effective sshd syntax/policy passes for loopback and representative remote contexts; real SSH attempts cannot obtain a shell, PTY, forwarding, sudo, Docker, or deploy-home access. The forced deny remains installed. Any disposable test credential is unique, non-production, and removed afterward.
- UFW remains active, the narrow managed deny is first ahead of a pre-existing broad allow, stale owned endpoints are removed, unrelated rules survive, and effective packet-filter/order inspection agrees with `ufw status numbered` and `ufw show added`.
- Validation/reload/health fault injection restores the prior sshd config and daemon state; restore-failure handling retains its backup and reports loudly. Compare hashes/state before and after each negative test.
- Enabled-unit guards are exercised for service and socket, with cleanup afterward. For active-state guards, use an operator-reviewed **test-only harmless unit fixture**, never the real bmcluster daemon or activation marker; verify the installer refuses before mutation, then stop/remove the fixture and restore the reviewed units.

**Evidence:** Per-host command/result checklist, before/after hashes where relevant, expected nonzero results for negative tests, and final inactive/disabled/deny-only state.  
**Recovery:** On unexpected mutation or unrecovered SSH/systemd/UFW state, stop all further tests and use the approved snapshot/backup procedure. Do not continue to two-host admission.

### Gate B — Disposable-host acceptance review

**Depends on:** S6  
**Action:** Independent reviewer and operator inspect all per-host evidence and the final diff. Any source change requires repeating S2–S4 and affected S6 tests. Only explicit operator approval opens the disposable two-host protocol stage; it does not approve live rollout.

### S7 — Operator executes the two-host verification matrix

**Depends on:** Gate B; matching cluster source/release and two resettable disposable hosts  
**Action:** Derive an exact runbook from the actual cluster repository and release help. Execute only through the operator. Cover the foundation plan's task 6: same-LAN DNS-SD, actual overlay multicast capability (or an explicit unavailable result), manual DNS/IP admission across LANs, approve and auto policy, duplicate/ambiguous discovery, restart and address/DNS change, peer loss, partition/reunion, conflicting/replayed decisions, block/unblock/delete/leave, forced orphan-reset safeguards, administrator/recovery-key backup and recovery, SSH reconciliation and privilege denial, operator-socket permissions, and firewall/interface exposure. Confirm pending versus acknowledged status during partitions and never claim cluster-wide revocation without acknowledgements.  
**Evidence:** Sanitized per-test topology, release/revision IDs, commands, observed state on both hosts, negative authorization results, recovery results, and final cleanup.  
**Failure:** A bootstrap defect returns to S1 and repeats dependent gates. A cluster executable/protocol defect stops this stage and produces a separate cluster-repository handoff; do not patch around it in bootstrap.

### S8 — Final reconciliation and operator acceptance handoff

**Depends on:** S7  
**Action:** Reconcile every row and all six required follow-ups in `docs/bmcluster-review-followup.md` with observed evidence. Record unresolved limitations, the reviewed source/release IDs, approvals, and the fact that no live deployment or commit occurred. Keep the production SSH deny and no-auto-activation language unless a later separately authorized change says otherwise.  
**Evidence:** Independent final inspection agrees with the note and repository diff. Successful tests support an operator acceptance decision only; they do not activate bmcluster or authorize production rollout.

## 4. Global controls and recovery

- Enforce write/network/approval limits in Kilo Code sandbox and tool permissions. Network is disabled for local fixtures; later access is limited to the operator-approved HTTPS release endpoint and required disposable test traffic.
- Use one writer at a time. Only the independent review is parallelizable, and it is read-only against a frozen source hash.
- Never discover or print secrets, read unrelated SSH keys, use alternate channels after denial, weaken validation, or fabricate command output.
- Do not alter git history or index. The change set remains uncommitted unless a separate explicit user request later authorizes a commit.
- Every repository edit is reversible through a saved baseline patch in scratch; host recovery uses the operator-reviewed snapshot plus sshd/unit/UFW backups. Cancellation alone is not rollback.
- Any omitted, `incomplete`, blocked, or failed required check keeps the corresponding stage unfinished.

## 5. Completion report

Report completed step IDs, exact modified paths, source/release hashes, harness/static commands and results, independent review findings, each operator gate and result, all deviations/unrun tests, remaining risks, and the next action. Distinguish clearly among:

1. local validation complete;
2. disposable-host acceptance complete;
3. two-host verification complete;
4. operator accepted the change set;
5. live rollout — always outside this plan.

The next action after full success is an operator decision on the uncommitted, verified change set; no automatic commit, activation, or deployment follows.
