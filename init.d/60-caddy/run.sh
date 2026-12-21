#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/conf.sh"
load_conf

# 60-caddy — Provision the host's central Caddy reverse proxy.
#
# Installs to /opt/infra/caddy as root:admins, syncs files, renders the Caddyfile
# template, and builds the custom Docker image. It NEVER starts a stopped
# container — bringing up the host's edge is an explicit operator action
# (`cd /opt/infra && docker compose up -d caddy`). When the container is
# already running, an update is applied in place (recreate on change) and
# routes.d replayed. Idempotent: safe to re-run.
#
# Per-user skills and context are installed by user-tier 60-caddy-context.
#
# This root-tier step uses Docker/Compose and cscli directly as root. Trusted
# day-2 operators need active admins and docker membership; provisioning does
# not depend on the invoking account's supplementary groups.
#
# Manual operator action: sudo ./init.sh 60-caddy. User context is a separate step.

STACK_DIR="/opt/infra/caddy"
ENV_FILE="/opt/infra/.env"
EDGE_DIR="/opt/infra/www"
SRC_DIR="$(dirname "$0")/stack"
BOOTSTRAP_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/user.sh"
require_deploy_user
getent group admins >/dev/null || groupadd --system admins
usermod -aG admins,docker "$DEPLOY_USER"
IFS=, read -ra admin_members <<< "$(getent group admins | cut -d: -f4)"
for admin in "${admin_members[@]}"; do
  [[ -z "$admin" ]] || usermod -aG docker "$admin"
done
umask 0007

# Refuse symlink ancestors before creating private credentials or retry state.
dest="$STACK_DIR"
while [[ "$dest" != / ]]; do
  [[ ! -L "$dest" ]] || { echo "ERROR: unsafe Caddy destination: $dest" >&2; exit 1; }
  dest="$(dirname "$dest")"
done
[[ ! -L "$EDGE_DIR" && ! -L "$ENV_FILE" ]] || { echo "ERROR: unsafe infra destination" >&2; exit 1; }
install -d -o root -g admins -m 2770 /opt/infra "$STACK_DIR" "$EDGE_DIR"

echo "=== 60-caddy: provisioning central Caddy ==="

# ---------------------------------------------------------------------------
# Step 0: Check optional firewall integration; user skills are separate.
# ---------------------------------------------------------------------------

# Per-user skills are installed separately by user-tier 60-caddy-context.

if [[ ! -x /usr/local/sbin/firewall-rule ]]; then
  printf '%s\n' 'WARNING: firewall-rule is not installed; public Caddy provisioning may continue.' >&2
  printf '%s\n' 'Before private backend startup, an operator must install root-tier 62-firewall-rule, initialize policy, and verify live protection.' >&2
fi

# ---------------------------------------------------------------------------
# Preflight — docker daemon access, compose, jq, curl, envsubst.
# ---------------------------------------------------------------------------

for cmd in docker jq curl envsubst python3 flock; do
  command -v "$cmd" >/dev/null 2>&1 || { echo "ERROR: $cmd not found" >&2; exit 1; }
done

if ! docker info >/dev/null 2>&1; then
  echo "ERROR: cannot reach the docker daemon — is $USER in the docker group?" >&2
  echo "       (root tier 50-docker adds it; log out and back in to pick it up)" >&2
  exit 1
fi

docker compose version >/dev/null 2>&1 || { echo "ERROR: docker compose plugin not available" >&2; exit 1; }

# Share the open lock description with the route engine through verified fd 9.
mkdir -p "$STACK_DIR"
[[ ! -L "$STACK_DIR/.routes.lock" ]] || { echo "ERROR: unsafe route lock" >&2; exit 1; }
exec 9>>"$STACK_DIR/.routes.lock"
chown root:admins "$STACK_DIR/.routes.lock"
chmod 0660 "$STACK_DIR/.routes.lock"
flock -x 9
export CADDY_ROUTE_LOCK_FD=9

# BEGIN registry preflight
# Refuse before changing templates, credentials or autosave recovery state.
if [[ ! -f "$STACK_DIR/.route-state.json" ]] &&
   [[ -e "$STACK_DIR/.route-initialized" || -e "$STACK_DIR/.route-journal.json" || -e "$STACK_DIR/.provision-journal.json" ]]; then
  echo "ERROR: initialized/recovering registry missing manifest; operator recovery required" >&2
  exit 1
fi
if [[ -e "$STACK_DIR/.route-state.json" || -e "$STACK_DIR/.route-initialized" || -e "$STACK_DIR/.route-journal.json" || -e "$STACK_DIR/.provision-journal.json" ]] &&
   ! docker ps -q --filter 'name=^caddy$' | grep . >/dev/null; then
  echo "ERROR: stopped Caddy registry; start and reconcile it before provisioning managed updates" >&2
  exit 1
fi
# END registry preflight

# Compose runs from the live dir so default file discovery picks up
# compose.yaml + the operator's compose.override.yaml (§6.3) and .env.
# (Explicit `-f` would suppress override discovery.)
compose() {
  (cd /opt/infra && docker compose "$@")
}

# ---------------------------------------------------------------------------
# Step 1: Seed .env if absent.
# ---------------------------------------------------------------------------

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Seeding $ENV_FILE from .env.example …"
  mkdir -p "$STACK_DIR"
  [[ ! -L "$STACK_DIR/.compose-update-pending" && ( ! -e "$STACK_DIR/.compose-update-pending" || -f "$STACK_DIR/.compose-update-pending" ) ]] || { echo "ERROR: unsafe pending state" >&2; exit 1; }
  touch "$STACK_DIR/.compose-update-pending"
  chown root:admins "$STACK_DIR/.compose-update-pending"
  chmod 0660 "$STACK_DIR/.compose-update-pending"
  install -g admins -m 0660 "$SRC_DIR/.env.example" /opt/infra/.env
  echo ""
fi

# ---------------------------------------------------------------------------
# Step 2: CrowdSec bouncer key generation (when public cap is on and key is
# empty). This root step invokes cscli directly; no per-user escalation.
# ---------------------------------------------------------------------------

# Change flags are initialized BEFORE Step 2: Step 2 sets compose_changed=1
# when it writes a bouncer key (a container-env change only applies on
# recreate), and initializing the flags later (in Step 5) would wipe that.
image_changed=0
compose_changed=0
config_changed=0
for flag in image_changed compose_changed config_changed; do
  pending="$STACK_DIR/.${flag%_changed}-update-pending"
  [[ ! -L "$pending" && ( ! -e "$pending" || -f "$pending" ) ]] || { echo "ERROR: unsafe pending state" >&2; exit 1; }
  if [[ -f "$pending" ]]; then declare "$flag=1"; fi
done
# .built-image.sha256 records the Dockerfile hash of the last successful
# image build (see Step 8). Same symlink guard as the pending markers: a
# symlinked state file must fail loudly, never be written through.
BUILT_IMAGE_HASH_FILE="$STACK_DIR/.built-image.sha256"
[[ ! -L "$BUILT_IMAGE_HASH_FILE" && ( ! -e "$BUILT_IMAGE_HASH_FILE" || -f "$BUILT_IMAGE_HASH_FILE" ) ]] || { echo "ERROR: unsafe pending state" >&2; exit 1; }
mark_change() {
  local flag="$1"
  local pending="$STACK_DIR/.${flag%_changed}-update-pending"
  [[ ! -L "$pending" && ( ! -e "$pending" || -f "$pending" ) ]] || { echo "ERROR: unsafe pending state" >&2; exit 1; }
  : > "$pending"
  chown root:admins "$pending"
  chmod 0660 "$pending"
  declare -g "$flag=1"
}

# Keep main's single version input for the builder, binary and runtime.
CADDY_VERSION="$(get_pinned_version caddy)"
if [[ "$CADDY_VERSION" == latest ]]; then
  CADDY_VERSION="$(curl -fsSL --retry 3 --max-time 15 \
    https://api.github.com/repos/caddyserver/caddy/releases/latest | jq -er '.tag_name | sub("^v"; "")')" || {
    echo "ERROR: could not resolve the latest stable Caddy release" >&2
    exit 1
  }
fi
if [[ ! "$CADDY_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "ERROR: versions.caddy must be 'latest' or an exact version" >&2
  exit 1
fi
export CADDY_VERSION
if ! grep -qxF "CADDY_VERSION=$CADDY_VERSION" "$ENV_FILE"; then
  mark_change image_changed
  if grep -q '^CADDY_VERSION=' "$ENV_FILE"; then
    sed -i "s/^CADDY_VERSION=.*/CADDY_VERSION=$CADDY_VERSION/" "$ENV_FILE"
  else
    printf '\nCADDY_VERSION=%s\n' "$CADDY_VERSION" >> "$ENV_FILE"
  fi
  image_changed=1
fi

if cap_enabled public; then
  if grep -q '^CROWDSEC_BOUNCER_KEY=$' "$ENV_FILE" 2>/dev/null; then
    if command -v cscli >/dev/null 2>&1; then
      echo "Generating CrowdSec bouncer key for caddy-edge …"
      if ! bkey="$(cscli bouncers add caddy-edge -o raw)"; then
        echo "ERROR: could not create bouncer key; existing registration left untouched" >&2
        exit 1
      fi
      if [[ -n "$bkey" ]]; then
        # `|` delimiter: cscli keys are base64 (charset A-Za-z0-9+/=) —
        # a `/`-delimited s/// would break on most keys.
        mark_change compose_changed
        sed -i "s|^CROWDSEC_BOUNCER_KEY=.*|CROWDSEC_BOUNCER_KEY=$bkey|" "$ENV_FILE"
        # The bouncer key reaches the container via environment (compose.yaml:23)
        # — a container-env change only applies on recreate, so mark the compose
        # layer changed even though no stack file moved (R3).
        compose_changed=1
        echo "Bouncer key written to $ENV_FILE"
      else
        echo "ERROR: cscli returned an empty bouncer key" >&2
        exit 1
      fi
    else
      echo "WARNING: public cap enabled but cscli not found (54-crowdsec not run?) — running without CrowdSec"
    fi
  fi
fi

# ---------------------------------------------------------------------------
# Step 3: Create /opt/infra/www (static roots for file_server snippets).
# Mounted into the container at /srv/www by compose.
# ---------------------------------------------------------------------------

if [[ ! -d "$EDGE_DIR" ]]; then
  mkdir -p "$EDGE_DIR"
  echo "Created $EDGE_DIR"
fi

# ---------------------------------------------------------------------------
# Step 4: Consume the edge network owned by 50-docker.
# ---------------------------------------------------------------------------

docker network inspect edge >/dev/null 2>&1 || {
  echo 'ERROR: edge network missing; run root-tier 50-docker first' >&2; exit 1;
}

# Always assign Caddy a stable address from the actual IPv4 network.
edge_subnet=$(docker network inspect edge | jq -er '.[0].IPAM.Config[] | .Subnet | select(contains(":") | not)')
caddy_edge_ipv4=$(python3 -c 'import ipaddress, sys; print(ipaddress.ip_network(sys.argv[1])[2])' "$edge_subnet")
if ! grep -qxF "CADDY_EDGE_IPV4=$caddy_edge_ipv4" "$ENV_FILE"; then
  touch "$STACK_DIR/.compose-update-pending"
  if grep -q '^CADDY_EDGE_IPV4=' "$ENV_FILE"; then
    sed -i "s/^CADDY_EDGE_IPV4=.*/CADDY_EDGE_IPV4=$caddy_edge_ipv4/" "$ENV_FILE"
  else
    printf '\nCADDY_EDGE_IPV4=%s\n' "$caddy_edge_ipv4" >>"$ENV_FILE"
  fi
  compose_changed=1
fi

# ---------------------------------------------------------------------------
# Step 5: Sync stack files (compare-before-write).
# (image_changed/compose_changed/config_changed initialized above Step 2.)
# ---------------------------------------------------------------------------

# sync_file src dst [mode] [flag]
#   flag: name of the change-flag to set on write (image_changed/compose_changed/
#   config_changed). Empty flag means "sync only, do not mark changed" — used for
#   build-context-only files (.dockerignore) whose content never affects the
#   running service and must not trigger a rebuild.
sync_file() {
  local src="$1" dst="$2" mode="${3:-0644}" flag="${4:-}"
  [[ ! -L "$dst" && ( ! -e "$dst" || -f "$dst" ) ]] || { echo "ERROR: unsafe managed destination: $dst" >&2; exit 1; }
  if [[ ! -f "$dst" ]]; then
    [[ -z "$flag" ]] || mark_change "$flag"
    install -g admins -m "$mode" "$src" "$dst"
    [[ -n "$flag" ]] && declare -g "$flag=1"
    echo "new:  ${dst#"$STACK_DIR"/}"
  elif ! cmp -s "$src" "$dst"; then
    [[ -z "$flag" ]] || mark_change "$flag"
    install -g admins -m "$mode" "$src" "$dst"
    [[ -n "$flag" ]] && declare -g "$flag=1"
    echo "diff: ${dst#"$STACK_DIR"/}"
  else
    echo "ok:   ${dst#"$STACK_DIR"/}"
  fi
}

mkdir -p "$STACK_DIR/bin" "$STACK_DIR/routes.d" "$STACK_DIR/logs" "$STACK_DIR/docs"

sync_file "$SRC_DIR/Dockerfile"           "$STACK_DIR/Dockerfile"            0644 image_changed
sync_file "$SRC_DIR/compose.yaml"         "/opt/infra/compose.yaml"          0644 compose_changed
sync_file "$SRC_DIR/Caddyfile.tmpl"       "$STACK_DIR/Caddyfile.tmpl"        0644 config_changed
sync_file "$SRC_DIR/bin/caddy-route"      "$STACK_DIR/bin/caddy-route"       0755 config_changed
sync_file "$SRC_DIR/bin/caddy_route.py"   "$STACK_DIR/bin/caddy_route.py"    0644 config_changed
sync_file "$(dirname "$0")/context.py"   "$STACK_DIR/bin/caddy_context.py"  0644
sync_file "$SRC_DIR/private-policy.example.json" "$STACK_DIR/private-policy.example.json"
sync_file "$SRC_DIR/private.caddy.tmpl" "$STACK_DIR/private.caddy.tmpl"
sync_file "$SRC_DIR/caddy-static-address.compose.yaml.tmpl" "$STACK_DIR/caddy-static-address.compose.yaml.tmpl"
install -d -g admins -m 2770 "$STACK_DIR/docs"
for document in central-caddy.md private-dev-routing.md private-dev-routing-acceptance.md; do
  sync_file "$BOOTSTRAP_ROOT/docs/$document" "$STACK_DIR/docs/$document"
done
sync_file "$BOOTSTRAP_ROOT/init.d/62-firewall-rule/OPERATIONS.md" "$STACK_DIR/docs/firewall-operations.md"
sync_file "$SRC_DIR/bin/acmedns-register" "$STACK_DIR/bin/acmedns-register"  0755 config_changed
sync_file "$SRC_DIR/.dockerignore"        "$STACK_DIR/.dockerignore"

# acmedns.json: seed as empty object if absent (compose volume mount needs a file).
[[ ! -L "$STACK_DIR/acmedns.json" && ( ! -e "$STACK_DIR/acmedns.json" || -f "$STACK_DIR/acmedns.json" ) ]] || { echo "ERROR: unsafe ACME credential destination" >&2; exit 1; }
if [[ ! -e "$STACK_DIR/acmedns.json" ]]; then
  cred_tmp="$(umask 077; mktemp "$STACK_DIR/.acmedns.XXXXXX")"
  printf '{}\n' > "$cred_tmp"
  chown root:admins "$cred_tmp"
  chmod 0660 "$cred_tmp"
  if ! ln "$cred_tmp" "$STACK_DIR/acmedns.json"; then rm -f "$cred_tmp"; exit 1; fi
  rm -f "$cred_tmp"
else
  chown root:admins "$STACK_DIR/acmedns.json"
  chmod 0660 "$STACK_DIR/acmedns.json"
fi

# ---------------------------------------------------------------------------
# Step 6: /usr/local/bin/caddy-route symlink.
# ---------------------------------------------------------------------------


# ln -sfn unconditionally: `[[ ! -L … ]]` passes on a broken/stale
# symlink and would leave it pointing at an old stack location.
if [[ "$(readlink /usr/local/bin/caddy-route 2>/dev/null || true)" == "$STACK_DIR/bin/caddy-route" ]]; then
  :
else
  ln -sfn "$STACK_DIR/bin/caddy-route" /usr/local/bin/caddy-route
  echo "Symlinked /usr/local/bin/caddy-route"
fi

# ---------------------------------------------------------------------------
# Step 7: Render Caddyfile.
# ---------------------------------------------------------------------------

provision_active=0
abort_provision() {
  local result=$?
  trap - EXIT
  if [[ "$provision_active" -eq 1 ]]; then
    "$STACK_DIR/bin/caddy-route" abort-provision ||
      echo "ERROR: provision recovery pending; retain gate and inspect journal" >&2
  fi
  exit "$result"
}
trap abort_provision EXIT
if [[ -f "$STACK_DIR/Caddyfile" ]] && docker ps -q --filter 'name=^caddy$' | grep . >/dev/null; then
  "$STACK_DIR/bin/caddy-route" begin-provision
  provision_active=1
elif [[ -f "$STACK_DIR/.route-state.json" ]] &&
     ! jq -e '.entries | type == "object" and all(.[]; .intent == "public")' "$STACK_DIR/.route-state.json" >/dev/null; then
  echo "ERROR: private/corrupt registry on stopped Caddy; managed updates require verified recovery" >&2
  exit 1
fi

ACME_EMAIL="$(get_caddy_conf acme_email "")"
read -r CROWDSEC_BOUNCER_KEY < <(grep '^CROWDSEC_BOUNCER_KEY=' "$ENV_FILE" | cut -d= -f2-) || true
read -r CROWDSEC_API_URL < <(grep '^CROWDSEC_API_URL=' "$ENV_FILE" | cut -d= -f2-) || true

CROWDSEC_API_URL="${CROWDSEC_API_URL:-http://host.docker.internal:8080}"

if [[ -z "$ACME_EMAIL" ]]; then
  echo "NOTE: caddy.acme_email is unset; ACME contact email is optional."
  echo "      Set it in the selected bootstrap config and re-run this step."
fi

template_text="$(cat "$SRC_DIR/Caddyfile.tmpl")"

# Caddy rejects a bare `email` line ("wrong argument count") — drop it when
# ACME_EMAIL is unset. Caddy runs fine without an ACME account email; the
# line returns on the next run once caddy.acme_email is configured.
if [[ -z "$ACME_EMAIL" ]]; then
  # Single quotes intentional — match the literal template text.
  # shellcheck disable=SC2016
  template_text="$(echo "$template_text" | grep -vF 'email ${ACME_EMAIL}')"
fi

if [[ -n "$CROWDSEC_BOUNCER_KEY" ]]; then
  crowdsec_block="	crowdsec {
		api_url ${CROWDSEC_API_URL}
		api_key {env.CROWDSEC_BOUNCER_KEY}
		ticker_interval 60s
	}
	order crowdsec first"
  template_text="${template_text/\$CROWDSEC_SECTION/$crowdsec_block}"
else
  # Drop the marker line entirely — a leftover blank line trips `caddy fmt`
  # warnings on every adapt. Single quotes intentional (literal match).
  # shellcheck disable=SC2016
  template_text="$(echo "$template_text" | grep -vF '$CROWDSEC_SECTION')"
fi

# shellcheck disable=SC2016  # envsubst takes a literal variable-name list
rendered="$(echo "$template_text" | ACME_EMAIL="$ACME_EMAIL" CROWDSEC_API_URL="$CROWDSEC_API_URL" envsubst '${ACME_EMAIL} ${CROWDSEC_API_URL}')"

if [[ ! -f "$STACK_DIR/Caddyfile" ]] || [[ "$(cat "$STACK_DIR/Caddyfile")" != "$rendered" ]]; then
  mark_change config_changed
  echo "$rendered" > "$STACK_DIR/Caddyfile"
  chmod 0644 "$STACK_DIR/Caddyfile"
  config_changed=1
  echo "Caddyfile rendered (new or changed)"
else
  echo "ok:   Caddyfile (render unchanged)"
fi

# ---------------------------------------------------------------------------
# Step 7.5: Render wildcard cert snippets from config.
# ---------------------------------------------------------------------------

wildcards="$(get_caddy_conf wildcards "")"
host_wildcard="$(get_caddy_conf host_wildcard false)"
case "$host_wildcard" in
  true)
    wildcard_hostname="$(get_host_conf hostname "")"
    if [[ ! "$wildcard_hostname" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ || "$wildcard_hostname" =~ ^[0-9]+$ ]]; then
      echo "ERROR: caddy.host_wildcard requires a valid host.hostname (lowercase short DNS label, not all numeric)." >&2
      exit 1
    fi
    if [[ "$(hostname)" != "$wildcard_hostname" ]]; then
      echo "ERROR: host.hostname differs from the runtime hostname; run root-tier 01-hostname before 60-caddy." >&2
      exit 1
    fi
    # Use the existing host zone slot without duplicating an explicit host label.
    read -ra wildcard_labels <<< "$wildcards"
    host_label_found=0
    for label in "${wildcard_labels[@]}"; do
      [[ "$label" != host ]] || host_label_found=1
    done
    if [[ "$host_label_found" -eq 0 ]]; then
      wildcards="${wildcards:+$wildcards }host"
    fi
    ;;
  false) wildcard_hostname="$(hostname)" ;;
  *) echo "ERROR: caddy.host_wildcard must be true or false." >&2; exit 1 ;;
esac

if [[ -z "$wildcards" ]]; then
  echo "NOTE: caddy.wildcards is empty or unset — no wildcard zones configured."
  echo "       Set wildcards labels in bootstrap.conf.yml to generate wildcard certs,"
  echo "       or set wildcards: \"\" to suppress this message."
else
  base_domain="$(get_caddy_conf base_domain "")"

  if [[ -z "$base_domain" ]]; then
    echo "NOTE: caddy.base_domain is empty or unset — skipping wildcard zone rendering."
    echo "       Set base_domain in bootstrap.conf.yml to define the zone apex."
  elif [[ ! -f "$STACK_DIR/acmedns.json" ]] || ! jq -e '. | keys | length > 0' "$STACK_DIR/acmedns.json" >/dev/null 2>&1; then
    echo "NOTE: acmedns.json is missing or empty — skipping wildcard zone rendering."
    echo "       Run bin/acmedns-register to create a real acme-dns account, then re-run this step."
  else
    active_labels=()
    invalid_labels=0
    # read -ra (not `for x in $wildcards`): an unquoted expansion would
    # pathname-expand glob chars in the config value against the CWD.
    read -ra wildcard_labels <<< "$wildcards"
    for label in "${wildcard_labels[@]}"; do
      if [[ "$label" != "*" && ! "$label" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?$ ]]; then
        echo "WARNING: ignoring invalid wildcard label '$label' — must match ^[a-z0-9]([a-z0-9-]*[a-z0-9])?\$" >&2
        invalid_labels=1
        continue
      fi
      file_label="$label"
      if [[ "$label" == "*" ]]; then
        zone_fqdn="$base_domain"
        file_label=apex
      elif [[ "$label" == "host" ]]; then
        zone_fqdn="$wildcard_hostname.$base_domain"
      else
        zone_fqdn="$label.$base_domain"
      fi
      active_labels+=("$file_label")
      dest="$STACK_DIR/routes.d/${file_label}-wildcard.caddy"
      site_addresses="*.$zone_fqdn"
      if [[ "$label" == host && "$host_wildcard" == true ]]; then
        site_addresses="$zone_fqdn, $site_addresses"
      fi
      # shellcheck disable=SC2016  # envsubst takes a literal variable-name list
      rendered="$(ZONE_FQDN="$zone_fqdn" SITE_ADDRESSES="$site_addresses" envsubst '$ZONE_FQDN $SITE_ADDRESSES' < "$SRC_DIR/wildcard.caddy.tmpl")"
      if [[ ! -f "$dest" ]] || [[ "$(cat "$dest")" != "$rendered" ]]; then
        mark_change config_changed
        echo "$rendered" > "$dest"
        chmod 0644 "$dest"
        echo "Rendered wildcard zone: *.$zone_fqdn"
        config_changed=1
      fi
    done

    # Stale cleanup only runs when every configured label validated — a
    # config with rejected labels is suspect, and deleting zones based on
    # it could turn a typo into an outage. Fail safe: touch nothing.
    if [[ "$invalid_labels" -eq 1 ]]; then
      echo "NOTE: skipping stale wildcard cleanup until the invalid labels above are fixed."
    else
      for dest in "$STACK_DIR/routes.d/"*-wildcard.caddy; do
        [[ -f "$dest" ]] || continue
        fname="${dest##*/}"
        label="${fname%-wildcard.caddy}"
        found=0
        for a in "${active_labels[@]}"; do
          [[ "$a" == "$label" ]] && { found=1; break; }
        done
        if [[ "$found" -eq 0 ]]; then
          mark_change config_changed
          rm "$dest"
          echo "Removed stale wildcard zone: $fname"
          config_changed=1
        fi
      done
    fi
  fi
fi

# Private-state recreation is an operator recovery-window action, not an
# automatic source provisioner side effect with unproved stale-autosave behavior.
if [[ "$image_changed" -eq 1 || "$compose_changed" -eq 1 ]] &&
   [[ -f "$STACK_DIR/.route-state.json" ]] &&
   ! jq -e '.entries | type == "object" and all(.[]; .intent == "public")' "$STACK_DIR/.route-state.json" >/dev/null; then
  echo "ERROR: private/corrupt registry prevents automatic Caddy recreation; use approved operator recovery" >&2
  exit 1
fi
if [[ -z "$wildcards" ]]; then
  for dest in "$STACK_DIR/routes.d/"*-wildcard.caddy; do
    [[ -f "$dest" ]] || continue
    mark_change config_changed
    rm "$dest"
    echo "Removed stale wildcard zone: ${dest##*/}"
    config_changed=1
  done
fi
if [[ "$provision_active" -eq 1 ]]; then
  "$STACK_DIR/bin/caddy-route" finish-provision
  provision_active=0
fi

# ---------------------------------------------------------------------------
# Step 7.6: Write discovery file — a well-known, machine-readable JSON blob
# that any project agent can read to discover the central Caddy instance.
# Path: /opt/infra/caddy/central.json (well-known: alongside the caddy files)
# ---------------------------------------------------------------------------

central_json() {
  local was_running_d="${1:-0}"
  python3 "$STACK_DIR/bin/caddy_context.py" \
    --hostname "$(hostname)" --running "$was_running_d" \
    --base-domain "$(get_caddy_conf base_domain "")" \
    --portal-mode "$(get_portal_conf mode dev)" \
    --wildcards "$wildcards" > "$STACK_DIR/central.json.new"
  if [[ ! -f "$STACK_DIR/central.json" ]] || ! cmp -s "$STACK_DIR/central.json.new" "$STACK_DIR/central.json"; then
    mv "$STACK_DIR/central.json.new" "$STACK_DIR/central.json"
  fi
}

# ---------------------------------------------------------------------------
# Step 8: Rebuild policy (on change); apply only when already running. This
# step NEVER starts a stopped container — bringing up the host's edge is an
# explicit operator action (`docker compose up -d` in the live dir). When the
# container IS running, the operator already opted in: an update is applied
# in place and routes.d replayed.
#
# Image changes rebuild; compose (service) changes recreate; config-only
# changes hot-reload through the admin API — never a build or recreate, so
# edge connections survive. See §8 rebuild policy.
# ---------------------------------------------------------------------------

wait_healthy() {
  # Wait healthy (returns immediately when already healthy).
  echo "Waiting for caddy to become healthy …"
  local status=""
  for _i in $(seq 1 60); do
    status="$(docker inspect -f '{{.State.Health.Status}}' caddy 2>/dev/null)" || status=""
    if [[ "$status" == "healthy" ]]; then
      break
    fi
    sleep 1
  done
  if [[ "$status" != "healthy" ]]; then
    echo "ERROR: caddy did not become healthy after 60s" >&2
    docker logs caddy --tail 30 >&2
    exit 1
  fi
  echo "Caddy is healthy"
}

# sha256_of FILE — compute a hex digest, portable: sha256sum on Linux,
# shasum -a 256 on macOS (same fallback convention as lib/os.sh
# sha256_verify; that helper only verifies, it does not compute).
sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  else
    shasum -a 256 "$1" | awk '{print $1}'
  fi
}

if [[ "$image_changed" -eq 1 ]]; then
  # Include the build argument as well as the Dockerfile in retry identity.
  dockerfile_hash="$( { sha256_of "$STACK_DIR/Dockerfile"; printf '%s\n' "$CADDY_VERSION"; } | sha256_of /dev/stdin)"
  built_hash=""
  [[ ! -f "$BUILT_IMAGE_HASH_FILE" ]] || built_hash="$(cat "$BUILT_IMAGE_HASH_FILE")"
  if [[ "$built_hash" != "$dockerfile_hash" ]]; then
    echo "Dockerfile or Caddy version changed — rebuilding image …"
    compose build caddy
  fi

  # Wipe autosave + push hash so the next start replays the global config
  # from --config (never a stale --resume) and reconcile pushes exactly once.
  # Do not inherit Caddy's reserved edge IP for this utility container.
  # Resolve only the image and config volume; never print interpolated config.
  cleanup_spec="$(compose config --format json | jq -er '
    . as $config | [.services.caddy.volumes[] | select(.target == "/config")]
    | if length == 1 and .[0].type == "volume" then .[0].source
      else error("autosave cleanup requires one named /config volume") end
    | . as $source | [$config.services.caddy.image, $config.volumes[$source].name]
    | if all(.[]; type == "string" and length > 0) then @tsv
      else error("autosave cleanup image or volume missing") end
  ')"
  read -r cleanup_image cleanup_volume <<< "$cleanup_spec"
  docker run --rm --pull=never --network none \
    --mount "type=volume,src=$cleanup_volume,dst=/config" --entrypoint rm \
    "$cleanup_image" -f /config/autosave.json /config/caddy/autosave.json
  rm -f "$STACK_DIR/.last-pushed.sha256"
  printf '%s\n' "$dockerfile_hash" > "$BUILT_IMAGE_HASH_FILE"
  chown root:admins "$BUILT_IMAGE_HASH_FILE"
  chmod 0660 "$BUILT_IMAGE_HASH_FILE"
fi

# Sample running state only AFTER any build, which can take minutes: an
# operator may have stopped (or started) caddy mid-run, and this step must
# NEVER start a stopped container. was_running also gates every apply path
# and the post-condition checks below.
was_running=0
docker ps -q --filter 'name=^caddy$' 2>/dev/null | grep . >/dev/null && was_running=1

if [[ "$was_running" -eq 1 ]]; then
  if [[ "$image_changed" -eq 1 || "$compose_changed" -eq 1 ]]; then
    # Image or service config changed: recreate the container in place. up -d
    # recreates on change, carries the new image/env, no-op otherwise.
    if [[ "$image_changed" -eq 1 ]]; then
      compose up -d caddy
    else
      # Compose-only change: `pull_policy: build` otherwise forces a rebuild
      # on `up -d` when the service definition changed. We only want a
      # recreate here — the image itself is unchanged (R2/R7: no rebuild for
      # a config-only service tweak).
      compose up -d --no-build caddy
    fi
    wait_healthy
  elif [[ "$config_changed" -eq 1 ]]; then
    # Config-only change: hot-reload through the admin API. No build, no
    # recreate, no health wait — existing connections stay alive. The
    # Effective configuration, not a cached hash, establishes convergence.
    echo "Configuration changed — hot-reloading via admin API …"
  else
    echo "No changes — caddy stack is up to date."
  fi

  # Always inspect/reconcile desired state, including unchanged-hash live drift.
  "$STACK_DIR/bin/caddy-route" reconcile
else
  echo ""
  echo "Caddy is provisioned but NOT started — this step never starts it automatically."
  if port_conflicts="$(ss -tlnH '( sport = :80 or sport = :443 )' 2>/dev/null)" && [[ -n "$port_conflicts" ]]; then
    echo ""
    echo "WARNING: ports 80/443 are currently in use by another service:" >&2
    ss -tlnpH '( sport = :80 or sport = :443 )' >&2 2>/dev/null || echo "$port_conflicts" >&2
    echo "Resolve the conflict (or remap ports via /opt/infra/compose.override.yaml) before starting." >&2
  fi
  echo ""
  echo "To bring it up:"
  echo "  cd /opt/infra && docker compose up -d caddy"
  if [[ "$image_changed" -eq 1 || "$compose_changed" -eq 1 || "$config_changed" -eq 1 ]]; then
    echo "Config changed since it last ran — after starting, replay routes once:"
    echo "  caddy-route reconcile"
  fi
fi

# ---------------------------------------------------------------------------
# Step 9: Post-condition checks (only meaningful against a running container
# that we just mutated — a no-change run does zero work and skips these).
# ---------------------------------------------------------------------------

if [[ "$was_running" -eq 1 ]]; then
  echo ""
  echo "=== Post-condition assertions ==="

  # Validate rendered Caddyfile adapts.
  if docker exec caddy caddy adapt --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1; then
    echo "  PASS: Caddyfile adapts"
  else
    echo "  FAIL: Caddyfile does not adapt:"
    docker exec caddy caddy adapt --config /etc/caddy/Caddyfile --adapter caddyfile 2>&1 || true
    exit 1
  fi

  # CrowdSec bouncer link — when a key is configured, prove decisions
  # actually stream from the host LAPI into caddy. The bouncer plugin is
  # fail-open (enable_hard_fails off), so a broken link is SILENT: caddy
  # keeps serving with zero protection. This assertion is the only thing
  # that catches it. The stream bouncer connects on its own retry loop —
  # allow a few ticker intervals (ticker_interval 60s) before failing.
  if [[ -n "$CROWDSEC_BOUNCER_KEY" ]]; then
    cs_healthy=0
    for _i in $(seq 1 12); do
      if docker exec caddy caddy crowdsec health --address unix//run/caddy-admin.sock >/dev/null 2>&1; then
        cs_healthy=1
        break
      fi
      sleep 5
    done
    if [[ "$cs_healthy" -eq 1 ]]; then
      echo "  PASS: CrowdSec bouncer link healthy (decisions streaming from host LAPI)"
    else
      echo "  FAIL: 'caddy crowdsec health' did not pass within 60s" >&2
      echo "        The edge is running UNPROTECTED — the bouncer fails open." >&2
      echo "        Diagnose:" >&2
      echo "          docker exec caddy caddy crowdsec ping --address unix//run/caddy-admin.sock" >&2
      echo "          cscli bouncers list                 (is caddy-edge registered?)" >&2
      echo "          grep listen_uri /etc/crowdsec/config.yaml   (default-bridge IPv4:8080 — root-tier 54-crowdsec)" >&2
      echo "          nft list table inet bootstrap_crowdsec; ufw status   (edge INPUT policy — 54-crowdsec)" >&2
      exit 1
    fi
  fi

  # Verify route listing works.
  if "$STACK_DIR/bin/caddy-route" list >/dev/null 2>&1; then
    echo "  PASS: caddy-route list works"
  else
    echo "  WARNING: caddy-route list failed"
  fi

  # Preserve main's running-stack IPv6 and wildcard certificate checks.
  docker inspect caddy | jq -e '
    .[0].NetworkSettings.Ports as $ports |
    all(["80/tcp", "443/tcp"][]; . as $port |
      any($ports[$port][]?; .HostIp == "::" and .HostPort == ($port | split("/")[0])))
  ' >/dev/null || { echo "ERROR: missing Caddy IPv6 publication" >&2; exit 1; }
  curl -6 -sS --noproxy '*' --max-time 5 -o /dev/null 'http://[::1]/'
  timeout 5 bash -c ':</dev/tcp/::1/443'
  if [[ -n "$wildcards" ]]; then
    read -ra wildcard_labels <<< "$wildcards"
    base_domain="$(get_caddy_conf base_domain "")"
    for label in "${wildcard_labels[@]}"; do
      case "$label" in
        '*') zone_fqdn="$base_domain" ;;
        host) zone_fqdn="$wildcard_hostname.$base_domain" ;;
        *) zone_fqdn="$label.$base_domain" ;;
      esac
      [[ -n "$base_domain" ]] || { echo "ERROR: wildcard base domain missing" >&2; exit 1; }
      readiness_hosts=("bootstrap-readiness.$zone_fqdn")
      if [[ "$label" == host && "$host_wildcard" == true ]]; then
        readiness_hosts+=("$zone_fqdn")
      fi
      for readiness_host in "${readiness_hosts[@]}"; do
      ready=0
      for _i in $(seq 1 18); do
        if curl -fsS --noproxy '*' --max-time 5 \
          --resolve "$readiness_host:443:127.0.0.1" \
          -o /dev/null "https://$readiness_host/"; then
          ready=1
          break
        fi
        sleep 5
      done
      [[ "$ready" -eq 1 ]] || { echo "ERROR: HTTPS not ready for $readiness_host" >&2; exit 1; }
      done
    done
  fi
fi

# ---------------------------------------------------------------------------
# Step 9.5: Write the discovery file exactly once, with the final running
# state. Skipped when nothing changed AND the recorded state already matches
# (avoids rewriting central.json every no-op run — R6).
# ---------------------------------------------------------------------------

central_json "$was_running"
rm -f "$STACK_DIR/.image-update-pending"
# A stopped stack has not applied its pending service/environment changes.
if [[ "$was_running" -eq 1 ]]; then
  rm -f "$STACK_DIR/.compose-update-pending"
fi

echo ""
if [[ "$was_running" -eq 1 ]]; then
  rm -f "$STACK_DIR/.config-update-pending"
fi
echo "60-caddy complete."
