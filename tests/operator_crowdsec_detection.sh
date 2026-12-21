#!/usr/bin/env bash
# Manual operator-only acceptance. Never run this from an agent session.
set -euo pipefail

[[ $(id -u) == 0 ]] || { echo 'ERROR: run manually in an existing operator root shell' >&2; exit 1; }
: "${LAPI_PROBE_IMAGE:?set an approved locally available curl image ID}"
for command in docker caddy-route cscli crowdsec jq sha256sum; do
  command -v "$command" >/dev/null
done
parser=/etc/crowdsec/parsers/s02-enrich/whitelists.yaml
scenario=/etc/crowdsec/scenarios/http-probing.yaml
[[ $(sha256sum "$parser" | cut -d' ' -f1) == 940322deea257698388981529bbd59a62dc963e4dd489db44fccbfd127903a5d ]] || {
  echo 'ERROR: whitelist differs from inspected v0.3; review before testing' >&2; exit 1;
}
[[ $(sha256sum "$scenario" | cut -d' ' -f1) == 37ae1c9aded8bf4a198aba5d38a4d651831c2b4dfe3e8a50efd13d2f2d78209e ]] || {
  echo 'ERROR: scenario differs from inspected v0.5; review before testing' >&2; exit 1;
}
docker image inspect "$LAPI_PROBE_IMAGE" >/dev/null
umask 077
work=$(mktemp -d /opt/infra/caddy/.crowdsec-detection.XXXXXX)
app="cs-detection-$(date +%s)-$$"
host="$app.invalid"
client="$app-client"
client_ip=''
caddy_ip=''
registered=0
container_created=0
parser_changed=0
printf 'Test evidence and backup: %s\n' "$work"

request_code() {
  docker exec "$client" curl --noproxy '*' --connect-timeout 3 --max-time 5 \
    --insecure --resolve "$host:443:$caddy_ip" -sS -o /dev/null -w '%{http_code}' \
    "https://$host/ready"
}

cleanup() {
  local result=$? failed=0 recovered=0 code attempt
  trap - EXIT INT TERM
  set +e
  if (( parser_changed )); then
    cp -a --remove-destination -- "$work/whitelists.original" "$parser" &&
      crowdsec -t -c /etc/crowdsec/config.yaml && systemctl restart crowdsec || failed=1
  fi
  if [[ -n "$client_ip" ]]; then
    cscli decisions delete --ip "$client_ip" --origin crowdsec \
      --scenario crowdsecurity/http-probing || failed=1
  fi
  # Keep the IP reserved until the decision removal reaches the bouncers.
  if (( registered && container_created )) && [[ -n "$client_ip" && -n "$caddy_ip" ]]; then
    for attempt in $(seq 1 18); do
      code=$(request_code)
      if [[ "$code" == 200 ]]; then recovered=1; break; fi
      sleep 5
    done
    (( recovered )) || failed=1
  fi
  if (( registered )); then caddy-route deregister "$app" || failed=1; fi
  if (( container_created && ! failed )); then docker rm -f "$client" || failed=1; fi
  if (( failed )); then
    printf 'ERROR: cleanup incomplete; retain client IP reservation and inspect %s\n' "$work" >&2
    result=1
  else
    echo 'Cleanup complete: original whitelist restored, test decision/route/client removed.'
  fi
  exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

printf '%s\n' "$host {" ' tls internal' ' @ready path /ready' ' route {' \
  '  crowdsec' '  respond @ready "Detection baseline" 200' \
  '  respond "Not found" 404' ' }' '}' > "$work/test.caddy"
registered=1
caddy-route register "$app" "$work/test.caddy"
container_created=1
docker run -d --pull=never --network edge --name "$client" \
  --entrypoint /bin/sh "$LAPI_PROBE_IMAGE" -c 'sleep 1800'
client_ip=$(docker inspect "$client" --format '{{(index .NetworkSettings.Networks "edge").IPAddress}}')
caddy_ip=$(docker inspect caddy --format '{{(index .NetworkSettings.Networks "edge").IPAddress}}')
[[ "$client_ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ && "$client_ip" != "$caddy_ip" ]]
printf 'Dedicated client: %s; hostname: %s\n' "$client_ip" "$host"
[[ $(request_code) == 200 ]]
cscli decisions list --ip "$client_ip" -o json | jq -e 'length == 0' >/dev/null

# Replace only the enabled parser entry; preserve its original file/symlink.
# All other client/hostname combinations retain the exact original whitelist.
cp -a -- "$parser" "$work/whitelists.original"
{
  printf 'filter: "evt.Meta.source_ip != '\''%s'\'' || evt.Meta.target_fqdn != '\''%s'\''"\n' "$client_ip" "$host"
  cat "$parser"
} > "$work/whitelists.candidate"
chmod 0644 "$work/whitelists.candidate"
parser_changed=1
mv -T -- "$work/whitelists.candidate" "$parser"
crowdsec -t -c /etc/crowdsec/config.yaml
systemctl restart crowdsec

# One exec avoids Docker startup overhead between distinct requests.
# The inspected scenario has capacity 10, leakspeed 10s, and distinct http_path.
docker exec "$client" /bin/sh -c '
  for n in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    if code=$(curl --noproxy "*" --connect-timeout 3 --max-time 5 --insecure \
      --resolve "$1:443:$2" -sS -o /dev/null -w "%{http_code}" \
      "https://$1/detection-probe-$n"); then
      printf "Probe %s: HTTP %s\n" "$n" "$code"
      case "$code" in 404|403) ;; *) exit 1 ;; esac
    else
      echo "Transport blocked; inspect automatic detection evidence next."
      break
    fi
  done
' sh "$host" "$caddy_ip"

detected=0
for attempt in $(seq 1 20); do
  printf 'Detection evidence check %s/20\n' "$attempt"
  cscli alerts list --ip "$client_ip" --scenario crowdsecurity/http-probing \
    --kind crowdsec --since 10m -o json > "$work/alerts.json"
  if jq -e --arg ip "$client_ip" --arg host "$host" 'any(.[];
    .kind == "crowdsec" and .scenario == "crowdsecurity/http-probing" and
    .source.ip == $ip and .events_count > 10 and .simulated != true and
    any(.events[]?.meta[]?; .key == "target_fqdn" and .value == $host) and
    any(.decisions[]?; .origin == "crowdsec" and .value == $ip and
      .type == "ban" and .simulated != true))' "$work/alerts.json" >/dev/null; then
    detected=1
    break
  fi
  sleep 3
done
cscli metrics show acquisition parsers
jq '[.[] | {id, kind, scenario, source, events_count, simulated, decisions}]' "$work/alerts.json"
(( detected )) || { echo 'FAIL: no matching automatic alert and non-simulated ban within 60s' >&2; exit 1; }
echo 'PASS: live Caddy requests triggered automatic HTTP probing detection and a ban.'
