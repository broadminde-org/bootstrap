# Omnigent Declarative Provider Provisioning

Disposition: active native-runner provider contract. Retained parser/picker evidence
is historical Omnigent **0.27.0** evidence, not qualification of newer releases.
Omitted `versions.omnigent` resolves the newest stable official release; explicit
exact pins are honored. One resolved release selects coordinator and runner; see
[release admission](linux-deployment.md#release-and-ownership).
The official coordinator container is provider-free/auth-only. All model providers,
inference bindings and native Claude/Codex/Pi provisioning belong to
`omnigent-runner`, not the coordinator or deploy user. Offline parsing/version
checks do not qualify live provider calls, UI selection or sandbox enforcement.
See [deployment and retirement blockers](linux-deployment.md).

## Configuration

The supported host config contains `omnigent.providers` and optional
`omnigent.inference.harnesses`. Root projects only these sections and whitelisted
resolved values into the runner's transient private `0600`
`/var/lib/omnigent-runner/config/.bootstrap-input.json`. The renderer consumes
`--service-input` with its installed tool interpreter; it never reads the host
config or full adjacent `.env` as the service identity. The existing root parser
is reused, never shell-sourced or replaced by another dotenv parser. Real secrets
belong only in the supported protected inputs, not examples, logs or argv.

```yaml
# Fragment of the operator-owned bootstrap.conf.yml; docker and omnigent enabled.
versions:
  omnigent: "0.27.0"
omnigent:
  # Omit image to resolve the verified official digest for the selected release.
  caddy:
    mode: disabled
  providers:
    Azure_AI:
      kind: gateway
      default: true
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
  inference:
    harnesses:
      pi-native:
        provider: Azure_Kimi
        default_model: REPLACE_WITH_AZURE_KIMI_DEPLOYMENT_ID
        model_allowlist:
          - REPLACE_WITH_AZURE_KIMI_DEPLOYMENT_ID
```

This illustrates schema, not a complete activation config. The tracked example
keeps optional provider placeholders commented out. Add a binding only after its
provider is ready: any retained binding to a skipped optional provider fails before
managed writes, rather than silently disappearing or binding to stale state.

`kind` is restricted to `key|gateway|local`; family blocks use the native
`openai|anthropic|gemini` schema. Real credentials use `api_key_ref: env:VAR`, not
literal keys or interactive keychain references. Endpoint `$VAR`/`${VAR}` and
credential references retain existing `OMNIGENT_<VAR>` fallback semantics.
No shell `${VAR:-default}` syntax is introduced. Bootstrap expands managed
non-secret endpoint references into generated config; credentials stay references.
Do not put secret query parameters in endpoint URLs.

At most one provider claims each family default. `Azure_AI` remains
`default: true`; approved optional defaults are Azure_Claude `anthropic` and
Azure_Kimi `pi`. Pi must not fall back to Claude. Kimi uses an OpenAI Chat-compatible
base (synthetic `https://azure-kimi.example.invalid/openai/v1/`), `wire_api: chat`
and Pi or another Chat-compatible harness, not Codex. Native Claude uses the
`anthropic` family and a base ending `/anthropic` (synthetic
`https://azure-claude.example.invalid/anthropic`), not `/messages` or `/openai/v1`;
do not add `wire_api`. Deployment model IDs come from the actual provider, not
guessed aliases. Local OpenAI-compatible endpoints use `kind: local`,
`wire_api: chat` and a structurally required non-secret placeholder credential
such as `api_key: ollama`; no model pull/inventory automation is provided.

## Merge And Readiness

The renderer manages exactly the listed providers, preserving unrelated runner
config and never-owned providers. Dropping or skipping an owned provider removes
its owned entry/env references on the next enabled run, not its installed CLI.
Absent provider maps converge-removes previously owned entries. Provider and
inference ownership files remain private and compare-before-write.

`optional: true` is bootstrap-only boolean metadata stripped before native parsing.
Missing/empty referenced inputs skip the whole optional provider and harness;
present invalid config fails. Required GPT remains strict. Diagnostics contain
provider/variable names only, never values. One renderer readiness decision drives
harness provisioning; consumers do not reparse dotenv independently.

Provider `models` tiers are advisory aliases. Native
`inference.harnesses.<harness>` bindings select authoritative provider,
`default_model` and ordered `model_allowlist`; default must belong to a supplied
allowlist. An absent allowlist is unrestricted, an empty one permits no models.
The installed 0.27.0 provider and inference parsers validate the merged output
before publication, including aliases, duplicate normalized identities and retained
references. Dropped owned bindings are removed; never-owned bindings survive.
The first PyYAML write reformats comments but preserves unrelated values.
Parser success is not live authentication or picker behavior.

## Private Native Harnesses

`versions.omnigent` pins the runner package to the coordinator release. Existing
validated immutable root uv/CPython/Node selections are prerequisites; step 63
never invokes steps 15/25 or deploy-user 20/35. Only the locked native runner owns
`/var/lib/omnigent-runner/tools/python-FULL`, `cli/node-vFULL` and private uv/npm
caches. Copy link mode, explicit managed CPython, no Python downloads and no force
remain required. PATH selects private CLI/tool bins, immutable Node/uv, then system
bins; `npm_config_prefix` is private. No coordinator native tools are provisioned.
An unchanged exact-release private uv environment is reused only after owned
receipt, copy-mode, link, runtime and installed-package validation, without
upgrading transitive dependencies. Fresh or validated changed selections may
install. A matching service-owned bootstrap attempt marker admits validated
receipt-less interrupted trees to retained quarantine and ordinary retry without
executing partial code. Unmarked/unsafe partials and invalid completed environments
refuse. This bounded admission is not full mount/race authenticity or live recovery;
see [Linux deployment](linux-deployment.md#native-runner).
The service-phase caller normalizes renderer change records and allows only fixed
result/harness output, rather than reporting arbitrary filenames or helper stdout.

Codex uses Omnigent's `harness_cli_installed('openai')` and
`try_install_harness_cli('openai')` APIs, retaining compatible private-prefix installs
and freshly rechecking compatibility. Foreign executables/prefixes refuse rather
than being replaced. Required GPT and unconditional Codex behavior are unchanged;
compatibility is distinct from connectivity and a real model call.

Ready Kimi provisions owned private-prefix Pi. Ready Claude emits `claude-native`
and validates the owned tool-bundled Claude SDK executable with an explicit-path
version probe, exposing a symlink at private CLI `bin/claude`. Missing/incompatible
bundles, foreign managed-slot occupants or selected-executable shadowing refuse;
unrelated lower-priority CLIs stay. No vendor/global installer runs.
Private `0600` `.claude-exposure.json` records exact validated SDK target/pending
replacement, permitting only recorded old/new exposure during interrupted or
Python-only switches. Arbitrary same-home links are not adopted; old trees remain.

Native anthropic invocation settings carry `base_url` and `apiKeyHelper`, not
global credential configuration. The credential-ready path needs no first-party
login; live Azure headers/model compatibility are unproven. Native children receive
only scoped provider environment, never admin seeds, enrollment passwords or
global Codex config. The main native Claude picker is distinct from `claude-sdk`.
New sessions explicitly select Azure_Claude/deployment model or Pi's Kimi shortlist.

The audited 0.27.0 runner picker correction resolves native Claude aliases
(`sonnet`, `sonnet_5`, `haiku`) to full model IDs, retains Default/exact IDs and
removes unresolved aliases. Fingerprint checks refuse unknown vendor drift.
This native package correction does not imply that the immutable official
coordinator image's web assets are patched. Container UI labels/selection require
separate operator qualification; do not claim browser behavior from runner tests.

The private runner also applies `provision_native_web.py` for exactly 0.27.0:
only the authentic `runner/tool_dispatch.py` or its exact managed revision is
admitted. The native relay adds spec-registered `web_search`, `web_read`, and
`web_fetch`; no dispatch, provider, policy or sandbox implementation changes.
`web_fetch` uses the existing `__web_researcher` spawn path: its static spec
inherits the parent's harness/auth/model/sandbox, while `_inherited_parent_model`
uses the parent session snapshot and native launchers resolve runner inference
bindings. No static credentials/model are invented for the native UI templates.
Unavailable/mismatched model inheritance retains upstream failure/default behavior.
Offline schema and mocked dispatch checks are not live child/provider acceptance.
The helper runs on reused exact-release environments too; its source participates
in the activation fingerprint and a changed patch reports runner changes. Existing
native CLI/relay sessions must be restarted or replaced with new sessions after
operator apply. This is native-only, not an immutable coordinator image patch.

## Authentication And Activation

Coordinator receives only approved server/auth inputs, with explicit accounts
authentication, canonical URL and persistent cookie/state storage. Paired existing
admin-seed username/password inputs seed its fresh database and become inert after
accounts exist; no automatic password reset occurs. Providers and inference are
never copied there. The server-wide sandbox baseline remains owned by
`server-config.yaml` and explicitly loaded via mounted `OMNIGENT_CONFIG`, not
runner-local policy. See [sandbox limits](linux-deployment.md#mandatory-server-sandbox-baseline).

Runner application `config/env` is private; the system unit uses root-owned
`/var/lib/bootstrap-omnigent/runner.environment` projected directly from trusted
root inputs, not service-writable files. Runner provider snapshots reject direct
or aliased admin references. Only the enrollment helper gets a separate transient
protected human username/password handoff after coordinator readiness.
`/auth/login` requests a refresh grant; no invite or account registration occurs.
Human JWT/refresh grant and admin authority intentionally persist in private
`data/auth_tokens.json`, while Linux identity remains `omnigent-runner`.
Matching grants/host ID are reused; cross-owner or inaccessible retained identity
refuses. Transient snapshots/handoffs use inode-bound cleanup; leftovers require
operator review, not overwrite/adoption.

Root activation receipts and unit reload markers retain interrupted update intent.
Explicit step 63 consumes runtime/package/provider/unit/helper/environment changes;
runtime-only selectors leave services untouched. Unchanged health-qualified reruns
preserve grant/host ID without invites or unnecessary restarts. Receipts are not
live acceptance evidence or cleanup targets. Host configs and `.env` remain
operator-owned; fresh-state retirement is never automated.

Manual operator entry point, repository root after reviewed prerequisites and
retirement blockers: `sudo ./init.sh 63-omnigent`, followed by an unchanged rerun.
Ordinary-user offline entry point: `bash init.d/63-omnigent/tests/test-provisioning.sh`.
Live human UI selection, native Claude/Codex/Pi calls, sandbox/failure paths,
idempotent live rerun and reboot remain unproven. Agents execute no privileged,
Docker or live harness qualification. Kilo-as-harness and local model inventory
automation remain deferred.
