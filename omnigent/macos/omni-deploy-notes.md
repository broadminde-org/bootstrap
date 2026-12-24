# Portable Omnigent Azure Setup

## Status

Deferred setup instructions. The existing configuration has not been changed.

The YAML structure and environment-variable resolution below were validated
against the installed Omnigent parser on December 10, 2026.

## Provider Configuration

Omnigent stores its provider configuration in `~/.omnigent/config.yaml`.

The current Azure provider uses `keychain:Azure_AI`, which refers to a secret
stored on this machine. Copying the YAML alone does not copy that secret.

For a redeployable setup, use environment variables for the endpoint and key:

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

Merge this block into the configuration, preserving other providers and
installation-specific settings.

Supply these variables through the deployment environment or secret manager:

```dotenv
AZURE_OPENAI_BASE_URL=https://<resource-name>.openai.azure.com/openai/v1/
AZURE_OPENAI_API_KEY=<azure-api-key>
```

The base URL ends at `/openai/v1/`, not `/responses`.
The `wire_api: responses` setting selects the Responses API.

## Redeployment

1. Keep the non-secret YAML in the deployment repository and install it as
   `~/.omnigent/config.yaml`.
2. Alternatively, set `OMNIGENT_CONFIG_HOME` to a directory containing
   `config.yaml`.
3. Inject `AZURE_OPENAI_BASE_URL` and `AZURE_OPENAI_API_KEY` into the Omnigent
   process environment, including its background host/server process.
4. Start or restart Omnigent so it inherits the deployment environment.

If using a local `.env`, keep it gitignored and track a `.env.example` containing
placeholder values. Have the launcher load it; automatic `.env` loading was
not verified.

Never commit actual API keys or print them during validation.

Do not copy this machine's `host.host_id` into new installations.
Preserve each installation's own host identity.

## Models

- `models.default` selects the default model; it is not an inventory of every
  available GPT model.
- Azure requests must use the Azure deployment name as the model identifier.
  The tested deployment is named `gpt-6.1-sol`.
- If a new deployment uses a different name, update `models.default`.
- Seeing a model in a picker does not provision an Azure deployment.
- Omnigent and Kilo have separate provider configurations. These instructions
  configure Omnigent only.

## Server-Side Caching

Azure server-side caching was verified directly against the configured Azure
Responses endpoint on December 10, 2026.

All five requests returned HTTP 200, identified the model as `gpt-6.1-sol`,
and completed successfully.

| Test | Input Tokens | Cached Tokens | Cache-Write Tokens |
| --- | ---: | ---: | ---: |
| Default: cold request | 3,490 | 0 | 3,487 |
| Default: identical repeat | 3,490 | 3,487 | 0 |
| Default: changed suffix | 3,492 | 0 | 3,489 |
| Explicit breakpoint: cold request | 3,495 | 0 | 3,486 |
| Explicit breakpoint: changed suffix | 3,497 | 3,486 | 0 |

The evidence was Azure's `usage.input_tokens_details.cached_tokens`,
not inferred latency. Tests used synthetic content.

Automatic caching requires no additional setting in the provider block above.

In this test, identical requests cached automatically. Changing the trailing
question missed the default cache, but an explicit breakpoint after the stable
prefix preserved a cache hit across different trailing questions.

Explicit breakpoints belong in API requests, not in this provider YAML.
The explicit test used:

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

The tests also used `store: false`; response storage is separate from prompt
caching.

These results verify Azure directly, not cache behavior through Omnigent or
Kilo. They do not establish guaranteed cache hits or validate long-term
retention.

Reference:
https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/prompt-caching