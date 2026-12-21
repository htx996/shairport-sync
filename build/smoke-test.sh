#!/bin/bash
set -euo pipefail

receiver_image=$1
panel_image=$2
expected_version=$3
receiver=sps-ci-receiver
second=sps-ci-second
panel=sps-ci-panel
test_dir=$(mktemp -d)

cleanup() {
  local result=$?
  if (( result )); then
    docker inspect --format '{{json .State.Health}}' "$receiver" "$second" >&2 || true
    docker logs "$receiver" >&2 || true
    docker logs "$second" >&2 || true
    docker logs "$panel" >&2 || true
    docker exec -e DBUS_SYSTEM_BUS_ADDRESS=unix:path=/run/shairport-sync/system-bus "$receiver" \
      timeout 4 avahi-browse -prt _airplay._tcp >&2 || true
  fi
  docker rm -f "$panel" "$second" "$receiver" >/dev/null 2>&1 || true
  rm -rf "$test_dir"
}
trap cleanup EXIT

retry() {
  local attempt
  for ((attempt = 0; attempt < 30; attempt++)); do
    if "$@"; then return; fi
    sleep 1
  done
  return 1
}

sps_version=$(docker run --rm --entrypoint shairport-sync "$receiver_image" -V)
nqptp_version=$(docker run --rm --entrypoint nqptp "$receiver_image" -V)
echo "$sps_version"
echo "$nqptp_version"
[[ "$sps_version" == "$expected_version"-* ]]
smi=$(grep -oE 'smi[0-9]+' <<< "$sps_version")
grep -Fq "$smi" <<< "$nqptp_version"
for feature in AirPlay2 Avahi ALSA soxr convolution metadata dbus mpris; do
  grep -Fqi "$feature" <<< "$sps_version"
done
grep -q -- '-mrp-' <<< "$sps_version"

mkdir "$test_dir/config" "$test_dir/data" "$test_dir/media"
cp config/{shairport-sync.conf,model.env} "$test_dir/config/"
cp data/settings.json "$test_dir/data/"
run_receiver() {
  docker run -d --name "$receiver" --ipc=shareable \
    -p 127.0.0.1::7000 \
    -v "$test_dir/config:/config" -v "$test_dir/media:/run/shairport-sync" "$@"
}

read_airplay_records() {
  docker exec -e DBUS_SYSTEM_BUS_ADDRESS=unix:path=/run/shairport-sync/system-bus "$receiver" \
    timeout 4 avahi-browse -prt _airplay._tcp
}

read_airplay_record() {
  local records
  records=$(read_airplay_records 2>/dev/null) || return 1
  grep -m 1 -E '^=;.*model=AirPort10,115' <<< "$records"
}

airplay_identity() {
  grep -oE '(deviceid|pi|pk|psi)=[A-Fa-f0-9:-]+' | sort
}

legacy_psi_identity() {
  awk '/^psi=/ { $0 = tolower($0) } { print }'
}

check_airplay_info() {
  local endpoint psi
  endpoint=$(docker port "$receiver" 7000/tcp)
  psi=$(sed -n 's/^psi=//p' <<< "$1")
  python3 - "${endpoint##*:}" "$psi" "$2" <<'PY'
from plistlib import loads
from socket import create_connection
import sys

with create_connection(("127.0.0.1", int(sys.argv[1])), timeout=5) as connection:
    connection.sendall(b"GET /info RTSP/1.0\r\nCSeq: 1\r\n\r\n")
    with connection.makefile("rb") as response:
        status = response.readline().split()
        assert status[1] == b"200", status
        headers = {}
        while (line := response.readline().strip()):
            name, value = line.split(b":", 1)
            headers[name.lower()] = value.strip()
        body = response.read(int(headers[b"content-length"]))
        info = loads(body)
        assert info["psi"] == sys.argv[2]
        assert bool(info["statusFlags"] & (1 << 10)) == (sys.argv[3] == "1"), info["statusFlags"]
PY
}

if [[ -n "${LEGACY_RECEIVER:-}" ]]; then
  echo "Record the previously published receiver identity before upgrading its config directory"
  run_receiver "$LEGACY_RECEIVER"
  baseline_record=$(retry read_airplay_record)
  baseline_identity=$(airplay_identity <<< "$baseline_record")
  docker exec "$receiver" cat /config/airplay-device-id > "$test_dir/airplay-device-id-before"
  docker rm -f "$receiver" >/dev/null
fi

run_receiver "$receiver_image"
echo "Check AirPlay 2 and RAOP advertisements"
record=$(retry read_airplay_record)
identity=$(airplay_identity <<< "$record")
for field in deviceid pi pk psi; do
  grep -q "^$field=" <<< "$identity"
done
grep -Eq '^psi=[0-9A-F]{8}(-[0-9A-F]{4}){3}-[0-9A-F]{12}$' <<< "$identity"
echo "Compare the AirPlay 2 Bonjour psi to RTSP /info"
check_airplay_info "$identity" 0
if [[ -n "${LEGACY_RECEIVER:-}" ]]; then
  echo "Compare deviceid, pi, pk and the psi UUID across the upgrade"
  test "$(legacy_psi_identity <<< "$baseline_identity")" = "$(legacy_psi_identity <<< "$identity")"
  docker exec "$receiver" cat /config/airplay-device-id | cmp "$test_dir/airplay-device-id-before" -
fi
raop=$(docker exec -e DBUS_SYSTEM_BUS_ADDRESS=unix:path=/run/shairport-sync/system-bus "$receiver" timeout 4 avahi-browse -prt _raop._tcp)
grep -Eq '^=;.*am=ShairportSync' <<< "$raop"

check_media_bus() {
  local names
  names=$(docker exec "$receiver" dbus-send --bus=unix:path=/run/shairport-sync/media-bus \
    --print-reply --dest=org.freedesktop.DBus / org.freedesktop.DBus.ListNames) || return 1
  grep -Fq org.gnome.ShairportSync <<< "$names" &&
    grep -Fq org.mpris.MediaPlayer2.ShairportSync <<< "$names"
}
echo "Check media interfaces and metadata FIFO"
retry check_media_bus
docker exec "$receiver" test -p /tmp/shairport-sync-metadata
docker exec "$receiver" dbus-send --bus=unix:path=/run/shairport-sync/media-bus \
  --print-reply --dest=org.mpris.MediaPlayer2.ShairportSync /org/mpris/MediaPlayer2 \
  org.freedesktop.DBus.Properties.Get string:org.mpris.MediaPlayer2.Player string:PlaybackStatus

receiver_healthy() {
  [[ "$(docker inspect --format '{{.State.Health.Status}}' "$1")" == healthy ]]
}
echo "Check Docker receiver health"
retry receiver_healthy "$receiver"

echo "Check the receiver identity after Docker restart"
docker restart "$receiver" >/dev/null
after=$(retry read_airplay_record)
test "$identity" = "$(airplay_identity <<< "$after")"
test -s "$test_dir/config/airplay-device-id"
cmp config/shairport-sync.conf "$test_dir/config/shairport-sync.conf"
cmp config/model.env "$test_dir/config/model.env"
cmp data/settings.json "$test_dir/data/settings.json"

echo "Check external Avahi and shared NQPTP with a second receiver"
mkdir "$test_dir/second-config"
sed 's/name = "AirPlay";/name = "AirPlay CI Second"; port = 7001;/' \
  config/shairport-sync.conf > "$test_dir/second-config/shairport-sync.conf"
cp config/model.env "$test_dir/second-config/"
printf '\ndiagnostics = { log_verbosity = 2; };\n' >> "$test_dir/second-config/shairport-sync.conf"
docker run -d --name "$second" --network "container:$receiver" --ipc "container:$receiver" \
  -v "$test_dir/second-config:/config" -v "$test_dir/media:/run/dbus:ro" \
  -e AVAHI_MODE=host -e DBUS_SYSTEM_BUS_ADDRESS=unix:path=/run/dbus/system-bus \
  -e ENABLE_NQPTP=0 "$receiver_image"
check_second_room() {
  local records
  records=$(read_airplay_records) || return 1
  awk -F';' '$1 == "=" && $9 == 7001 && $0 ~ /model=AirPort10,115/ { print; found=1; exit }
            END { if (!found) exit 1 }' <<< "$records"
}
retry docker exec "$second" bash -c 'exec 3<>/dev/tcp/127.0.0.1/7001'
second_record=$(retry check_second_room)
test "$identity" != "$(airplay_identity <<< "$second_record")"
retry receiver_healthy "$second"
docker rm -f "$second" >/dev/null

echo "Check the container exits when NQPTP fails"
docker exec "$receiver" pkill -TERM -x nqptp
test "$(timeout 15 docker wait "$receiver")" = 1

echo "Check legacy psi formatting on the same image and persisted device identity"
docker rm -f "$receiver" >/dev/null
run_receiver -e SPS_LEGACY_PSI=1 "$receiver_image"
legacy_record=$(retry read_airplay_record)
legacy_identity=$(airplay_identity <<< "$legacy_record")
test "$legacy_identity" = "$(legacy_psi_identity <<< "$identity")"
check_airplay_info "$legacy_identity" 0

if [[ "${CHECK_HOME_CONTROL_EXPERIMENT:-0}" == 1 ]]; then
  echo "Check opt-in HomeKit access flag and unchanged Bonjour identity"
  docker rm -f "$receiver" >/dev/null
  run_receiver -e SPS_EXPERIMENTAL_HOME_CONTROL=1 "$receiver_image"
  homekit_record=$(retry read_airplay_record)
  test "$(airplay_identity <<< "$homekit_record")" = "$identity"
  homekit_flags=$(grep -oE 'flags=0x[0-9A-Fa-f]+' <<< "$homekit_record")
  (( ${homekit_flags#flags=} & (1 << 10) ))
  check_airplay_info "$identity" 1
fi

echo "Check WebUI starts and reads the existing settings"
docker run -d --name "$panel" --network none \
  -e PANEL_HOST=127.0.0.1 -e PANEL_PASSWORD=ci-panel-pass -e EXPECTED_VERSION="$expected_version" \
  -v "$test_dir/config:/config" -v "$test_dir/data:/data" "$panel_image"
retry docker exec "$panel" python -c '
import base64
import json
import os
from urllib.request import Request, urlopen
headers = {"Authorization": "Basic " + base64.b64encode(b"admin:ci-panel-pass").decode()}
with urlopen(Request("http://127.0.0.1:8099/api/state", headers=headers), timeout=2) as response:
    state = json.load(response)
assert state["settings"]["model"] == "AirPort10,115"
assert state["settings"]["audio_device"] == "default"
assert state["version"] == os.environ["EXPECTED_VERSION"]
'

echo "Check live EQ writes are visible to the receiver without a restart"
test "$(docker inspect -f '{{index .Config.Labels "io.htx996.live-eq"}}' "$receiver")" = 1
before_eq=$(docker inspect -f '{{.State.StartedAt}}' "$receiver")
docker exec "$panel" python -c '
import base64, json
from urllib.request import Request, urlopen
headers = {"Authorization": "Basic " + base64.b64encode(b"admin:ci-panel-pass").decode(),
           "Content-Type": "application/json"}
url = "http://127.0.0.1:8099/api/live-eq"
body = {"enabled": True, "gains": [4, 2.5, -1, 0, 0, 0.5, 0]}
with urlopen(Request(url, headers=headers, data=json.dumps(body).encode()), timeout=3) as response:
    assert json.load(response) == body
with urlopen(Request(url, headers=headers), timeout=5) as response:
    assert json.load(response)["gains"] == body["gains"]
'
test "$(docker exec "$receiver" cat /config/live-eq.v1)" = "EQ1 1 8 5 -2 0 0 1 0"
test "$(docker inspect -f '{{.State.StartedAt}}' "$receiver")" = "$before_eq"
cmp config/shairport-sync.conf "$test_dir/config/shairport-sync.conf"
cmp data/settings.json "$test_dir/data/settings.json"
