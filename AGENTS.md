# AGENTS.md — bootstrap

Host provisioning for fresh Debian/Ubuntu cloud VPSes. Two tiers, each an
`init.sh` + `init.d/` numbered-step system:

| Tier | Runs as | Runner | Purpose |
|------|---------|--------|---------|
| root | root (via `sudo`) | `./init.sh` | Host provisioning: apt, packages, deploy user, groups, sudo, SSH hardening, ufw, fail2ban, Docker, KVM, CrowdSec |
| user | deploy user (NOT root) | `./user/init.sh` | Per-user tooling into `$HOME`: uv/Python, Go, Node, kilo CLI, direnv, scripts, central Caddy |

Privilege separation is strict and enforced: the root runner refuses non-root,
the user runner refuses root. A step that needs root belongs in `init.d/`;
a step that touches `$HOME` belongs in `user/init.d/`. Never mix.

Chat LLM sessions must never execute privilege escalation, even for an approved
change. Root-tier commands are manual operator actions; agents provide exact
commands, execution context, expected results, and non-privileged verification
where possible. Step 37's managed command denials are not a complete sandbox.

## Step format (`init.d/`)

```
init.d/
  NN-name.sh            # flat-file step (rare — only for single self-contained scripts)
  NN-name/              # directory step (the norm)
    run.sh              # entry point — REQUIRED
    run.macos.sh        # optional macOS variant — preferred over run.sh on Darwin
    .requires           # optional: one capability per line (see below)
    packages.txt        # supporting files: templates, lists, snippets, assets
    ...
  NN-name.disabled/     # .disabled suffix → always skipped by the runner
  lib/                  # shared helpers — NOT a step (no numeric prefix)
    conf.sh             #   unified config reader (both tiers source this)
    common.sh           #   root check + DEBIAN_FRONTEND/NEEDRESTART exports
                        #   + env_file_value (parsed repo-root .env reads)
    env.sh              #   EE_ROOT + toolchain version pins
    user.sh             #   require_deploy_user: DEPLOY_USER resolution for
                        #   steps that act on the deploy account
```

Rules:

- **Numeric prefix `NN-`** determines execution order. Leave gaps (01, 05, 10,
  20…) for future insertion.
- Directory steps run with `cd` into their own directory — reference
  supporting files via `"$(dirname "$0")/..."` or relative paths.
- Every step: `#!/usr/bin/env bash`, `set -euo pipefail`, **idempotent**,
  **non-interactive**. Root-tier steps source `../lib/common.sh` (enforces
  root + apt non-interactive); user-tier steps source `../lib/common.sh`
  (enforces non-root + loads config + exports version pins).
- Fail loudly: non-zero exit on error. The runner collects failures and
  reports them by name at the end.

macOS (Darwin) conventions:

- **No zsh scripts anywhere** — both runners stay bash (the host has bash
  5.3). zsh only matters as an *rc-file target* (`.zshrc`/`.zprofile`).
- Both runners require Bash 4.3 or newer before associative-array use. On fresh
  macOS, the operator explicitly invokes `"$(brew --prefix bash)/bin/bash"`.
  Child dispatch uses the selected interpreter; Homebrew privilege handoff
  preserves it and its PATH. Agents must not execute that handoff.
- Root tier on Darwin is intentionally tiny: a directory step runs **only**
  when it carries a `run.macos.sh` variant; every other step is skipped
  (user creation, sudoers, sshd/ufw/fail2ban/crowdsec/kvm/mdns/docker are
  server-only). Darwin variants are `05-packages/run.macos.sh` (baseline
  formulas/casks, with `gh` folded in) and gated `50-docker/run.macos.sh`
  (Docker CLI, Compose and Colima). No separate `59-gh-cli/run.macos.sh`.
- The **user tier** has no `run.macos.sh` files: steps dual-path in-step via
  `user/init.d/lib/os.sh` (`BOOTSTRAP_OS`, `sed_i` for BSD/GNU `sed -i`,
  `sha256_verify` with `shasum -a 256` fallback, `run_with_timeout` with
  `gtimeout`/no-timeout fallback).
- Do **not** rely on brew coreutils gnubin to paper over GNU-isms — its
  binaries are `g`-prefixed and it doesn't cover `sed`/`find`/`getent`.
  Make each affected step portable in place.

## `.requires` and `bootstrap.conf.yml`

Capabilities gate **provisioning, not runtime state** — disabling a
capability stops its steps from running but never uninstalls anything.

- A step with **no `.requires`** always runs.
- A step with `.requires` (one capability name per line, `#` comments and
  blank lines OK) runs only when **every** listed capability is `true`.
- Capabilities are defined in the `capabilities:` section of the conf file:

```yaml
# bootstrap.conf.yml  (gitignored — copy from example.bootstrap.conf.yml)
capabilities:
  docker: true      # 50-docker, 55-lazydocker
  caddy: true       # user/60-caddy (also requires docker → .requires lists both)
  kvm: false        # 57-kvm
  dev: false        # 06-playwright-deps + user/98-npm-shared, user/99-go-shared
  public: false     # 54-crowdsec (internet-facing hosts only)
```

- **Unlisted capabilities are disabled** (allowlist gating: a capability is
  enabled only when listed and set `true`, so a typo'd key or a newly
  introduced capability can never silently activate). Host confs should list
  every capability explicitly — `example.bootstrap.conf.yml` does. A missing
  conf file also disables everything, and versions default to `"latest"`.
- Config resolution: `<hostname>.conf.yml` (repo root) takes precedence over
  `bootstrap.conf.yml`. Both runners resolve the file the same way and export
  it as `BOOTSTRAP_CONFIG_FILE`, so step subshells that re-source `conf.sh`
  evaluate the identical capability set.
- Malformed/unreadable config is a failure before execution, not a capability
  skip. `.requires` returns enabled (0), disabled (1), or admission error (2);
  both runners collect admission errors and exit nonzero. The supported YAML
  subset uses two-space entries and plain/single/double-quoted scalars; duplicate
  sections/keys and ambiguous scalar forms are rejected.

Current capability map (verify against `*/.requires` files before editing):

| Capability | Gated steps |
|---|---|
| `docker` | `init.d/50-docker`, `init.d/55-lazydocker`, `user/init.d/50-docker-plugins`, `user/init.d/60-caddy` |
| `caddy` | `user/init.d/60-caddy` (with `docker`) |
| `kvm` | `init.d/57-kvm` |
| `dev` | `init.d/06-playwright-deps`, `user/init.d/98-npm-shared`, `user/init.d/99-go-shared` |
| `public` | `init.d/54-crowdsec` |
| `woodpecker` | `init.d/45-woodpecker-local` |

The conf file also has `versions:` (toolchain pins: uv, python, kilo, go,
node — `"latest"`, `"24"`, `"1.26"`, or `"1.26.4"`), `skills:` (npx skills
agent targets), `caddy:` (wildcard zone config), and `github:` (host
credential role for the access walk: `packages_write` / `source_rw`).
See `example.bootstrap.conf.yml` for the annotated template.

## Configuration & secrets

- Project-specific parameters come from **`.env`** at the repo root
  (gitignored). Nothing host-specific is
  hardcoded in steps.
- **`.env` never stores tokens or PATs.** The GitHub classic PATs live in
  `~/.config/gh/broadminde-*.token` (0600), managed by `github-access` — see
  `docs/adr/0001-github-pat-storage.md`.
- Required bootstrap-time parameters come from the environment or the
  repo-root `.env` (parsed via `env_file_value` in `init.d/lib/common.sh` —
  never shell-sourced). Putting them in `.env` instead of on the command
  line keeps secrets like `BOOTSTRAP_PASSWORD` out of the root shell
  history.
- No step currently generates host secret files; if one ever does, generate
  it in-step, write it outside the repo or under a gitignored `secrets/`
  (0700/0600), and never commit it.

## Runner CLI (both tiers, identical)

```bash
./init.sh              # all steps in numeric order
./init.sh --from 25    # step 25 onward
./init.sh 25           # only step 25   (also accepts "50-docker")
./init.sh --help
```

Selector semantics: numbers are compared numerically (`5` matches `05-…`);
a bare selector that matches no step is a hard error (a typo must never
become a full run or a silent no-op), as is any unrecognized argument or
a missing/non-numeric `--from` operand.

## Adding a new step

1. Pick the next free number; leave gaps.
2. Use the **directory format** (`NN-name/run.sh`) as soon as the step needs
   any supporting file — flat files only for truly self-contained scripts.
3. Write it idempotent and non-interactive; `set -euo pipefail`; fail loudly.
4. Root tier → `init.d/`, user tier → `user/init.d/`. If it needs root it's
   root-tier; if it touches `$HOME` it's user-tier. No exceptions.
5. Read parameters from the environment or repo-root `.env` (parsed via
   `env_file_value`); steps acting on the deploy account resolve it via
   `require_deploy_user` from `init.d/lib/user.sh`, never raw `SUDO_USER`.
6. Add `.requires` only if the step depends on an optional capability; add
   the capability flag to `example.bootstrap.conf.yml`, this file's table,
   **and every host conf** — an unlisted capability is disabled, so a new
   capability activates nowhere until each host opts in.

## Testing

No automated test suite — verify by running steps on a disposable VM.
Every step must be safe to re-run. Test both selectors:

```bash
sudo ./init.sh 50-docker     # single step
sudo ./init.sh --from 50     # resume from a point
```

## Conventions

- Steps and libs carry `shellcheck` annotations; keep them clean.
- Compare-before-write for any managed file (sudoers, profile blocks,
  Caddyfile); validate before activating (`visudo -c`, `sshd -t`).
- Supporting data files (`packages.txt`, `groups.txt`, `commands.txt`) are
  one-entry-per-line with `#` comments — prefer editing the data file over
  editing the script.
- The user tier's `lib/common.sh` provides `sync_dir_preserve()` for
  deploying file trees into `$HOME` without deleting user extras.
- `README.md` documents the system for humans; `docs/codemap.md` is a deeper
  architecture map. Keep both in sync when adding/removing steps or
  capabilities.
