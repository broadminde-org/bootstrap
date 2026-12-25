# Provision the shared application firewall foundation

**Disposition:** active

## Objective

Make root `init.d/62-firewall-rule` provision the shared registry, Caddy caller identity, owned nftables state, and systemd reconciliation/inspection services so `63-omnigent` can register its application policy without separate manual firewall setup.

## Current State

Step 62 now derives and compare-preserves Caddy caller identity, rejects incomplete state regardless of discovery, initializes only fresh registries, adopts a current Caddy identity into legacy sealed null-config registries without changing applications/tombstones, reconciles through the installed systemd service, enables/starts the timer and status socket, restarts changed timer/observer/socket units, independently checks their activity, and verifies convergence plus a real status-observer request. Status connections are handled concurrently and registry validation uses stdin rather than argv. Fresh non-Caddy hosts defer activation. Existing registries reconcile without discovery; applications and tombstones are preserved. Documentation now assigns shared-foundation ownership to step 62 and application registration to step 63. Live execution remains an operator action.

## Acceptance Evidence

- `bash init.d/62-firewall-rule/tests/test-provisioning.sh`: PASS, 36 isolated scenarios covering fresh/rerun/deferred/existing state, legacy identity adoption, large reports, drift, incomplete state with and without discovery, malformed topology, symlink discovery, initialization/adoption/systemd/list failures, independent unit activity, changed timer/executable/unit restarts, observer activation, and convergence fields.
- `/usr/bin/python3 -I -B -m unittest discover -s init.d/62-firewall-rule/tests -p 'test_*.py'`: PASS, 83 tests, including null-config adoption and idle-client concurrency.
- `bash init.d/63-omnigent/tests/test-provisioning.sh`: PASS, 109 scenarios.
- ShellCheck on step 62 and its shell tests: PASS.
- Bash/Python syntax checks and `git diff --check`: PASS.
- No privileged deployment, nftables mutation, systemd mutation, or packet-path acceptance was performed.

## Remaining Actions

1. Operator runs `sudo ./init.sh 62-firewall-rule` from the repository root; expect the final convergence message and active timer/status socket.
2. Operator runs `sudo ./init.sh 63-omnigent`; perform the documented live HTTPS, backend-isolation, service, persistence, and reboot acceptance separately.

## Acceptance

- With valid running central Caddy, step 62 creates or preserves the exact caller identity, initializes only a fresh complete-absent registry, reconciles owned state, enables/starts the timer and status socket, and requires an authoritative converged registry.
- Without central Caddy or an existing registry, step 62 defers activation rather than sealing a registry without caller identity.
- Existing applications, tombstones, incomplete state, and changed identities are never reset or rewritten.
- `63-omnigent` remains responsible only for Omnigent-specific policy and route registration.
