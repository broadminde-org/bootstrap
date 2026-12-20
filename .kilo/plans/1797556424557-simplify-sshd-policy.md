# Simplify Bootstrap SSH Server Policy

Disposition: completed (source implementation and offline validation only).
User authorized source implementation on 2026-12-20;
privileged rollout, commits and pushes remain separate gates.

## Goal And Decisions

Consolidate step 51 into one bootstrap-owned, key-only server policy without changing client SSH tooling or the cluster account's separate restrictions.

- Manage `/etc/ssh/sshd_config.d/00-bootstrap-sshd.conf` from one tracked template. Remove the two existing templates and all Round 1/Round 2 messaging.
- Disable SSH password and keyboard-interactive authentication from the outset. Never enable them as a fallback on reruns.
- Preserve step 10's optional account passwords for sudo/console access. Password-only account creation remains supported, but cannot satisfy step 51's key prerequisite.
- Automatically migrate only bootstrap-marked legacy drop-ins. The user chose manual cleanup for unmarked `10-userlimit.conf` and `20-hardening.conf`.
- Do not edit the base `sshd_config`, change its Include ordering, or rewrite unrelated Match blocks. Fail clearly on conflicting effective policy.
- No new capability, configuration flag, dependency, or authentication mode.

## Current Evidence

- Implemented one tracked key-only template and transactional step 51; removed the two old templates, base-file edits and password fallback. Step 65 source is unchanged.
- Enrollment preflight uses installed OpenSSH tooling, checks path safety and effective key paths, and never writes the deploy home. Numeric contexts require `UseDNS no`; hostname-dependent policy with `UseDNS yes` is refused for manual qualification rather than guessed.
- Rollback remains armed through reload and same-service health checks; candidate cleanup precedes directory-absence restoration. Saved contents, ownership, modes and timestamps are restored; filesystem change-time/history is not reversible.
- Existing documentation and step-10 comments/messages updated. No step-10 provisioning behavior changed.
- Final validation on 2026-12-20: `bash -n` and ShellCheck passed for `init.d/51-ssh-hardening/run.sh` and `init.d/10-create-deploy-user/run.sh`; `git diff --check` passed.
- `python3 -m unittest discover -s tests -p 'test_ssh_hardening.py'`: 24 passed, including caught TERM, failed file restoration with retained snapshot, failed atomic rename and uppercase effective log level.
- `python3 -m unittest discover -s tests -p 'test_security_provisioning.py'`: existing 26 passed.
- Test ownership is virtualized; the first-value/Match evaluator is a limited mock. Individual rm/chmod failures are not injected. Local tests do not qualify actual root metadata handling, daemon configuration evaluation, authentication or live service state.
- No live host configuration, daemon state or fresh login has been tested. Prior reported host state is not current verified evidence.

## Execution State

No source-implementation actions remain. This completed plan is not an executable
queue. Applicable implementation requirements are retained below as the contract
satisfied by the source and offline tests, not instructions to repeat work.

Manual rollout remains unperformed and separately reserved to the operator.
Required input is a disposable Debian/Ubuntu host, console access and an enrolled
client key. The operator supplies these and root authority; acceptance requires
the fresh-login, effective-policy and rerun checks below and in README's
`SSH policy rollout and recovery` section. No agent execution can replace it.

## Implementation Contract

1. Replace `init.d/51-ssh-hardening/00-bootstrap-auth.conf` and `01-bootstrap-hardening.conf` with `00-bootstrap-sshd.conf`, retaining the step-51 ownership marker and this policy:

   ```sshconfig
   PubkeyAuthentication yes
   PasswordAuthentication no
   KbdInteractiveAuthentication no
   PermitRootLogin no
   UsePAM yes
   AllowTcpForwarding yes
   AllowAgentForwarding yes
   X11Forwarding no
   ClientAliveCountMax 2
   LogLevel VERBOSE
   MaxAuthTries 5
   MaxSessions 3
   TCPKeepAlive no
   LoginGraceTime 20
   ```

2. Simplify `init.d/51-ssh-hardening/run.sh` while retaining root enforcement, `require_deploy_user`, strict shell flags, and non-interactive behavior. Remove base-file substitutions, base-file backup creation, the password-status fallback, and the password-enabled assertion. Do not remove an existing historical base backup.

3. Perform key and ownership preflight before managed writes. Resolve the deploy home through passwd; require an existing regular authorized-keys file with at least one recognizable public key, not merely nonempty bytes. Check home/SSH-path ownership and absence of group/world write permissions consistent with StrictModes; refuse unsafe symlinks and report actionable guidance without printing key contents. Use installed OpenSSH tooling rather than a homegrown key parser. Verify the effective key path and public-key authentication can use the checked enrollment; explicitly refuse unsupported custom key paths or external-only authentication with guidance, rather than silently accepting or rewriting them. This is a conservative prerequisite, not proof of a successful login. Do not modify files in the deploy home from step 51.

4. Reconcile the single drop-in with explicit root:root ownership and mode 0644, and the directory with mode 0755. Refuse unsafe managed-path symlinks and an unmarked pre-existing destination; compare contents and metadata before replacing. Stage replacements beside their destination and rename atomically. Limit legacy removals to `60-auth.conf`, `61-hardening.conf`, `00-bootstrap-auth.conf`, and `01-bootstrap-hardening.conf` carrying the existing marker. A marker denotes ownership even if someone edited the marked file; do not claim such edits are preserved. Leave unmarked files untouched.

5. Snapshot every path this transaction may replace/remove, including original absence and metadata. Install the new file and remove owned legacy files, then run `sshd -t` against the merged configuration before any service operation. Read back effective policy using `sshd -T -C` for the deploy account and root separately. Check all listed policy values for the deploy account and root-login denial for root. Cover loopback and the actual remote connection context when available from validated `SSH_CONNECTION`; document that arbitrary Match contexts cannot be proven exhaustively. Refuse conflicting AuthenticationMethods or access restrictions that obviously exclude the deploy account's key login. Never automatically rewrite conflicting operator configuration.

6. Keep the rollback trap through activation. Select the installed SSH service, reload only if managed content/metadata or migration changed, and verify that same service remains active. On validation failure, restore exactly the touched files without reloading. On reload/health failure or caught interruption after a reload attempt, restore files, validate the restored configuration, attempt a rollback reload, and check health. Preserve backups and give console-recovery guidance if restoration or rollback activation fails; exit nonzero. Commit the transaction only after successful activation. Do not restart sshd. Document that multi-file changes are not crash-proof and existing sessions are not an acceptance test.

7. Update existing documentation only: `README.md`, `docs/codemap.md`, `AGENTS.md` where relevant, `.env.example`, and step 10's comments/messages referring to step 51. Make `BOOTSTRAP_SSH_PUBKEY` required for fresh-host hardening unless a usable key is already enrolled, while keeping account passwords optional for sudo/console. Explain that adopting an existing account can skip step-10 enrollment; document explicitly selecting that account through `BOOTSTRAP_USER` when enrollment is needed. Do not broaden step 10's provisioning behavior or edit historical plans. Document manual cleanup, console recovery, one-file ownership, and the separate step-65 policy.

## Regression Validation

Use the existing standard-library offline test approach in `tests/test_security_provisioning.py`, or one adjacent focused test file if that keeps the harness smaller. Exercise source-owned reconciliation/transaction code with fixture paths and mocked privileged commands; do not execute root checks, real service operations, or provisioning. Do not add production environment overrides solely for tests.

- Fresh installation with valid enrollment; password-only, missing, empty, comment-only, malformed-key and unsafe-permission enrollment refusals before writes.
- Correct existing enrollment without retained bootstrap credentials; unsupported effective key paths refused explicitly.
- Migration of all four marked legacy names; preservation of unmarked 10/20 and other drop-ins; refusal of unsafe destination/symlinks; correct permissions.
- First-value precedence fixture with legacy password-disabled files and cloud-init password-enabled defaults; effective checks for password/key/root/forwarding/limits and conflicting Match policy.
- Exact base-config preservation, including the step-65 Match block; assert no base-file substitutions remain.
- Validation failure and assertion failure restore contents, metadata and original absence without reload.
- Reload failure and health failure restore and attempt rollback activation; rollback failure retains recovery data and reports nonzero.
- Second successful run is unchanged and does not reload; missing legacy files, including already-deleted 61, are harmless.

Run `bash -n` and ShellCheck on touched shell files, then the focused unittest command and existing security-provisioning tests. Discover installed tool availability during implementation; it was not verified in planning. Keep test scratch under `$HOME/.tmpdir/` or the harness-approved `/tmp/kilo`, never generic host temp. Offline mocks prove sequencing and file behavior, not actual authentication or live daemon state.

## Operator Rollout And Acceptance

All privileged/live actions are manual operator actions, never agent execution. Implementation must include exact commands, their working directory, expected results and recovery steps in the existing README.

1. On a disposable Debian/Ubuntu host first, ensure console access and retain an existing SSH session. From a separate client session, verify a fresh public-key-only login with password and keyboard-interactive fallback disabled and multiplexing disabled, so the test cannot reuse an existing connection.
2. Back up the host's SSH configuration outside the included `*.conf` directory. Inspect the unmarked 10/20 files for custom directives. Leave them present during step 51's first migration; confirm their actual policy rather than relying on earlier reported values.
3. From the repository root, the operator runs `sudo ./init.sh 51-ssh-hardening`. Expect one new bootstrap file, owned legacy files removed, password authentication disabled, and LoginGraceTime 20. Check `sshd -t` and effective policy using the actual management-client context, not only localhost.
4. Verify another fresh key-only login before closing the retained session. Manually remove the backed-up unmarked 10/20 files only after confirming their full policy is covered, then validate, reload, and repeat the fresh-login check. Do not delete cloud-init or unrelated files.
5. Rerun the single-step selector and confirm no changes or reload. On the disposable host, also exercise `--from 51` with its enabled capabilities; if cluster is enabled, verify its account restrictions remain effective afterward. Never run a broad resume on the production host just to test the selector.
6. On any acceptance failure, keep the original session open, use backups to restore the exact prior files, validate and reload as an operator. Use console recovery if SSH access or rollback activation fails.

## Boundaries And Completion

- Out of scope: step 56 client defaults, user shared-repository aliases, retired Woodpecker configuration, firewall policy, new authentication modes, and moving/refactoring step 65.
- Root step 51 remains the server-global policy owner; user-home enrollment remains step 10's existing responsibility, not a new step-51 write path.
- Done when there is one tracked server-policy template, reruns cannot enable SSH passwords, all failure paths are tested, documentation matches behavior, and manual live acceptance is explicitly distinguished from offline evidence.
- User-authorized source implementation is complete. This plan alone authorizes no further source edits, privileged actions, commits or pushes; live rollout remains operator-only.
