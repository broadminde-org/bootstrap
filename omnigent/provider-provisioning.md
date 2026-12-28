# Omnigent Declarative Provider Provisioning

Disposition: active design contract. Historical provider research used installed
0.26.0, then the installed 0.27.0 inference parser (re-verify after any `omnigent`
upgrade). Shared-runtime source and offline integration checks are complete; exact
evidence is recorded in
[`Omnigent Shared Runtime Migration`](../.kilo/plans/1798355704094-omnigent-shared-runtime-migration.md).
No live service, native model call or current-host state is qualified here.

Goal: render provider configuration for the running Omnigent server from the
bootstrap init.d system, starting with the Azure `gpt-6.1-sol` provider and
extending to Ollama and other local/network OpenAI-compatible endpoints.
Kilo-as-harness is deferred (needs its own session).

## Server Sandbox Baseline (0.27.0)

The production renderer now also reconciles a mandatory server-wide
`policies.admin__bootstrap_sandbox` function entry independently of provider
selection. The system unit explicitly supplies the rendered `--config` file:
provider config-home discovery alone does not load server default policies.
Provider/inference ownership and private environment projection are unchanged;
runner snapshots do not acquire a local policy. No new bootstrap deployment keys
are introduced. See [the exact baseline, merge limits and operator checks](linux-deployment.md#mandatory-server-sandbox-baseline).
Installed parser/transform tests are not live native enforcement qualification.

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
  preserve unrelated content. Step 63 manages only the providers it owns and
  preserves user extras and other providers.

## Implemented Declarative Design

The existing `omnigent:` section supports a `providers` map alongside endpoint,
Caddy and optional inference settings. Each provider entry is keyed by name:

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
`inference.harnesses` in each service's `$OMNIGENT_CONFIG_HOME/config.yaml`, beside
`providers`:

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
`$OMNIGENT_CONFIG_HOME/.bootstrap-providers.inference` (0600, compare-before-write).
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
within the identity's owned `HOME/cli/node-vFULL` npm prefix/package; foreign binaries, destination
ancestors and installer-contract drift refuse. Compatible Pi is retained and
fresh uncached compatibility is checked after any install. Ready `Azure_Claude`
emits `claude-native`. The helper reuses the service-owned `claude-agent-sdk`
bundled executable under the Omnigent tool environment, validates its supported
Claude version range with an explicit-path probe, then exposes a symlink at the
owned private CLI `bin/claude`. Foreign managed-slot occupants or
selected-executable shadowing refuse, rather than being adopted or overwritten.
Unrelated lower-priority CLIs are retained. No vendor curl installer or global Claude install
runs. Missing/incompatible SDK bundles fail clearly and require operator tool
provisioning. Server and runner have separate private CLI/tool PATHs and tool state;
only the immutable root-owned runtime selection is shared.

The private CLI prefix's service-owned `0600` `.claude-exposure.json` records exact
target/pending SDK exposure for interrupted or Python-only switches at unchanged
Node prefix. Only a recorded validated old service-owned versioned SDK and the
newly probed tool SDK permit atomic relinking; arbitrary same-home links and unsafe
or mismatched receipts refuse. Old tools remain retained. An exact current SDK
exposure can acquire its receipt; it does not authorize other legacy adoption.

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
owned bundle/link, separate server/runner private PATHs, unchanged worker identity and
connectivity, and explicit new-session picker/shortlist behavior without
first-party login on the credential-ready path. Actual Pi/Claude model calls and
Azure auth-header/model compatibility remain separate live operator checks.

### Private Inputs And Runtime Ownership

Root steps `15-python-runtime` and `25-node-runtime` each require `omnigent`,
install immutable root-owned runtimes under `/opt/bootstrap/runtimes`, and publish
validated `0644` `python.json`/`node.json` records atomically. Step 63 requires the
existing selection (CPython 3.12+); it never installs runtimes or invokes user steps
20/35 or any other numbered step. Deploy-user uv/Python, Ruff, nvm, npm tools,
profiles, project environments and lockfiles remain unchanged.

Real `EE_UV_VERSION`/`EE_PYTHON_VERSION`/`EE_NODE_VERSION` environment overrides
precede the runner-selected conf, then `latest`. Python exact/partial requests
reuse matching managed CPython without incidental patch upgrades; `latest` uses
the selected uv's stable catalog with no guessed fallback. Shared Node supports
exact/partial requests; `latest` is the newest stable release actually marked LTS
in the official index. Runtime-only runs never control services. Explicit step 63
switches the private application environment and restarts only affected services;
old runtimes/private trees are retained for reviewed application/schema rollback.

Each locked system identity owns `HOME/tools/python-FULL` and its private `bin`,
`HOME/cli/node-vFULL`, and separate uv/npm caches. Tools use explicit immutable uv
and CPython, copy link mode, no interpreter downloads and no force. Unit PATH is
private CLI bin, private tool bin, immutable Node bin, immutable uv bin, then
system bins. `npm_config_prefix` is the private CLI prefix; native helpers receive
separate `--node-bin` and `--cli-prefix`. Installed helpers under root-owned
`/usr/local/lib/bootstrap/omnigent` need no repository/human-home access.

Secrets: only env-var **names** belong in tracked/example config. Root's trusted
system Python/PyYAML reads the runner-pinned host config and its adjacent `.env`
(parsed, never shell-sourced; first duplicate assignment wins), using the existing
reference/resolution rules. Only `omnigent.providers`, `omnigent.inference` and
whitelisted resolved values are projected into private service-owned `0600`
transient `config/.bootstrap-input.json` snapshots. The server snapshot alone may include
the paired existing admin seeds; the runner snapshot contains provider values
only and rejects direct/aliased admin references. Neither service receives the
host config path, full `.env` or ambient unrelated secrets. The runner never reads
the adjacent `.env` or server files. A separate root-projected `0600` transient
handoff exposes only the configured existing human username/password to the
enrollment helper, never provider renderers or native-child environments. The
human JWT/refresh grant and admin authority intentionally persist in runner
`data/auth_tokens.json`, expressly approved by the user; the password does not.

Snapshots and enrollment credential handoffs use inode-bound exit cleanup. Unexpected existing
handoffs after an interruption require operator review, not automatic overwrite.
Root environment files and application config/token state persist independently.

Each service renderer consumes its own `--service-input` snapshot and writes its
own `$OMNIGENT_CONFIG_HOME/env` (`0600`, compare-before-write), referenced by the
application's protected env loading. System-unit `EnvironmentFile=` instead uses
root-owned `0600` `/var/lib/bootstrap-omnigent/server.environment` and
`runner.environment`, generated directly from trusted root projection with the
same role boundaries, never from service-writable snapshots or `config/env`.
Integrated root `+ExecStartPre` uses isolated system Python (`-I`); no service-owned
env file may supply environment to that privileged gate. Missing required inputs fail
before managed provider/env writes; optional missing/empty inputs skip their
provider/harness. Diagnostics list names only, never values. No provider or native
worker phase installs system Python/PyYAML. If `python3-yaml` is absent, root input
preflight currently fails with actionable operator guidance before account or
application mutation.

Root `05-packages` owns `python3-yaml`; current step-63 guidance names the manual
`sudo ./init.sh 05-packages` prerequisite. The explicit apt command below is an
independent operator alternative. Root per-service activation receipts under
`/var/lib/bootstrap-omnigent` retain health-qualified restart intent across
interrupted updates, and unit reload markers retain daemon-reload intent. They are
not proof of operator acceptance or cleanup targets.

For bootstrap-owned providers, `base_url` references are expanded into literal
non-secret endpoints in the generated config, so native terminals need not inherit
endpoint variables. Credential references remain unchanged. Unmanaged providers
are preserved. Endpoint changes require rerunning step 63, not just restarting
the services; do not put credentials or secret query parameters in endpoint URLs.
`OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME` and
`OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD` are optional, must be supplied together,
and are rendered only into the server's 0600 env file even without providers. They are
preserved across provider updates and unchanged rerenders; the application makes
them inert after an account exists.

Step behavior (`init.d/63-omnigent/user-run.sh` is installed as a root-owned helper;
root 63 invokes it separately as each service identity through a scrubbed boundary):

1. Root validates existing runtime records and nested configuration/input with
   trusted system Python/PyYAML before account/application mutation. It installs
   immutable helper code and projects role-appropriate private JSON snapshots.
   Topology/ownership checks and, in integrated mode, firewall-before-route
   registration plus a fresh gate must succeed before tool/provider/unit mutation.
   The service phase invokes `render_config.py` with its own installed Omnigent
   tool interpreter against private JSON, not the host conf or adjacent `.env`.
2. Absent/empty `providers` map = converge-removes previously owned
   providers (tracked in `$OMNIGENT_CONFIG_HOME/.bootstrap-providers`) and the env
   file unless server-only declarative admin-seed values are present; otherwise no-op.
3. Schema-validates projected entries/values and role boundaries. The projection
   reuses the existing `env:VAR`/`$VAR` rules and `OMNIGENT_<VAR>` fallback;
   consumers do not introduce another dotenv parser or resolve ambient credentials.
   Missing required names fail loudly; optional entries with missing names skip
   provider and harness provisioning. Runner input cannot carry admin seeds.
4. Deep-merges owned entries into `$OMNIGENT_CONFIG_HOME/config.yaml` preserving all
   unrelated content; validates the merged result with omnigent's own
    parsers (`onboarding.provider_config` and `inference_config`) in a scratch config home before
   writing anything. Note: the first managed write reformats the file via
   PyYAML (comments are dropped, extras preserved).
5. Writes `config.yaml`, `env`, and ownership-state files (0600) compare-before-write
   and reports changes. Root alone manages system units and restarts only the
   service whose selected runtime/tool/provider/unit/helper or root-projected
   environment changed. Missing/mismatched activation receipts may require recovery
   restart even without current-run installation changes. An unchanged
   health-qualified rerun preserves runner tokens/host ID, creates no invite and
   restarts neither service.
    Human-account login consumes only a protected root-projected credential handoff,
    never a human-home `.env`; connection uses the approved human refresh grant.

No new runtime capability or version key is introduced: existing `omnigent` and
`versions.uv/python/node` select this work. Host confs and `.env` are operator-owned
and are not automatically migrated. Manual operator commands from repository root,
after reviewing fresh/partial state, ownership/listeners/units and backups:

```bash
sudo apt-get install -y python3-yaml
sudo ./init.sh 15-python-runtime
sudo ./init.sh 25-node-runtime
sudo ./init.sh 63-omnigent
sudo ./init.sh 63-omnigent
```

Expected: validated selections precede application provisioning; the unchanged
rerun retains both services and the same connected human-owned local host
without restarts/invites. A full root run orders 15 before 25 before 63; resume
`--from 25` omits 15, and single 63 installs neither prerequisite. No automatic
cleanup, account reset, database move or route deregistration is allowed. See
`linux-deployment.md` for rollback and non-privileged verification. Offline suites
and syntax/lint checks are offline evidence, not live/native acceptance;
actual model calls, ownership/connectivity and reboot remain operator work.

## Deferred

- Kilo-as-harness integration (own session; harness behavior unverified).
- Server-wide policies/`policy_modules`; admin-seed env rendering is implemented
  above, while interactive account management remains application-owned.
- Ollama model pull/inventory automation (endpoint config only here).

## Historical Decisions (user, 2026-12-22)

The original step-45/deploy-user path decisions below describe the old layout,
not current execution instructions. Step 63's separate system identities, private
config/env paths and root-projected inputs supersede those ownership assumptions;
the required GPT/provider semantics remain unchanged.

1. Extend step 45 in place — same ownership, one restart decision.
2. Env file at `~/.omnigent/env` (0600) — app-owned, matches `OMNIGENT_DATA_DIR`.
3. Reuse the existing Azure resource
   (`https://luke-ai-resource.openai.azure.com/openai/v1/`, deployment
   `gpt-6.1-sol`); `AZURE_OPENAI_API_KEY` supplied via repo-root `.env`.
