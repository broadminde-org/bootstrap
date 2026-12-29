# Omnigent Web Tools

**Disposition:** historical
**Objective:** Modify `init.d/63-omnigent/` so its deployed `config.yaml` includes the three existing opt-in web tools. This is a deployment configuration change, not a custom-agent development project.
**Current state:** Superseded by the user's explicit request to simply add the declarations to step 63's deployment output. The tracked fragment and coordinator renderer now merge the three builtin entries by name, preserving unrelated tools and the sandbox policy. A regression covers output, duplicate replacement, invalid entries, and unchanged rendering. No deployment or live tool exposure is claimed. The source limitation below remains a runtime caveat, not a blocker to the requested configuration edit. This historical plan is not an executable queue.

## Loader Limitation

Evidence is the installed package under `$HOME/.local/share/uv/tools/omnigent/lib/python3.13/site-packages/`; `omnigent-0.27.0.dist-info/METADATA:3` confirms the release.

- `omnigent/server/server_config.py:64-126` loads `OMNIGENT_CONFIG` as a server settings mapping; it does not parse builtin declarations or merge them into agent specs.
- `omnigent/onboarding/provider_config.py:610-647` loads the runner/global YAML as a mapping. Step 63's `render_config.py:432-453` checks providers, inference, default policies and sandbox arguments, not agent tools.
- `omnigent/spec/parser.py:219-260` parses an agent image directory's own `config.yaml`, requires `spec_version`, and obtains tools from that file's `raw.get("tools")`.
- `omnigent/runtime/agent_cache.py:63-103` describes the execution source of truth as artifact-store bundle tarballs and loads specs from extracted agent directories, not deployment configuration.
- `omnigent/tools/manager.py:401-447` registers only `self._spec.tools.builtins`, dispatching the existing web tools from those entries.
- A bounded package-wide search for direct `tools` mapping accesses found agent-spec, agent-editing, deploy-time agent expansion and protocol consumers, but no server/global builtin-default merge into agent specs.

Adding the requested YAML to either step-63 output would therefore not enable these tools for existing agents. No inert settings were shipped. Online documentation is not used as proof of pinned-release behavior.

**Blocker:** The pinned loader lacks a deployment-level builtin-default path. Resumption requires evidence of such a supported path in the pinned release, or explicit user authorization for a different scope (agent configuration or an upstream/release change). The implementer can verify source evidence; only the user can authorize scope changes. No agent selection question or architectural work is required within the current scope.

## Target And Scope

The target is the configuration produced by our deployment step. Do not ask the user to identify an existing agent, configuration path, or UI workflow. Resolve placement from the existing step and upstream configuration loader.

Existing rendering seams:

- `coordinator_inputs.py::rendered_configuration()` produces `/opt/infra/omnigent/config.yaml` for the official coordinator in both deployment modes.
- `user-run.sh` invokes `render_config.py` to produce the private runner's `$HOME/config/config.yaml`, preserving providers, inference bindings, and unrelated settings.
- `server-config.yaml` is the existing tracked deployment fragment. Its sandbox policy must remain unchanged. Extend this fragment if appropriate and update only the existing rendering/validation necessary to carry the new entries; do not invent another configuration system.

Required declaration:

```yaml
tools:
  builtins:
    - name: web_search
      search_provider: duckduckgo
    - name: web_read
      read_provider: jina
    - name: web_fetch
```

## Ordered Work

1. Resolve the loader blocker above before implementation. The bounded pinned-release source trace is complete; remaining actions are conditional on a supported configuration path or newly authorized scope. Do not mistake YAML parse success for proof the entries are consumed or expand into architecture work.
2. Keep the implementation to the tracked configuration and minimal renderer/validation changes under step 63. Merge builtin entries without duplicates or loss of unrelated tools; preserve the sandbox baseline, provider/model bindings, secrets separation, ownership checks, and validate-before-write behavior. Retain existing change reporting and activation fingerprints so the first apply changes configuration and an unchanged rerun does not restart unnecessarily. Do not copy provider or secret inputs into coordinator configuration.
3. Extend the existing rendering tests to verify all three declarations in the output actually consumed by Omnigent, preservation of existing settings, unchanged rerun, and invalid input leaving valid state untouched. Cover integrated and standalone coordinator rendering if that renderer changes. Use upstream tools unchanged; no mocked reimplementation of search, reading, researcher children, or native relay behavior.
4. Run `bash init.d/63-omnigent/tests/test-provisioning.sh` non-root from the repository root, applicable Python lint/format checks, Bash syntax and source-following shellcheck for any changed shell files, and `git diff --check`. Use the existing interpreter and explicit unique scratch paths under `$HOME/.tmpdir/`; do not install missing prerequisites. Report unavailable or failed checks.
5. Update the relevant existing deployment documentation with the config addition and keyless limitations. Report exact changed files and offline evidence. Operator rollout, from the repository root, is the existing `sudo ./init.sh 63-omnigent` workflow after protected backups; agents never execute it. The operator verifies the tools in fresh sessions using the existing agents, then checks an unchanged rerun and identity persistence. Rollback restores the prior managed configuration/code through the same operator workflow, never resets accounts or databases.

## Boundaries And Acceptance

- One implementation agent; no mandatory subagents, new named agents/bundles, registration APIs, startup adaptations, Compose redesign, runner patches, custom images, release upgrades, or upstream tool implementation work.
- No user host-config edits, tool credentials, paid backends, new environment variables, Playwright integration, listeners/routes, broad environment passthrough, or automatic session replacement.
- Follow repository `AGENTS.md`: no privilege escalation, service/account mutation, live harness/provider calls, secret inspection, destructive cleanup, commit, or push by agents.
- Offline completion means step 63 emits and validates the supported configuration enabling the three builtins, with the relevant regressions and required existing checks passing. Live tool exposure, approvals, backend reliability, and sandbox enforcement remain operator qualification, not claims inferred from fixtures.
- DuckDuckGo receives queries; Jina receives requested URLs. Keyless services may rate-limit. `web_fetch` may incur child-model usage. Preserve upstream approval/error behavior, existing network allowance, sessions, grants, and host IDs.

## Documentation Basis

- https://omnigent.ai/docs/build/tools#built-in-tools documents enabling builtins by name under `tools.builtins`, including explicit keyless DuckDuckGo selection.
- https://omnigent.ai/docs/build/builtin-tools#opt-in-tools lists `web_search`, `web_read`, and `web_fetch` as existing opt-in tools, not tools to implement.
- Those pages describe agent configuration; checking how deployment config reaches that configuration is the implementer's source task, not a missing user decision. Online docs may be newer than the pinned release; report a concrete incompatibility if found without reviving the withdrawn programme.
