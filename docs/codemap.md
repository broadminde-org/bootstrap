# Bootstrap — Codemap

## System Overview

Bootstrap is a two-tier provisioning system for Debian/Ubuntu cloud VPSes and
opt-in Colima-backed macOS development hosts.
The root tier (`init.sh`) provisions the host: apt, baseline packages, the deploy
user and groups, Docker, SSH and firewall hardening, optional virtualization and
IPS tooling, mDNS, and a dedicated Woodpecker local-backend account. The user
tier (`user/init.sh`) runs as the deploy user and installs per-user tooling,
Kilo configuration, agent skills, shared-repository access, Woodpecker CLI, and
the optional central Caddy stack.

Both runners discover flat `NN-name.sh` files and directory steps containing
`run.sh`, sort them numerically, support `--from` and single-step selectors
(numerically normalized — `5` matches `05-…`; an unmatched selector or
unrecognized argument is a hard error), and skip disabled steps. A step-local
`.requires` file gates optional capabilities.
Steps without `.requires` always run. The root and user runners resolve the same
configuration, preferring `<hostname>.conf.yml` over `bootstrap.conf.yml`, and
export the selected path as `BOOTSTRAP_CONFIG_FILE`.
Malformed or unreadable config aborts before steps. Requirements admission has
three outcomes: enabled, disabled, and error. Both runners collect admission
errors as failures rather than reporting a successful skip. The parser supports
two-space scalar entries and quoted/plain values, rejecting duplicates and
ambiguous unsupported forms.

### macOS (Darwin)

The root runner dispatches on `uname -s`: on Darwin a directory step runs only
when it carries a `run.macos.sh` sibling (preferred over `run.sh`); every other
step is skipped, so the macOS root tier is intentionally tiny (`05-packages`,
with gh folded in, and gated `50-docker` for Docker CLI/Compose/Colima). The user tier needs no runner
change — steps dual-path in-step via `user/init.d/lib/os.sh`
(`BOOTSTRAP_OS`, `sed_i`, `sha256_verify`, `run_with_timeout`), writing zsh rc
files (`.zshrc`/`.zprofile`) where the default shell is zsh.
Both runners require Bash 4.3 or newer and dispatch child scripts using the
selected interpreter, including the Homebrew root-to-user handoff. The manual
operator prerequisite commands are documented in README; no agent executes
privilege escalation.

## Tier Model

```mermaid
flowchart TD
    A["Fresh VPS (root only)"] --> B["Root tier: init.sh"]
    B --> C["Provisioned deploy user + host services"]
    C --> D["Log in as deploy user"]
    D --> E["User tier: user/init.sh"]
    E --> F["Per-user tooling + Kilo context + optional Caddy"]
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
| Install target | `/etc`, `/usr`, system services, root-owned service accounts | `$HOME/.local/`, `$HOME/.config/`, `$HOME/.kilo/`, `$HOME/infra/` |
| Shared config | `init.d/lib/conf.sh` | sources `../init.d/lib/conf.sh` through user `lib/common.sh` |
| Root-only dependencies | apt, system accounts, Docker, sshd, ufw, fail2ban, CrowdSec | nvm/Node, uv/Python, Go, npm, Kilo, user config |

This table describes provisioning ownership, not authority granted to an LLM.
Chat LLM sessions do not execute privilege escalation. Root-tier commands are
manual operator actions; agents provide exact commands and verification steps
when elevated work is required.

## Pipeline Flow

```mermaid
flowchart LR
    subgraph Root["Root tier"]
        R1["01 apt"] --> R2["05 packages"] --> R3["06 Playwright deps"]
        R3 --> R4["10 deploy user"] --> R5["20 groups"] --> R6["30 sudo"]
        R6 --> R7["40 profile"] --> R8["45 Woodpecker account"] --> R9["50 Docker"]
        R9 --> R10["51 SSH hardening"] --> R11["52 ufw"] --> R12["53 fail2ban"]
        R12 --> R13["54 CrowdSec"] --> R14["55 lazydocker"] --> R15["56 SSH client"]
        R15 --> R16["57 KVM"] --> R17["58 mDNS"] --> R18["59 gh cli"]
    end
    subgraph User["User tier"]
        U1["10 llmdocs"] --> U2["12 bashrc"] --> U3["15 direnv"] --> U4["20 Python"]
        U4 --> U5["25 Go"] --> U6["30 scripts"] --> U7["35 Node"] --> U8["36 Kilo"]
        U8 --> U9["37 Kilo settings"] --> U10["38 Woodpecker CLI"] --> U11["40 npx skills"]
        U11 --> UD["50 Docker plugins"] --> U12["60 Caddy"] --> U13["97 gh auth instructions"] --> U14["98 npm shared"] --> U15["99 Go shared"]
    end
    Root -->|"log in as deploy user"| User
    User --> Apps["App repos / Woodpecker jobs"]
```

## Capability Configuration

Capabilities are parsed by `init.d/lib/conf.sh`. A capability is enabled only
when listed and set to `true` — unlisted capabilities are disabled. If the
config file is missing entirely, all capabilities are disabled and version
pins default to `latest`.

| Capability | Gated steps |
|---|---|
| `docker` | `init.d/50-docker`, `init.d/55-lazydocker`, `user/init.d/50-docker-plugins`, `user/init.d/60-caddy` |
| `caddy` | `user/init.d/60-caddy` (also requires `docker`) |
| `kvm` | `init.d/57-kvm` |
| `dev` | `init.d/06-playwright-deps`, `user/init.d/98-npm-shared`, `user/init.d/99-go-shared` |
| `public` | `init.d/54-crowdsec`; also enables CrowdSec integration in `60-caddy` when present |
| `woodpecker` | `init.d/45-woodpecker-local` |

Steps that act on the deploy account (`20-groups`, `30-passwordless-sudo`,
`40-profile`, `51-ssh-hardening`, `55-lazydocker`, `56-ssh-client`, `57-kvm`)
resolve that account through `init.d/lib/user.sh`'s `require_deploy_user`:
`BOOTSTRAP_USER` from the environment, then parsed repo `.env`, then `SUDO_USER`;
empty, `root`, an invalid account name, or a nonexistent user is a hard error.

The example configuration also contains `versions:` pins for `uv`, `python`,
`kilo`, `go`, and `node`; `skills.agents` for explicit `npx skills` targets;
and `caddy.base_domain` plus `caddy.wildcards` for wildcard zone rendering.

## Root-Tier Step Ownership

| Step | What it installs or configures |
|---|---|
| `01-apt-update-upgrade` | Refreshes apt indexes and applies pending upgrades. |
| `05-packages` | Installs baseline packages from `packages.txt`, including curl, git, sudo, jq, openssl, gettext-base, direnv, and build tools. |
| `06-playwright-deps` | Installs distro-specific shared libraries required by Chromium, Firefox, and WebKit. Unknown distros are skipped with instructions. Requires `dev`. |
| `10-create-deploy-user` | Creates the configured non-root deploy user, home, shell, and sudo membership; applies the bootstrap password and/or enrolls `BOOTSTRAP_SSH_PUBKEY` into `authorized_keys`. Parameters come from the environment or a parsed repo-root `.env`. |
| `20-groups` | Adds the resolved deploy user to groups listed in `groups.txt`: `adm`, `docker`, `sudo`, and `systemd-journal`. |
| `30-passwordless-sudo` | Manages a validated (temp-file + `visudo -cf` before install) sudoers drop-in, exact cscli bouncer commands, and root-owned maintenance wrappers. Existing wildcard systemctl arguments are not an exact-unit security boundary; narrowing them requires approved units/verbs or an explicit root-equivalence decision. |
| `40-profile` | Adds the marker-guarded PATH block for `~/.local/bin` and `~/.kilo/bin` to the deploy user’s `~/.profile`. |
| `45-woodpecker-local` | Creates the unprivileged `woodpecker` service account and home, then runs selected user-tier toolchain steps for that account; installs a SHA256-verified `plugin-git`. Requires `woodpecker`. |
| `50-docker` | Linux installs Docker CE, Compose/buildx plugins, and merges dual-stack IPv4/IPv6 daemon settings into `daemon.json` (app-added keys survive re-runs; fingerprint-pinned GPG key). Darwin installs Homebrew Docker CLI/Compose/Colima without starting the runtime. Requires `docker`. |
| `51-ssh-hardening` | Applies sshd hardening via `00-bootstrap-*.conf` drop-ins that sort before cloud-init's, validates with `sshd -t` before reload, asserts effective values via `sshd -T`, and refuses to disable root login without a working non-root login path. |
| `52-ufw` | Installs ufw, disables LLMNR, stages deny-incoming/allow-outgoing plus SSH (from `.env`'s `MGMT_SSH_CIDR`) and LLMNR rules, and enables ufw non-interactively once the SSH rule is verified staged. |
| `53-fail2ban` | Requires active ufw, validates staged SSH/Caddy jails and filters before activation, selects file/journal SSH ingestion, gates Caddy jails on available JSON logs, and persists activation recovery. Actual bans/log matching require operator qualification. |
| `54-crowdsec` | Installs CrowdSec and its firewall bouncer, collections, Caddy log acquisition, LAPI configuration, and the Docker-bridge ufw rule. Requires `public`. |
| `55-lazydocker` | Downloads and SHA256-verifies the pinned lazydocker release into the deploy user’s `~/.local/bin/`. Requires `docker`. |
| `56-ssh-client` | Manages deploy-user SSH defaults, `hosts.d` inclusion, and stale ControlMaster cleanup. |
| `57-kvm` | Installs and configures the KVM/libvirt virtualization stack. Requires `kvm`. |
| `58-mdns` | Enables private-interface mDNS through nsswitch and Avahi while excluding public uplinks. |
| `59-gh-cli` | Installs GitHub CLI from the official signed Debian repository; authentication remains a separate per-user operation. |

**Root-tier step count: 18** (01, 05, 06, 10, 20, 30, 40, 45, 50, 51, 52,
53, 54, 55, 56, 57, 58, 59).

## User-Tier Step Ownership

| Step | What it installs or configures |
|---|---|
| `10-llmdocs` | Deploys the llmdocs framework and its `~/.local/bin/llmdocs` wrapper. |
| `12-bashrc` | Adds the managed PATH block to `~/.bashrc` and, on macOS, zsh rc files for non-login shells, including Go and `~/go/bin` tools. |
| `15-direnv` | Adds the direnv Bash hook and creates the profile-level direnv scaffold. |
| `20-python` | Installs uv and a uv-managed CPython according to version pins. |
| `25-go` | Installs Go, shell environment, persistent Go settings, and development tools under `~/go/bin/`. |
| `30-scripts` | Syncs repository scripts to `$HOME/scripts/` (including the interactive `github-access` helper and the capability-driven `bootstrap-access` walk), installs their local wrappers, deploys the air skill, and ships the canonical `templates/air.toml.template`. |
| `35-node` | Installs nvm and pinned Node.js, global npm packages, and Playwright browsers; publishes the active Node bin directory to `~/.zshenv` on macOS for non-interactive CLIs such as pm2. |
| `36-kilo` | Installs `@kilocode/cli` from npm and removes stale legacy Kilo installations. |
| `37-kilo-settings` | Deploys canonical agents/commands/rules and default/selected optional skills with private per-file receipts, preserving destination-only extras and retaining deselected optionals without refresh. Retires explicit unchanged receipt-owned files only. Preflights roots/manifests/selection/state. Seeds absent JSON/ignore files; reports local differences without live values. Migrates ordered managed Bash/seeded-MCP denials with JSONC-only rollback. No scratch/timer provisioning. Source edits require separately approved rollout and fresh-session discovery; full rollout remains nontransactional. |
| `38-woodpecker-cli` | Installs the pinned Woodpecker CLI into `~/.local/bin/`. |
| `40-npx-skills` | Installs the configured general, frontend, and UI engineering skills through `npx skills` for explicit agents. |
| `50-docker-plugins` | Darwin-only Docker CLI plugin discovery using the discovered Homebrew prefix. Preserves JSON keys/plugin directories/modes; rejects unsafe destinations. Requires `docker`; never starts Colima or changes context. Linux is unchanged. |
| `60-caddy` | Provisions `~/infra/caddy`, the `edge` network, central Caddy files, wildcard snippets, `caddy-route`, and the central-caddy skill. Requires `docker` and `caddy`; never starts a stopped stack. |
| `97-gh-auth-instructions` | Points operators to the interactive `~/scripts/bootstrap-access` walk (and the underlying `github-access` helper); does not authenticate or modify credentials. |
| `98-npm-shared` | Requires `dev`; configures and verifies GitHub Packages npm auth for `@broadminde-org/*` when a packages token is present. |
| `99-go-shared` | Requires `dev`; creates dedicated read-only GitHub deploy keys, registers them through `gh api` when authenticated and authorized, manages known-host files, SSH aliases, Git URL rewrites, and verifies both shared repositories. |

**User-tier step count: 16** (10, 12, 15, 20, 25, 30, 35, 36, 37, 38, 40,
50, 60, 97, 98, 99).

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
denials after overlapping local allows, preserves unrelated permissions and
sensitive-read prompts, validates the effective config and restores exact JSONC
bytes/modes on failure. Ambiguous/conflicting structures receive screened manual
merge guidance. These permissions do not prove visibility, connection state,
arbitrary-server closure or an OS sandbox.

### Official-client permission configuration and evidence limits

`37-kilo-settings/run.sh` uses the official client supplied by step 36, with no
private capability gate or implicit client installation. File/selection/state
preflight and JSONC structural preflight precede deployment writes; nvm/client
availability checks remain. Config files deploy and receipt-owned retirement runs
before create-once `kilo.json`, JSONC migration/validation, workspace ignore
seeding and skill deployment. Client diagnostics from JSONC validation are neither
relayed nor retained. The existing `kilo config check` command is unchanged; its
availability on an identified official release is not established by stub tests.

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
use portable Python file-mode checks and SHA-256 fallbacks instead of GNU-only
`stat -c`, `chmod --reference` and mandatory `sha256sum`; actual macOS execution
still requires validation on macOS. Local execution requires existing tools, not
installation under this bounded patch. See the [README local-check commands](../README.md#official-client-role-permissions-step-37).

The runner is nontransactional: earlier context writes/receipts, owned retirement
and new `kilo.json` survive a later JSONC failure; skills follow successful JSONC
migration. No scratch/timer changes occur. Review and back up all affected live
destinations and receipt state before rollout, not just JSONC. Symlink preflight
cannot eliminate concurrent filesystem races; failed rollback I/O can leave
partial state. The current source/static milestone does not qualify runtime
behavior or authorize host application.

## Version Pins and Shared Access

Version pins live in `bootstrap.conf.yml` under `versions:` and are exported by
the user common library. Supported tools are `uv`, `python`, `kilo`, `go`, and
`node`; `latest`, major, major.minor, and exact pins are supported where the
individual step documents them. Environment variables override configuration.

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
each enabled capability that needs credentials — `gh` login, then `dev` (via
`github-access`), then `caddy` (ACME email in `~/infra/caddy/.env`, acme-dns
registration when `caddy.wildcards` is non-empty) — verifying current state
before prompting so re-runs are idempotent. Capabilities with no interactive
credentials (`docker`, `kvm`, `public`) are reported and skipped.

## Relationship to App Repositories

Bootstrap is a prerequisite for app repositories and Woodpecker jobs. It
provides the deploy user, Docker and Compose, group membership, passwordless
service administration, PATH setup for login and non-login shells, SSH defaults,
baseline packages, optional host security services, uv/Python, Go, Node/npm,
Kilo, shared-repository access, and the central Caddy discovery and routing
tools. The Woodpecker local-backend account additionally receives its own home,
toolchain, CLI, and `plugin-git` binary.

```mermaid
flowchart LR
    A["init.sh\nroot tier"] --> B["user/init.sh\nuser tier"]
    B --> C["app init.sh / Woodpecker jobs"]
    style A fill:#e8f5e9
    style B fill:#e3f2fd
    style C fill:#fff3e0
```

## Completeness Verification

| Tier | Expected steps | Found in source | Status |
|---|---|---|---|
| Root (`init.d/`) | 01, 05, 06, 10, 20, 30, 40, 45, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59 = **18** | Same 18 directory steps, plus `lib/` (library, not a step) | All accounted for |
| User (`user/init.d/`) | 10, 12, 15, 20, 25, 30, 35, 36, 37, 38, 40, 60, 97, 98, 99 = **15** | Same 15 directory steps, plus `lib/` (library, not a step) | All accounted for |
| **Total executable steps** | **33** | **33** | Complete |
