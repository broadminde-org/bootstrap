# Codex Multi-Model Coding Agent in Omnigent

## Approach

Build a custom Codex-only version of Polly: one Codex model supervises,
while separate Codex workers implement and review. All workers can use the
same harness; their model IDs and role prompts are configured separately.

Separate agents using the same model provide a multi-agent workflow. Assigning
different model IDs makes it multi-model as well.

## Locally Verified Configuration

During the setup discussion, the installed Omnigent package was version
`0.25.0`. Its bundled Polly example was located at:

```text
/Users/lukewilliams/.local/share/uv/tools/omnigent/lib/python3.12/site-packages/omnigent/resources/examples/polly/
```

The local provider configuration named `gpt-6.1-sol` as its default model.
Other model IDs available through that provider were not verified. These are
source/configuration observations, not a runtime qualification of this team.
Package paths and available models may change after an upgrade.

## Custom Bundle

Copy the bundled Polly directory to a custom location rather than editing the
installed package. Adapt the copy to this structure:

```text
codex-team/
  config.yaml
  agents/
    implementer/
      config.yaml
    reviewer/
      config.yaml
  skills/
    ...
```

### Supervisor

Change the root agent's name, executor, and worker roster. The following YAML
is an excerpt, not a complete replacement for Polly's configuration. Preserve
applicable orchestration controls and guardrails, and update the prompt to
describe the new workers.

```yaml
spec_version: 1
name: codex-team
description: Codex coding team with independent implementation and review.

executor:
  type: omnigent
  model: gpt-6.1-sol
  config:
    harness: codex

tools:
  agents:
    - implementer
    - reviewer
```

Use `codex` for the supervisor. The bundled Polly Codex worker uses
`codex-native`, which runs the real Codex CLI in a worker terminal.

### Implementer

Adapt the copied Codex worker into `agents/implementer/config.yaml`.
The relevant fields are shown below; this excerpt omits environment,
sandbox, and guardrail configuration that must be reviewed in the copied file.

```yaml
spec_version: 1
name: implementer
description: Implements a scoped coding task and runs required checks.

executor:
  type: omnigent
  model: YOUR_IMPLEMENTATION_MODEL_ID
  config:
    harness: codex-native

prompt: |
  Implement only the assigned task in the assigned worktree.
  Run the relevant tests, lint, and type checks.
  Report changes, exact validation commands, and unresolved issues.
  Do not commit, push, or open a PR unless explicitly authorized.
```

Replace `YOUR_IMPLEMENTATION_MODEL_ID` with an exact model ID supported by
the configured Codex provider, not a display name or an assumed model name.

### Reviewer

Create a separate worker at `agents/reviewer/config.yaml`, using its own name,
model ID, and read-only review prompt. Its relevant fields are:

```yaml
spec_version: 1
name: reviewer
description: Independently reviews an implementation against its contract.

executor:
  type: omnigent
  model: YOUR_REVIEW_MODEL_ID
  config:
    harness: codex-native

prompt: |
  Review only the assigned diff against the acceptance criteria.
  Do not edit code, commit, push, or open a PR.
  Report blocking and non-blocking findings separately with file:line evidence.
  State any validation gaps and unresolved assumptions.
```

This is also an excerpt, not a complete worker configuration. Use an available
model ID in place of `YOUR_REVIEW_MODEL_ID`.

Both workers can initially use `gpt-6.1-sol`. That is a multi-agent setup;
select different available models to make it multi-model.

## Workflow Changes

Polly's default prompt and skills require different-vendor review and direct
implementers to push branches and open PRs. Those defaults do not match a
Codex-only, local-first workflow. Update both the root prompt and copied skills
to use this contract:

1. The supervisor decomposes the task and delegates implementation.
2. Each concurrent implementer gets a separate Git worktree.
3. A separate reviewer checks the diff against the acceptance criteria.
4. Review findings return to the implementer until resolved.
5. The supervisor reports changes and validation, leaving integration to the user.
6. Commits, pushes, and PR creation require explicit authorization.

Remove obsolete worker names and different-vendor requirements throughout the
copied prompts and skills. Preserve applicable safety and dispatch controls;
do not treat a prompt-only restriction as a substitute for enforced permissions.

## Approval and Sandbox Policy

The bundled native Codex worker enables `yolo: true`, which bypasses approvals
and Codex's sandbox. Its environment also declares `sandbox.type: none`.
Do not copy these settings blindly.

Choose the approval and sandbox policy deliberately. Without bypass,
approval-requiring operations may pause unattended workers. Review the copied
guardrails too: the stock worker permits publishing operations and relies on
a blast-radius policy to deny a catastrophic subset of commands.

Reuse configured credentials. Do not embed API keys in the agent bundle.

## Launch and Qualification

From the repository where the team should work, run:

```bash
omnigent run /absolute/path/to/codex-team/
```

Before relying on the team, verify that the supervisor and both workers launch
with the intended models and credentials. Exercise a small scoped coding task,
confirm worktree isolation and independent review, and check that required
validation runs and unauthorized publishing does not occur.

No custom bundle was created or runtime-tested as part of the original setup
discussion; this document records the proposed configuration and workflow.

## References

- [Custom Agents](https://omnigent.ai/docs/use/custom-agents)
- [Polly](https://omnigent.ai/docs/use/builtin-agents/polly)
- [Models and Credentials](https://omnigent.ai/docs/build/models)
