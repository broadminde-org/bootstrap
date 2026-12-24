# Omnigent Azure AI Connection

## Scope and Status

Documented December 17, 2026 for a fresh Omnigent installation on a remote
Linux host. Chat history, the local database, and session artifacts are not
required and should not be migrated.

The current Mac runs Omnigent 0.25.0. Its Azure configuration is present, but
the portable environment-variable configuration below has not been applied.
No Linux deployment or new Azure request was performed while writing this guide.

## Current Connection

Omnigent reads the current provider configuration from
`~/.omnigent/config.yaml`:

```yaml
providers:
  Azure_AI:
    default: true
    kind: gateway
    openai:
      api_key_ref: keychain:Azure_AI
      base_url: https://luke-ai-resource.openai.azure.com/openai/v1/
      models:
        default: gpt-6.1-sol
      wire_api: responses
```

- `Azure_AI` is the provider name and is marked as the default.
- The connection uses Azure's OpenAI-compatible Responses API.
- The endpoint ends at `/openai/v1/`, not `/responses`.
- `gpt-6.1-sol` is the configured Azure deployment identifier. A different
  Azure deployment name must replace this value on another resource.
- `keychain:Azure_AI` references a credential stored on the Mac. The YAML
  contains no Azure API key, and copying it does not transfer the credential.

The original credential-entry procedure and Azure resource provisioning steps
were not established by this inspection. Obtain the endpoint, deployment name,
and API key from the Azure resource owner or authorized Azure management access.

## Portable Linux Configuration

Install Omnigent on the Linux host and configure its provider with environment
references instead of the Mac keychain:

```yaml
providers:
  Azure_AI:
    default: true
    kind: gateway
    openai:
      base_url: $AZURE_OPENAI_BASE_URL
      api_key_ref: env:AZURE_OPENAI_API_KEY
      wire_api: responses
      models:
        default: gpt-6.1-sol
```

Put this block in `~/.omnigent/config.yaml`, preserving any installation-specific
settings and other providers. Alternatively, `OMNIGENT_CONFIG_HOME` can select
a directory containing `config.yaml`.

Supply these variables through the launcher, service environment, or secret
manager:

```dotenv
AZURE_OPENAI_BASE_URL=https://<resource-name>.openai.azure.com/openai/v1/
AZURE_OPENAI_API_KEY=<azure-api-key>
```

The existing Azure endpoint can be reused if authorized; the placeholder above
also supports a different resource. Do not put the actual key in this document
or tracked configuration.

If using a local `.env`, keep it gitignored and maintain a tracked `.env.example`
with placeholder values for both keys. The launcher must load the variables:
automatic `.env` loading by Omnigent has not been verified.

Both the CLI and background host/server processes must inherit the variables.
Restart existing processes after changing their environment.

## Fresh Installation Checklist

1. Install the Linux-compatible Omnigent runtime and confirm its version.
2. Obtain the authorized Azure endpoint, API key, and deployment name.
3. Write the portable provider block and inject the two environment variables.
4. Preserve the Linux installation's own host identity; do not copy the Mac's
   `host.host_id`, PID files, locks, or generated native-session configurations.
5. Start Omnigent through the intended Linux launcher or service so background
   processes receive the same environment.
6. Exercise a new conversation using `Azure_AI` and confirm a successful
   response from the intended deployment. This end-to-end check remains pending.

Do not copy `chat.db`, its WAL files, conversation artifacts, or historical
session state. Linux service supervision and secure remote access are separate
deployment work, not provided by this Azure configuration.

## Validation Evidence and Limits

The prior `~/.omnigent/omni-deploy-notes.md` records that the YAML structure and
environment-variable resolution were validated against the installed Omnigent
parser on December 10, 2026. That validation was not rerun for this document.

Those notes also record five successful direct Azure Responses API requests
using `gpt-6.1-sol`, including prompt-cache hits measured through
`usage.input_tokens_details.cached_tokens`. This is historical direct-Azure
evidence, not verification of the Linux deployment or caching through Omnigent.

All five requests returned HTTP 200, identified the model as `gpt-6.1-sol`,
and completed successfully. The tests used synthetic content and did not change
the provider configuration.

| Test | Input Tokens | Cached Tokens | Cache-Write Tokens |
| --- | ---: | ---: | ---: |
| Default: cold request | 3,490 | 0 | 3,487 |
| Default: identical repeat | 3,490 | 3,487 | 0 |
| Default: changed suffix | 3,492 | 0 | 3,489 |
| Explicit breakpoint: cold request | 3,495 | 0 | 3,486 |
| Explicit breakpoint: changed suffix | 3,497 | 3,486 | 0 |

Cache hits were established from Azure's usage fields, not inferred latency.
Identical requests cached automatically. Changing the trailing question missed
the default cache in this test, but an explicit breakpoint after the stable
prefix preserved a cache hit across different trailing questions.

Automatic Azure prompt caching requires no additional provider setting.
Explicit cache breakpoints belong in API request payloads, not this provider
YAML. They are not required to establish the connection.

The explicit test used these request-wide settings:

```json
{
  "prompt_cache_options": {
    "mode": "explicit",
    "ttl": "30m"
  }
}
```

The reusable `input_text` block included:

```json
{
  "prompt_cache_breakpoint": {
    "mode": "explicit"
  }
}
```

The requests also used `store: false`; response storage is separate from prompt
caching. These results do not establish guaranteed cache hits for all workloads
or validate long-term retention. No new cache test was run when adding these
historical results to this document.

Omnigent and Kilo have separate provider configurations. This document configures
Omnigent only.

Reference: https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/prompt-caching
