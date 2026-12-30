# Bootstrap — Codemap

## System Overview

Bootstrap is a two-tier provisioning system for fresh Debian/Ubuntu cloud VPSes.
The root tier (`init.sh`) provisions the host: apt, baseline packages, the deploy
user and groups, Docker, SSH and firewall hardening, optional virtualization and
IPS tooling, mDNS, central Caddy and app firewall policy tooling. The retired dedicated Woodpecker account step is disabled;
the CI repo provisions its local agent under the deploy user. The user
tier (`user/init.sh`) runs as the deploy user and installs per-user tooling,
Kilo configuration, agent skills, shared-repository access, Woodpecker CLI, and
optional central Caddy context (not the stack).

Both runners discover flat `NN-name.sh` files and directory steps containing
`run.sh`, sort them numerically, support `--from` and single-step selectors
(numerically normalized — `5` matches `05-…`; an unmatched selector or
unrecognized argument is a hard error), and skip disabled steps. A step-local
`.requires` file gates optional capabilities.
Steps without `.requires` always run. The root and user runners resolve the same
configuration, preferring `<hostname>.conf.yml` over `bootstrap.conf.yml`, and
export the selected path as `BOOTSTRAP_CONFIG_FILE`.

## Tier Model

```mermaid
flowchart TD
    A["Fresh VPS (root only)"] --> B["Root tier: init.sh"]
    B --> C["Provisioned deploy user + host services"]
    C --> D["Log in as deploy user"]
    D --> E["User tier: user/init.sh"]
    E --> F["Per-user tooling + Kilo context + optional Caddy context"]
    F --> G["App repositories and Woodpecker jobs"]
    style B fill:#e8f5e9
    style E fill:#e3f2fd
    style G fill:#fff3e0
```

### Tier Privilege Model

| Aspect | Root tier | User tier |
|---|---|---|
| Runner | `bootstrap/init.sh` | `user/init.sh` |
| Runs as | root, normally via `sudo` | deploy user, never root |
| Install target | `/etc`, `/usr`, system services, root-owned `/opt/bootstrap/runtimes`, service accounts, shared root:admins `/opt/infra/` | `$HOME/.local/`, `$HOME/.config/`, `$HOME/.kilo/` |
| Shared config | `init.d/lib/conf.sh` | sources `../init.d/lib/conf.sh` through user `lib/common.sh` |
| Tool/dependency ownership | apt, system accounts, Docker, sshd, ufw, fail2ban, CrowdSec; immutable uv/CPython/Node for Omnigent; shared Node and Playwright CLI/MCP/browsers | nvm/Node, uv/Python, Go, npm, Kilo, deploy-user config (unchanged) |

This table describes provisioning ownership, not authority granted to an LLM.
Chat LLM sessions do not execute privilege escalation. Root-tier commands are
manual operator actions; agents provide exact commands and verification steps
when elevated work is required.

## Pipeline Flow

```mermaid
flowchart LR
    subgraph Root["Root tier"]
        RH["01 hostname"] --> R1["02 apt"] --> R2["05 packages"]
        R2 --> R4["10 deploy user"] --> RP["15 Python runtime (omnigent)"] --> R5["20 groups"] --> RN["25 Node runtime (playwright OR omnigent)"] --> R6["30 sudo"]
        R6 --> R38["38 shared Playwright (playwright)"] --> R7["40 profile"] --> R9["50 Docker"]
        R9 --> R10["51 SSH hardening"] --> R11["52 ufw"] --> R12["53 fail2ban"]
        R12 --> R13["54 CrowdSec"] --> R14["55 lazydocker"] --> R15["56 SSH client"]
        R15 --> R16["57 KVM"] --> R17["58 mDNS"] --> R18["59 gh cli"] --> RC["60 Caddy"] --> RF["62 firewall-rule"] --> RO["63 Omnigent coordinator container + native runner"] --> R19["65 bmcluster (opt-in)"]
    end
    subgraph User["User tier"]
        U1["10 llmdocs"] --> U2["12 bashrc"] --> U3["15 direnv"] --> U4["20 Python"]
        U4 --> U22["22 Python dev: Ruff (dev)"] --> U5["25 Go"] --> U6["30 scripts"] --> U7["35 Node"] --> U8["36 Kilo"]
        U8 --> U9["37 Kilo settings"] --> U10["38 Woodpecker CLI"] --> U12["40 npx skills"]
        U12 --> U13["60 Caddy context"] --> U14["97 gh auth instructions"] --> U15["98 npm shared"] --> U16["99 Go shared"]
    end
    Root -->|"log in as deploy user"| User
    User --> Apps["App repos / Woodpecker jobs"]
```

## Capability Configuration

Capabilities are parsed by `init.d/lib/conf.sh`. A capability is enabled only
when listed and set to `true` — unlisted capabilities are disabled. Both runners
fail preflight if the config file or `capabilities:` block is missing. Omitted
user-tool and Caddy version pins default to `latest`; bmcluster instead requires
an exact signed-release tag whenever `cluster` is enabled. Omitted Omnigent selects
the newest stable official release; omitted Playwright CLI/MCP versions independently
select their newest stable official npm releases. Explicit exact pins are honored;
there is no hardcoded CLI/MCP pair restriction. Root shared Node omission retains
newest stable official LTS selection. Version resolution and subprocess failures
require contextual safe sanitized diagnostics; stable defaults never waive verified
release/architecture identity, immutable ownership or compatibility checks.
Exact unchanged Node/Playwright selections may reuse authentic validated local
state without index/npm access; floating selections still resolve officially.
Step 25 cleans only admitted attempt receipts/staging trees under its install lock;
unsafe or unmarked attempts refuse. Step 38 reconciles OS dependencies on apply and
quarantines matching provenance-marked interrupted releases before rebuilding.
Step 63 reuses a validated matching private runner environment without incidental
transitive upgrades. Its matching service-owned attempt marker admits validated
receipt-less interrupted trees to retained quarantine and ordinary retry without
executing partial code; unmarked/unsafe partials and invalid completed environments
refuse. This does not establish full mount/race authenticity or live recovery.
Its service-phase reporting filters helper output and normalizes renderer change
records. Retained rollback trees and fail-closed foreign-state checks remain.

| Capability | Gated steps |
|---|---|
| `docker` | `init.d/15-python-runtime`, Omnigent use of `init.d/25-node-runtime`, `init.d/50-docker`, `init.d/55-lazydocker`, `init.d/60-caddy`, `init.d/63-omnigent`, `user/init.d/60-caddy-context` |
| `caddy` | `init.d/60-caddy`, `user/init.d/60-caddy-context` (also requires `docker`) |
| `kvm` | `init.d/57-kvm` |
| `dev` | `user/init.d/22-python-dev`, `user/init.d/25-go`, `user/init.d/97-gh-auth-instructions`, `user/init.d/98-npm-shared`, `user/init.d/99-go-shared` |
| `playwright` | root `init.d/25-node-runtime` (OR `omnigent`), `init.d/38-playwright`; no `dev`/Docker/Omnigent prerequisite |
| `public` | `init.d/54-crowdsec`; also enables CrowdSec integration in `60-caddy` when present |
| `cluster` | `init.d/65-bmcluster` (no Docker/dev prerequisite; preparation only) |
| `omnigent` | root `init.d/15-python-runtime`, `init.d/25-node-runtime`, `init.d/63-omnigent` (all require `docker`; immutable runner runtimes, official coordinator container, native runner) |
| `woodpecker` | RETIRED — `init.d/45-woodpecker-local.disabled` (local agent runs as deploy user via ci repo) |

Steps that act on the deploy account (`20-groups`, `30-passwordless-sudo`,
`40-profile`, `51-ssh-hardening`, `55-lazydocker`, `56-ssh-client`, `57-kvm`,
`60-caddy`, `63-omnigent`, `65-bmcluster`) resolve that account through `init.d/lib/user.sh`'s `require_deploy_user`:
`BOOTSTRAP_USER` first, then `SUDO_USER`; empty, `root`, an invalid account
name, or a nonexistent user is a hard error.

The example configuration also contains `versions:` pins for `uv`, `python`,
`kilo`, `go`, `node`, `caddy`, exact signed-release `bmcluster`, and exact-release
`omnigent`, historical reproducibility pins `playwright: "1.66.1"` and `playwright_mcp: "0.0.88"`;
`skills.agents` for explicit `npx skills` targets;
and `caddy.base_domain` plus `caddy.wildcards` for wildcard zone rendering.
Optional `caddy.host_wildcard: true` includes `<host.hostname>.<base_domain>`
and `*.<host.hostname>.<base_domain>` for certificate coverage.
`caddy.acme_email` is an optional contact rendered into the Caddyfile;
`ufw.mgmt_ssh_cidr` is required when step 52 runs, with no environment/.env fallback.
`portal.mode` (`dev` or `image`) is published with the base domain in Caddy's
`central.json`; `cluster` holds opt-in release trust and private listener settings.
Disabling or omitting `dev` skips provisioning of its steps but leaves existing
tools installed; unconditional `20-python` still ensures uv and managed CPython.

## Root-Tier Step Ownership

Shared native `bootstrap-playwright test [args]`/`--help` use the selected test CLI
with scrubbed environment/private HOME/tmp scratch and caller project workspace;
they are not MCP-confined. Install/uninstall/general command passthrough is refused.
Confined smoke and fixed-selector MCP remain separate. Rollback restores matched
selection/dispatcher/wrappers while retaining Node/release/launcher trees.

| Step | What it installs or configures |
|---|---|
| `01-hostname` | Reads optional `host.hostname` from the selected config; validates a short DNS label, sets static/runtime hostname, reconciles `127.0.1.1` in `/etc/hosts`, and preserves it through cloud-init. Empty/omitted leaves the host unchanged. Renaming affects hostname-specific config discovery on the next run. |
| `02-apt-update-upgrade` | Refreshes apt indexes and applies pending upgrades. |
| `05-packages` | Installs baseline packages from `packages.txt`, including curl, git, sudo, jq, openssl, gettext-base, direnv, build tools and trusted system `python3-yaml` for root nested-config preflight. |
| `06-playwright-deps.disabled` | RETIRED; root 38 is the sole shared browser-dependency owner. Old selectors error; no user-cache cleanup. |
| `10-create-deploy-user` | Creates the configured non-root deploy user, home, shell, and sudo membership; applies the bootstrap password and/or enrolls `BOOTSTRAP_SSH_PUBKEY` into `authorized_keys`. Parameters come from the environment or a parsed repo-root `.env`. |
| `15-python-runtime` | Requires `docker`, then `omnigent`; installs immutable root-owned versioned uv/managed CPython under `/opt/bootstrap/runtimes`, validates then atomically publishes root-owned `0644` `python.json`. Numeric major/minor/exact requests reuse matching managed CPython; `latest` resolves from selected uv's stable catalog without fallback. Never controls services or replaces OS Python. |
| `20-groups` | Adds the resolved deploy user to groups listed in `groups.txt`: `adm`, `docker`, `sudo`, and `systemd-journal`. |
| `25-node-runtime` | Internal `playwright OR omnigent` guard; Docker required whenever Omnigent is enabled, including direct entry/both consumers. Installs immutable root-owned official Node distributions under `/opt/bootstrap/runtimes`, validates then atomically publishes root-owned `0644` `node.json`. Supports exact/partial requests; `latest` selects the newest stable release actually marked LTS in the official index. Never controls services or changes user nvm/global PATH; general `.requires` remains AND. |
| `30-passwordless-sudo` | Manages a validated (temp-file + `visudo -cf` before install) sudoers drop-in with verb-scoped systemctl entries, the exact cscli bouncer commands, and the root-owned maintenance wrappers it installs to `/usr/local/sbin/`. |
| `38-playwright` | Sole shared owner of pinned test CLI/MCP packages, matching Chromium/Firefox/WebKit and OS dependencies under `/opt/bootstrap/playwright`. Requires only `playwright` and an existing validated shared Node selection. Publishes `bootstrap-playwright`/`bootstrap-playwright-mcp` and the fixed private `bootstrap-playwright-mcp-http` service launcher; no runtime installation, service activation or project/user revision replacement. Step 63 owns optional Omnigent registry integration. Retains immutable old trees; native MCP uses disposable bubblewrap confinement, with unsafe server-code/network exposure expressly accepted. See [rollout and caller gate](../omnigent/linux-deployment.md#shared-playwright). |
| `40-profile` | Adds the marker-guarded PATH block for `~/.local/bin` and `~/.kilo/bin` to the deploy user’s `~/.profile`. |
| `45-woodpecker-local.disabled` | RETIRED — formerly provisioned a dedicated `woodpecker` service account for the local backend. Canonical architecture: the local agent runs as the deploy user via a user systemd unit from the ci repo's `init.d/20-agent-local`. Kept for reference only; never re-enable without an ADR. |
| `50-docker` | Installs Docker CE, Compose/buildx plugins, and merges dual-stack IPv4/IPv6 daemon settings into `daemon.json` (app-added keys survive re-runs; fingerprint-pinned GPG key). After the daemon is running, owns edge creation/validation using the former step 60 random non-overlapping `/16` allocator within `172.16.0.0/12`; validates rather than replaces existing edge. Requires `docker`. |
| `51-ssh-hardening` | Owns only `00-bootstrap-sshd.conf`: key-only SSH, no root login, forwarding enabled, LoginGraceTime 20. Requires usable existing deploy-user key enrollment and safe ownership/permissions before writes; never writes the deploy home. Migrates only marked legacy 60/61/00/01 files, leaves unmarked 10/20 for manual cleanup, and preserves the base config including step 65's separate Match policy. Validates syntax and effective deploy/root contexts before changed-only reload; keeps rollback through activation and verifies service health. See README's operator rollout for live acceptance and recovery. |
| `52-ufw` | Reads/validates/normalizes required `ufw.mgmt_ssh_cidr` from the selected bootstrap conf before mutations; no environment/.env fallback. Installs ufw, disables LLMNR, stages deny-incoming/allow-outgoing plus SSH and LLMNR rules, and enables ufw once the SSH rule is verified staged, including UFW's short-form all-source rule. An explicit all-source CIDR relies on trusted upstream access control; existing SSH allowances are not removed. |
| `53-fail2ban` | Installs fail2ban, reconciles bootstrap-owned SSH-only jail.local, removes only marked obsolete NetBird filters, validates before activation. |
| `54-crowdsec` | Installs CrowdSec and its firewall bouncer, SSH/Caddy collections, and fully compared marked Caddy acquisition only when the request log exists. Resolves deploy user through the shared helper. Only discovers the default-bridge IPv4 gateway as LAPI destination and existing edge interface/subnet as sources; no edge creation or manual LAPI address key. Binds/updates host clients to gateway:8080, rejects unsupported host-gateway overrides, and installs a persistent early endpoint-specific nftables INPUT guard allowing loopback/all edge callers plus a narrow UFW rule. No localhost translation. Requires `public`, running Docker, validated edge from 50 and active UFW. |
| `55-lazydocker` | Downloads and SHA256-verifies the pinned lazydocker release into the deploy user’s `~/.local/bin/`. Requires `docker`. |
| `56-ssh-client` | Manages deploy-user SSH defaults, `hosts.d` inclusion, and stale ControlMaster cleanup. |
| `57-kvm` | Installs and configures the KVM/libvirt virtualization stack. Requires `kvm`. |
| `58-mdns` | Enables private-interface mDNS through nsswitch and Avahi while excluding public uplinks. |
| `59-gh-cli` | Installs GitHub CLI from the official signed Debian repository; authentication remains a separate per-user operation. |
| `60-caddy` | Requires `docker` and `caddy`; owns the root:admins host project `infra` at `/opt/infra/compose.yaml`, Caddy files, assets and `/usr/local/bin/caddy-route`. Consumes edge from 50 and preserves Caddy's subnet-plus-two reservation. Never starts stopped Caddy; private-state recovery remains operator-only. |
| `62-firewall-rule` | Always installs root-owned app policy tooling. With running central Caddy or an existing registry, derives/preserves caller identity, initializes only a fresh complete-absent registry, reconciles the dedicated inet nftables app table, enables the reconciliation timer/status socket and verifies convergence. Exact known NetBird `wt0` external-chain ACCEPTs are compatible under the operator-accepted NetBird-ACL trust model (including the broad INPUT bypass); other foreign drift refuses. Fresh non-Caddy hosts defer activation; existing identities and incomplete state refuse. Never owns Docker/UFW/NetBird tables. Convergence is not backend activation or packet-path proof. |
| `63-omnigent` | Requires `docker`, then `omnigent` and existing immutable runtime selections (CPython 3.12+); never installs runtimes or invokes numbered steps. Omitted `versions.omnigent` resolves newest stable official release; explicit exact pins are honored. One resolved release selects official coordinator image and native runner package; automatically resolves a verified host-architecture digest, with optional verified `omnigent.image` override. Preflight carries the admitted digest into apply; automatic same-release reruns revalidate retained identity. Owns protected `/opt/infra/omnigent` read-only config and persistent SQLite/artifacts/cookie state, not old `/var/lib/omnigent`. Coordinator receives server/auth/policy inputs only. Creates/validates only locked native `omnigent-runner` and hardened `omnigent-host.service`, private tools/CLI/cache/config/data and root-owned helpers. Providers/inference/harnesses remain runner-only; protected human login handoff retains approved JWT/refresh grant and stable host ID, with cross-owner/inaccessible state refused. Integrated uses shared `edge`, no backend publication, private `edge_tcp` route to `omnigent:8000`; edge-peer exposure is accepted, not Caddy-only isolation. No native Omnigent INPUT/UFW/root prestart gates. Standalone is loopback-only on its own project network, no Caddy base or registration. Targeted Compose activation/health receipts preserve interrupted intent and unchanged reruns. Existing native upstream migration requires separate operator `caddy-route rebind-private`; step 63 never rebinds. See `omnigent/linux-deployment.md`; live UI/sandbox/rerun/reboot remain unproven. |
| `65-bmcluster` | Requires `cluster`; verifies a pinned amd64/arm64 prebuilt binary with an out-of-band Ed25519 key, signed manifest and SHA-256 checksum before preparing a locked account, private state parent, root-owned binary, disabled systemd service and operator socket, denied SSH command, and UFW deny. Never creates membership or activates admission. See `docs/cluster.md`. |

Steps 53 and 54 also expose operator-only `--ban-policy-only` modes. Step 53
updates scoped TCP DOCKER-USER actions for existing HTTP jails without restoring
those jails to normal SSH-only provisioning. Step 54 installs validated,
credential-free bouncer overlays for INPUT/FORWARD and, when available in both
families, DOCKER-USER; single-family Docker chains fail validation. Its normal
provisioning retains the gateway-only LAPI listener and endpoint INPUT guard.
Ban-jump presence is not proof of effective ordering or packet-path enforcement.

**Root-tier inventory: 24 active step numbers** (01, 02, 05, 06, 10, 15, 20, 25,
30, 40, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 62, 63, 65).
Step 45 is retained but disabled. Completed runtime migration source/offline evidence
is recorded in `.kilo/plans/1798355704094-omnigent-shared-runtime-migration.md`;
this inventory is not a test receipt.

Step 63's server renderer also owns `policies.admin__bootstrap_sandbox`, a fixed
server-wide `enforce_sandbox` baseline (`linux_bwrap`, network allowed, persistent
workspace writes, empty extra read/env grants). The coordinator explicitly loads
the read-only rendered mount through `OMNIGENT_CONFIG`; runner config remains
provider/inference-only, coordinator provider-free. Reviewed unrelated non-provider
config/policies survive. Docker is not the execution sandbox. Upstream merging and adapter internal grants
mean this is not an exact filesystem ceiling or supervisor/in-process MCP
containment. See `omnigent/linux-deployment.md#mandatory-server-sandbox-baseline`
for installed-version semantics and operator-only native acceptance.

### Omnigent Runtime Boundaries

`init.d/lib/runtime.py` is an import-safe standard-library validator for canonical
immutable selection records; records are never shell-sourced. Real
`EE_UV_VERSION`/`EE_PYTHON_VERSION`/`EE_NODE_VERSION` environment overrides precede
runner-selected conf values, then `latest`. Step 63 snapshots validated paths and
uses absolute executables. Unit PATH is private CLI bin, private tool bin, immutable
Node bin, immutable uv bin, then system bins; `npm_config_prefix` is private.
No service depends on the repository or human homes. Deploy-user steps 20/35,
Ruff, nvm, developer npm packages, profiles, projects and lockfiles stay unchanged.
Step 15 prepares uv's exact empty root-owned, single-link Python lock as `0644`
without replacing its inode and resolves managed minor-version aliases before
tree validation. Foreign lock state and unsafe runtime contents still refuse.
Step 25 skips valid prerelease index entries, never selects them, and requires
stable LTS for `latest`. Malformed official-index entries still fail.

Root config/input preflight requires trusted system Python/PyYAML and currently
fails with guidance when `python3-yaml` is absent. Root projects only
`omnigent.providers`/`omnigent.inference` and whitelisted resolved credentials into
the runner's transient `0600` `config/.bootstrap-input.json`; runner input rejects
direct/aliased admin references. No service receives the host config path/full
`.env`. Installed helpers are root-owned and service-readable; service tools,
native CLI prefixes and caches remain private and service-owned.
Private app `config/env` is not the system unit's trusted environment source:
`EnvironmentFile=` points to root-owned `0600`
`runner.environment` under `/var/lib/bootstrap-omnigent`, generated from the same
root projection, never read back from service-writable files. Coordinator receives
only approved server/auth inputs. No native Omnigent root prestart gate remains.

Root-owned runner receipts under `/var/lib/bootstrap-omnigent` and coordinator
receipts under `/opt/infra/omnigent` retain health-qualified desired state across
interrupted updates; unit reload
markers retain daemon-reload intent. A private-prefix `.claude-exposure.json`
records validated exact SDK target/pending exposure for Python-only/recovery
switches, never permission to adopt arbitrary executables. These receipts are
implementation state, not live test evidence or automatic cleanup targets.

Manual operator commands, **working directory repository root**, after reviewed
fresh/partial layout and backups:

```bash
sudo apt-get install -y python3-yaml
sudo ./init.sh 15-python-runtime
sudo ./init.sh 25-node-runtime
sudo ./init.sh 63-omnigent
```

Expected: validated immutable selections before application provisioning. A full
`sudo ./init.sh` orders 15 before 25 before 63, with optional 38 between 25 and 63;
`sudo ./init.sh --from 25` skips 15;
a single 63 selector installs no prerequisites. Runtime-only changes never touch
active services until explicit step 63. Keep old runtimes/private tools/CLI trees
for application/schema-reviewed rollback; no automatic cleanup or account/database
migration. Unchanged reruns must not restart services or create invites. These are
operator acceptance requirements, not live results; non-privileged status and
listener checks are in `omnigent/linux-deployment.md`.

## User-Tier Step Ownership

| Step | What it installs or configures |
|---|---|
| `10-llmdocs` | Deploys the llmdocs framework and its `~/.local/bin/llmdocs` wrapper. |
| `12-bashrc` | Prepends a managed PATH block to `~/.bashrc` before Debian's non-interactive guard, exposing uv, Go, and the exact default nvm Node version to SSH-launched editor servers as well as interactive shells. Existing blocks after the guard are moved on re-run. A running editor server retains its old environment until restarted. |
| `15-direnv` | Adds the direnv Bash hook and creates the profile-level direnv scaffold. |
| `20-python` | Unconditional uv plus managed CPython. Accepts numeric major/minor/exact requests, reusing a matching managed interpreter without patch upgrades; system Python cannot satisfy the check. Resolves `latest` from the selected uv's stable CPython catalog after uv setup, failing without a hardcoded fallback if no candidate is available. |
| `22-python-dev` | Requires only `dev`; installs/upgrades unpinned Ruff via `uv tool install --upgrade`, explicitly selecting an existing matching managed CPython (`latest`: installed managed discovery), with `--no-python-downloads` and no `--force`. Missing uv/Python fails with remediation to run step 20; it never invokes step 20 or uses system Python. Registry, install, and executable-collision failures remain nonzero. |
| `25-go` | Requires `dev`; installs Go, shell environment, persistent Go settings, and development tools under `~/go/bin/`. |
| `30-scripts` | Syncs repository scripts to `$HOME/scripts/` (including the interactive `github-access` helper and the capability-driven `bootstrap-access` walk), installs their local wrappers, deploys the air skill, and ships the canonical `templates/air.toml.template`. |
| `35-node` | Installs nvm and pinned Node.js plus non-Playwright global npm packages. |
| `36-kilo` | Installs `@kilocode/cli` from npm and removes stale legacy Kilo installations. |
| `37-kilo-settings` | Deploys canonical agents/commands/rules and default/selected optional skills with private per-file receipts, preserving destination-only extras and retaining deselected optionals without refresh. Retires explicit unchanged receipt-owned files only. Preflights roots/manifests/selection/state. Seeds absent JSON/ignore files; reports local differences without live values. Migrates ordered managed Bash/seeded-MCP denials with JSONC-only rollback. No scratch/timer provisioning. Source edits require separately approved rollout and fresh-session discovery; full rollout remains nontransactional. |
| `38-woodpecker-cli` | Installs the pinned Woodpecker CLI into `~/.local/bin/`. |
| `39-playwright.disabled` | RETIRED; existing user packages/cache remain, but root 38 owns shared provisioning. Old selectors error; project-owned revisions remain independent. |
| `40-npx-skills` | Installs the configured general and UI engineering skills through `npx skills` for explicit agents. |
| `60-caddy-context` | Requires `docker` and `caddy`; installs user skills and context only. Root `init.d/60-caddy` owns the stack and CLI. |
| `97-gh-auth-instructions` | Requires `dev`; points operators to the interactive `~/scripts/bootstrap-access` walk (and the underlying `github-access` helper); does not authenticate or modify credentials. |
| `98-npm-shared` | Requires `dev`; configures and verifies GitHub Packages npm auth for `@broadminde-org/*` when a packages token is present. |
| `99-go-shared` | Requires `dev`; creates dedicated read-only GitHub deploy keys, registers them through `gh api` when authenticated and authorized, manages known-host files, SSH aliases, Git URL rewrites, and verifies both shared repositories. |

**User-tier step count: 17** (10, 12, 15, 20, 22, 25, 30, 35, 36, 37, 38, 39, 40,
60, 97, 98, 99).

Step 37 configures `~/.config/kilo/rules/*.md` as always-on instructions.
`execution-focus.md` favors the smallest safe authorized integrated result,
separating optional expansion from mandatory behavior/checks and retaining
approval boundaries. Source edits alone are not live: rollout requires
separate approval, then operator-chosen reload/restart and discovery of the
rule and updated context in a fresh session. Prose is not runtime enforcement.

`37-kilo-settings/context-files.py` supplies one stdlib inventory/receipt path
used by forward deployment and the reverse wrapper. Canonical source files and
the two skill manifests are authoritative. Deployment overwrites managed edits,
retains extras, and refreshes only default/selected skills; deselected installed
optionals are reported and retained. Private receipts at
`~/.local/state/bootstrap/kilo-context/` record each managed path and successfully
deployed source/content hashes (`0700` directory, `0600` files). Interruption
before receipt commit leaves new ownership unproven. Explicit retired files
require an authentic matching receipt and unchanged content; modified/unknown
legacy files are not deleted, and no directories are recursively removed.

`user/sync-kilo-context.sh` defaults to value-free preview; `--apply` requires an
explicit known non-sensitive file selection and current source deployment
baselines. All selections are validated before source writes; JSON/JSONC,
feature-owned resources, unknown/retired names, binary files, deletions and agent
frontmatter changes are excluded. Source import never advances deployment
receipts. Identical imports are no-ops, later changes need a new deployment
baseline; failure attempts source/mode rollback while receipts stay paired.
Recovery continues across independent files after a conflict or restore failure,
preserving external changes and reporting incomplete rollback without live values.
Feature skill owners/canonical resources are reported rather than imported.
Secret screening is not proof of absence. Existing Python 3.10+ is required; no
dependency preparation is performed by the file helper.

`kilo.json` and bootstrap `.kilocodeignore` remain create-once/user-maintained,
with filename-only manual-merge notices. The JSONC migrator admits a bounded
recognized structure, orders managed Bash and named seeded-server tool/resource
denials after overlapping local allows, and preserves unrelated permissions and
sensitive-read prompts. Validation is offline and structural only; the migrator
never invokes a client, restores exact JSONC bytes/modes only after interrupted
installation, and reports synchronization status without effective-client
qualification. Ambiguous/conflicting structures receive screened manual
merge guidance. These permissions do not prove visibility, connection state,
arbitrary-server closure or an OS sandbox.

### Official-client permission configuration and evidence limits

`37-kilo-settings/run.sh` performs offline file/structural synchronization only
and never invokes the Kilo client: no nvm or client availability prerequisite
remains. File/selection/state preflight and JSONC structural preflight precede
deployment writes. Config files deploy and receipt-owned retirement runs before
create-once `kilo.json`, JSONC structural migration, workspace ignore seeding
and skill deployment. Effective-configuration validation (`kilo debug config`)
is a separate operator action against the official client supplied by step 36;
client diagnostics from any such validation are neither relayed nor retained by
this step, and its availability on an identified official release is not
established by stub tests.

The three affected `_config/kilo/agents/*.md` files use documented YAML
`permission` overrides. [Official permission rules](https://kilo.ai/docs/customize/agent-permissions)
are last-match-wins in configuration order, including top-level keys; file-tool
paths are checked relative to the worktree. No unsupported strict-mode key is
required. Read/search rules are left inherited without broad agent allowances,
rather than attempting to reproduce or replace sensitive-path asks/denials.
Migration's ordered-read preservation checks are serialization regressions, not
proof of effective policy composition. Built-in `.env` protections documented by
Kilo do not establish universal sensitive-content admission for attached context,
search results or alternate transports.

| Agent file | Edit declaration | Other explicit declarations |
|---|---|---|
| `architect.md` | Deny `*`, then allow `.kilo/plans/*.md`, `plans/*.md`, `.plans/*.md` | Common denials/approvals below; `open_plan: allow` when the active client provides it. An unsupported exact reminder-selected path must be reported, not redirected. |
| `code-reviewer.md` | `edit: deny` | Common denials/approvals below. Review-only findings and unavailable checks do not authorize writes or execution. |
| `mapper.md` | Deny `*`, then allow `docs/*.md`, `*/docs/*.md` | Common denials/approvals below. Write only assigned documentation; review-only drift is a finding. |

Common declarations deny Bash, task, Agent Manager, goal, LSP and skill requests;
allow web fetch/search and questions; and ask for external-directory access.
Scoped edit fallbacks precede exceptions. External-directory approval does not
expand the permitted edit scope. Skills are denied because [trusted skills can
execute embedded shell commands](https://kilo.ai/docs/customize/skills), not
because skill loading is assumed execution-free.

Plan-only, documentation-only, review-only and non-execution are prompt-level
scope instructions alongside these permissions. They are not inherited policy
ceilings, an OS sandbox, or proof of closure of every patch/move, MCP/custom-tool
or execution mechanism. Bash/LSP denials do not guarantee suppression of internal
formatters, validators, language-server warm-up, plugins or automatic context.
Prompts prohibit bypassing inherited sensitive-file protections or exceeding role
scope through other tools; arbitrary-tool closure is not claimed as enforced.

Current official new-platform documentation is the reference, not evidence of
compatibility in every client release. Zero internal execution or complete path
confinement requires an explicit operator acceptance of the limitation or revised
requirement before equivalent enforcement may be declared. Runtime compatibility
requires separate authorization, an identified official release and authentic
receipts. Source changes/local fixtures do not authorize deployment or establish
live qualification.

`tests/test-policy.sh` checks exact bounded permission blocks and source order,
absence of unsupported frontmatter/private runner commands, and isolated JSONC
migration/rollback. `tests/test-deployment.sh` copies the runner, reverse wrapper
and step into disposable non-root state. Its nvm stub does nothing and its client
stub accepts only the existing JSONC validation command, recording/rejecting any
unexpected invocation. Coverage includes normal deployment, invalid-selection
preflight before writes, corrected agent copies, optional refresh/retention,
receipt-owned retirement, reverse-import baselines, JSONC-only rollback and
screened failure diagnostics with/without tracing. Receipts generated there are
fixture ownership evidence, not live official-client receipts. Neither test
qualifies permission matching/enforcement, visibility or connection state. They
currently rely on GNU-style `sha256sum`, `stat -c` and migration utilities;
stock macOS portability is unverified. Local execution requires existing tools,
not installation under this bounded patch. See the [README local-check commands](../README.md#official-client-role-permissions-step-37).

The runner is nontransactional: earlier context writes/receipts, owned retirement
and new `kilo.json` survive a later JSONC failure; skills follow successful JSONC
migration. No scratch/timer changes occur. Review and back up all affected live
destinations and receipt state before rollout, not just JSONC. Symlink preflight
cannot eliminate concurrent filesystem races; failed rollback I/O can leave
partial state. The current source/static milestone does not qualify runtime
behavior or authorize host application.

## Private Dev Routing Status

Authoritative owners are `init.d/62-firewall-rule`,
`init.d/60-caddy/stack/bin/caddy-route`, step 30's `scripts/dev` and
`scripts/dev.d/50-vite.sh`, plus root networking steps 50/52/54.
See [workflow and pending contracts](private-dev-routing.md) and the
[execution record](private-dev-routing-acceptance.md). Step 62 installs root-owned
policy tooling and provisions its registry, caller identity, reconciliation timer
and status socket when Caddy or existing state is available; fresh non-Caddy
hosts defer registry activation. Caddy uses strict private policies and a serialized registry.
Private Caddy ingress always allows the entire overlay and delegates peer
authorization to NetBird ACLs; open-LAN source restrictions are optional. Native
backend caller policy remains separate and Caddy-only. The native
`overlay_host_service` schema still rejects whole-overlay CIDRs pending a
separately authorized correction. The
dedicated inet app table integrates ahead of observed iptables-nft filter chains
without replacing Docker/UFW/NetBird ownership. Source implementation, actual
adapter tests and live packet/lifecycle evidence are distinct gates. Generated
installed context remains pending operator rollout; unsupported transports refuse.

## Version Pins and Shared Access

Version pins live in `bootstrap.conf.yml` under `versions:`. User tools `uv`,
`python`, `kilo`, `go`, and `node` support the formats their steps document;
the root-tier `bmcluster` installer accepts only an exact signed release tag.
Environment variables override user-tool configuration where documented.

Python's partial requests reuse an existing matching managed CPython without
a patch upgrade. Ruff has no version key or pin: step 22 asks uv for the latest
compatible release on each enabled run and does not unnecessarily reinstall an
already-current tool. The unversioned install replaces previous uv tool pins;
rerun 20 then 22 when changing Python series. Older managed interpreters and
user-created executable links are preserved. Tool environments are isolated
under the deploy user's home; mypy, pytest, coverage, and project dependencies
remain project-owned, with no project `.venv` or lockfile changes.

For manual non-root validation on a disposable development host, run
`./user/init.sh 20-python` then `./user/init.sh 22-python-dev` twice from the
repository root with `dev: true`. Compare `uv python list --only-installed --managed-python`,
`uv tool list`, and `ruff --version` between runs; verify `ruff check --help` and
`ruff format --help`. An already-current Ruff should retain its version. In an
isolated disabled/omitted-dev fixture, confirm step 22 is skipped and the
existing tool still runs. Validate CLIs and uv inventory, not Python imports
or project-environment creation. Registry/offline failures must remain visible
even when an older Ruff is usable.

The `dev` capability deliberately gates only development-node extras, not the
core user tier. `98-npm-shared` reads `BROADMINDE_PACKAGES_TOKEN` from the
environment, then `~/.config/gh/broadminde-packages.token` (the authoritative
store), then a legacy repo-root `.env` entry; the interactive
`github-access packages [--write]` helper validates and stores the classic
PAT. GitHub Packages' npm registry requires a classic PAT, and `gh` cannot
mint a separate PAT. `github-access source-rw` manages the optional
`BROADMINDE_SOURCE_RW_TOKEN` (`repo`, `workflow`) for CI/update hosts that push
source changes and create issues or PRs; it lives in
`~/.config/gh/broadminde-source-rw.token`. Neither PAT is ever stored in the
bootstrap checkout (see `docs/adr/0001-github-pat-storage.md`).
`99-go-shared` generates separate keys
for `broadminde-org/go-shared` and `broadminde-org/frontend-shared`, uses
`gh api` to create matching read-only deploy keys when the authenticated
operator has permission, and then verifies access with `git ls-remote`.

Interactive post-bootstrap credential setup is orchestrated by
`~/scripts/bootstrap-access` (no arguments). It loads the active conf, walks
each enabled capability that needs credentials — `gh` login, package access
for `dev` or Docker hosts with `github.packages_read`/`packages_write`, then
`caddy` (optional `caddy.acme_email` in the selected conf, without writing
`/opt/infra/.env`; acme-dns registration when
`caddy.wildcards` is non-empty) — verifying current state before prompting so
re-runs are idempotent. `kvm` and `public` have no interactive credentials.

The Caddy stage requires `admins` access, serializes credential writes with the
host route lock and preserves `0660` permissions. Group enrollment needs a new
login, not a child bash. `id -nG` verifies active process groups;
`id -nG ACCOUNT` does not. It only prints the manual root-tier apply command;
it never invokes sudo or root provisioning. Source
documentation is separately installed by user `60-caddy-context` under
`$HOME/.local/share/bootstrap/caddy`, with skills under `$HOME/.kilo/skills`.

## Relationship to App Repositories

Bootstrap is a prerequisite for app repositories and Woodpecker jobs. It
provides the deploy user, Docker and Compose, group membership, passwordless
service administration, PATH setup for login and non-login shells, SSH defaults,
baseline packages, optional host security services, uv/managed CPython,
dev-gated Ruff, Go, Node/npm,
Kilo, shared-repository access, and the central Caddy discovery and routing
tools. The CI repo provisions the Woodpecker local agent as a deploy-user
systemd unit; bootstrap's old dedicated-account step is disabled.

```mermaid
flowchart LR
    A["init.sh\nroot tier"] --> B["user/init.sh\nuser tier"]
    B --> C["app init.sh / Woodpecker jobs"]
    style A fill:#e8f5e9
    style B fill:#e3f2fd
    style C fill:#fff3e0
```

## Source Inventory

| Tier | Expected step numbers | Qualification |
|---|---|---|
| Root (`init.d/`) | 01, 02, 05, 06, 10, 15, 20, 25, 30, 40, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 62, 63, 65 = **24 active** | Verified against source directory steps. Disabled 45 and `lib/` are not executable steps. |
| User (`user/init.d/`) | 10, 12, 15, 20, 22, 25, 30, 35, 36, 37, 38, 39, 40, 60, 97, 98, 99 = **17** | Unchanged by the runtime migration; `lib/` is not a step. |
| **Total executable steps** | **41** | Source inventory, not provisioning or live acceptance evidence. |
