#!/usr/bin/env bash
# Manual operator-only acceptance. Never execute from an agent session.
set -euo pipefail
export LC_ALL=C

[[ $(id -u) == 0 ]] || { echo 'ERROR: run manually in an existing operator root shell' >&2; exit 1; }
for command in docker jq curl ss nft ufw systemctl python3 awk sort; do
  command -v "$command" >/dev/null
done

# Resolve only an already-local image to an immutable ID; never pull implicitly.
image=$(docker image inspect --format '{{.Id}}' "${LAPI_PROBE_IMAGE:-curlimages/curl:latest}")
[[ "$image" =~ ^sha256:[a-f0-9]{64}$ ]] || { echo 'ERROR: invalid local probe image ID' >&2; exit 1; }
containers=()
cleanup() {
  local result=$? name
  trap - EXIT INT TERM
  for name in "${containers[@]}"; do
    if docker container inspect "$name" >/dev/null 2>&1; then
      if ! docker rm -f "$name" >/dev/null; then
        printf 'ERROR: could not remove temporary probe %s\n' "$name" >&2
        result=1
      fi
    fi
  done
  if (( result == 0 )); then
    echo 'PASS: host and edge reachable; default-bridge caller blocked; Caddy bouncer healthy.'
  fi
  exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

for service in docker bootstrap-crowdsec-guard crowdsec crowdsec-firewall-bouncer; do
  if ! systemctl is-active --quiet "$service"; then
    printf 'ERROR: service is not active: %s\n' "$service" >&2
    exit 1
  fi
  printf 'Service active: %s\n' "$service"
done

bridge_json=$(docker network inspect bridge)
edge_json=$(docker network inspect edge)
gateway=$(jq -er '[.[0].IPAM.Config[].Gateway | select(type == "string" and (contains(":") | not))] |
  if length == 1 then .[0] else error("expected one default bridge IPv4 gateway") end' <<< "$bridge_json")
jq -e '.[0] | .Driver == "bridge" and .Scope == "local" and .Internal == false' <<< "$edge_json" >/dev/null || {
  echo 'ERROR: edge must be a local non-internal bridge' >&2; exit 1;
}
subnet=$(jq -er '[.[0].IPAM.Config[].Subnet | select(contains(":") | not)] |
  if length == 1 then .[0] else error("expected one edge IPv4 subnet") end' <<< "$edge_json")
edge_interface=$(jq -er '.[0] | .Options["com.docker.network.bridge.name"] // ("br-" + (.Id[0:12]))' <<< "$edge_json")
[[ "$edge_interface" =~ ^[a-zA-Z0-9_.-]{1,15}$ ]] || { echo 'ERROR: invalid edge interface name' >&2; exit 1; }
caddy_json=$(docker inspect caddy --format '{{json .NetworkSettings.Networks}}')
jq -e 'keys == ["edge"]' <<< "$caddy_json" >/dev/null || {
  echo 'ERROR: Caddy must be attached only to edge' >&2; exit 1;
}
caddy_ip=$(jq -er '.edge.IPAddress' <<< "$caddy_json")
expected_ip=$(python3 -c 'import ipaddress,sys; print(ipaddress.IPv4Network(sys.argv[1])[2])' "$subnet")
[[ "$caddy_ip" == "$expected_ip" ]] || { echo 'ERROR: Caddy does not use its edge subnet-plus-two reservation' >&2; exit 1; }
# getent hosts can prefer IPv6 and omit the IPv4 result on dual-stack hosts.
# Inspect only the exact Docker-injected alias, tolerating duplicate identical rows.
mapping=$(docker exec caddy awk '
  /^[0-9]+\./ {
    for (i = 2; i <= NF && substr($i, 1, 1) != "#"; i++) {
      if ($i == "host.docker.internal") { print $1; break }
    }
  }
' /etc/hosts | sort -u)
printf 'Default bridge IPv4 gateway: %s\nCaddy injected host.docker.internal IPv4: %s\n' "$gateway" "${mapping:-<none>}"
[[ "$mapping" == "$gateway" ]] || {
  echo 'ERROR: Caddy injected host.docker.internal IPv4 mapping differs from default bridge gateway' >&2; exit 1;
}
printf 'LAPI destination: %s:8080\nPermitted edge: %s on %s\nCaddy IP: %s\n' "$gateway" "$subnet" "$edge_interface" "$caddy_ip"

listeners=$(ss -H -lnt 'sport = :8080')
printf 'Listener:\n%s\n' "$listeners"
[[ $(awk '{print $4}' <<< "$listeners") == "$gateway:8080" ]] || {
  echo 'ERROR: expected exactly one LAPI listener at the default bridge gateway' >&2; exit 1;
}
guard=$(nft list table inet bootstrap_crowdsec)
printf 'Effective guard:\n%s\n' "$guard"
grep -Eq 'type filter hook input priority (filter - 10|-10); policy accept;' <<< "$guard" || {
  echo 'ERROR: expected early INPUT guard hook missing' >&2; exit 1;
}
for rule in \
  "ip daddr $gateway tcp dport 8080 iifname \"lo\" accept" \
  "ip daddr $gateway tcp dport 8080 iifname \"$edge_interface\" ip saddr $subnet accept" \
  "ip daddr $gateway tcp dport 8080 drop"; do
  grep -Fq "$rule" <<< "$guard" || { printf 'ERROR: expected guard rule missing: %s\n' "$rule" >&2; exit 1; }
done
ufw_status=$(ufw status verbose)
printf 'UFW:\n%s\n' "$ufw_status"
grep -Fxq 'Status: active' <<< "$ufw_status" || { echo 'ERROR: UFW is not active' >&2; exit 1; }

code=$(curl --noproxy '*' --connect-timeout 3 --max-time 5 -sS -o /dev/null \
  -w '%{http_code}' "http://$gateway:8080/health")
printf 'Host HTTP %s\n' "$code"
[[ "$code" == 200 ]]

prefix="lapi-probe-$(date +%s)-$$"
containers+=("$prefix-edge")
code=$(docker run --rm --pull=never --network edge --name "$prefix-edge" \
  --add-host host.docker.internal:host-gateway --entrypoint curl "$image" \
  --noproxy '*' --connect-timeout 3 --max-time 5 -sS -o /dev/null -w '%{http_code}' \
  http://host.docker.internal:8080/health)
printf 'Edge HTTP %s\n' "$code"
[[ "$code" == 200 ]]

containers+=("$prefix-bridge")
if code=$(docker run --rm --pull=never --network bridge --name "$prefix-bridge" \
  --entrypoint curl "$image" --noproxy '*' --connect-timeout 3 --max-time 5 \
  -sS -o /dev/null -w '%{http_code}' "http://$gateway:8080/health"); then
  printf 'FAIL: default-bridge caller reached LAPI (HTTP %s)\n' "$code" >&2
  exit 1
else
  rc=$?
  printf 'Default-bridge HTTP %s; curl exit %s\n' "$code" "$rc"
  [[ "$rc" == 28 && "$code" == 000 ]] || {
    echo 'INVALID negative probe: expected curl timeout 28 and HTTP 000' >&2; exit 1;
  }
fi

docker exec caddy caddy crowdsec health --address unix//run/caddy-admin.sock
docker exec caddy caddy crowdsec ping --address unix//run/caddy-admin.sock
echo 'NetBird ingress is an approved exception; its ACLs and external/public paths are not tested here.'
echo 'No services/firewalls were restarted or reloaded; no routes or decisions were changed.'
