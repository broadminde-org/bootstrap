# Harness-Friendly Decision Flow

**Disposition:** completed
**Objective:** Update bootstrap-managed Kilo instructions and Sol plan guidance so agents request material decisions, pause only dependent work, and resume authorized work after an answer.
**Current state:** Source implementation completed on 2026-12-18. Existing Execution Focus, Plan Lifecycle, Session Economy, Architect, and standalone Sol skill/template/optimization owners encode decision acquisition, answer reconciliation, bounded recovery, pending-event handling, and unchanged authority boundaries. Focused static assertions and a separate operator-run assessment were added. No deployment or behavioral evaluation ran.

## Source Evidence

Paths below are relative to `user/init.d/37-kilo-settings/`.

- `_config/kilo/rules/execution-focus.md`: replaces overlapping blocker/retry language with the shared decision and continuation contract.
- `_config/kilo/rules/plan-lifecycle.md`, `session-economy.md`, and `_config/kilo/agents/architect.md`: actionable pending decisions, resumption, model-failure distinction, and explicit permitted question use. Architect permission declarations and finalization gates are unchanged.
- `_kilo/skills/gpt-6-sol-execution-plans/SKILL.md`, `assets/execution-plan-template.md`, and `references/optimization.md`: essential standalone executor guidance and targeted decision/continuation failure diagnosis, without a new framework.
- `tests/test-policy.sh`: focused source assertions plus existing migration invariants. An existing strict JSON assertion was made JSONC-comment-aware using `JSON::PP->relaxed`, consistent with another suite assertion, after its observed parser failure prevented the new checks from running.
- `tests/decision-flow-fresh-session.md`: runnable safe prompts, operator answer sequences, separate reviewer rubric, transcript requirements, and explicit unavailable criteria. `tests/agent-context-fresh-session.md` remains unchanged.
- Related agent/command and skill blocker wording was inspected; preparation and authority restrictions do not conflict with the decision contract and were retained.

## Static Acceptance

- [x] Named owners encode the contract without a new policy layer or weakened authority boundaries.
- [x] `TMPDIR=/tmp/kilo bash user/init.d/37-kilo-settings/tests/test-policy.sh` passed as non-root: `PASS: canonical denial strings, decision-flow source contracts, and isolated migration file invariants (not effective enforcement or behavioral qualification)`.
- [x] `bash -n user/init.d/37-kilo-settings/tests/test-policy.sh` and `git diff --check` passed. Complete tracked diff and the new assessment content were reviewed for duplication, contradictions, permission changes, and unintended edits.
- [x] Separate assessment contains safe prompts, answer sequences, reviewer roles, trace requirements, and explicit pass/unavailable criteria.
- [x] Source/static completion is distinguished from unobserved runtime qualification.

## Outstanding External Qualification

Non-executable scope only, requiring separate authorization: rollout through the existing deployment mechanism while preserving local customization; actual installed and fresh-session loaded-context verification; decision, continuation, stale-answer, recovery, approval, and suspension probes with screened transcripts; verified native harness routing/correlation and applicable delegated authority. All remain unobserved. No Omnigent interface was found in the prior repository inspection; compatibility is not established. Source changes or deployment alone prove neither runtime behavior nor Omnigent compatibility. This completed plan is not an executable queue and grants no deployment, assessment, model, permission, commit, push, or publication authority.
