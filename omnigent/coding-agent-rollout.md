# Omnigent Coding-Agent Rollout

Disposition: active.

Objective: use Omnigent on this host to automate coding work across hosts —
multi-agent planning, implementation, and review — with fewer unattended
stalls than the current gpt-6.1-sol interactive usage, while keeping commits,
pushes, and PRs behind explicit authorization.

Entry point: declarative Azure provider configuration on the local server.
Provisioning source is implemented; live service/UI/provider and lifecycle
qualification is tracked separately below.
Sources: `codex-multi-model-agent.md` (team bundle proposal),
`macos/azure-ai-setup.md` + `macos/omni-deploy-notes.md` (portable provider
block, caching evidence), `macos/kilo-skills-import.md` (skills mechanism),
`linux-deployment.md` (provisioning contract and remaining operator
qualification; current source refuses wildcard listeners), `host-model.md` (host
registration, tunnel topology, ownership rules).

The installed package (0.26.0 at time of install) and its bundled Polly
example under
`/home/luke/.local/share/uv/tools/omnigent/lib/python3.13/site-packages/omnigent/resources/examples/polly/`
are the ground truth for schemas, flags, and harness behavior; web
documentation is secondary and must be verified against the install.

## Current State

- Historical December 22 observations below are retained evidence, not a fresh
  runtime qualification. The legacy wildcard endpoint in `host-model.md` is
  refused by current root step 63; operator endpoint migration and acceptance under
  `linux-deployment.md` precede live rollout checks.
- Server was installed and running in the December 22 snapshot.
- 2026-12-22: declarative provider provisioning implemented (step 45 +
  `render_config.py`; see `provider-provisioning.md`) and deployed.
  `Azure_AI` provider (gateway, `wire_api: responses`, default `gpt-6.1-sol`)
  rendered into `~/.omnigent/config.yaml`; secrets resolved into 0600
  `~/.omnigent/env` and confirmed present in the running service process
  environment. Service restarted cleanly on the config change.
- First admin `luke` created 2026-12-22 via
  `OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD` appended to `~/.omnigent/env`
  (placeholder password; change via Account menu after first login).
  Server log: `accounts: created 'luke' admin from supplied password`;
  `/v1/info` reports `needs_setup: false`. Ad hoc env lines are replaced on
  rerender; declarative admin values from the pinned `.env` are now retained.
  The seed is inert once an account exists.
- End-to-end conversation against `gpt-6.1-sol` (action 3) not yet exercised.
- No host registered yet — web UI host picker is empty as expected
  (registration is host-side `omnigent login` + `omnigent host`, never
  automatic; see `host-model.md`). `server: http://localhost:6767` set in
  `~/.omnigent/config.yaml`.
- No codex-team bundle, no skills import, no linger/boot qualification.

## Remaining Ordered Actions

1. ~~Create the first admin account via the web UI~~ — done 2026-12-22
   (env pre-seed instead of the wizard; see Current State).
2. ~~Configure the Azure_AI provider declaratively per
   `provider-provisioning.md`~~ — completed 2026-12-22 (see Current State).
   `omnigent.providers` deep-merges owned entries into
   `~/.omnigent/config.yaml`; secrets resolve from the `.env` adjacent to the
   runner-pinned bootstrap config or process environment into the
   `0600` `~/.omnigent/env` file wired into the service via `EnvironmentFile=`.
   The design supports Ollama/other OpenAI-compatible endpoints (`kind: local`,
   `wire_api: chat`) without schema changes. Never commit or print the API key.
3. Verify one end-to-end conversation against `gpt-6.1-sol` through the
   running server.
4. Register this machine as a host: `omnigent login <verified-server-url>`
   (interactive username+password), then `omnigent host enable` (persistent
   user service). Use the accepted endpoint from `linux-deployment.md`, with
   explicit HTTPS login for integrated mode; do not reuse the historical
   localhost default without verification. Verify the resulting `server:`
   default in config.yaml and
   the host appears in the web UI picker under the `luke` account.
5. Decide the autonomy policy (user-reserved choice, see Blockers): approval
   bypass (`yolo`), sandbox type, permitted publishing/destructive operations,
   and blast-radius guardrails. Record the choice before implementing bundle
   configuration; prompt-only restrictions are not enforced permissions.
6. Build the `codex-team/` bundle from the installed package's bundled Polly
   copy: supervisor (`codex` harness) + `implementer` and `reviewer` workers
   (`codex-native`), per `codex-multi-model-agent.md`. Use exact model IDs
   supported by the configured provider; initially all may be `gpt-6.1-sol`.
   Adapt prompts and copied skills to the Codex-only, local-first workflow;
   remove different-vendor and push/PR defaults.
   Implement the policy selected in action 5; do not supply implicit approval
   or sandbox defaults before that decision.
7. Import Kilo skills via directory symlinks into the codex-native skills
   directory (mechanism in `macos/kilo-skills-import.md`); re-resolve the
   instance-ID path on this host, restart the session if skills are not
   discovered mid-session.
8. Qualify the team on a small scoped coding task: supervisor and both workers
   launch with intended models and credentials, worktree isolation holds,
   independent review runs, required validation executes, and no unauthorized
   commit/push/publish occurs.
9. Backport validated configuration into provisioning where appropriate
   (compare-before-write; tracked example updated for any new config keys).
   Candidates: declarative `omnigent.server` conf key rendering `server:`
   into config.yaml and local host enablement in root step 63. Admin-seed env
   rendering is already implemented and covered by renderer regression tests.

## Blockers

- **Autonomy policy decision (action 5; gates bundle implementation in 6 and
  qualification in 8).**
  Required input: how far unattended workers may go — approvals bypassed or
  not, sandbox level, and whether commit/push/PR remains user-gated.
  Acceptable proof: explicit user choice recorded in the bundle configuration.
  Supplier: user. Authority: user (trust-model change). Recommendation:
  bypass step-level approvals for implementation/review loops inside the
  worktree, keep an OS sandbox rather than `sandbox.type: none`, and keep
  commit/push/PR explicitly authorized.

## Acceptance

- `Azure_AI` provider responds through the running server (action 3 evidence).
- codex-team bundle launches all three agents with intended models; scoped
  task completes implement→review→resolve loop in isolated worktrees.
- No unattended stall on solvable step-level blockers under the chosen
  autonomy policy; no unauthorized commit, push, PR, or publish.
- Skills visible to codex-native sessions on this host.
- Secrets never committed, printed, or copied into artifacts.

Offline inspection and source review do not establish live model, harness,
or review-loop behavior; each claim requires its runtime evidence above.

## References

- Upstream topics (verify against installed package): Custom Agents, Agent
  YAML Spec, Models & Credentials, Harness Configuration, OS Sandbox
  Configuration, Policies Reference, Programmatic Usage (`omni run` flags).
- https://omnigent.ai/docs/use/custom-agents
- https://omnigent.ai/docs/use/builtin-agents/polly
- https://omnigent.ai/docs/build/models
