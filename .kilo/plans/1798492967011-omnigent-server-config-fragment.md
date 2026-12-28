# Omnigent Server Configuration Fragment

**Disposition:** completed
**Executor:** GPT-6.1 Sol, original session model and reasoning settings retained.
**Objective:** Step 63 renders its mandatory server sandbox baseline from a tracked YAML fragment, installs the sibling fragment with its helpers, and detects fragment-only changes for server activation while preserving runner behavior and unrelated configuration.

## Current State

Implementation and offline qualification completed on 2026-12-28. The operator confirmed that concurrent baseline work was finished and handed off before overlapping writes. Existing unrelated edits in `seven-iron-rules.md` were preserved.

- `init.d/63-omnigent/server-config.yaml` is the single production policy-body owner. It retains `admin__bootstrap_sandbox`, `linux_bwrap`, network allowance, persistent `write_paths: ['.']`, and explicit empty read/environment grants.
- `render_config.py` loads the sibling only for server rendering, validates its narrow structure and complete argument types, replaces only the owned policy last, and validates through Omnigent before publishing outputs. No alternate-path option or embedded fallback was added. YAML owns values; Python validates structure rather than duplicating the baseline body.
- `run.sh` publishes the fragment through existing immutable `0644` helper admission and compare-before-write installation. Its bytes/mode enter only the server activation digest. User caller and systemd templates are unchanged.
- Existing regressions now cover exact semantics, preservation/order, unchanged config bytes/mtime, missing/invalid fragments preserving outputs, initially absent outputs, runner non-loading, installed fragment equality/mode, unsafe linked installed-slot refusal, semantic and comment-only fragment changes restarting only the server, and unchanged convergence.
- `AGENTS.md` and the mandatory-sandbox section of `omnigent/linux-deployment.md` identify YAML ownership and Python rendering/merging.

## Qualification Evidence

Working directory: `/home/luke/bootstrap`. Existing tools and interpreter were used; no installation or project environment creation occurred.

- Final `bash init.d/63-omnigent/tests/test-provisioning.sh` passed: 34 Python-runtime, 22 Node-runtime, 41 regression, 8 picker, 24 private-input, 18 shared-native, and 19 orchestration tests, 166 total. Tracked process receipt: `bgp_2bea85c680016iAfvKcVES3EJ6`, exited successfully.
- Focused activation regression passed separately: `TMPDIR="$HOME/.tmpdir" PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=init.d/63-omnigent/tests "$HOME/.local/share/uv/tools/omnigent/bin/python" -m unittest test_orchestration.OrchestrationTests.test_fragment_change_restarts_only_server_and_converges -v`. Receipt: `bgp_2bea713ae001nti1SpKvtyqb8X`.
- `bash -n init.d/63-omnigent/run.sh`, `shellcheck init.d/63-omnigent/run.sh`, and `git diff --check` passed.
- Core Ruff validation passed on all four touched Python files with `--isolated --select E4,E7,E9,F --ignore E402`, respecting the tests' existing path-before-import convention. The unrestricted host Ruff configuration reported 13 pre-existing findings in unchanged code/imports; broad lint cleanup was not performed and unrestricted lint is not clean.
- Independent read-only review and recheck: subagent `ses_d4163cfc6ffevKfjFM9dssV1kP`. Required structural/atomicity and runner-separation corrections were implemented; recheck reported no remaining concrete defects under YAML-only value ownership.
- Initial aggregate failures were new test-fixture assumptions, corrected before final qualification: no-provider runner config is absent; existing activation receipts refresh mtimes even when digest contents are unchanged. Final assertions verify unchanged runner digest contents and no restart rather than changing receipt semantics.

## Remaining Actions And Blockers

No remaining implementation actions. No missing offline prerequisites. Unrestricted host Ruff retains the pre-existing findings noted above.

Production metadata admission remains source-inspected: non-root orchestration test mode does not prove root ownership or foreign-mode refusal. The installed linked-slot rejection and `0644` publication are exercised offline.

## Scope And Rollout Boundary

Follow repository `AGENTS.md` and applicable Python, Config Hygiene, Execution Focus, Plan Lifecycle, and temporary-file policies. This completed plan is evidence, not an executable queue or permission grant.

This is a source-only refactor. A future operator-authorized root step publishes the fragment; no privileged commands, live service/native harness checks, credential inspection, commits, pushes, deployment, state migration or receipt deletion were performed. Runtime trees, identities, tokens and existing configuration extras remain untouched by the agent. Offline tests do not prove live bubblewrap enforcement, human UI access, firewall behavior or service health. Live rollout and acceptance remain operator-only and unqualified.
