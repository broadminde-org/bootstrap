# Review: macOS Compatibility Plan Execution

**Date:** 2026-12-15
**Reviewer:** Kilo (source/offline review pass)
**Subject:** `_plans/macos-compatibility.md` (disposition: blocked — authorized source/offline slice implemented; live qualification pending)
**Scope:** Verification of the plan's claimed evidence against the actual worktree, plus a code-quality review of the substantive changes. No live target provisioning was performed or claimed.

## Verdict

The plan's claims check out against the actual worktree. All claimed offline test receipts reproduce, lint/syntax gates pass, the recorded incidents are accurate and still unresolved (not stale), and the plan's blocked disposition is honest — no completion overclaim.

## Verification Results

All claimed test receipts reproduced locally (exit 0 each):

| Suite | Result |
|---|---|
| `tests/config-admission.sh` | 57 pass |
| `tests/docker-provisioning.py` | 15 pass |
| `tests/provisioning.py` | 16 pass |
| `tests/linux-safety.sh` | 14 pass |
| `tests/fail2ban.sh` | 56 pass |
| `tests/caddy-recovery.sh` | pass |
| `tests/helper-deployment.sh` | pass — production input SHA256 `cb8a21350da67395dac34e053528751a7bd4886e9859d90ba0732bdb5b0d440d` matches plan |
| `user/init.d/30-scripts/tests/` (dev-runtime, build-portability, build-stack, helpers-portability, helpers-lsp) | all 5 pass |
| `user/init.d/37-kilo-settings/tests/` (deployment, policy) | both pass |

**Lint/syntax:** `bash -n` and `shellcheck -x -P SCRIPTDIR` pass over the full 56-file inventory (changed + untracked `*.sh` plus extensionless `dev`, `stack`, `acmedns-register`); `git diff --check` clean.

**Recorded incidents confirmed accurate:** the nine PM2 God Daemons listed in the plan (PIDs 2916, 12477, 15064, 22275, 38075, 41889, 71613, 87208, 89374) are still running against `dev-runtime.*` scratch roots. The blocker is real and unresolved, not stale. Cleanup remains gated on operator approval, correctly.

## Code Quality Observations

- **`init.d/50-docker/run.macos.sh`** — solid: Bash 4.3 gate, brew prefix discovery (no hardcoded `/opt/homebrew`), safe root→user handoff via `dscl`-resolved HOME with interpreter/PATH preservation, refuses root `SUDO_USER`. Matches the plan's contract (no Colima start, no context switch).
- **`user/init.d/50-docker-plugins/configure.py`** — defensively correct: symlink/ancestor rejection, ownership+mode checks on HOME and `~/.docker`, duplicate-key and nonstandard-constant JSON rejection, TOCTOU re-check before atomic `os.replace`, mode preservation. Fail-closed throughout.
- **`user/init.d/30-scripts/scripts/dev.d/common.sh`** — the teardown hardening is well-designed: PGID + start-time identity verification before any signal, PID written last so partial receipts can't authorize kills, refusal-with-receipts on any verification gap, and the port-inference kill path removed. The macOS `set -m` job-control fallback for absent `setsid` is the right minimal approach.
- **`init.d/lib/conf.sh`** — three-outcome admission (0/1/2) implemented consistently; malformed YAML rejects rather than guesses; both runners propagate admission errors as failures. The `_parse_section` awk rewrite is strict, and the 57-case suite covers the documented subset.
- **`user/init.d/12-bashrc/managed-rc.sh`** — symlink-resolving, duplicate-marker-rejecting block replacement with mode preservation; the 12-bashrc refactor removes real duplication.
- **Fail2ban rewrite (`init.d/53-fail2ban`)** — staged candidate/effective validation, ufw-active prerequisite, journal-backend binding check via distro Python, Caddy jails conditional on verified JSON log shape. Consistent with the "no live qualification" stance.
- **Docs** — AGENTS.md, README, `docs/codemap.md`, and `example.bootstrap.conf.yml` are all in sync with the new steps (50-docker macOS variant, user 50-docker-plugins in the capability map, Bash 4.3 requirement, admission semantics).

## Gaps / Notes

1. **PM2 residue is live on this host** — nine orphaned God Daemons holding deleted scratch paths. Not a code defect, but needs the operator cleanup the plan blocks on; worth doing soon since they hold deleted-inode file handles.
2. **Plan disposition is honest** — everything checked `[x]` is offline-verifiable; the live macOS/Linux acceptance boxes remain unchecked, and the blockers (operator decisions, disposable targets, root executors, UV logs) accurately describe what's missing.
3. **Contract compliance** — no secrets, no privilege escalation, and the pre-existing edits (`20-python`, `35-node`, `17-vscodium/`, `TODO.md`) are untouched.

## Conclusion

The work performed matches the plan's authorized slice and its evidence table. Remaining items are genuinely external-gated (operator approvals, disposable targets, policy decisions), not incomplete implementation.
