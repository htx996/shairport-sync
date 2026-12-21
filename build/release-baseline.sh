#!/usr/bin/env bash
# Capture both public manifests before CI, then compare them again before merge.
set -euo pipefail
for name in airplay airplay-panel; do
  ref="hanfu1997/$name:latest"
  digest=$(docker buildx imagetools inspect --format '{{.Manifest.Digest}}' "$ref")
  [[ $digest =~ ^sha256:[0-9a-f]{64}$ ]] || exit 1
  if [[ $name == airplay ]]; then
    echo "receiver=$digest"
  else
    echo "panel=$digest"
  fi
done
