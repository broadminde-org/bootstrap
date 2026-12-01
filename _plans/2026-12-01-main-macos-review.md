# Main / macOS Branch Review

Date: 2026-12-01. Status: findings recorded; fixes and branch integration pending.

This note keeps findings from both branches in the current `macos` checkout.
References below apply to the reviewed commits, not necessarily future line
numbers. Recording the findings does not implement fixes or authorize provisioning.

## Reviewed State

| Branch | Reviewed remote tip | Local tip before fast-forward | Behind |
|---|---|---|---:|
| `main` | `8b2faf1966ebc36346d804e5e4d50a3b9b16a428` | `b6aeba7` | 2 |
| `macos` | `bfc6217375b99b36021ceca35559446cb9267c3c` | `b535e1a` | 3 |

The operator subsequently fast-forwarded both branches. At note creation, `main`
and `macos` match the reviewed remote tips, and this checkout is on `macos`.
Before this note, both worktrees were clean, neither branch had local-only
commits, there were no stashes, and no open GitHub PRs were found.

Incoming main work was `f4e215a` (bmcluster host preparation) plus merge commit
`8b2faf1`. Incoming macOS work was `d355e08`, `9c8a3a6`, and `bfc6217` (skill
hardening, guidance, and Kilo context deployment/permissions).

## Findings

### P1: Cluster preparation can weaken unrelated SSH policies

Reference: `main@8b2faf1:init.d/65-bmcluster/run.sh:163-173,227-228`.

The installer prepends `Match User bmcluster`, terminated by `Match all`, before
the entire existing `sshd_config`. Previously global authentication defaults
then become an earlier matching policy for other users. An existing later
`Match User restricted` with `PasswordAuthentication no` can lose precedence to
an earlier `PasswordAuthentication yes` from the original global configuration.

A non-root check with a disposable host key and disk-backed SSH configurations
confirmed this on the local macOS OpenSSH implementation:

```text
Original configuration, user=restricted: PasswordAuthentication no
With managed prefix, user=restricted:    PasswordAuthentication yes
```

The candidate checks at lines 215-223 validate only the bmcluster account, not
preservation of unrelated account policies. Fix configuration placement without
reclassifying existing global defaults, and add before/after effective-policy
regressions for unrelated users and competing Match blocks. Validate on the
target Linux OpenSSH version before enabling the feature.

### P2: IPv6 cluster provisioning can fail its UFW ordering assertion

Reference: `main@8b2faf1:init.d/65-bmcluster/run.sh:290-294`.

The installer inserts its narrow deny and requires it to be the first entry in
the entire `ufw status numbered` display. UFW lists IPv4 rules before IPv6 rules.
On a normal dual-stack host with existing IPv4 SSH rules, an IPv6 deny can be
first within its family while failing this whole-display assertion.

Verify ordering within the selected address family and its relevant rule chain.
Add separate IPv4 and IPv6 fixtures, including broader existing allows and
idempotent reruns. This finding is source-based; Linux UFW runtime validation
was not performed.

Both cluster findings require opting into `cluster`, which defaults to disabled.
Keep it disabled until the defects are fixed and target-host checks pass.

### P2: macOS regression suites reject their own temporary paths

References under `macos@bfc6217:user/init.d/37-kilo-settings/`:

- `tests/test-deployment.sh:11` and `tests/test-policy.sh:58`.
- `tests/test-context-files.py:27-29`.
- `_kilo/skills/skill-creator/tests/test_creator_unit.py:20-22`.

These fixtures use temporary paths without resolving their physical ancestors.
On this host, the default temporary directory is under `/var/folders`, and
`/var` and `/tmp` are symlinks. Production checks in `context-files.py:51` and
`migrate-kilo-jsonc.sh:36-39` reject symlink ancestors, so the suites can reject
their own fixtures before reaching the intended assertions.

Canonicalize test-owned scratch roots before constructing fixtures. Do not
weaken production path admission. Run the affected suites with both the default
Darwin temporary directory and an explicitly physical temporary root. The path
metadata and source were reviewed; these suites were not executed.

## Integration Recommendations

The reviewed remote branches share base `897f1b8`. There are 52 main-only and nine
macOS-only commits, including merge commits. A non-checkout merge preview using
`git merge-tree --write-tree --name-only origin/main origin/macos` found 25
conflicted paths. Conflicts include documentation, `init.sh`, Bash startup/Go
provisioning, Vite/stack helpers, and Kilo deployment, migration, and tests.

Reconcile `main` into `macos` before considering integration back into `main`.
Preserve macOS dispatch, portability shims, shell setup, and start/stop lifecycle
work while retaining main's newer fixes. Do not resolve all conflicts by choosing
one branch wholesale.

Most of the recent macOS Kilo work already exists on main: agents, commands,
rules, JSON templates, and skill manifests are identical at the reviewed tips.
Only 19 files under step 37 differ. Avoid wholesale cherry-picks of the three
overlapping Kilo commits; selectively reconcile the remaining changes.

Useful macOS improvements missing from main, under `user/init.d/37-kilo-settings/`:

- `resolve-python.sh` and runner/wrapper integration: use an existing Python
  3.10+ from PATH or uv-managed installations without downloads.
- `migrate-kilo-jsonc.sh`: portable permission-mode preservation instead of
  GNU-only `chmod --reference`.
- `context-files.py`: quoted credential-key screening and a pre-write source
  conflict check for reverse imports, with rollback of earlier imports.
- Skill-creator helpers: bounded input reads and aggregate packaging limits.
- Browser supervision: SIGHUP handling, protected handler installation, and an
  interruption exception that cannot be swallowed by selector EINTR retries.
- Browser examples: require an observable hidden-to-visible result transition
  rather than accepting an already-visible result.

Preserve main's required-config/capability validation, root-runner fail-fast
contract, Python/Ruff tooling contract, retired Woodpecker architecture, and
cluster documentation. Merge macOS documentation additions narrowly; its older
optional-config and collect-and-continue descriptions are not main's contract.

The artifact helper's removed preliminary dependency-tree scan is redundant:
admission still scans dependencies. Browser supervision and skill initialization
remain explicitly Linux-only; these repairs do not qualify them for macOS.

## Validation and Limits

- Incoming shell scripts passed Bash syntax checks; incoming patches passed
  `git diff --check`.
- The unrelated-user SSH authentication regression was reproduced using a
  disposable configuration and host key; the temporary fixture was removed.
- No GitHub check runs were returned for either reviewed remote tip.
- This was a targeted incoming-change and integration review, not a full audit
  or disposable-VM provisioning test.
- No provisioning, privilege escalation, live Kilo deployment, branch merge,
  or code fix was performed during the review.

Follow-up commits are needed for the findings and eventual integration. There
was nothing pre-existing to commit or push at the end of the original review.
