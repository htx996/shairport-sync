#!/bin/bash
set -euo pipefail

receiver_image=$1
panel_image=$2
receiver=sps-ci-receiver
panel=sps-ci-panel
test_dir=$(mktemp -d)

cleanup() {
  local result=$?
  if (( result )); then
    docker logs "$receiver" >&2 || true
    docker logs "$panel" >&2 || true
  fi
  docker rm -f "$panel" "$receiver" >/dev/null 2>&1 || true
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
smi=$(grep -oE 'smi[0-9]+' <<< "$sps_version")
grep -Fq "$smi" <<< "$nqptp_version"
for feature in AirPlay2 Avahi ALSA soxr convolution metadata dbus mpris; do
  grep -Fqi "$feature" <<< "$sps_version"
done

mkdir "$test_dir/config" "$test_dir/data"
cp config/{shairport-sync.conf,model.env} "$test_dir/config/"
cp data/settings.json "$test_dir/data/"
docker run -d --name "$receiver" -v "$test_dir/config:/config" "$receiver_image"

read_airplay_record() {
  local records
  records=$(docker exec -e DBUS_SYSTEM_BUS_ADDRESS=unix:path=/run/shairport-sync/system-bus "$receiver" timeout 4 avahi-browse -prt _airplay._tcp 2>/dev/null) || return 1
  grep -m 1 -E '^=;.*model=AirPort10,115' <<< "$records"
}

record=$(retry read_airplay_record)
identity=$(grep -oE 'deviceid=[0-9A-Fa-f:]+' <<< "$record")
test -n "$identity"
raop=$(docker exec -e DBUS_SYSTEM_BUS_ADDRESS=unix:path=/run/shairport-sync/system-bus "$receiver" timeout 4 avahi-browse -prt _raop._tcp)
grep -Eq '^=;.*am=ShairportSync' <<< "$raop"

check_media_bus() {
  local names
  names=$(docker exec "$receiver" dbus-send --bus=unix:path=/run/shairport-sync/media-bus \
    --print-reply --dest=org.freedesktop.DBus / org.freedesktop.DBus.ListNames) || return 1
  grep -Fq org.gnome.ShairportSync <<< "$names" &&
    grep -Fq org.mpris.MediaPlayer2.ShairportSync <<< "$names"
}
retry check_media_bus
docker exec "$receiver" dbus-send --bus=unix:path=/run/shairport-sync/media-bus \
  --print-reply --dest=org.mpris.MediaPlayer2.ShairportSync /org/mpris/MediaPlayer2 \
  org.freedesktop.DBus.Properties.Get string:org.mpris.MediaPlayer2.Player string:PlaybackStatus

docker restart "$receiver" >/dev/null
grep -Fq "$identity" <<< "$(retry read_airplay_record)"
cmp config/shairport-sync.conf "$test_dir/config/shairport-sync.conf"
cmp config/model.env "$test_dir/config/model.env"
cmp data/settings.json "$test_dir/data/settings.json"

docker exec "$receiver" pkill -TERM -x nqptp
test "$(timeout 15 docker wait "$receiver")" = 1

docker run -d --name "$panel" --network none \
  -e PANEL_HOST=127.0.0.1 -e PANEL_PASSWORD=ci-panel-pass \
  -v "$test_dir/config:/config" -v "$test_dir/data:/data" "$panel_image"
retry docker exec "$panel" python -c '
import base64
import json
from urllib.request import Request, urlopen
headers = {"Authorization": "Basic " + base64.b64encode(b"admin:ci-panel-pass").decode()}
with urlopen(Request("http://127.0.0.1:8099/api/state", headers=headers), timeout=2) as response:
    state = json.load(response)
assert state["settings"]["model"] == "AirPort10,115"
assert state["settings"]["audio_device"] == "default"
assert state["version"]
'
