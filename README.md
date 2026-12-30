# bootstrap

Host provisioning for fresh cloud VPSes.

This repo is split into **two tiers** that run in sequence:

| Tier   | Runs as | Runner               | Location                       |
|--------|---------|----------------------|--------------------------------|
| root   | root    | `./init.sh`          | top-level `bootstrap/`         |
| user   | user    | `./user/init.sh` | top-level `user/` |

The **root tier** turns a stock Debian/Ubuntu box into a deploy-ready
host: apt is updated, a baseline sysadmin toolset is installed, a
non-root deploy user is created with `sudo` membership, common dev/
ops packages are added, passwordless sudo is configured for
`systemctl` and `docker`, SSH is hardened, ufw is staged, fail2ban is
installed, and — depending on the capability flags set in
`bootstrap.conf.yml` — Docker CE, KVM, and CrowdSec are installed.

After the root tier finishes, log in as the deploy user and run the
**user tier** (`./user/init.sh`). It installs per-user
tooling under `$HOME`, with CLIs exposed through the user PATH — `uv`,
uv-managed CPython, Ruff when `dev` is enabled, the
`kilo` CLI, Go toolchain, Node.js, direnv, and wrappers for the
`llmdocs` and user scripts that ship in this repo — and, when the
`caddy` capability is enabled, installs context for the root-provisioned
central Caddy at `/opt/infra/caddy/`. The user tier is **not**
capability-gated as a whole; individual steps declare their own
`.requires`.

After both tiers finish, individual apps (e.g. `apps/<app>/` in
their own repository) take over and run their own `init.sh` as the
deploy user.

### Omnigent Coordinator And Runner

The `omnigent` capability, with prerequisite `docker`, selects root-tier
`15-python-runtime`, `25-node-runtime`, and `63-omnigent`. Steps 15/25 install immutable root-owned
uv/managed CPython and official Node distributions under `/opt/bootstrap/runtimes`,
then atomically publish validated root-owned `0644` `python.json`/`node.json`
selection records. These are data, never shell-sourced, and runtime steps never
control services. Step 63 requires an existing valid selection, independently
enforces CPython 3.12+, and never installs runtimes or invokes another numbered step.
Deploy-user steps 20/35, Ruff, nvm, developer npm tools, profiles, projects and
lockfiles remain unchanged; there is no OS Python replacement or global PATH change.
Step 15 prepares uv's validated empty root-owned Python lock as `0644` without
replacing its inode, and resolves managed minor-version aliases to canonical trees.
Foreign lock state and unsafe runtime contents still refuse.
Step 25 skips valid prerelease entries in the official Node index, selecting only
stable releases and requiring LTS for `latest`; malformed index entries still fail.
Step 25 also runs for independent `playwright` use without Docker or Python;
enabling Omnigent always requires Docker, even when Playwright is enabled too.

After reviewing fresh or partial new-layout state and taking backups, the operator
runs these commands **from the repository root**, never through an agent:

```bash
sudo apt-get install -y python3-yaml
sudo ./init.sh 15-python-runtime
sudo ./init.sh 25-node-runtime
sudo ./init.sh 63-omnigent
```

System Python/PyYAML is required for root configuration/input preflight; absent
`python3-yaml` currently makes step 63 fail with guidance before account/application
mutation, not install it from a service or user phase. Root `05-packages` also owns
this system dependency; the apt command above is an independent manual alternative.
A full `sudo ./init.sh`
orders 15 before 25 before 63 (with 38 between 25 and 63 when Playwright is enabled).
`sudo ./init.sh --from 25` omits step 15; a single
63 selector installs neither prerequisite. Missing selections require the explicit
15/25 commands above. Root 63 creates or strictly validates only the locked, nologin
native `omnigent-runner` account, installs bubblewrap, and snapshots the
selection for a scrubbed service-account phase. The runner owns `HOME/tools/python-FULL`
and `HOME/cli/node-vFULL` for private Omnigent tools/native CLIs and private caches.
Unit PATH is private CLI bin, private tool bin, immutable Node bin, immutable uv
bin, then system bins; `npm_config_prefix` is the private CLI prefix. Installed
root-owned helpers at `/usr/local/lib/bootstrap/omnigent` remove any service
dependency on the repository or human homes.

The coordinator is the official pinned container, not native `omnigent.service`.
Omitted `versions.omnigent` resolves the newest stable official release; an explicit
exact pin is honored. One resolved exact release selects both it and the runner package;
Step 63 resolves and verifies the official image for that release and host architecture;
`omnigent.image` is an optional verified digest override, not a required second pin.
No guessed image, independently unpinned runner upgrade or local-build fallback.
The historical verified amd64 0.27.0 digest and attestation identity are recorded in
[Linux deployment](omnigent/linux-deployment.md#release-and-ownership); the tracked
example intentionally omits the image override.

Step 63 owns protected `/opt/infra/omnigent` rendered config and persistent
SQLite/artifacts/accounts cookie state. Config is read-only mounted and explicitly
loaded through `OMNIGENT_CONFIG=/config/config.yaml`; persistent data is `/data`.
Coordinator inputs are provider-free/auth-only plus mandatory policies. Fresh
state is not adoption of the old `/var/lib/omnigent` database. Preserve old state
for reviewed rollback; never reset the new database/cookie material on rerun.
The native `omnigent-host.service` runs as `omnigent-runner` with private `0700`
`/var/lib/omnigent-runner`, protected config/data, explicit HOME/TMPDIR/PATH,
`ProtectHome=true`, `NoNewPrivileges=true`, `PrivateTmp=true`,
`ProtectSystem=strict`, `UMask=0077` and own-path-only `ReadWritePaths=`.
No native server tools, deploy-user units or lingering user manager are provisioned.
Foreign/legacy state refuses rather than being automatically adopted or repaired.

Root projects only `omnigent.providers`/`omnigent.inference` and whitelisted resolved
inputs from the pinned config and adjacent `.env` into the runner's protected
transient `config/.bootstrap-input.json`. Coordinator input contains only approved
server/auth values; runner input contains provider values only and rejects direct/aliased
admin references. Neither receives the host config path or full `.env`.
Private `config/env` remains application-owned; system-unit `EnvironmentFile=`
uses root-owned `0600` `runner.environment` under
`/var/lib/bootstrap-omnigent`, projected from the same trusted root inputs rather
than service-writable files. There is no Omnigent root prestart firewall gate.
Input snapshots and enrollment credential handoffs use identity-bound exit cleanup; unexpected
leftovers require operator review, not automatic overwrite. Root environment
files and application config/token state persist independently.
After server readiness, root separately projects only the existing admin-seed
username/password into a runner-owned `0600` transient enrollment handoff. The
helper logs in to the intended existing human application account (`luke` when
configured) with `issue_refresh: true`, without creating invites or accounts.
The password is never persisted in runner configuration or passed in argv/logs;
the handoff is removed before host startup. The human JWT/refresh grant and its
admin authority persist in private `data/auth_tokens.json`, expressly approved
by the user. Native children receive no enrollment password or admin seed env.
Matching grants and host ID are reused; existing cross-owner state refuses and
requires reviewed operator migration, never automatic reset/deletion. The Linux
service/session/child identity remains `omnigent-runner`. Connection verification
uses the human grant but does not prove normal web UI visibility/selectability;
see `omnigent/host-model.md#host-access-contract` for manual acceptance.

The runner phase also provisions its private-prefix native Codex CLI through
Omnigent's installation API, retaining compatible versions and refusing foreign
executable replacement. A fresh uncached Codex compatibility check is separate
from server health and worker connectivity. The native worker uses only its
protected provider environment, with no inline credentials, admin/unrelated
secrets or global `~/.codex` edits. Root restarts only the service whose
selected runtime/tool/provider/unit/helper or root-projected environment changed;
unchanged health-qualified reruns create no invites and do not restart either
service. A missing or mismatched activation receipt can require recovery restart
even when current-run installation reports no changes. Runtime-only changes do not touch active services
until explicit step 63. Keep old runtimes/private tool and CLI trees; application
and schema rollback requires review and backups, never automatic cleanup, account
reset, database moves or route deregistration. See
[`omnigent/linux-deployment.md`](omnigent/linux-deployment.md#native-runner)
for the contract and remaining operator acceptance.

Root-owned runner activation receipts under `/var/lib/bootstrap-omnigent` and
coordinator receipts under `/opt/infra/omnigent` retain restart intent after
interrupted updates; unit reload markers retain
daemon-reload intent. They record health-qualified desired state, not operator
acceptance, and are not cleanup targets.

The step installs the exact resolved runner PyPI package with uv, copy link mode,
selected managed CPython 3.12+, and no interpreter downloads or forced replacement.
An already validated matching private environment is reused without upgrading its
transitive dependencies; fresh or changed selections install separately.
Reuse requires an owned exact uv receipt, copy link mode, admitted entrypoint/link
targets and a matching CPython/package probe. A matching bootstrap attempt marker
admits validated receipt-less interrupted trees to retained quarantine and ordinary
retry, without executing partial code. Unmarked or unsafe partials and invalid
completed environments refuse. See [the recovery boundaries](omnigent/linux-deployment.md#native-runner).
Switching selected runtimes requires explicit step 63 to provision the private
application environment and restart only affected services.
Standalone mode binds `127.0.0.1:6767`; legacy wildcard/LAN binds are refused.
`omnigent.caddy.mode` supports `auto|disabled|required`; Caddy is conditional.
Integrated mode joins shared external `edge`, publishes no backend port and uses
one private `edge_tcp` route to `omnigent:8000`. Edge peers can reach the backend;
this shared-edge exposure is accepted, not Caddy-only isolation. Existing source
policy/TLS/DNS-01 and Caddy's edge-only static identity remain unchanged.
There are no Omnigent native INPUT/UFW registrations or root firewall gates;
unrelated native protection is preserved. Standalone uses only its private project
network, loopback publication and an operator SSH tunnel, with no Caddy base or
infrastructure registration. Invalid present inputs/conflicting retained state
refuse; existing mode/URL is not silently switched.

Step 60 retains `/opt/infra/compose.yaml`; step 63 owns coordinator fragments.
All Compose callers use one identical explicit file order with admitted operator
overrides, project `infra`, and target only `up -d --no-deps omnigent`. Never broadly
start/down the project. Caddy-only reruns must not activate Omnigent. Effective
config may contain secrets and is not log output; Compose success is not readiness.

Ordinary private registration keeps native route upstreams immutable and
deregistration leaves a tombstone. Explicit `caddy-route rebind-private` changes
only the upstream with an expected old identity, preserving private intent,
source policy, TLS and old native port reservations. Cutover requires separate
operator authorization and qualification; never directly edit registries,
tables or UFW rules. Preserve protected backups.
Optional manual old enrollment cleanup removes only tokens and config `host`, not
providers/workspaces; fresh enrollment may create a new ID, subsequent reruns must
preserve it. See [deployment](omnigent/linux-deployment.md) for exact commands,
entry points, rollback limits and unproven operator acceptance.
Offline tests: `bash init.d/63-omnigent/tests/test-provisioning.sh`.

Azure_Kimi and Azure_Claude support bootstrap-only `optional: true`: missing or
empty referenced inputs skip provider and harness, while invalid present config
fails. Skipped owned entries/env references are removed, installed CLIs retained.
Ready Kimi provisions owned private-prefix Pi; ready Claude emits `claude-native`.
The helper validates the owned Omnigent tool's Claude SDK bundle by explicit-path
version probe, then exposes its executable by symlink at owned private CLI
`bin/claude`. Foreign managed-slot occupants, selected-executable shadowing and
missing/incompatible bundles refuse; unrelated lower-priority CLIs are retained;
no vendor/global Claude installer runs. Tooling is runner-only. Native generic
anthropic providers use `base_url` and `apiKeyHelper` in protected
invocation settings, not global credential config. No first-party login is needed
on the credential-ready configured path. Live Azure auth headers and model
compatibility are not proven.

Step 63 also enforces a fixed server-wide `enforce_sandbox` baseline:
`linux_bwrap`, `allow_network: true`, persistent `write_paths: ['.']`, and empty
extra `read_paths`/`env_passthrough`. It preserves reviewed unrelated non-provider
config/policies and explicitly loads the rendered mount through `OMNIGENT_CONFIG`.
Docker is not the native execution sandbox.
The upstream merge retains other sandbox options; native internal grants,
default read visibility and supervisor/in-process MCP execution are separate
limits. No egress restrictions are added, but direct adapter network access is
not guaranteed. See [sandbox semantics and operator acceptance](omnigent/linux-deployment.md#mandatory-server-sandbox-baseline).

Approved scoped defaults keep `Azure_AI: default: true`, set Azure_Claude's
`default: anthropic` and Azure_Kimi's `default: pi`; Pi must not fall back to
Claude. The main native Claude picker is distinct from the `claude-sdk` agent.
Create new sessions explicitly selecting `Azure_Claude` and its deployment model,
or Pi and its Kimi shortlist. Required GPT and unconditional Codex provisioning
are unchanged. Operator step 63 and an idempotent rerun must verify the per-identity
links/PATHs, same connected human-owned local worker and these explicit
new-session choices; actual Pi/Claude model calls remain separate operator
acceptance. See `omnigent/provider-provisioning.md`.
Syntax/lint and this existing regression suite are offline checks only. Agents
never run privileged provisioning; the operator must run step 63 and rerun it,
then verify connection, visibility/selectability in the intended human account's
UI, and a session on the local host as Linux user `omnigent-runner`. Runner picker
patches do not prove the immutable coordinator web assets' behavior. The operator
reported successful step 63, an active runner with `SHELL=/bin/sh`, and a working
live UI prompt after the terminal startup fix. This qualifies that startup fix
only; full harness/provider coverage, sandbox/failure paths, persistence, rerun
and reboot remain unproven.

### Python tooling (20-python, 22-python-dev)

`20-python` always runs, independently of `dev`. It installs or updates uv
according to the existing version policy, then ensures **uv-managed CPython**.
Numeric major (`3`), major.minor (`3.13`), and exact (`3.13.2`) requests match
literal version components. An existing matching managed interpreter is reused;
a partial request does not trigger a patch upgrade. System Python does not
satisfy the check. For `latest`, resolve a stable CPython candidate from the
selected uv's catalog only after uv installation/update; fail clearly if none
is available, rather than using a hardcoded fresh-host fallback. Existing
environment-over-configuration precedence remains unchanged. Older managed
interpreters, system Python, and user-created executable links are not pruned.

`22-python-dev` requires **only `dev`** and installs **only Ruff**, in an
isolated uv tool environment under the deploy user's home. It requires uv and
an existing managed CPython matching the configured request; for `latest`, it
discovers an installed managed CPython after step 20. It passes that interpreter
explicitly with the equivalent of
`uv tool install --upgrade --python "$managed_python" --no-python-downloads ruff`.
It neither runs step 20 nor downloads Python or falls back to system Python.
Missing prerequisites fail with guidance to run `./user/init.sh 20-python`
from the repository root, including when step 20 failed earlier in a full run.

Ruff has **no version pin or configuration key**. Each enabled provisioning run
lets uv resolve the latest release compatible with the selected interpreter;
an already-current tool is not unnecessarily reinstalled. The unversioned
install request also replaces a previous uv tool pin. Changing Python series
requires rerunning 20 then 22 to bind Ruff to the selected interpreter.
Registry access is required: resolution, installation, and offline failures
remain visible and nonzero even if an older Ruff still works. An unrelated
executable collision fails rather than overwriting it with `--force`.

mypy, pytest, coverage, and project dependencies remain **project-owned**.
Bootstrap does not add pyright, install these tools into project `.venv`s, or
change project lockfiles. Disabling or omitting `dev` skips step 22's
provisioning; it does not uninstall existing Ruff or other development tools.

Manual validation, as the **non-root deploy user** from the repository root on
a disposable development host with `dev: true` (not a live bootstrap run):

```bash
./user/init.sh 20-python
./user/init.sh 22-python-dev
uv python list --only-installed --managed-python
uv tool list
ruff --version
ruff check --help
ruff format --help

# Repeat in the same order and compare the inventories/version.
./user/init.sh 20-python
./user/init.sh 22-python-dev
uv python list --only-installed --managed-python
uv tool list
ruff --version
```

Expect matching managed CPython to be reused and an already-current Ruff version
to remain unchanged. In an isolated fixture with `dev: false` or omitted, run
the step-22 selector and verify it is skipped while `uv tool list` and
`ruff --version` still show the existing tool. Use CLI and uv inventories for
validation, not imports through `uv run --no-project -- python`, which do not
verify isolated tools and can create an environment.

Focused regression tests use stubbed uv/network commands and a disposable home
under `${TMPDIR:-/tmp}`; they do not provision the host:

```bash
bash user/init.d/22-python-dev/tests/test-provisioning.sh
```

### Central Caddy (60-caddy)

When both `docker` and `caddy` capabilities are enabled, root-tier `60-caddy`
installs **one host Compose project**, `infra`, at `/opt/infra/compose.yaml`.
Caddy files live at `/opt/infra/caddy`, static assets at `/opt/infra/www`,
and the CLI is `/usr/local/bin/caddy-route`. The root-created `admins` group
is fully trusted with shared configuration and Docker access (root-equivalent).
User-tier `60-caddy-context` installs only per-user skills and context.
It listens on 80/443 and serves
TLS for every app on the host. App stacks register Caddyfile snippets
via `caddy-route`:

```bash
caddy-route register myapp ./myapp.caddy   # add a site
caddy-route deregister myapp               # public removal; private deny tombstone
caddy-route list --json                    # desired/effective status; nonzero on drift
```

Public snippets are canonical default-HTTPS443 DNS site blocks, with no redirects,
catchalls, alternate ports or imports. Hostname ownership and private endpoint
reservations are enforced, but trusted snippets are not a secret/file-root sandbox.
Global options, logging, CrowdSec and Admin API are owned centrally. Start the provisioned
stack explicitly with `cd /opt/infra && docker compose up -d caddy`; the
provisioning step never starts a stopped container. Caddy resumes its autosaved
configuration across restarts, while sealed `.route-state.json` is authoritative.
Legacy `routes.d/` files are retained/suppressed, not ongoing authority; changed
legacy bytes require migration. `list` also prints JSON and exits zero only for
effective state without pending transactions; corruption can fail without JSON.
Provisioning an existing stopped registry refuses before managed updates; start
and reconcile its current configuration first, or follow clean redeployment.

Full documentation: [docs/central-caddy.md](docs/central-caddy.md)

Wildcard zones are configured via the `caddy:` section of `bootstrap.conf.yml`
(`base_domain` + `wildcards` labels, with optional `host_wildcard: true` to add
`<host.hostname>.<base_domain>` and `*.<host.hostname>.<base_domain>`);
optional `caddy.acme_email` supplies the
ACME account contact directly to the Caddyfile, not `/opt/infra/.env`.
Wildcard snippets render only after acme-dns
registration; see [Wildcard zones](docs/central-caddy.md#wildcard-zones).

---

## Quick start

Fresh hosts provision in two phases. Step 10 — which creates the deploy
user — runs as **root** on the fresh VPS. Run the remaining root-tier
steps via `sudo` as the deploy user; they resolve `BOOTSTRAP_USER` from
the environment or `.env`, falling back to `SUDO_USER`.

```bash
# ---- Phase 1: as root on the freshly provisioned VPS ----
apt-get install -y git
git clone https://github.com/<your-org>/bootstrap.git /opt/bootstrap
cd /opt/bootstrap

# Configure capabilities for this host.
cp example.bootstrap.conf.yml bootstrap.conf.yml
# Edit bootstrap.conf.yml — set docker, caddy, kvm, dev, public to true/false.
$EDITOR bootstrap.conf.yml

# Provide the deploy-user parameters via .env (gitignored). Keeping the
# password in .env — instead of on the command line — keeps it out of
# root's shell history.
cat > .env <<'EOF'
BOOTSTRAP_USER=luke
# Optional: account password for sudo/console, not SSH authentication.
BOOTSTRAP_PASSWORD='…'
# Required for fresh-host hardening unless a usable key is already enrolled.
BOOTSTRAP_SSH_PUBKEY='ssh-ed25519 <your-public-key> you@your-workstation'
EOF
chmod 600 .env

./init.sh 10          # creates the deploy user (as root)
chown -R luke:luke /opt/bootstrap  # use the BOOTSTRAP_USER from .env

# ---- Phase 2: log out, log back in as the deploy user ----
cd /opt/bootstrap
sudo ./init.sh        # all remaining root-tier steps
cd user
./init.sh             # user tier

# ---- hand off to an app repo ----
cd ../<app>            # or wherever the app repo lives
./init.sh
```

### SSH policy rollout and recovery

Step 51 owns one file, `/etc/ssh/sshd_config.d/00-bootstrap-sshd.conf`.
It disables root, password, and keyboard-interactive SSH login immediately;
public-key login and TCP/agent forwarding remain enabled, with
`LoginGraceTime 20`. Account passwords from step 10 remain optional for
sudo/console only. Password-only account creation cannot satisfy step 51.
On a fresh host provide `BOOTSTRAP_SSH_PUBKEY`; on reruns usable existing
enrollment suffices without retaining bootstrap credentials. When step 10
adopts the invoking sudo account without an explicit `BOOTSTRAP_USER`, it
skips enrollment too. Set that account explicitly in `.env` and run step 10
when enrollment is needed. Step 51 checks actual keys and safe ownership and
permissions, rejects unsupported effective key paths and conflicting access
policy, and never changes the deploy home.
Its automatic contexts use numeric peer addresses and require `UseDNS no`
(OpenSSH's default). `UseDNS yes` is refused with guidance for operator
qualification rather than guessing hostname-dependent `Match Host` behavior.

Only legacy `60-auth.conf`, `61-hardening.conf`, `00-bootstrap-auth.conf`,
and `01-bootstrap-hardening.conf` bearing
`Managed by bootstrap/init.d/51-ssh-hardening` are automatically migrated.
Edits inside marked files are bootstrap-owned and can be replaced/removed.
Unmarked files, including `10-userlimit.conf` and `20-hardening.conf`, are
never automatically removed. The base `sshd_config`, Include ordering, and
unrelated Match blocks are not rewritten. Step 65's restricted
`Match User bmcluster` policy is separate and must remain byte-for-byte intact.

**All commands below are manual operator actions, never agent execution.**
First qualify on a disposable Debian/Ubuntu host with console access. Retain
an existing SSH session throughout. Substitute your actual client key, host,
deploy account and management connection addresses; do not paste placeholders.
From a separate management-client terminal, working directory `$HOME`, test:

```bash
ssh -i "$HOME/.ssh/id_ed25519" -o IdentitiesOnly=yes \
  -o PreferredAuthentications=publickey -o PasswordAuthentication=no \
  -o KbdInteractiveAuthentication=no -o ControlMaster=no -o ControlPath=none \
  deploy@HOST 'id -un'
```

Expected: a new connection prints the deploy username with no password or
keyboard-interactive fallback. An existing connection is not acceptance.

In the retained host session, working directory `/opt/bootstrap` (or your
repository root), create a root-only backup **outside** the included directory
and inspect any existing unmarked files in full:

```bash
backup="/root/bootstrap-sshd-backup-$(date -u +%Y%m%dT%H%M%SZ)"
sudo install -d -m 0700 "$backup"
sudo cp -a /etc/ssh/sshd_config /etc/ssh/sshd_config.d "$backup/"
printf 'Recovery backup: %s\n' "$backup"
sudo test ! -f /etc/ssh/sshd_config.d/10-userlimit.conf || sudo cat /etc/ssh/sshd_config.d/10-userlimit.conf
sudo test ! -f /etc/ssh/sshd_config.d/20-hardening.conf || sudo cat /etc/ssh/sshd_config.d/20-hardening.conf
sudo ./init.sh 51-ssh-hardening
sudo /usr/sbin/sshd -t
sudo stat -c '%U:%G %a %n' /etc/ssh/sshd_config.d/00-bootstrap-sshd.conf
```

Expected: successful validation; one managed file with `root:root 644`, owned
legacy files removed, unmarked files retained. Leave 10/20 present for this
first migration; if their full policy conflicts, stop and review rather than
rewriting unrelated configuration. Record the backup path for console recovery.
Use the actual management connection context, not just loopback:

```bash
deploy_user=deploy
read -r client_addr client_port server_addr server_port <<< "$SSH_CONNECTION"
client_host=CLIENT_HOSTNAME
context="host=$client_host,addr=$client_addr,laddr=$server_addr,lport=$server_port"
sudo /usr/sbin/sshd -T -C "user=$deploy_user,$context"
sudo /usr/sbin/sshd -T -C "user=root,$context"
if systemctl cat ssh.service >/dev/null 2>&1; then ssh_service=ssh.service; else ssh_service=sshd.service; fi
systemctl is-active "$ssh_service"
```

Set `client_host` to the hostname applicable to any `Match Host` policy. If
`SSH_CONNECTION` is unavailable (console), supply all four actual connection
fields manually before these checks. Expected deploy policy:
`pubkeyauthentication yes`, `passwordauthentication no`,
`kbdinteractiveauthentication no`, `permitrootlogin no`, `usepam yes`,
`allowtcpforwarding yes`, `allowagentforwarding yes`, `x11forwarding no`,
`clientalivecountmax 2`, `loglevel VERBOSE`, `maxauthtries 5`, `maxsessions 3`,
`tcpkeepalive no`, `logingracetime 20`; root must have `permitrootlogin no`.
Check AuthenticationMethods and account access restrictions too. Expected
service state: `active`. Neither these contexts nor offline tests exhaust all
possible Match contexts or prove authentication.

Repeat the separate-client fresh-login command before closing any session.
Only after confirming every custom directive in the backed-up unmarked 10/20
files is covered or intentionally retired, manually remove **only those two**:

```bash
# Same retained host shell, repository root; backup and ssh_service remain set.
sudo rm -f /etc/ssh/sshd_config.d/10-userlimit.conf /etc/ssh/sshd_config.d/20-hardening.conf
sudo /usr/sbin/sshd -t && sudo systemctl reload "$ssh_service"
systemctl is-active "$ssh_service"
sudo /usr/sbin/sshd -T -C "user=$deploy_user,$context"
sudo /usr/sbin/sshd -T -C "user=root,$context"
sudo ./init.sh 51-ssh-hardening
```

Expected: validation and reload succeed, service stays active, effective policy
is unchanged, another fresh client login succeeds, and the rerun reports no
managed changes or reload. Do not delete cloud-init or unrelated drop-ins.
On the disposable host only, also run `sudo ./init.sh --from 51` from the
repository root with its configured capabilities. If cluster is enabled, check
`sudo /usr/sbin/sshd -T -C "user=bmcluster,$context"` against the separate
restrictions in [docs/cluster.md](docs/cluster.md), and verify its base-config
block is unchanged. Never broadly resume production merely to test a selector.

On any acceptance failure, keep the original session open. Step 51 retains
transaction rollback through reload and health checks, but multi-file migration
is not crash-proof. Rollback restores contents, ownership, modes and saved
timestamps; filesystem change-time/history is not reversible. A failed rollback requires operator recovery; do not assume
the active daemon matches disk. From the retained shell, or a provider console
root shell if SSH/rollback activation fails, working directory `/opt/bootstrap`,
restore the exact pre-rollout configuration (no concurrent SSH edits may be
discarded without review). Run recovery commands one at a time and stop on
any failure; in particular, do not move the live directory unless both backup
checks succeed:

```bash
# Set to the recorded path, not a new timestamp.
backup=/root/bootstrap-sshd-backup-RECORDED_TIMESTAMP
sudo test -f "$backup/sshd_config" && sudo test -d "$backup/sshd_config.d"
# Move the failed directory outside Include; preserve it for diagnosis.
failed="/root/bootstrap-sshd-failed-$(date -u +%Y%m%dT%H%M%SZ)"
sudo mv /etc/ssh/sshd_config.d "$failed"
sudo cp -a "$backup/sshd_config.d" /etc/ssh/sshd_config.d
sudo cp -a "$backup/sshd_config" /etc/ssh/sshd_config
sudo /usr/sbin/sshd -t && sudo systemctl reload "$ssh_service"
systemctl is-active "$ssh_service"
```

At a root console omit `sudo` and reselect `ssh_service` using the earlier
service-selection command. Expected: exact prior files/metadata restored,
syntax valid, selected service active, and a new client connection works under
the prior policy. If validation/reload fails, retain console access and both
backup directories; inspect service errors with `journalctl -u "$ssh_service"`
and correct the restored configuration before another reload. Do not restart
sshd or close the retained session as a substitute for fresh-login acceptance.

Run a single step (e.g. just Docker):

```bash
sudo ./init.sh 50-docker
```

Run everything from a chosen point onward:

```bash
sudo ./init.sh --from 30
```

`./init.sh --help` lists the `--from <NN>` and `<NN>` selectors.
Both runners accept the same selectors.

---

## Post-bootstrap credential setup

The root tier installs `gh`, but authentication and host credentials remain
per-user and interactive. After both bootstrap tiers complete, run:

```bash
~/scripts/bootstrap-access
```

It takes no arguments: it reads the active `bootstrap.conf.yml` (or
`<hostname>.conf.yml`), works out which capabilities are enabled, and walks
each one that needs interactive credentials:

- **gh login** — whenever any enabled stage needs `gh` (today: `dev`).
- **dev** — read-only `go-shared`/`frontend-shared` deploy keys registered via
  the GitHub API, the GitHub Packages classic PAT (validated and stored in
  `~/.config/gh/broadminde-packages.token`, then written to `~/.npmrc` by
  `98-npm-shared`), and the
  optional source RW PAT (`repo`, `workflow`). Credential breadth comes from
  the conf's `github:` section: `packages_write: true` collects
  `write:packages` on publish hosts, `source_rw: true` collects the source RW
  PAT — the walk reads the conf instead of asking per run.
- **caddy** — checks the optional `caddy.acme_email` contact in the selected
  bootstrap conf without prompting or writing `/opt/infra/.env`, plus acme-dns
  account registration when `caddy.wildcards` declares zone labels (prints the
  `_acme-challenge` CNAMEs to add to DNS).

`docker`, `kvm`, and `public` need no interactive credentials (the CrowdSec
bouncer key is generated non-interactively by `60-caddy`), so on a host with
only those enabled the script reports that and exits. Every stage verifies
current state before prompting, so re-running is safe and idempotent.

The stages are also runnable individually — see below.

## GitHub private access

The GitHub stages of `bootstrap-access` delegate to the `github-access`
helper, which is also the standalone entry point when you want to redo one
piece:

```bash
~/scripts/github-access setup
```

The normal setup authenticates `gh`, asks `99-go-shared` to create/register
read-only `go-shared` and `frontend-shared` deploy keys through the GitHub API,
and configures a package-registry PAT through `98-npm-shared`.

Credentials are intentionally split by blast radius:

| Credential | Where it lives | Minimum permissions | Purpose |
|---|---|---|---|
| Operator `gh` auth | gh credential store | gh defaults | Human issue/PR/API workflows |
| Per-repo deploy keys | `~/.ssh/` | read-only | Source fetches for shared repos |
| `BROADMINDE_PACKAGES_TOKEN` | `~/.config/gh/broadminde-packages.token` → `~/.npmrc` and, on Docker hosts, `~/.docker/config.json` | `read:packages` | npm package access and private GHCR image pulls |
| `BROADMINDE_PACKAGES_TOKEN` on publish hosts | Same token file and client configs | `read:packages`, `write:packages` | Publish npm packages and GHCR images |
| `BROADMINDE_SOURCE_RW_TOKEN` | `~/.config/gh/broadminde-source-rw.token` | `repo`, `workflow` | CI/source updates, pushes, issues, and PRs |

The classic PATs live in dedicated mode-0600 files under `~/.config/gh/`,
never in the bootstrap checkout — see `docs/adr/0001-github-pat-storage.md`.
Legacy `bootstrap/.env` entries are migrated on the next `github-access` run.

GitHub Packages' npm registry requires a classic PAT. `gh` cannot mint a
separate PAT, and its broader OAuth token is not copied into `~/.npmrc`. If the
organization enforces SSO, authorize each new PAT for `broadminde-org` after
creating it.

For a RW update/test host such as a CI control host, run:

```bash
~/scripts/github-access setup --ci
```

That requests a package token with `write:packages` and a separate source RW
token with `repo` and `workflow`.

Useful follow-ups:

```bash
~/scripts/github-access status
~/scripts/github-access deploy-keys
~/scripts/github-access packages          # read:packages
~/scripts/github-access packages --write  # read:packages + write:packages
~/scripts/github-access source-rw         # repo + workflow
~/scripts/github-access clear source-rw   # remove a stored token
~/scripts/github-access clear --all       # remove both stored tokens
```

---

## Configuration (`bootstrap.conf.yml`)

`bootstrap.conf.yml` is a single file with sections: `capabilities:` (which
provisioning steps run), `versions:` (which toolchain versions to install),
`skills:` (which agent targets receive npx-installed skills), `caddy:`
(wildcard zone `base_domain`, `wildcards` labels and optional `acme_email`),
`ufw:` (explicit `mgmt_ssh_cidr` source policy), `github:` (host
credential role for the access walk), `portal:` (the central-Caddy Portal
mode, `dev` or `image`), and `cluster:` (opt-in release trust and private
listener settings). The Caddy discovery file publishes the effective
`base_domain` and `portal_mode` so app repositories consume one runtime
contract instead of parsing bootstrap configuration.

Step 52 reads `ufw.mgmt_ssh_cidr` from the selected conf, not `MGMT_SSH_CIDR`
in the environment or repo-root `.env`. Missing/empty/invalid values fail before
system changes. An explicit `0.0.0.0/0` delegates SSH restriction to trusted
upstream/cloud firewall policy; verify that policy for every public address
family. Changing the CIDR adds an allowance and does not remove existing SSH
allow rules; review those separately as an operator.

### Capability flags

Each step in `init.d/` may declare required capabilities via a `.requires` file;
steps without one always run. A step is skipped when its selecting capability
is disabled. For multiple entries, list prerequisites first and the selecting
feature last (e.g. `docker`, then `caddy`): enabling the feature without its
prerequisites fails before any step runs.

| Capability | Steps gated | Default |
|---|---|---|
| `caddy` | root-tier 60-caddy + user-tier 60-caddy-context | `true` |
| `docker` | root-tier 15-python-runtime, Omnigent use of 25-node-runtime, 50-docker, 55-lazydocker, 60-caddy, 63-omnigent + user-tier 60-caddy-context | `true` |
| `kvm` | 57-kvm | `false` |
| `dev` | user-tier 22-python-dev, 25-go, 97-gh-auth-instructions, 98-npm-shared + 99-go-shared | `false` |
| `playwright` | root-tier 25-node-runtime (OR omnigent), 38-playwright; independent of dev/docker/omnigent | `false` |
| `public` | 54-crowdsec | `false` |
| `cluster` | 65-bmcluster (preparation only; no Docker/Go dependency) | `false` |
| `omnigent` | root-tier 15-python-runtime, 25-node-runtime, 63-omnigent (all require docker; immutable runner runtimes, official coordinator container, native runner) | `false` |
| `woodpecker` | RETIRED — 45-woodpecker-local.disabled (local agent runs as deploy user via ci repo) | `false` |

Always-run root-tier steps (no `.requires`): 01-hostname, 02-apt, 05-packages, 10-user,
20-groups, 30-sudo, 40-profile, 51-ssh-hardening, 52-ufw,
53-fail2ban, 56-ssh-client, 58-mdns, 59-gh-cli, 62-firewall-rule. Step 25 has an
internal `playwright OR omnigent` guard, not an unconditional install or a change
to general `.requires` AND semantics. Step 62 installs
root-owned app policy tooling and, with running central Caddy or an existing
registry, initializes/reconciles the registry and enables its reconciliation and
inspection units. Fresh non-Caddy hosts defer registry activation rather than
sealing an absent caller identity. Installation or convergence is not backend
activation or proof of packet-path enforcement. The user tier always runs;
per-step gating applies (e.g. 22-python-dev requires only `dev`, while 20-python
is unconditional; 60-caddy-context requires `docker` + `caddy`).

Capabilities are an allowlist: a capability is enabled only when it is listed
and set to `true`. Unlisted capabilities are disabled; host confs can omit
disabled features. `example.bootstrap.conf.yml` defines the valid names. Both
runners reject missing configs or `capabilities:` blocks, unknown/duplicate
names, malformed entries, and unknown active `.requires` names before running
any steps. Other sections (`versions`, `skills`, `caddy`, `github`, `portal`, `cluster`)
remain optional and retain their existing defaults.

The `ufw` section is required when step 52 is selected; its SSH source CIDR
has no environment or `.env` fallback.

A hostname-specific override (`<hostname>.conf.yml` in the repo root) takes
precedence over `bootstrap.conf.yml` when present. Both tiers resolve it the
same way: each runner selects the file and exports it as
`BOOTSTRAP_CONFIG_FILE`, and step subshells that re-source `conf.sh` honor
that export — so root-tier gating and user-tier steps (e.g. 60-caddy-context's
`public` check) never evaluate different capability sets.

### Native IPv6 Ingress Policy

Docker's native published-port DNAT normally uses FORWARD, not host INPUT.
IPv6 host listeners/userland proxies can use INPUT instead. Root step `52-ufw`
does not add HTTPS INPUT rules merely to duplicate Docker publications. Verify
IPv4/IPv6 ban-chain ordering and enforcement on the actual traffic paths through
the existing `53-fail2ban` and `54-crowdsec` owners; UFW INPUT bans alone do not
prove protection of Docker DNAT. Caddy's HTTP bouncer does not protect STUN UDP.

Normal step `53-fail2ban` provisioning manages SSH only, retaining its UFW action.
The operator-only `--ban-policy-only` mode supports existing HTTP jails without
reintroducing them into normal provisioning. Each such HTTP jail keeps UFW and adds one
DOCKER-USER DROP action, restricted to TCP on its configured `port` (bootstrap
default 443). Port matching sees the post-DNAT container port; verify the mapping before
changing published ports. There is no extra Fail2ban FORWARD-wide or UDP/STUN
action. Packets accepted earlier on `wt0` bypass this Docker action, and a
packet-source ban cannot enforce a proxy-reported client address when those
addresses differ. Detection remains HTTP-log based. Step
`54-crowdsec` uses the bouncer's supported `.yaml.local` overlay to select INPUT,
FORWARD and, when both Docker ban chains exist, DOCKER-USER in both families.
Hosts without Docker ban chains use the tracked host-only overlay; a
single-family Docker ban chain is rejected. FORWARD covers earlier overlay accepts;
DOCKER-USER retains a ban path if Docker later prepends its forwarding jumps.
No existing NetBird, Docker, SSH, ICMPv6 or LAPI allowance is rewritten.

The tracked templates are `53-fail2ban/forward-bans.local`,
`54-crowdsec/firewall-bouncer.yaml.local` and
`54-crowdsec/firewall-bouncer-host.yaml.local` under `init.d/`. Different existing
destination files are refused rather than overwriting local values/extras, except
step 53 can upgrade the exact previously deployed two-hook template identified
by its pinned SHA-256. The existing destination filename is retained. Local edits
or extras do not match that identity and are preserved for operator review.
The primary bouncer file and its exact credentials remain unchanged. Step 54
installs the distro `python3-yaml` parser for secret-screened YAML validation.
Do not use the bouncer's `-t` against a live installation: version 0.0.36
initializes and cleans up firewall state even in test mode.

After disposable-host qualification (or an explicit operator-authorized bypass)
and root-policy application/recovery
approval, the operator can apply only these policies from the bootstrap root:

```bash
sudo bash init.d/53-fail2ban/run.sh --ban-policy-only
sudo bash init.d/54-crowdsec/run.sh --ban-policy-only
```

These commands require the installed services and active UFW. Step 53 validates
the installed configuration and, when changed or not active, restarts only the
HTTP jails without `--unban`, then asserts `ufw` and `docker` actions are present
and the obsolete `forward` action is absent. Ordinary reload in the installed
Fail2ban 1.1.0 was reproduced discarding newly added actions. An unchanged,
already-active policy requires no jail restart. Verify restoration of existing
unexpired HTTP bans after a restart; SSH and the daemon are not restarted. Step 54 restarts
only the firewall bouncer when installing its overlay; decision hydration can
leave a transient protection gap. Neither runs apt, edits UFW defaults/LAPI,
restarts Docker/Caddy/Management/relay, or performs network migration. Presence
of ban jumps is not proof of ordering or enforcement: verify both families before
Docker/overlay accepts, existing decision hydration and controlled bans from a
test source, never the operator's source. Recheck after other firewall writers.

Before application, record whether each destination was absent and identify any
pre-existing local override. Qualify apply/rerun and recovery on a disposable
host unless the operator explicitly waives that test under AGENTS.md. Under
separate root recovery approval, if an originally absent destination
now matches its exact tracked template, remove only that generated file and
reconcile the same HTTP jails or restart the bouncer as appropriate. Never remove
a pre-existing/local-edited file or change credentials to force recovery.
Reverting forwarding bans restores the known enforcement gap and blocks network
migration/relay activation until policy is safe again.

Offline policy/detection checks: `python3 init.d/lib/test_ban_policy.py` (requires
installed fail2ban and distro PyYAML); these never call a live firewall or daemon.

Before migration, confirm the intended exposure of existing IPv6 publications
and obtain site-owner authorization contracts for private sites on shared Caddy.
Public API success or unchanged route files do not prove private-site safety.
Required host-policy changes must be operator-applied before unsafe native
ingress is exposed. No blanket INPUT/FORWARD accepts or competing firewall owner.

Step `50-docker` already provisions IPv6, ip6tables, userland proxy and kernel
forwarding; inspect applied settings rather than restarting the daemon merely to
reapply them. Native STUN remains a separately approved app activation after the
network checkpoint. Verify exact UDP publications and FORWARD/NAT counters and
use an independent IPv6 STUN executor: UDP6-to-IPv4 proxy responses are not proof
of native IPv6 mapped addresses. Historical host work is retained in
`_plans/NETBIRD_DUAL_STACK_PLAN.md`; it is not a current execution queue.

### Edge Network Ownership

Root step `50-docker` creates or validates `edge`, using a non-overlapping IPv4
subnet rather than pinned host-specific addressing. Root step `60-caddy` consumes
that network; user step `60-caddy-context` installs context only. Existing
incompatible networks are rejected and left unchanged. Bootstrap does not provide edge migration or
rollback tooling. Verify firewall enforcement and application authorization on
both address families before exposing services.

### Shared project script configuration

Shared `dev` and `build` source project-root `.env` files as trusted Bash, so
custom command values can use shell syntax. Docker Compose uses dotenv
interpolation semantics, not Bash. Values shared with Compose should use the
portable dotenv subset; do not assume Bash expansion or command substitution
works in Compose. The `stack` wrapper should not add a third incompatible
parser. Never log secrets or place secret values in reports or other result
artifacts.

All shared-script variables added or standardized by the script consolidation
are listed here. Unset values preserve the prior behavior. Examples show
project-local `.env` values, not repository defaults:

| Variable | Default and behavior | Example |
|---|---|---|
| `FRONTEND_DEV_HOST` | `::`; dual-stack Vite bind default (pre-existing behavior) | `127.0.0.1` |
| `FRONTEND_PORT` | Unset; auto-parse and export Vite's selected port. A configured value is passed as a strict port. | `5173` |
| `FRONTEND_HMR_HOST` | Unset; leaves project HMR behavior unchanged | `portal.dev.example.net` |
| `FRONTEND_HMR_PROTOCOL` | Unset; leaves project HMR behavior unchanged | `wss` |
| `FRONTEND_HMR_CLIENT_PORT` | Unset; leaves project HMR behavior unchanged | `443` |
| `DEV_CADDY_HOST_PREFIX` | Unset; does not inspect central Caddy config; when set derives an HMR host if none is explicit | `portal.dev` |
| `CI_TEST_GO_DIR` | `.`; root-level Go detection | `backend` |
| `CI_TEST_NODE_DIR` | `.`; root-level Node detection | `frontend` |
| `CI_TEST_PYTHON_DIR` | `.`; root-level Python detection | `python` |
| `CI_TEST_NODE_CHECK_SCRIPT` | `check`; required when Node directory/script configuration is enabled, otherwise prior detection applies | `lint` |
| `CI_TEST_NODE_BUILD_SCRIPT` | `build`; required when Node directory/script configuration is enabled, otherwise prior optional-build behavior applies | `build:ci` |
| `CI_TEST_NODE_E2E_SCRIPT` | `test:e2e`; configured E2E script is required with `--e2e`, while unconfigured projects retain the root-level optional step | `test:browser` |
| `BUILD_SWAG_VERSION` | Unset; use the pre-existing Swagger executable resolution | `v1.16.4` |
| `BUILD_SWAG_DIR` | `backend`; Swagger working directory | `api` |
| `BUILD_SWAG_MAIN` | `main.go`; Swagger entry point | `cmd/server.go` |
| `BUILD_SWAG_OUTPUT` | `docs/swagger`; generated output directory | `api/openapi` |
| `BUILD_SWAG_PARSE_DEPENDENCY` | `true`; preserves existing dependency parsing | `false` |
| `BUILD_SWAG_PARSE_INTERNAL` | `true`; preserves existing internal parsing | `false` |
| `BUILD_SWAG_REQUIRED_PATHS` | Empty; no required path validation. Multiple exact paths are comma-separated. | `/api/health,/api/config` |
| `BUILD_GENERATE_STRICT` | `false`; preserves compatibility behavior for generation failures | `true` |
| `IMAGE_ALIAS_TAGS` | Empty; no alias tags. Multiple Docker tags are comma-separated. | `main,stable` |

`stack config` displays the effective Compose configuration using the wrapper's
resolved files and profiles, and forwards Compose config flags. Its output can
contain interpolated secrets; keep it out of logs and result artifacts.

Capabilities gate **provisioning, not runtime state**: disabling one stops its
steps from running but never undeploys anything already installed (e.g.
`caddy: false` leaves a running central Caddy holding 80/443 — see
[docs/central-caddy.md](docs/central-caddy.md) for teardown).

### Version pins

The `versions:` section sets the toolchain and central Caddy version.
Set a tool to `"latest"` to auto-resolve the newest stable release at install
time, or pin an exact version string. Caddy defaults to `"latest"` when omitted;
its resolved version is saved in `/opt/infra/.env` for subsequent Compose runs.
Python, Go, and Node also accept numeric major and major.minor requests.
For Python, a matching installed managed interpreter satisfies a partial
request without a patch upgrade; `latest` uses uv's catalog after uv setup.
Ruff is deliberately outside `versions:` and upgrades unpinned via uv.

Shared root runtimes use real `EE_UV_VERSION`/`EE_PYTHON_VERSION`/`EE_NODE_VERSION`
environment overrides before the runner-selected conf, then `latest`. Python uses
the selected uv's stable CPython catalog with no guessed fallback; exact/partial
requests reuse matching managed interpreters without incidental patch upgrades.
Shared Node `latest` means the newest stable release actually marked LTS in the
official index, not simply the newest Node release. Exact/partial pins remain
supported. This does not change the user-tier nvm installer's version policy.

| Tool | Env var | Description |
|---|---|---|
| `uv` | `EE_UV_VERSION` | Astral uv Python package manager |
| `python` | `EE_PYTHON_VERSION` | Managed CPython via uv; numeric major/minor/exact or `latest` |
| `kilo` | `KILO_VERSION` | Kilo CLI binary |
| `go` | `EE_GO_VERSION` | Go toolchain |
| `node` | `EE_NODE_VERSION` | User Node.js via nvm; immutable official Node for root shared runtimes |
| `caddy` | `CADDY_VERSION` | Central Caddy builder, binary, and runtime (exact version or `"latest"`) |
| `bmcluster` | None | YAML `versions.bmcluster`: exact signed prebuilt release tag (required only when `cluster: true`; no latest fallback) |
| `omnigent` | None | YAML `versions.omnigent`: explicit exact pin or, when omitted, newest stable official release; same resolved coordinator/runner release |
| `playwright` | None | YAML `versions.playwright`: explicit exact test CLI/browser pin or, when omitted, newest stable official npm release |
| `playwright_mcp` | None | YAML `versions.playwright_mcp`: explicit exact official MCP/engine pin or, when omitted, its newest stable official npm release; no fixed CLI/MCP pair |

### Cluster host preparation

The opt-in root-tier `65-bmcluster` prepares a password-locked, no-sudo,
no-Docker service account and private system state after verifying a pinned
architecture-specific binary against a signed SHA256 manifest. The publisher
key is operator-provisioned out of band. The unit is installed **disabled**
and requires a separate activation marker; sshd enforces a forced deny for
the account, and the UFW rule is deny-only. It does not initialize or join a
cluster, open multicast or control ingress, or change Avahi. The cluster
executable has locally tested operator-socket and SSH-dispatcher paths, but
neither the service nor cluster-managed SSH is live. A real signed release,
two-host privilege checks and operator review remain prerequisites; opted-in
hosts must supply their own gitignored conf after review. The service owns
`/var/lib/bmcluster/state/sshcontrol/{id_ed25519,ssh_host_ed25519_key,binding.json,authorized_keys,known_hosts}`;
bootstrap never creates or activates these SSH files. See the exact ownership,
sshd handoff and enablement order in [docs/cluster.md](docs/cluster.md) before
preparing any host. Existing live Caddy/container stacks are not affected.

### GitHub credential role

The `github:` section is read by `bootstrap-access`. Development hosts
configure package access automatically; Docker-only hosts can opt in to private
GHCR pull access. It declares host credential breadth — no init.d step is gated on
it, and flipping a key never mints a token by itself; the walk validates (or
re-collects) the stored classic PATs to match.

```yaml
github:
  packages_read: false  # true on Docker hosts that pull private GHCR images
  packages_write: false  # true on publish hosts → PAT gains write:packages
  source_rw: false       # true on push/PR hosts → collects repo,workflow PAT
```

`packages_read` and `packages_write` default to `false` when unlisted. A dev
host gets package access automatically; a Docker-only host must set
`packages_read: true` to configure private GHCR pulls. Set `packages_write: true`
on publish hosts to require `write:packages`; Docker hosts also configure GHCR
auth and dev hosts configure npm auth. To widen an existing host, change the
role and re-run `~/scripts/bootstrap-access`. Docker credentials are stored in
`~/.docker/config.json` with mode 0600 (unless Docker uses an external credential
helper).

### Example configurations

**Full public app server** (Docker + Central Caddy + CrowdSec + shared Playwright):
```yaml
capabilities:
  docker: true
  caddy: true
  kvm: false
  dev: true
  public: true
  playwright: true

versions:
  playwright: "1.66.1"
  playwright_mcp: "0.0.88"
```

**Public app server** (Docker + CrowdSec, no VMs, no browser-test deps):
```yaml
capabilities:
  docker: true
  caddy: true
  kvm: false
  dev: false
  public: true
```

**Internal build server** (Docker + KVM + shared Playwright, pinned versions, no edge proxy):
```yaml
capabilities:
  docker: true
  caddy: false
  kvm: true
  dev: true
  public: false
  playwright: true

versions:
  uv: "latest"
  python: "3.13"
  kilo: "latest"
  go: "1.26.4"
  node: "24.5.0"
  playwright: "1.66.1"
  playwright_mcp: "0.0.88"
```

**Minimal private host** (bare baseline, no Docker, no extras):
```yaml
capabilities:
  docker: false
  caddy: false
  kvm: false
  dev: false
  public: false
```

---

## Layout

```
bootstrap/
├── bootstrap.conf.yml                # capability flags + toolchain version pins (copy from example)
├── example.bootstrap.conf.yml        # template — unconfigured
├── init.sh                           # ROOT-tier runner — picks up init.d/<NN>-* as root
├── init.d/
│   ├── lib/
│   │   ├── env.sh                    # sets EE_ROOT=bootstrap, toolchain version pins
│   │   ├── common.sh                 # root check + DEBIAN_FRONTEND / NEEDRESTART_MODE exports
│   │   ├── conf.sh                   # unified config reader: load_conf, cap_enabled, step_requires_caps, get_pinned_version
│   │   └── runtime.py                # import-safe shared runtime record/version validation
│   ├── 01-hostname/                  # optional host.hostname from config
│   ├── 02-apt-update-upgrade/        # apt-get update + upgrade -y
│   ├── 05-packages/                  # git, curl, wget, vim, htop, unzip, ca-certificates, sudo,
│   │   └── packages.txt              #   gnupg, gettext-base, jq, openssl, direnv, build-essential
│   ├── 06-playwright-deps.disabled/  # RETIRED: root 38 owns shared browser dependencies
│   ├── 10-create-deploy-user/        # useradd + chpasswd + sudo group + SSH key enrollment (idempotent)
│   ├── 15-python-runtime/            # immutable root uv/managed CPython + python.json (docker + omnigent)
│   ├── 20-groups/                    # DEPLOY_USER → groups from groups.txt
│   │   └── groups.txt                # adm, docker, sudo, systemd-journal, kvm, libvirt
│   ├── 25-node-runtime/              # immutable official Node + node.json (playwright OR omnigent)
│   ├── 30-passwordless-sudo/         # writes /etc/sudoers.d/99-<user>-passwordless (visudo-checked first)
│   │   ├── commands.txt              # verb-scoped systemctl, exact cscli bouncer cmds, maintenance wrappers
│   │   └── wrappers/                 # root-owned /usr/local/sbin helpers (drop-caches, prune-text-logs)
│   ├── 38-playwright/                # shared pinned test CLI/MCP + browsers (playwright only)
│   ├── 40-profile/                   # writes bootstrap-managed PATH block to the deploy user's .profile
│   │   └── profile.snippet           # idempotent ~/.local/bin + ~/.kilo/bin PATH block
│   ├── 45-woodpecker-local.disabled/ # RETIRED: local agent runs as deploy user via ci/init.d/20-agent-local
│   ├── 50-docker/                    # installs Docker CE + Compose plugin, merges daemon.json
│   ├── 51-ssh-hardening/             # one 00-bootstrap-sshd.conf; key-only SSH, validated changed-only reload + rollback
│   ├── 52-ufw/                       # ufw staging + gated enable (ufw.mgmt_ssh_cidr in bootstrap conf)
│   ├── 53-fail2ban/                  # fail2ban with SSH-only managed jail
│   ├── 54-crowdsec/                  # gateway-bound LAPI + edge-only INPUT guard + bouncer
│   ├── 55-lazydocker/                # drops lazydocker into the deploy user's ~/.local/bin/
│   ├── 56-ssh-client/                # SSH client defaults + ControlMaster cleanup
│   ├── 57-kvm/                       # qemu-kvm, libvirt, virtinst, bridge-utils
│   ├── 58-mdns/                      # mDNS via nsswitch + private-interface Avahi config
│   ├── 59-gh-cli/                    # GitHub CLI from the official signed APT repository
│   ├── 60-caddy/                     # single /opt/infra host Compose project, root:admins
│   ├── 62-firewall-rule/             # root-owned app policy registry and owned inet nftables protection
│   ├── 63-omnigent/                  # official coordinator container + native runner (docker + omnigent)
│   └── 65-bmcluster/                 # signed prebuilt release, locked account, disabled unit (cluster-gated)
├── user/                   # USER-tier — runs as the deploy user, not as root
│   ├── init.sh                       # user-tier runner — refuses root
│   ├── init.d/
│   │   ├── lib/
│   │   │   └── common.sh             # non-root check + sources conf.sh, exports version pins
│   │   ├── 10-llmdocs/               # installs `llmdocs` wrapper at $HOME/.local/bin/
│   │   ├── 12-bashrc/                # user toolchain PATH before ~/.bashrc's non-interactive guard
│   │   ├── 15-direnv/                # direnv bashrc hook + profile-level direnvrc scaffold
│   │   ├── 20-python/                # unconditional uv + managed CPython; reuses matching interpreter
│   │   ├── 22-python-dev/            # unpinned Ruff upgrades via uv with existing managed Python
│   │   │   └── .requires             # dev only
│   │   ├── 25-go/                    # installs Go toolchain + dev tools (dev-gated)
│   │   ├── 30-scripts/               # scripts/→$HOME/scripts/, runners→$HOME/.local/bin/, air skill + .air.toml template
│   │   ├── 35-node/                  # installs Node.js via nvm + global npm packages
│   │   ├── 36-kilo/                  # installs Kilo CLI via npm (after Node)
│   │   ├── 37-kilo-settings/         # deploys Kilo context, permissions, and global LLM safety rules
│   │   ├── 38-woodpecker-cli/        # installs pinned Woodpecker CLI into ~/.local/bin/
│   │   ├── 39-playwright.disabled/   # RETIRED: retained user packages/caches are not shared ownership
│   │   ├── 40-npx-skills/            # installs agent skills via npx skills CLI
│   │   ├── 60-caddy-context/         # per-user skills/docs only; no stack provisioning
│   │   ├── 97-gh-auth-instructions/  # points operators to the interactive ~/scripts/github-access helper (dev-gated)
│   │   ├── 98-npm-shared/            # configures GitHub Packages npm auth
│   │   │   ├── .requires             # dev
│   │   │   └── kilo/skills/          # frontend-shared-access agent skill
│   │   └── 99-go-shared/             # configures Go shared-module access
│   │       ├── .requires             # dev
│   │       ├── run.sh                # SSH deploy keys (gh-assisted) and Go module routing
│   │       └── kilo/skills/          # go-shared-access agent skill → ~/.kilo/skills/
│   ├── llmdocs/                      # stdlib-only Python docs framework (moved here)
│   ├── scripts/                      # user scripts (bootstrap-access, github-access, kilo-session-report.py)
│   ├── script-runners/               # thin wrappers deployed to $HOME/.local/bin/
│   └── vscode/                       # workspace VS Code recommendations + settings
├── LICENSE
└── README.md
```

### Tier-privilege model

- **Root tier** (`./init.sh`) — refuses to run as non-root. Steps
  `20-groups`, `30-passwordless-sudo`, `40-profile`, `51-ssh-hardening`,
  `55-lazydocker`, `56-ssh-client`, `57-kvm`, `60-caddy`, and `65-bmcluster` resolve the deploy user
  via `init.d/lib/user.sh` (`require_deploy_user`): `BOOTSTRAP_USER`
  first, then `SUDO_USER`; empty, `root`, an invalid account name, or a
  nonexistent user is a hard error. The remaining steps work as plain
  root. Central Caddy also owns the shared `/opt/infra` host project; trusted
  operators need active `admins` and `docker` membership after a new login.
  A child bash does not refresh groups; `id -nG` checks the current process,
  whereas `id -nG ACCOUNT` checks account database membership.
- **User tier** (`./user/init.sh`) — refuses to run as
  root. All steps operate on `$HOME` and need no privilege
  escalation.

The provisioning privilege model does not grant privilege escalation to chat
LLM sessions. Chat LLM sessions never execute privilege escalation, even for
an approved change. Root-tier commands are run manually by the operator; an
agent must instead provide the exact commands, execution context, expected
result, and non-privileged verification steps where possible. Step
`37-kilo-settings` manages bash command denials as the privilege policy for
chat LLM sessions; they block common direct invocations but are not a
complete security sandbox.

### Idempotency

Every step in both tiers is designed to be safe to re-run:

- `01-hostname` — optional `host.hostname` in the selected config sets the static/runtime hostname, reconciles `/etc/hosts` at `127.0.1.1`, and enables cloud-init hostname preservation when installed. Empty/omitted is a no-op. Use a lowercase short DNS label (1-63 characters, not all numeric). The current run retains its selected config; rename a hostname-specific config to match the new hostname before subsequent runs, or use `bootstrap.conf.yml`.
- `02-apt-update-upgrade` — `apt-get upgrade -y` is a no-op when up to date.
- `05-packages` — `apt-get install -y` is a no-op when satisfied.
- `10-create-deploy-user` — `useradd` is skipped if the user exists; `usermod -aG sudo` is idempotent; `chpasswd` always reapplies the supplied password.
- `20-groups` — `usermod -aG` is idempotent.
- `30-passwordless-sudo` — content is compared to the existing file; `visudo -c` validates before write.
- `40-profile` — the PATH block is wrapped in stable BEGIN/END markers; if both markers are present, the content between them is compared to the canonical snippet and the file is left alone when they match.
- `50-docker` — `apt-get install -y` is idempotent; `daemon.json` is rewritten each run. After Docker is running, this step creates and validates `edge`, retaining the former step 60 random non-overlapping `/16` allocator within `172.16.0.0/12`; an existing network is validated, not replaced.
- `55-lazydocker` — version is detected; reinstall only on mismatch.
- `59-gh-cli` — the official APT keyring and repository are compared before write; package installation is idempotent. Authentication remains a separate per-user operation.
- `65-bmcluster` — verifies a pinned binary against a signed manifest before installation; rejects unexpected account privilege and active/enabled units, compares managed files, validates sshd atomically before reload with rollback, reconciles the first-match UFW deny, and never enables the service or opens ingress.
- Root `60-caddy` owns the single `/opt/infra/compose.yaml` host project and generates CrowdSec credentials without sudo subprocesses. Shared directories are root:admins `2770`, locks/state/secrets group-accessible and not world-readable. Route changes retain serialized recovery and effective API inspection. **Never starts a stopped container**; private-state recreation requires an operator recovery window. User `60-caddy-context` installs skills/docs only. See [clean redeployment](docs/central-caddy.md#clean-redeployment).

- Security steps follow the empty replacement route inventory: fail2ban manages SSH only and removes obsolete NetBird filters only with the exact bootstrap ownership marker. Operator jail/filter files are preserved or cause a refusal, not overwritten. CrowdSec compares its entire marked acquisition drop-in and omits it until the Caddy request log exists; rerun step 54 after logging starts. Both validate installed configuration before activation. Neither service health nor UFW bans prove Docker protection.
- Step 54 only discovers Docker's default-bridge IPv4 gateway as the LAPI destination and edge's actual interface/subnet as permitted sources; it does not create edge or require a manual `CROWDSEC_LAPI_HOST_IPV4` key. LAPI and host clients use that gateway on TCP 8080. The persistent early nftables INPUT guard allows loopback and all edge callers only to that endpoint and drops other callers; active UFW and a narrow interface/source/destination rule are required. Step 60 consumes edge, preserving Caddy's subnet-plus-two reservation and edge-only `host.docker.internal:host-gateway` mapping. Unsupported host-gateway overrides are rejected; there is no localhost translation. Existing wildcard listeners/local overrides require operator review. See [CrowdSec boundaries and manual acceptance](docs/central-caddy.md#crowdsec). This is the requested ownership contract; documentation updates alone do not establish implementation or live acceptance.
- Offline security regression command: `uv run --no-project python -B -m unittest discover -s tests -p test_security_provisioning.py -v`. Tests use explicit `/tmp/kilo` scratch and mocked validators/system commands; no root provisioning or live firewall changes.
- `10-llmdocs` / `30-scripts` — rewrites wrappers each run; no state to track.
- `20-python` — checks uv's version and only uv-managed CPython; matching numeric major/minor/exact requests are reused without patch upgrades. Resolves Python `latest` from the selected uv's catalog after uv setup, with no hardcoded fallback.
- `22-python-dev` — requires only `dev`; unpinned `uv tool install --upgrade` resolves Ruff against an explicit existing managed interpreter with Python downloads disabled and no `--force`. Already-current tools are not unnecessarily reinstalled; failures remain nonzero. Disabling `dev` leaves existing tools installed.
- `36-kilo` — resolves `@kilocode/cli@latest` through npm, removes legacy native and nvm-local Kilo installs, and verifies the installed package version.
- `37-kilo-settings` — deploys canonical agents, commands, rules, default skills and explicitly selected optional skills, preserving destination-only extras. Managed destination edits are overwritten on an approved deployment. Deselected installed optionals are reported and retained without refresh, not uninstalled. Per-file deployment receipts live outside loaded context at `~/.local/state/bootstrap/kilo-context/` (directory `0700`, files `0600`), advancing after each successful write/comparison. Roots, paths, manifests, selections and receipts are preflighted before deployment. Explicit retired files are deleted only when authentic deployment receipts identify unchanged content; modified files, unknown legacy ownership and nested extras are preserved. The step does not provision scratch directories or timers. Existing `kilo.json` and bootstrap `.kilocodeignore` remain user-maintained, with filename-only manual-merge notices, never raw diffs. Recognized JSONC receives managed instructions and ordered Bash/named seeded-MCP denials through offline structural checks only; the step never invokes the client, and effective-configuration validation is a separate operator action. Tool permissions, visibility and server connections are distinct; no startup or sandbox guarantee follows. Rollout is nontransactional: earlier file writes/receipts/retirement survive a later JSONC failure. Source edits are not live until separately approved rollout and operator-chosen reload; review the complete destination/receipt recovery set and verify fresh-session discovery.

- Root `38-playwright` is the sole shared owner: independently resolved newest stable official npm CLI/MCP releases when version keys are omitted, or honored explicit exact pins, matching browsers and OS dependencies. Exact pins are recommended for reproducibility; the historical `1.66.1`/`0.0.88` pair is not mandatory. `capabilities.playwright` is independent of `dev`, Docker and Omnigent; disabled/omitted skips provisioning without uninstalling. Root 25 supplies Node; 38 never installs runtimes or activates services. Retired root 06/user 39 selectors error; prior user installs remain. `bootstrap-playwright` and `bootstrap-playwright-mcp` do not override project-owned revisions or user `playwright`. Shared browsers are not restored by user-cache maintenance. With both Playwright and Omnigent enabled, explicit step 63 provisions the confined native HTTP service, dedicated internal Docker network, ingress guard and selectable `playwright` registry catalog; existing callers are unchanged. See [operator rollout and smoke](omnigent/linux-deployment.md#shared-playwright) for opt-in, `25 -> 38 -> 63`, rollback limits, accepted unsafe server-code/network exposure and recommended agent restrictions. Continuity/isolation remain operator tests after deployment, not demonstrated capability.

Exact unchanged Node/Playwright selections can reuse validated retained local state
without release-index/npm-registry access. Playwright still reconciles OS dependencies,
which can require apt network access. Node retries only validated attempt-receipt/
staging state; Playwright quarantines matching provenance-marked partial releases
and rebuilds without executing their partial code. Foreign, tampered or unmarked
legacy partial state requires operator review. Recovery is distinct from unchanged
reuse; Omnigent has its own attempt-marker recovery path described above.

Shared `bootstrap-playwright test [args]` and `--help` run the exact selected native
test CLI with scrubbed environment/private HOME/tmp scratch and caller project
access, explicitly not MCP confinement. Install/uninstall/general command passthrough
is refused. Confined smoke and selector-only MCP do not admit the caller workspace.
See the linked rollout guidance for matched selection/dispatcher/wrapper checkpoints.

### Official-client role permissions (step 37)

Step 37 uses the official Kilo client already supplied by step 36. It has no
private capability prerequisite and does not install or modify a client. Existing
file/JSONC preflight, deployment ordering, receipt-owned retirement and JSONC
validation/rollback remain in place.

Architect, Code Reviewer and Mapper use the documented YAML `permission` key,
not a private strict-mode extension. See [Agent Permissions](https://kilo.ai/docs/customize/agent-permissions)
and [Skills](https://kilo.ai/docs/customize/skills). Rules are ordered overrides:
the last matching rule wins, including top-level permission keys. File-tool
patterns are worktree-relative. Scoped edit rules put `"*": deny` first and
exceptions afterward; they must not be reversed.

| Agent | Matching edit requests | Role instructions |
|---|---|---|
| Architect | Plan Markdown under `.kilo/plans/`, `plans/`, or `.plans/` | Plan only; no implementation or execution. An exact reminder-selected path outside the permitted scope is a blocker, not authority to redirect or broaden access. |
| Code Reviewer | `edit: deny` | Review only; no writes or execution. Unavailable checks are reported, not bypassed. |
| Mapper | Markdown under `docs/`, including nested/module documentation paths | Only the assigned documentation; no source edits or execution. Review-only findings do not authorize writes. |

All three deny matching Bash, task, Agent Manager, goal, LSP and skill requests;
allow web fetch/search and questions; and use `external_directory: ask`.
Architect also allows `open_plan` when available in the active client. External
approval is not permission to write outside the role's edit scope. Read/search
policy is left inherited rather than replaced with broad allowances, preserving
configured sensitive-path asks/denials. Kilo documents additional protection for
`.env`/`.env.*` reads; agents must not bypass protections through another tool or
attached context. These overrides are **not inherited policy ceilings**.

Plan-only, documentation-only, review-only and non-execution requirements are
prompt-level instructions alongside tool permissions. Bash/LSP denials do not
prove that internal formatters, configuration validators, language-server warm-up,
plugins, automatic context or other execution mechanisms are suppressed. Skills
are denied because trusted skills can execute embedded shell commands; allowing
skills is not execution-free. Permissions do not establish an OS sandbox,
complete path confinement across every patch/move endpoint, or closure of
arbitrary MCP/custom tools. The prompts prohibit using inherited or newly exposed
tools to exceed scope; this is not a runtime guarantee.

If complete confinement or zero internal execution is required as enforced
behavior, the operator must explicitly accept the documented limitation or revise
the requirement before equivalent enforcement can be declared. Current official
new-platform documentation is the configuration reference, not proof of support
in every release. Tool availability, effective permission composition and runtime
behavior require a separately authorized check against an identified official
release with authentic receipts. Step 37 performs offline structural
synchronization only and never invokes the client; effective-configuration
validation is a separate operator action (`kilo debug config`) under separately
authorized client execution, with raw output screened. Structural admission
failures reject with manual-merge guidance; JSONC rollback covers only
interrupted installation of the staged file. Successful synchronization is not
permission-enforcement qualification.
No source or stubbed-test result is live qualification or deployment authority.

Private dev routing is tracked separately in
[`docs/private-dev-routing.md`](docs/private-dev-routing.md). Its acceptance
record distinguishes safe source work from pending enforced private registration,
firewall topology and operator-only remote validation. No source plan authorizes
host deployment or private backend publication.

Local checks (non-root, existing dependencies only):

```bash
bash user/init.d/37-kilo-settings/tests/test-policy.sh
bash user/init.d/37-kilo-settings/tests/test-deployment.sh
```

The policy test checks exact declarations/order and isolated JSONC migration. The
deployment test operates on a copied repository and disposable HOME with a client
stub that rejects any invocation. They check
normal deployment without nvm or a client, preflight rejection before writes,
agent copying, optional-skill retention/refresh, receipt-owned retirement,
selected reverse import, offline JSONC migration with mode preservation, and
idempotent unchanged/changed JSONC paths. Neither invokes an installed Kilo
client or proves matcher, permission enforcement, tool visibility or server
connection behavior. These
scripts currently use GNU-style `sha256sum`, `stat -c` and migration utilities;
stock macOS execution is not established. Do not install tools to run them under
this bounded patch authorization.

`./user/sync-kilo-context.sh` defaults to a value-free preview. To apply, select
reviewed known non-sensitive canonical paths, for example
`./user/sync-kilo-context.sh --apply config/rules/execution-focus.md` from the
repository root (the absolute wrapper path also works from another CWD).
No JSON/JSONC, unknown skills, feature-owned resources, retired names, deletions,
binary inputs or changed agent frontmatter are imported. Each changed import
requires a current source deployment baseline; secret screening is conservative,
not proof of absence. Every selected file is validated before writes. Import
does not advance deployment receipts; an identical repeated import is a no-op,
but another change requires deployment of the new canonical baseline. Failed
imports attempt exact source/mode rollback with receipts unchanged. Recovery
continues across independent files when a conflict or restore failure occurs,
preserves external changes, and reports incomplete recovery without live values.
Back up both source and receipts before authorized operations; filesystem races and
rollback I/O failure cannot be made transactional by these checks. Unknown
ownership on older installations must be reviewed, never inferred from names
or current live bytes. Both wrappers require existing Python 3.10+ and non-root use.

---

## Origin / split history

`bootstrap.sh` was a single 90-line script doing apt update, baseline
package install, and deploy-user creation. The host-provisioning
steps it grew into (groups, packages, passwordless sudo, docker,
lazydocker) were lifted out of the application repos that had been
handing them and merged into `init.d/` here, leaving `bootstrap` as
the canonical home for everything that needs root.

Per-user tooling (`llmdocs/`, `scripts/`, the kilo CLI, `vscode/`)
was originally placed directly under
`bootstrap/` and a `60-kilo-tooling/` step installed it from
there. That mixed root-tier and user-tier concerns in one repo:
host state and developer workspace state lived in the same tree.
The split into `user/` puts per-user installs in a
runner that is required NOT to run as root, returning the root
tier to a pure host-provisioning role.
