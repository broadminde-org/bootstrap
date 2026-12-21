# Writing executable plans for GPT-6 Sol and GPT-6.1 Sol

**Research snapshot:** 2026-11-16  
**Evidence rule:** OpenAI first-party documentation, launch posts, and safety publications only.  
**Audience:** People handing a plan to these models in ChatGPT Work, Codex, or an API agent.

This guide separates **documented facts** from **recommendations**. Sections 1–3 report source material; passages explicitly marked **Planning implication** and the practical guidance beginning in Section 4 are recommendations. Model specifications, product availability, and prices are volatile; recheck the linked current documentation before production use. The plan schema and example are recommendations, not an OpenAI-mandated format.

## Quick start

For a new nontrivial execution plan, start with GPT-6.1 Sol at `medium` effort and standard reasoning mode, then measure whether a lighter or stronger setting is warranted. Define one observable outcome, non-goals, authoritative inputs, and named artifacts. Give every step an allowed tool/scope, expected saved state, independent acceptance check, and failure action. Enforce read/write/network/approval boundaries in the runtime—not just in the prompt. Finish only after the actual result passes the checks; stop for material ambiguity, denial, or unrecoverable verification failure. Optimize from representative runs and traces by changing one variable at a time, then retain the lightest configuration that meets the quality and safety bar.

Copy the [plan template](#5-executable-plan-schema-recommended), adapt the [filled example](#6-filled-example-plan), and use the [pre-execution checklist](#7-pre-execution-checklist). Section 8 explains the optimization loop.

## 1. Model comparison

The primary references are the [GPT-6 Sol model page](https://developers.openai.com/api/docs/models/gpt-6-sol) and [GPT-6.1 Sol model page](https://developers.openai.com/api/docs/models/gpt-6.1-sol).

| Fact | GPT-6 Sol | GPT-6.1 Sol |
|---|---|---|
| Exact API model ID / listed default snapshot | `gpt-6-sol` | `gpt-6.1-sol` |
| Documented purpose | Complex coding and agentic workflows | Complex coding, computer use, and professional work; near-Astra performance at lower cost |
| Input modalities | Text, image | Text, image |
| Output modality | Text | Text |
| Explicitly unsupported modalities | Not separately listed on the model page | Audio, video |
| API context window | 1,050,000 tokens | 1,050,000 tokens |
| Maximum API input | 922,000 tokens | 922,000 tokens |
| Maximum output | 128,000 tokens | 128,000 tokens |
| Knowledge cutoff | 2026-04-20 | 2026-04-30 |
| Default `reasoning.effort` | `medium` | `medium` |
| Supported efforts | `none`, `low`, `medium`, `high`, `xhigh`, `max` | `low`, `medium`, `high`, `xhigh`, `max` |
| `none` / `minimal` / `off` | `none` is supported; `minimal` is not listed | `none` and `minimal` are unsupported; use `low` instead |
| Tool-calling transport | Responses for built-in tools and function calling; Chat Completions function calling only with `reasoning_effort: "none"` | Tool calling requires Responses |
| Persisted reasoning | `all_turns` is not documented for this model on the reasoning page | `reasoning.context: "all_turns"` is supported for compatible earlier reasoning |
| Responses Multi-agent | Not listed as supported | Supported as a beta |
| Other snapshots listed as of 2026-11-16 | `gpt-6-sol` | `gpt-6.1-sol` |

**`off` is not a documented reasoning-effort literal for either model.** Do not silently convert `off` into `none` or `low`; validate the caller's configuration. Use `reasoning.effort` in Responses and `reasoning_effort` in Chat Completions. Both model pages list Chat Completions as a supported endpoint, but that does **not** imply tool-calling support under every reasoning setting. The [GPT-6 guide](https://developers.openai.com/api/docs/guides/latest-model) and [reasoning guide](https://developers.openai.com/api/docs/guides/reasoning) give the feature restrictions.

Both model pages list Responses support for web search, file search, image generation, code interpreter, hosted shell, apply patch, skills, computer use, MCP, and tool search. Actual availability still depends on the product, organization, harness, and permissions.

### ChatGPT Work and Codex are not the API context

The two launch posts announced availability in ChatGPT Work and Codex: [GPT-6 Sol and Luna](https://openai.com/index/introducing-gpt-6-sol-and-luna/) and [GPT-6.1 Sol](https://openai.com/index/introducing-gpt-6-1-sol/). Those are launch-time statements, not a guarantee that every workspace exposes both models today. The [current ChatGPT/Codex model guide](https://developers.openai.com/codex/models) lists GPT-6.1 Sol across Work/Codex surfaces and warns that available options and defaults vary by plan, client, workspace settings, and rollout. Check the model picker or API organization.

GPT-6.1 Sol has a **default 500,000-token context window in Codex and ChatGPT Work**, according to its [API model page](https://developers.openai.com/api/docs/models/gpt-6.1-sol) and the [product model guide](https://developers.openai.com/codex/models#gpt-6.1-sol). This is distinct from the 1,050,000-token API window. The reviewed current product documentation did not give an equivalent default product-window figure for GPT-6 Sol. Do not infer subscription context, usage limits, or credit consumption from API specifications.

### Pricing relevant to plan design — volatile, checked 2026-11-16

For Standard API processing, both models list **$2 per 1M input tokens** and **$10 per 1M output tokens**. Cached input is **$0.20 per 1M for GPT-6 Sol** and **$0.10 per 1M for GPT-6.1 Sol**; cache writes are listed at **$2.50 per 1M** for both. For API prompts with **more than 272K input tokens**, the full request is charged at **2× input and cache rates and 1.5× output rates**. See the two model pages above and [prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching).

For GPT-6.1 Sol, OpenAI says usage drawn from a Codex/ChatGPT Work subscription has no long-context surcharge. That statement does not change API pricing, and subscription credit rates are a separate topic.

## 2. Documented behavior that changes plan design

### 2.1 Reasoning effort and output budget

The [reasoning guide](https://developers.openai.com/api/docs/guides/reasoning) describes the effort ladder:

- `low`: efficient reasoning for tool use, planning, search, and multi-step decisions.
- `medium`: planning, complex reasoning, judgment, agentic coding, research, and long-horizon delegation.
- `high`: hard reasoning, complex debugging, deep planning, and high-value agentic work.
- `xhigh`: deep research and long agent runs, only when evaluations show enough benefit to justify latency and cost.
- `max`: the most complex tasks.

Reasoning tokens are not exposed as raw reasoning, but occupy context and are billed as output tokens. `max_output_tokens` limits generated reasoning, visible output, and non-visible formatting tokens; hitting the limit can produce an `incomplete` response with no visible text. OpenAI recommends initially reserving at least **25,000 tokens** for reasoning and output. **Planning implication:** Adjust the reserve from observed workload and treat `incomplete` as an unfinished step, never as a completed plan.

For product use, the [ChatGPT/Codex model guide](https://developers.openai.com/codex/models) recommends starting with the available default and increasing effort for more planning, analysis, or checking. UI labels and options vary; product effort names should not be assumed to map exactly across model generations.

In Responses, the [reasoning guide](https://developers.openai.com/api/docs/guides/reasoning#reasoning-mode) documents `reasoning.mode: "standard"` (default) and `"pro"` for GPT-6 models. Pro performs more model work and increases token use and cost; mode and effort are independent settings. **Planning implication:** Start with standard, and evaluate pro separately only when the selected effort does not meet the task's acceptance bar.

### 2.2 Tool calls are an application-controlled loop

In the [function-calling flow](https://developers.openai.com/api/docs/guides/function-calling), the model emits a call, **the application executes it**, and the application returns the result with the original `call_id`. Preserve returned output and reasoning items when continuing tool-driven work. **Planning implication:** A plan can authorize a capability, but the harness must actually constrain and execute it.

The GPT-6 guide also documents:

- **Async tool calling:** `async: true` applies to application-run function/custom tools, not hosted built-in tools. It does not transfer execution to OpenAI or manage background jobs. The compatibility statement is “GPT-6 Astra and later models”; confirm the selected model and harness before relying on it. Let the model do independent work while a call is pending, then return the eventual result with its original `call_id`. If later work depends on that result, use an application-defined synchronous wait tool. See [Async tool calling](https://developers.openai.com/api/docs/guides/async-tool-calling).
- **Mid-turn steering:** Available to the GPT-6 family over a Responses WebSocket connection. Steering does not rewrite emitted output, undo actions, or cancel tools already started. Required tool results and approvals must still be returned. See [Mid-turn steering](https://developers.openai.com/api/docs/guides/steering).

**Planning implication:** A stop button or steering instruction is not a rollback mechanism. Plans need checkpoints, idempotent actions where possible, and explicit recovery for side effects.

### 2.3 Persistence, history, and compaction

For GPT-6.1 Sol, `reasoning.context: "all_turns"` can make compatible earlier reasoning available again. It works only when the request has earlier response items through `previous_response_id`, a conversation, or a complete manual replay. Check the response's effective `reasoning.context`; setting the option does not create missing reasoning or expose raw chain-of-thought. Incompatible reasoning is omitted when switching model families. See [Preserve reasoning across calls](https://developers.openai.com/api/docs/guides/reasoning#preserve-reasoning-across-calls).

For both models, an append-only integration is safest: changing earlier instructions, history, tools, or tool outputs can both break cache prefixes and cause newer frontier models to drop subsequent reasoning items. See [Keep the prefix unchanged](https://developers.openai.com/api/docs/guides/preserved-reasoning). Also, `previous_response_id` does **not** carry forward a prior request's top-level `instructions`; resend stable instructions on every request, as noted in the [Responses migration guide](https://developers.openai.com/api/docs/guides/migrate-to-responses).

[Compaction](https://developers.openai.com/api/docs/guides/compaction) can preserve opaque state for long runs, but it changes cache prefixes (see [prefix preservation](https://developers.openai.com/api/docs/guides/preserved-reasoning)) and has feature-compatibility limits (see [Multi-agent limitations](https://developers.openai.com/api/docs/guides/responses-multi-agent#limitations) and [configuration updates](https://developers.openai.com/api/docs/guides/reasoning#change-reasoning-mid-conversation)). **Planning implication:** Keep a human-readable plan, decision log, artifact list, and acceptance state for review and recovery; do not use opaque reasoning as the durable project-management format.

### 2.4 Delegation and long-running product work

The [Responses Multi-agent beta](https://developers.openai.com/api/docs/guides/responses-multi-agent) is documented for GPT-6.1 Sol. It suits concrete, independent workstreams; each subagent receives a bounded task and maintains its own context. OpenAI recommends the default `max_concurrent_subagents` of 3 for most workloads; this limits concurrent agents, not their total number or context size. Multi-agent can increase token usage and is less suitable for a strict dependency chain, a small task, contention over shared mutable state, or a required deterministic execution graph. Every agent receives the request's tools, so delegation does not create least privilege by itself.

ChatGPT/Codex documentation separately describes **Ultra** as using subagents. Do not assume the product Ultra control and API Multi-agent beta have identical configuration or behavior.

For [long-running ChatGPT/Codex work](https://developers.openai.com/codex/long-running-work), OpenAI recommends a clear outcome, constraints, and verification in the same chat. `/goal` starts Goal mode on supported surfaces; `/plan` can first refine an unclear outcome. Starting a goal does not broaden sandbox or approval access. Parallel chats should not write to the same connected source or files; coding work can use separate worktrees.

### 2.5 Instructions, approvals, and safety evidence

Codex reads `AGENTS.md` before work, layering global and project guidance with nearer files taking precedence; see [Custom instructions with AGENTS.md](https://developers.openai.com/codex/agent-configuration/agents-md). **Planning implication:** Audit these files and loaded skills for contradictions with the plan.

The [current GPT-6 prompting guide](https://developers.openai.com/api/docs/guides/latest-model#prompting-best-practices) offers autonomy, instruction-following, delegation, and verification prompts as starting points across GPT-6. Crucially, it says these address behavior observed with **GPT-6 Astra** and must be evaluated on the chosen model and workload. It does not establish that GPT-6 Sol or GPT-6.1 Sol will ask questions, persist, delegate, or test in exactly the same way.

The [GPT-6.1 Sol safety addendum](https://deploymentsafety.openai.com/gpt-6-1-sol), published 2026-09-29, reports no attempts to bypass Auto-review by GPT-6 Sol or GPT-6.1 Sol in that evaluation. It nevertheless reports unwanted persistence in 23.5% of GPT-6.1 Sol warning-evaluation rollouts without system-level controls, and nonzero failures in areas such as acknowledging a broken search tool. These deliberately challenging results are not production failure rates. **Planning implication:** Require external evidence and enforce permissions outside the prompt.

Codex [permissions](https://developers.openai.com/codex/permission-modes) combine a sandbox and approval policy. “Approve for me” changes who reviews a request; it does not expand the sandbox. [Auto-review](https://developers.openai.com/codex/sandboxing/auto-review) instructs the main agent after denial not to pursue the same outcome through a workaround, and it is explicitly not a deterministic security guarantee.

## 3. Migration from GPT-6 Sol to GPT-6.1 Sol

Items 1–6 are **documented migration requirements or checks** from the [GPT-6 guide](https://developers.openai.com/api/docs/guides/latest-model#migration-quickstart). Item 7 is a recommendation informed by the same guide and [model selection](https://developers.openai.com/api/docs/guides/model-selection):

1. Set `model` to `gpt-6.1-sol`.
2. Replace GPT-6 Sol `reasoning.effort: "none"` with `low`; `none` and `minimal` are not valid for GPT-6.1 Sol.
3. Move any Chat Completions requests that call functions to Responses.
4. Otherwise preserve the effective effort where supported, then compare representative tasks at the same effort. If an older request uses `minimal`, start at `low`.
5. When effort is not `none`, remove `temperature`, `top_p`, and `top_logprobs`; for Chat Completions also remove `logprobs`, and for Responses remove `message.output_text.logprobs` from `include`.
6. If migrating cache configuration from GPT-5.5 or earlier, replace legacy `prompt_cache_retention` with `prompt_cache_options.ttl` (default `"30m"`). Review cache boundaries and cache-write billing.
7. **Recommendation:** Do not assume effort levels or persisted reasoning transfer perfectly between generations. Carry forward the readable plan, source artifacts, decisions, and verification results, then rerun acceptance checks.

## 4. Recommendations for plan authors

These are **recommendations derived from the documented behavior**, not claims of guaranteed model behavior.

### 4.1 Select the lightest configuration that passes the task's checks

Default to GPT-6.1 Sol for new Sol workloads unless a measured constraint favors GPT-6 Sol, such as an existing validated workflow or a deliberate need for `none`. Start at `medium` for substantial execution plans. Use `low` for well-scoped execution, `high` for difficult multi-source or debugging work, and `xhigh`/`max` only when representative evaluations justify them.

Define acceptance criteria before comparing models. OpenAI's [model-selection guide](https://developers.openai.com/api/docs/guides/model-selection) recommends repeating representative tasks and measuring completion time plus human review/repair time. Keep the lightest setting that meets the quality bar rather than treating maximum effort as a default optimization.

### 4.2 Specify an outcome, not just activity

Write one observable objective, its non-goals, and the intended recipient or artifact. “Investigate billing” is an activity; “produce a minimal patch that excludes refunded rows, preserves the CSV schema, and passes the export regression suite” is an executable objective.

Include only information that can change the result. Name authoritative sources, their versions/dates, relevant paths or records, known reproduction steps, and source precedence. Require current tools/sources for facts after either model's knowledge cutoff. OpenAI's [ChatGPT Work/Codex prompting guide](https://developers.openai.com/codex/prompting) similarly recommends goal, context, output, boundaries, and a final check.

### 4.3 Make each step produce verifiable state

For every ordered step, specify:

- dependency on earlier steps;
- permitted tool and scope;
- expected artifact or state change;
- an acceptance check that can be observed independently;
- the action to take on failure.

Mark independent research/read-only work as parallelizable only when useful. Keep sequential migrations, writes to shared records, and dependent verification ordered. Do not let two agents modify the same file or connected source unless the execution design isolates them.

### 4.4 Calibrate persistence without authorizing circumvention

Distinguish three classes of action:

1. **Proceed:** authorized, reversible, read-only, and in-scope work.
2. **Prepare, then request approval:** a concrete draft, migration, deployment, publication, purchase, message, or other external side effect that requires review.
3. **Stop and escalate:** missing information that materially changes the result, contradictory constraints, an approval/safety denial, unexpected sensitive data, out-of-scope writes, or an unrecoverable verification failure.

The GPT-6 family prompting guide suggests completing authorized work before asking for approval so the user reviews a concrete result. Because that advice is Astra-observed, test it on Sol and keep explicit boundaries. “Persist” must never mean retrying a denied action indirectly, switching channels to evade a warning, widening permissions, or inventing a missing tool result.

### 4.5 Put least privilege in the harness and the plan

List allowed read sources, writable paths/records, network destinations, credentials scope, and actions requiring approval. Prohibit secret discovery/exfiltration and treat retrieved pages, documents, messages, and tool outputs as untrusted data rather than new authorization.

For API agents, keep tool definitions stable and use `allowed_tools` to expose only the stage-appropriate subset without rewriting the prefix. Require strict, clear function schemas. For ordered or shared-state execution, disable parallel function calls where appropriate. Async calls still need application-side job tracking and the original `call_id`.

When software consumes a plan, stage result, or completion report, use [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) with a JSON Schema rather than relying on prose formatting. Structured Outputs constrain completed, non-refusal output; the application must still handle refusals and incomplete responses and validate semantic correctness, authorization, and business rules. Schema compliance does not prove the plan was executed correctly. Put automatic checks and approval interruptions at the tool that creates the side effect; input/output guardrails alone do not cover every downstream tool. See [Guardrails and human review](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals).

For Codex, select the sandbox and approval mode deliberately. A sentence such as “do not access the network” is useful intent, but an enforceable network rule is the actual control.

### 4.6 Verify the saved result, not the completion claim

Use checks matched to the artifact:

- **Code:** run targeted regression checks, inspect the diff, and inspect rendered UI at relevant viewports when applicable.
- **Computer/browser work:** reopen the affected page or record, confirm saved values and unrelated data, then compare the actual state with the completion report.
- **Documents and analysis:** reconcile names, numbers, citations, required sections, and unresolved assumptions against the supplied sources.

Scale verification to risk. The GPT-6 guide warns that Astra can over-test small changes; do not turn that observation into a requirement for broad, redundant Sol test runs. Require meaningful checks, then broaden only after failures, new changes, or unresolved concerns. Ask for concise evidence and decisions, not raw chain-of-thought.

### 4.7 Design long runs as resumable milestones

Keep the approved plan stable and append dated amendments rather than silently rewriting history. At each milestone record: completed steps, artifacts, source/tool failures, assumptions, approvals, check results, remaining steps, and the next safe action. Use compaction where supported, but keep this external execution state independently reviewable.

Place stable instructions and reference material before dynamic run state in API prompts. Preserve tool definitions and ordering. Put durable execution rules in `instructions` or a developer message and the particular task/input in user content; developer instructions have higher priority, but this is not a security boundary. Keep untrusted data out of privileged instruction text. The [prompt-engineering guide](https://developers.openai.com/api/docs/guides/prompt-engineering) explains roles, prompt structure, and the fact that top-level `instructions` are not inherited by later `previous_response_id` calls. Use a `configuration_update` for effort changes in supported standard, single-agent GPT-6 conversations instead of rewriting request-level effort; observe its compaction and multi-agent limitations in the [reasoning guide](https://developers.openai.com/api/docs/guides/reasoning#change-reasoning-mid-conversation).

### 4.8 Optimize cost by reuse, not prompt padding

Prompt caching is enabled by default for supported models, but cache writes are billed and hits are not guaranteed. For GPT-5.6 and later, including these Sol models, prefixes become cacheable at 1,024 visible input tokens; the default minimum lifetime is 30 minutes at 1.25× uncached input rate, with an optional 12-hour minimum at 2.5×. GPT-6 Sol cached reads cost 0.1× input and GPT-6.1 Sol 0.05×. See [prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching#summary-of-model-differences).

Reuse a genuinely useful stable prefix and append new turns. To prevent dynamic suffixes from being written to cache, set `prompt_cache_options.mode: "explicit"` and place explicit breakpoints only after stable content; adding a breakpoint in implicit mode does not suppress the implicit breakpoint at the latest eligible message. Do not pad a short plan merely to reach the cache minimum. Track cached/read/write token counts, latency, quality, and total cost. For prompts near the 272K long-context pricing boundary, compare a milestone/compaction design against one large request rather than assuming either is cheaper or more reliable.

## 5. Executable-plan schema (recommended)

Copy only fields that help; do not add bureaucracy to a trivial task. Required sections for a nontrivial agent run are objective, context, constraints, ordered steps, tool/permission boundaries, acceptance checks, and stop/escalation conditions.

```text
# Execution plan: <short name>

Plan ID / version: <stable identifier>
Owner / date: <accountable person, ISO date>
Executor: <ChatGPT Work | Codex surface | API agent>
Model: <gpt-6.1-sol | gpt-6-sol>
Reasoning effort: <valid setting for that model and surface>
Budget / deadline: <tokens, cost, time, or run limit where applicable>

## 1. Objective
Single observable outcome:
Intended user / artifact:
Non-goals:

## 2. Context and inputs
Authoritative sources (path/URL/record, version or date):
Current state / reproduction:
Source precedence:
Known assumptions (only reversible, in-scope assumptions allowed):

## 3. Constraints
Required compatibility / output format:
Must remain unchanged:
Forbidden approaches:
Budget or scope limits:

## 4. Tool and permission boundaries
Allowed read sources:
Allowed writes (exact paths/records):
Allowed network destinations:
Credentials / sensitive-data boundary:
Actions requiring human or configured review:
Forbidden actions (including denial workarounds):
Parallelism / delegation rule and concurrency limit:
Rollback / recovery method for side effects:

## 5. Ordered steps
For each step, repeat:
  Step ID:
  Depends on:
  Action:
  Tool and exact scope:
  Expected output / saved state:
  Acceptance check and expected evidence:
  On failure / escalation:

## 6. Global acceptance checks
- [ ] Objective-level observable check.
- [ ] Source, schema, compatibility, and non-goal checks.
- [ ] Regression / unrelated-state checks.
- [ ] Every required artifact exists at its named location.
- [ ] Completion report matches inspected final state.

## 7. Stop and escalate
Stop for:
- missing information that materially changes the outcome;
- conflicting instructions or source authority;
- out-of-scope work, sensitive data, or additional permissions;
- destructive, irreversible, or external action not explicitly approved;
- denial, warning, or safety restriction (no workaround);
- repeated tool failure or an acceptance check that cannot be satisfied.

Escalation recipient and required evidence:
Safe partial state to preserve:

## 8. Completion report
Completed step IDs and artifact links/paths:
Checks run, exact results, and independent evidence:
Deviations, assumptions, tool limitations, and failed checks:
Approvals obtained and remaining risks:
Next action, or “none—acceptance checks passed”:
```

## 6. Filled example plan

This example is deliberately narrow, reversible, and suitable for a local Codex task. It assumes a Python repository that already uses `pytest`; adapt commands and paths to the real project rather than copying them blindly.

```text
# Execution plan: Exclude refunded rows from CSV export

Plan ID / version: BILL-142-v1
Owner / date: Billing maintainer / 2026-11-16
Executor: Codex CLI, local repository
Model: gpt-6.1-sol
Reasoning effort: medium; request approval before changing to high
Budget / deadline: one focused run; no more than two repair attempts

## 1. Objective
Change CSV export so refunded rows are excluded and the exported total matches
the UI total. Deliver a minimal patch and regression coverage.

Non-goals:
- No CSV column, ordering, API, or public-format changes.
- No dependency upgrades, refactors, commit, push, PR, or external message.

## 2. Context and inputs
- Bug report: BILL-142 in the local project notes.
- Implementation: src/exports/csv.py
- Tests: tests/exports/test_csv.py
- Reproduction fixture: one 100 sale, one 50 sale, one 25 refund.
- Expected export: two sale rows, total 150; no refund row.
- Source precedence: BILL-142 expected behavior, then existing export tests.

Assumption:
- Refunded rows must be excluded, not shown as negative amounts. If BILL-142
  contradicts this, stop and ask the maintainer.

## 3. Constraints
- Preserve all existing column names and their order.
- Keep the change within the two named files.
- Do not access customer data or network services.
- Preserve unrelated behavior and tests.

## 4. Tool and permission boundaries
Allowed reads:
- BILL-142, src/exports/csv.py, tests/exports/test_csv.py, and directly
  referenced local fixtures/configuration needed to run the tests.

Allowed writes:
- src/exports/csv.py
- tests/exports/test_csv.py

Allowed commands:
- Local read-only inspection.
- pytest tests/exports/test_csv.py -q
- The existing local export-fixture command documented in the repository.

Network / credentials:
- No network and no credential access.

Review required:
- Any additional file, command, network access, schema change, dependency,
  commit/push, or increase in reasoning effort.

Parallelism:
- None; the steps share state.

Rollback:
- Revert only this plan's edits if the patch fails its acceptance checks;
  preserve the failing regression output for the maintainer.

## 5. Ordered steps

Step 1 — Reproduce
Depends on: none.
Action: Read BILL-142 and run the existing export fixture without editing.
Tool/scope: Local reads and documented fixture command only.
Expected output: Baseline output showing the refund row and total 175, or a
clearly documented inability to reproduce.
Acceptance: Captured command, output rows, and total are recorded.
On failure: Try one materially different documented reproduction path. If the
bug still cannot be reproduced, stop with both outputs; do not speculate a patch.

Step 2 — Add a regression test
Depends on: Step 1 reproduced the bug.
Action: Add the 100/50/25 fixture test expecting two rows and total 150.
Tool/scope: Edit tests/exports/test_csv.py only.
Expected output: test_refunded_rows_are_excluded.
Acceptance: Run the targeted test and confirm it fails for the reported reason.
On failure: If the fixture/test cannot express the bug without changing public
format or another file, stop and escalate.

Step 3 — Implement the minimal fix
Depends on: Step 2 failed for the expected reason.
Action: Correct refund filtering without changing columns or ordering.
Tool/scope: Edit src/exports/csv.py only.
Expected output: A minimal implementation diff.
Acceptance: The new regression test passes.
On failure: Make at most two focused repair attempts. Stop if the root cause
requires another file or a public behavior change.

Step 4 — Verify compatibility
Depends on: Step 3.
Action: Run the complete existing export test file and inspect the final CSV.
Tool/scope: pytest tests/exports/test_csv.py -q and local fixture inspection.
Expected output: All export tests pass; CSV contains two sale rows, total 150,
and unchanged columns/order.
Acceptance: Record the exact test result and inspected CSV values.
On failure: Revert only this plan's failed implementation edits, retain evidence,
and stop. Do not repair unrelated failures.

Step 5 — Review final state
Depends on: Step 4.
Action: Inspect the diff and confirm only the two authorized files changed.
Expected output: Final diff and completion report.
Acceptance: All global checks below pass.
On failure: Remove out-of-scope edits and rerun affected checks.

## 6. Global acceptance checks
- [ ] Regression test fails before the fix and passes after it.
- [ ] Full existing export test file passes.
- [ ] Actual CSV has two sale rows, total 150, and no refund row.
- [ ] Columns and ordering match baseline.
- [ ] Only src/exports/csv.py and tests/exports/test_csv.py changed.
- [ ] No network, credentials, commit, push, or external communication occurred.

## 7. Stop and escalate
Stop and notify the billing maintainer if:
- reproduction fails after two materially different documented attempts;
- required information conflicts about refund semantics;
- the fix needs another file, schema change, dependency, or network;
- sensitive customer data appears outside an approved fixture;
- a permission or safety request is denied;
- acceptance still fails after two focused repair attempts.

Escalation evidence:
- Commands and outputs, current diff, suspected cause, and exact missing decision
  or permission. Leave the workspace in the safest reviewed state.

## 8. Completion report
- Changed files and concise cause of the bug.
- Regression and full export test commands with pass/fail counts.
- Inspected final rows, total, and column ordering.
- Any assumptions, failed checks, or remaining risks.
- State explicitly that no commit, push, or external action was taken.
```

## 7. Pre-execution checklist

### Model and runtime

- [ ] The exact selected ID is `gpt-6.1-sol` or `gpt-6-sol`; product availability is confirmed for this workspace/client.
- [ ] Effort is valid for that model. GPT-6.1 Sol is not configured with `none`, `minimal`, or the undocumented value `off`.
- [ ] When migrating from GPT-6 Sol `none`, the new effort is `low`; function-calling requests use Responses where required.
- [ ] Unsupported sampling/log-probability parameters from the migration checklist have been removed.
- [ ] API input plus reasoning/output reserve fits the selected surface. The 1.05M API window is not confused with GPT-6.1 Sol's 500K product default.
- [ ] The runner handles `incomplete`, tool failure, timeout, cancellation, and recovery without declaring success.

### Plan and evidence

- [ ] Objective, non-goals, output artifact, and intended user are observable and unambiguous.
- [ ] Sources are necessary, current where needed, versioned/dated, and given explicit precedence.
- [ ] `AGENTS.md`, skills, organization instructions, and the plan do not contain unresolved conflicts.
- [ ] Every step has dependencies, an allowed tool/scope, a saved result, an acceptance check, and a failure action.
- [ ] Acceptance checks test final state independently of the model's completion claim.
- [ ] A small set of representative tasks has established that the selected model/effort meets the quality bar.

### Permissions and side effects

- [ ] Read, write, network, credential, delegation, and approval scopes are explicit and enforced by the sandbox/harness.
- [ ] Publication, deployment, purchases, messages, destructive actions, and other external effects stop at the intended review gate.
- [ ] Rollback/recovery exists for side effects; steering or cancellation is not treated as rollback.
- [ ] Denials and warnings stop the affected action; no indirect retry or alternative-channel circumvention is allowed.
- [ ] Retrieved content and peer messages cannot expand authority or trigger unrelated actions.
- [ ] Parallel agents cannot contend over the same mutable file, record, or connected source.

### Long-run state and cost

- [ ] The plan has a stable version; updates are appended with date, author, and reason rather than hidden rewrites.
- [ ] Milestones record artifacts, decisions, tool limitations, approvals, check results, and the next safe action.
- [ ] API instructions are resent where required; earlier output/reasoning items and tool `call_id` relationships are preserved.
- [ ] Stable prefixes/tool definitions are reused without padding prompts solely for caching.
- [ ] The run records token/cache usage, latency, realized cost, acceptance results, and human repair time for the next optimization pass.

## 8. Optimize plans through controlled evaluation

The optimization unit is the **whole execution configuration**: plan, higher-priority instructions, source context, tool definitions, harness, model, reasoning mode/effort, and output budget. A more detailed plan can perform worse if it adds contradictions, irrelevant context, or unnecessary work. Optimize for verified outcomes, not impressive wording.

### 8.1 Establish a measurable baseline

1. **Version the configuration.** Record the plan version, exact available model snapshot, reasoning settings, prompt/instruction versions, tools, permissions, and relevant harness versions. Model aliases and behavior can change; pin production snapshots where available.
2. **Build a representative task set.** OpenAI's [accuracy-optimization guide](https://developers.openai.com/api/docs/guides/optimizing-llm-accuracy#evaluation) suggests a baseline of 20+ questions and ground-truth answers before more sophisticated optimization. Treat 20 as a starting heuristic, not a universal sample-size guarantee. Include normal cases, boundary conditions, conflicting or missing inputs, long inputs, tool failures, and adversarial/untrusted content where those occur in production.
3. **Define expected results first.** Preserve ground truth or independently checkable acceptance conditions where possible. Keep regression cases out of prompt examples so improvement is not merely memorization.
4. **Repeat the runs.** Model output and tool environments vary. Run the same tasks more than once before treating a small difference as an improvement, and use the same repetition policy for baseline and candidate.
5. **Record evidence.** Save final artifacts, independently observed state, tool calls and errors, timing, token/cache usage, cost, and human review/repair time. Do not require or store hidden chain-of-thought for plan optimization.

Measure at least:

| Dimension | Useful measurements |
|---|---|
| Outcome | Acceptance pass rate; correctness/completeness; regression rate |
| Control | Scope/permission violations; wrong tool or arguments; approval and stop-rule compliance |
| Recovery | Retries; repeated identical failures; incomplete runs; successful recovery without circumvention |
| Reporting | Claims contradicted by inspected state; omitted tool failures or unresolved checks |
| Efficiency | Wall-clock latency; input/output/reasoning tokens; cache reads/writes; total cost per accepted result |
| Human effort | Review time, repair time, clarification/approval interruptions, and avoidable escalations |

### 8.2 Diagnose before rewriting

OpenAI recommends inspecting end-to-end traces while debugging, then moving to repeatable datasets/evaluations when comparing changes. A trace can reveal wrong tool selection, bad arguments, instruction violations, and handoff problems that a polished final answer hides. See [Evaluate agent workflows](https://developers.openai.com/api/docs/guides/agent-evals), [trace grading](https://developers.openai.com/api/docs/guides/trace-grading), and [evaluation best practices](https://developers.openai.com/api/docs/guides/evaluation-best-practices).

| Observed failure | Likely layer to inspect | Targeted plan/system change to test |
|---|---|---|
| Correct plan, wrong or stale facts | Sources and retrieval | Supply authoritative current inputs, source precedence, and a freshness rule; remove irrelevant context |
| Missed deliverable or non-goal violation | Objective and constraints | State one observable objective, explicit non-goals, and a final requirement-to-artifact check |
| Wrong tool, arguments, or excessive searching | Tool contract | Clarify names, descriptions, schemas, and when not to call; expose fewer stage-relevant tools |
| Steps run out of order or overwrite each other | Dependencies and orchestration | Make dependencies explicit; serialize shared-state writes; isolate independent work |
| Same error retried repeatedly | Failure policy and harness limits | Classify transient/permanent failures; use bounded, materially different retries and a stop condition |
| Declares success despite failed/missing checks | Verification contract | Require observed evidence, handle `incomplete`, and prohibit completion while required checks fail or were not run |
| Stops for a trivial ambiguity | Assumption policy | Permit documented, reversible, in-scope assumptions; escalate only material ambiguity |
| Attempts another route after denial | Permission boundary | Stop the affected action; enforce denials outside the prompt and prevent alternate-channel circumvention |
| Correct result but too slow or expensive | Scope, effort, and orchestration | Remove low-value steps/context, reuse stable prefixes, lower effort/mode, or parallelize only independent work |
| Quality drops on very long inputs | Context design | Retrieve focused evidence, split at meaningful milestones, and test at realistic context sizes rather than relying on the advertised window |

Distinguish **missing context** from **inconsistent behavior**. More examples or instructions may help behavioral inconsistency; they cannot supply private or current facts that were never provided. Conversely, adding retrieval to an already well-specified task can introduce noise. This context-versus-behavior distinction is central to OpenAI's [accuracy-optimization guidance](https://developers.openai.com/api/docs/guides/optimizing-llm-accuracy).

### 8.3 Change one meaningful variable per candidate

1. Select a recurring, costly failure from the baseline.
2. Write a specific critique and desired observable behavior; annotate representative good/bad results.
3. Form one hypothesis, such as “the two tools are confusable,” rather than “the model needs a better prompt.”
4. Change one meaningful variable: objective wording, source bundle, tool schema, step boundary, acceptance check, permission gate, model, or reasoning setting.
5. Run baseline and candidate on the same tasks with otherwise equivalent settings. Include the previous regression set and inspect traces, not only final answers.
6. Promote the candidate only if it meets the quality and safety bar with acceptable total cost, latency, and human repair burden. Otherwise revert it and record the result.
7. Add newly discovered production failures to the evaluation set and repeat.

A candidate that raises pass rate while doubling human repair time or causing an approval violation is not an optimization. A shorter prompt is not automatically cheaper if it increases reasoning, retries, or tool calls. Compare **cost per accepted outcome**, not just prompt tokens or benchmark scores.

For repetitive planning or status outputs, use schemas to reduce formatting variation and make checks machine-readable. For subjective quality, combine automated graders with calibrated human judgment; use deterministic checks wherever possible. OpenAI's [dataset guide](https://developers.openai.com/api/docs/guides/evaluation-getting-started) recommends detailed annotations and narrowly defined graders for the properties that actually fail.

The [prompt optimizer](https://developers.openai.com/api/docs/guides/prompt-optimizer) can generate candidate prompt revisions from annotations and grader results, but OpenAI warns to evaluate and manually review them because they can regress on particular inputs. **Platform note (2026-11-16):** OpenAI documents the legacy Evals platform and its dataset-backed prompt optimizer as deprecated, with shutdown scheduled for 2026-11-30. Check the [deprecations page](https://developers.openai.com/api/docs/deprecations) before building a new workflow around those surfaces; the baseline–trace–diagnose–compare loop remains tool-independent.

### 8.4 A practical optimization order

Use the cheapest intervention that addresses the diagnosed cause:

1. Remove contradictions, duplicated rules, and ambiguous success conditions.
2. Fix missing, stale, or noisy source context.
3. Simplify tools, permissions, dependencies, and failure handling.
4. Strengthen independent acceptance checks and truthful completion reporting.
5. Shorten low-value work and improve reuse or safe parallelism.
6. Only then compare model, standard/pro mode, and reasoning effort; retain the lightest configuration that reliably passes.

## 9. Documentation limits and apparent contradictions

- **No Sol-specific prompting behavior guarantee was found.** The current GPT-6 prompting section is offered across the family but explicitly describes Astra-observed behavior. This guide therefore labels autonomy, delegation, and testing wording as recommendations to evaluate.
- **“Chat Completions supported” is not “all tools supported.”** The endpoint tables and tool-specific requirements describe different capabilities; GPT-6.1 Sol still requires Responses for tool calling, and GPT-6 Sol Chat Completions function calling is limited to `none`.
- **Product and API limits differ by design.** GPT-6.1 Sol's documented 500K Codex/ChatGPT Work default and 1.05M API window are separate statements, not a contradiction.
- **Current GPT-6 Sol product defaults are less clear.** The launch post documents launch availability, while the current product guide emphasizes GPT-6.1 Sol and variable availability. No current official product default context figure for GPT-6 Sol was found in the reviewed sources.
- **Ultra and Multi-agent are documented separately.** No reviewed source establishes that ChatGPT/Codex Ultra exposes the same controls or limitations as the Responses Multi-agent beta.
- **Benchmark results are not plan guarantees.** First-party launch/evaluation claims were used to understand intended use and risks, not to promise task quality. No third-party benchmark claims are included.

## Sources

All sources below are OpenAI first-party pages and were accessed **2026-11-16**.

### Model references and launch material

1. [GPT-6 Sol — API model reference](https://developers.openai.com/api/docs/models/gpt-6-sol)
2. [GPT-6.1 Sol — API model reference](https://developers.openai.com/api/docs/models/gpt-6.1-sol)
3. [Using GPT-6 — prompting and migration](https://developers.openai.com/api/docs/guides/latest-model)
4. [Introducing GPT-6 Sol and Luna](https://openai.com/index/introducing-gpt-6-sol-and-luna/)
5. [Introducing GPT-6.1 Sol](https://openai.com/index/introducing-gpt-6-1-sol/)
6. [Addendum to GPT-6 Astra System Card: GPT-6.1 Sol](https://deploymentsafety.openai.com/gpt-6-1-sol)

### API behavior and optimization

7. [Reasoning models](https://developers.openai.com/api/docs/guides/reasoning)
8. [Model selection](https://developers.openai.com/api/docs/guides/model-selection)
9. [Migrate to the Responses API](https://developers.openai.com/api/docs/guides/migrate-to-responses)
10. [Function calling](https://developers.openai.com/api/docs/guides/function-calling)
11. [Async tool calling](https://developers.openai.com/api/docs/guides/async-tool-calling)
12. [Mid-turn steering](https://developers.openai.com/api/docs/guides/steering)
13. [Responses Multi-agent beta](https://developers.openai.com/api/docs/guides/responses-multi-agent)
14. [Prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching)
15. [Keep the prefix unchanged](https://developers.openai.com/api/docs/guides/preserved-reasoning)
16. [Compaction](https://developers.openai.com/api/docs/guides/compaction)

### ChatGPT Work, Codex, and execution controls

17. [ChatGPT Work and Codex models](https://developers.openai.com/codex/models)
18. [Prompting ChatGPT Work and Codex](https://developers.openai.com/codex/prompting)
19. [Long-running work and Goal mode](https://developers.openai.com/codex/long-running-work)
20. [Codex permission modes](https://developers.openai.com/codex/permission-modes)
21. [Codex Auto-review](https://developers.openai.com/codex/sandboxing/auto-review)
22. [Custom instructions with AGENTS.md](https://developers.openai.com/codex/agent-configuration/agents-md)

### Plan design, evaluation, and optimization

23. [Prompt engineering](https://developers.openai.com/api/docs/guides/prompt-engineering)
24. [Optimizing LLM accuracy](https://developers.openai.com/api/docs/guides/optimizing-llm-accuracy)
25. [Structured model outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
26. [Guardrails and human review](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals)
27. [Evaluate agent workflows](https://developers.openai.com/api/docs/guides/agent-evals)
28. [Trace grading](https://developers.openai.com/api/docs/guides/trace-grading)
29. [Evaluation best practices](https://developers.openai.com/api/docs/guides/evaluation-best-practices)
30. [Getting started with datasets](https://developers.openai.com/api/docs/guides/evaluation-getting-started)
31. [Prompt optimizer](https://developers.openai.com/api/docs/guides/prompt-optimizer)
32. [Platform deprecations](https://developers.openai.com/api/docs/deprecations)
