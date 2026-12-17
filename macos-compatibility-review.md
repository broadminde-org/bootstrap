# macOS Compatibility Implementation Review

Date: 2026-12-15

Scope: Read-only review of the current uncommitted implementation against `_plans/macos-compatibility.md`, including relevant callers and tests.

## Findings

1. **High: Failed generators do not prevent image publication.** At `user/init.d/30-scripts/scripts/build.d/20-go-generate.sh:57` and `user/init.d/30-scripts/scripts/build.d/15-swag.sh:65`, generator failures now return nonzero, but `user/init.d/30-scripts/scripts/build:372-384` merely records those errors and continues. Only frontend and binary failures block downstream steps. If stale generated files still compile, `40-docker` can build and push an image before the overall command reports failure. Generator failure must block dependent binary/image steps.

2. **High: Disabling Caddy provisioning disables protection for an existing Caddy service.** `init.d/53-fail2ban/run.sh:34-36` defaults both Caddy jails to disabled unless the capability is enabled; lines `91-105` render that state and `130-147` install and activate it. Turning off `caddy` to stop provisioning therefore removes existing runtime protection, contrary to the capability contract. Preserve existing jail protection when provisioning is disabled.

3. **Medium: Normal backend exit leaves receipts that permanently block restart.** The supervisor exits when its backend exits at `user/init.d/30-scripts/scripts/dev.d/common.sh:105-108`, but its receipts remain. `kill_pid` then refuses the absent leader at lines `177-179`, preventing subsequent startup or teardown. The natural-exit test manually deletes receipts rather than testing production recovery. Retain refusal for unauthenticated surviving descendants, but permit recovery when the recorded group is confirmed absent.

4. **Medium: Default builds regress for projects without a Go module.** `user/init.d/30-scripts/scripts/build.d/20-go-generate.sh:29-40` runs `go generate ./...` even when neither supported `go.mod` exists, and now makes that failure fatal. The build runner supports frontend-only and Dockerfile-only projects, and includes this step by default. Skip generation for non-Go projects while preserving failure propagation for actual Go projects.

5. **Medium: An empty Caddy access log persistently disables its jails.** `init.d/53-fail2ban/run.sh:41-55` requires a nonempty log before enabling protection. Running provisioning after log rotation or before the first request installs disabled jails; later log entries do not reenable them. Missing sample data should not deactivate previously configured protection.

6. **Medium: Explicit deploy-account credentials are silently ignored.** `init.d/10-create-deploy-user/run.sh:45-47` now skips whenever `BOOTSTRAP_USER` matches `SUDO_USER`, even if a replacement password or additional SSH key was supplied. This bypasses reconciliation at lines `104-124` and reports success without applying the requested credentials. Restrict skipping so explicit reconciliation inputs remain effective.

7. **Medium: Docker plugin discovery updates the wrong configuration when `DOCKER_CONFIG` is set.** `user/init.d/50-docker-plugins/configure.py:25-28` always selects `$HOME/.docker`. Users with an alternative active Docker configuration receive a success message, but `docker compose` still cannot discover the Homebrew plugin through that configuration. Resolve the supported override before applying destination validation.

8. **Medium: Stopped Caddy repeatedly rebuilds unchanged images.** `user/init.d/60-caddy/run.sh:100-108` restores `.pending-image_changed`, which triggers another build and transient autosave-removal container at lines `465-474`. The marker is cleared only for an already-running service at lines `599-600`. Repeated provisioning while stopped therefore repeats successful build work and autosave removal. Separate completed image construction from pending service activation.

## Acceptance Status

The source/offline implementation is not equivalent to completed provisioning. The plan correctly retains blocked status for disposable macOS/Linux qualification, replacement SSH login, operator policy decisions, PM2 residue resolution, and unknown Homebrew developer-mode state. Its claim of no remaining concrete source regressions should be revised in light of these findings.

## Review Limitations

This was a read-only review of the current uncommitted implementation and relevant callers/tests. During the review, no files changed, tests were rerun, provisioning was executed, services were started, or cleanup was attempted. Existing reported test passes were not independently revalidated. Findings and line references describe the worktree at review time.
