# Omnigent Declarative Provider Provisioning

Disposition: implemented design record. Research verified against the installed
0.26.0 provider research, extended against the installed 0.27.0 inference parser
(re-verify after any `omnigent` upgrade). Step 63 and `render_config.py` implement
the declarative provisioning described below.

Goal: render provider configuration for the running Omnigent server from the
bootstrap init.d system, starting with the Azure `gpt-6.1-sol` provider and
extending to Ollama and other local/network OpenAI-compatible endpoints.
Kilo-as-harness is deferred (needs its own session).

## Verified Ground Truth (0.26.0)

- **File**: `$OMNIGENT_CONFIG_HOME/config.yaml`, else `~/.omnigent/config.yaml`.
  CLI and `omni server` read the same file. Project-level `./.omnigent/config.yaml`
  exists but `providers`, `auth`, `server`, `default_agent` are user-owned and
  ignored there — provider config lives only in the user file.
- **No non-interactive CLI writes providers.** `omni config set` covers only
  harness/model/server defaults; `omni setup` is interactive. Rendering
  `config.yaml` directly is the only declarative path.
- **Provider schema** (`providers:` map, parsed in
  `onboarding/provider_config.py`):
  - `kind`: `key | subscription | gateway | local | databricks | cli-config | bedrock`
  - `default`: `true | false | <family> | [families]`; at most one default per
    family (`anthropic|openai|gemini`), hard error on conflict.
  - Family block `openai:`: `base_url` (required), exactly one of
    `api_key` / `api_key_ref` / `auth_command`, optional `wire_api`
    (`responses|chat`, openai family only), optional `models` map
    (tier alias → model id; `models.default` is the family default; values may
    alias other keys), optional `pricing`, `context_window`,
    `max_output_tokens`.
- **Env interpolation**: `$VAR` / `${VAR}` in `base_url` and `api_key`;
  `api_key_ref: env:VAR` (also `keychain:name`). All env resolution has an
  `OMNIGENT_<VAR>` fallback. Resolution is lazy per family — an unused
  provider's unset env var does not error. No `${VAR:-default}` syntax.
- **Ollama/local endpoints**: `kind: local` (descriptively "self-hosted";
  parses identically to `gateway`) with
  `base_url: http://host:11434/v1`, `wire_api: chat`, and a structurally
  required placeholder credential (`api_key: ollama`). Azure OpenAI keeps
  `wire_api: responses`. Any OpenAI-compatible network endpoint works the
  same way via `kind: gateway|local`.
- **Multiple models per provider**: the `models` map holds named tiers
  (e.g. `default`, `fast`) aliasing model IDs; per-harness model sets belong
  in an optional `inference.harnesses.<harness>` binding
  (`provider`, `default_model`, `model_allowlist`) which overrides
  provider-level defaults.
- **Literal `api_key:`** parses fine in the user file but is rejected when
  config is copied into managed/sandbox contexts — always provision
  `api_key_ref: env:VAR` for real secrets.
- **Server settings** (policies, branding, `policy_modules`) are a separate
  concern: same file by default on single-user deploys, but secrets are
  deliberately env-only. Paired admin-seed environment variables are implemented
  below; interactive account management and other server settings remain outside
  this iteration.
- **Merge semantics**: internal writers deep-merge the `providers` key and
  preserve unrelated content. Our step must do the same — manage only the
  providers it owns, preserve user extras and other providers.

## Implemented Declarative Design

Extend the existing `omnigent:` config section in `bootstrap.conf.yml`
(currently `host`/`port`) with a `providers` map. One entry per provider,
keyed by provider name:

```yaml
# bootstrap.conf.yml (capabilities: omnigent: true)
omnigent:
  host: 127.0.0.1
  port: 6767
  caddy:
    mode: disabled
  providers:
    Azure_AI:
      kind: gateway
      default: true              # one default per family; family blocks are native
      openai:
        base_url: $AZURE_OPENAI_BASE_URL
        api_key_ref: env:AZURE_OPENAI_API_KEY
        wire_api: responses
        models:
          default: gpt-6.1-sol
    Azure_Kimi:
      optional: true
      kind: gateway
      default: pi
      openai:
        base_url: $AZURE_KIMI_BASE_URL
        api_key_ref: env:AZURE_KIMI_API_KEY
        wire_api: chat
        models:
          default: REPLACE_WITH_AZURE_KIMI_DEPLOYMENT_ID
    Azure_Claude:
      optional: true
      kind: gateway
      default: anthropic
      anthropic:
        base_url: $AZURE_CLAUDE_BASE_URL
        api_key_ref: env:AZURE_CLAUDE_API_KEY
        models:
          default: REPLACE_WITH_AZURE_CLAUDE_DEPLOYMENT_ID
    ollama:
      kind: local
      openai:
        base_url: http://192.168.x.y:11434/v1
        api_key: ollama          # placeholder, structurally required, not secret
        wire_api: chat
        models:
          default: llama3.3
```

Provider entries use omnigent's native family-block schema (`openai:`,
`anthropic:`, `gemini:`) rather than a provisioning-specific indirection.
`kind` is restricted to `key|gateway|local`; `subscription`, `databricks`,
`cli-config`, and `bedrock` require interactive setup and are rejected.
`api_key_ref` must be `env:VAR` (keychain refs are interactive-only).

### Authoritative Harness Bindings

Optional `omnigent.inference.harnesses` is rendered to top-level
`inference.harnesses` in `~/.omnigent/config.yaml`, beside `providers`:

```yaml
omnigent:
  inference:
    harnesses:
      pi-native:
        provider: Azure_Kimi
        default_model: REPLACE_WITH_AZURE_KIMI_DEPLOYMENT_ID
        model_allowlist:
          - REPLACE_WITH_AZURE_KIMI_DEPLOYMENT_ID
```

Provider `models` tiers are advisory aliases, not an enforced shortlist.
Bindings select an authoritative provider and optionally a literal default model
and ordered allowlist, overriding legacy provider defaults. The default must
belong to the allowlist when both are set. An absent allowlist is unrestricted;
an empty list permits no models. Native Omnigent 0.27.0
`inference_config.parse_inference_config` validates supported harness identities,
aliases, duplicate normalized identities, fields, models and provider references.
This parser is explicitly called in addition to provider validation, even when
no providers are managed by bootstrap. No credentials or live calls are resolved
by inference parsing.

Binding names are tracked separately in
`~/.omnigent/.bootstrap-providers.inference` (0600, compare-before-write).
Dropping an owned binding removes it; never-owned bindings are preserved.
The existing provider state format remains unchanged. Omit the entire inference
section to remove all previously owned bindings. Bindings may select unmanaged
providers, but every retained binding referencing a skipped optional provider
fails before config, env or ownership-state writes, even if a stale unmanaged
provider of that name exists. Remove the binding or supply the provider's inputs;
bindings are not silently skipped with optional providers.

Local host configuration is not migrated automatically. Add this optional map
to the supported host config only when its referenced providers are ready, and
replace placeholder IDs with actual deployment IDs. Existing native bindings
remain unmanaged until explicitly listed. Offline parser tests do not prove
native picker behavior, Azure authentication or a successful model call.

### Optional Provider Readiness

The user chose to add placeholders first and supply API keys later. The tracked
example keeps these entries commented out with synthetic endpoints; the YAML
above illustrates their eventual shape, not an activation instruction. Keep
`Azure_AI` and its `default: true` GPT path unchanged. Approved scoped defaults
are Azure_Claude `default: anthropic` and Azure_Kimi `default: pi`; Pi must not
fall back to Claude. `models.default` selects a model within that provider, not
a global default. These approved defaults do not activate commented placeholders.

- `AZURE_KIMI_BASE_URL`: the deployment's OpenAI Chat-compatible API base, e.g.
  `https://azure-kimi.example.invalid/openai/v1/`. Use the base supplied for the
  actual Azure deployment, not a full `/chat/completions` operation URL. Kimi
  requires `wire_api: chat` and a Chat-compatible Pi or OpenAI Agents SDK
  harness, **not Codex** (the existing GPT Responses/Codex path is separate).
- `AZURE_CLAUDE_BASE_URL`: the native Claude anthropic API base, e.g.
  `https://azure-claude.example.invalid/anthropic`. The base ends in
  `/anthropic`, not `/messages` or `/openai/v1/`. Use the `anthropic` family
  for the main native Claude picker, distinct from the `claude-sdk` agent;
  do not add OpenAI's `wire_api` field.
- Replace both `REPLACE_WITH_AZURE_*_DEPLOYMENT_ID` values with the actual
  deployment IDs accepted by the respective endpoint, not guessed model names.
  `AZURE_KIMI_API_KEY` and `AZURE_CLAUDE_API_KEY` are names only; no key values
  are included in these templates. Endpoint variables are optional alternatives
  to literal non-secret bases in the supported bootstrap configuration.

`optional: true` is bootstrap-only boolean metadata, stripped before native
parsing. Schema errors and present invalid endpoints/values fail. Missing or
empty referenced endpoint/key values skip the whole optional provider with
provider/variable names only; required providers (including GPT) remain strict.
Previously owned skipped providers are removed and their env references omitted;
unmanaged providers and installed CLIs remain. The renderer emits one readiness
decision consumed by user-run, with no second dotenv parser.

Ready `Azure_Kimi` provisions Pi through Omnigent's installed harness API, only
within the owned selected-nvm npm prefix/package; foreign binaries, destination
ancestors and installer-contract drift refuse. Compatible Pi is retained and
fresh uncached compatibility is checked after any install. Ready `Azure_Claude`
emits `claude-native`. The helper reuses the deploy-user-owned `claude-agent-sdk`
bundled executable under the Omnigent tool environment, validates its supported
Claude version range with an explicit-path probe, then exposes a symlink at the
owned selected-nvm `bin/claude`. Foreign managed-slot occupants or
selected-executable shadowing refuse, rather than being adopted or overwritten.
Unrelated lower-priority CLIs are retained. No vendor curl installer or global Claude install
runs. Missing/incompatible SDK bundles fail clearly and require operator tool
provisioning. Server and worker use the same selected-nvm PATH.

The native generic anthropic provider sets `base_url` and `apiKeyHelper` in
protected invocation settings, not global credential configuration. The
credential-ready configured path needs no first-party login. Explicit-path
version readiness does not prove live Azure authentication headers or deployment
model compatibility; both remain unproven. Codex provisioning stays unconditional
and unchanged.

The main native Claude picker is not the `claude-sdk` agent: reusing the SDK's
bundled executable supplies the native CLI, not SDK-agent session selection.
Create new sessions explicitly selecting `Azure_Claude` and the configured
deployment model; for Pi, explicitly choose from the Kimi shortlist, with no
fallback to Claude. Existing sessions do not establish these new selections.
Step 63 also applies `provision_picker.py` after installation: an audited
Omnigent 0.27.0 correction replaces `sonnet`, `sonnet_5`, and `haiku` native
catalog IDs with their resolved model IDs (including cached rows), preserving
Default, and displaying full Claude model IDs instead of ambiguous short labels.
Unresolved alias rows and the shared web alias fallback
are removed; valid resolved Claude models must not be discarded.
Exact deployment IDs and Default remain available. The helper validates all
vendor fingerprints before writing, accepts its own patched state idempotently,
and refuses unknown versions or source drift. Upgrades therefore require a new
source audit rather than silently restoring the aliases. A browser hard reload
is required for previously cached UI assets. This does not rewrite old session
overrides or relax the model allowlist.
Operator acceptance from the repository root runs `sudo ./init.sh 63-omnigent`
and reruns the same command. Verify `claude-native` readiness, the compatible
owned bundle/link, shared server/worker PATH, unchanged worker identity and
connectivity, and explicit new-session picker/shortlist behavior without
first-party login on the credential-ready path. Actual Pi/Claude model calls and
Azure auth-header/model compatibility remain separate live operator checks.

Secrets: only env-var **names** in the tracked/example config; values come
from the `.env` adjacent to the runner-pinned bootstrap config (parsed, never
shell-sourced; first duplicate assignment wins) or the process environment.
The step collects every `api_key_ref: env:VAR`
name across providers and renders a single gitignored environment file at
`~/.omnigent/env` (`0600`, compare-before-write), referenced from
`omnigent.service` via `EnvironmentFile=-%h/.omnigent/env`. This satisfies
the deferred requirement in `linux-deployment.md` that credential
configuration explicitly account for the service environment. Missing env
values for required providers fail loudly, listing the needed `.env` keys before any provider or
environment-file mutation; no unresolved provider entries are rendered.
For bootstrap-owned providers, `base_url` references are expanded into literal
non-secret endpoints in the generated config, so native terminals need not inherit
endpoint variables. Credential references remain unchanged. Unmanaged providers
are preserved. Endpoint changes require rerunning step 63, not just restarting
the services; do not put credentials or secret query parameters in endpoint URLs.
`OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME` and
`OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD` are optional, must be supplied together,
and are rendered into the same 0600 env file even without providers. They are
preserved across provider updates and unchanged rerenders; the application makes
them inert after an account exists.

Step behavior (implemented in `init.d/63-omnigent/user-run.sh`; root 63 invokes
it as the deploy user through a scrubbed environment because it touches `$HOME`):

1. After root prerequisite orchestration, topology/ownership checks and, in
   integrated mode, firewall-before-route registration plus a fresh gate succeed,
   `user-run.sh` invokes `render_config.py` with the omnigent tool's own
   interpreter (PyYAML + omnigent package guaranteed present post-install).
   Failed prerequisites, registration or preflight render nothing. The flat
   conf.sh awk reader cannot represent the nested map, so the renderer parses
   the resolved bootstrap conf itself with PyYAML.
2. Absent/empty `providers` map = converge-removes previously owned
   providers (tracked in `~/.omnigent/.bootstrap-providers`) and the env
   file unless declarative admin-seed values are present; otherwise no-op.
3. Schema-validates entries and resolves every `env:VAR`/`$VAR` reference from
   the process environment or the `.env` adjacent to the runner-pinned bootstrap
   config (parsed, never sourced; `OMNIGENT_<VAR>` fallback honored). Root 63
   deliberately forwards no inherited secret environment values, so its supported
    entry point uses the adjacent `.env`. Missing required names fail loudly;
    optional entries with missing names skip provider and harness provisioning.
4. Deep-merges owned entries into `~/.omnigent/config.yaml` preserving all
   unrelated content; validates the merged result with omnigent's own
    parsers (`onboarding.provider_config` and `inference_config`) in a scratch config home before
   writing anything. Note: the first managed write reformats the file via
   PyYAML (comments are dropped, extras preserved).
5. Writes `config.yaml` (0600), `~/.omnigent/env` (0600), and the state
   file compare-before-write; reports `RESULT: changed ...` so user-run.sh
   restarts the service only on real changes. The unit template gained
   `EnvironmentFile=-%h/.omnigent/env`.

New keys: `omnigent.providers` added to `example.bootstrap.conf.yml`, this
file's design record, and each host conf opting in. Secret placeholders
added to `.env.example`. No new capability — gated by existing
`omnigent: true`. Offline coverage: `tests/test-provisioning.sh` (mock
scenarios plus direct renderer scenarios with the real tool interpreter
when present).

## Deferred

- Kilo-as-harness integration (own session; harness behavior unverified).
- Server-wide policies/`policy_modules`; admin-seed env rendering is implemented
  above, while interactive account management remains application-owned.
- Ollama model pull/inventory automation (endpoint config only here).

## Decisions (user, 2026-12-22)

1. Extend step 45 in place — same ownership, one restart decision.
2. Env file at `~/.omnigent/env` (0600) — app-owned, matches `OMNIGENT_DATA_DIR`.
3. Reuse the existing Azure resource
   (`https://luke-ai-resource.openai.azure.com/openai/v1/`, deployment
   `gpt-6.1-sol`); `AZURE_OPENAI_API_KEY` supplied via repo-root `.env`.
