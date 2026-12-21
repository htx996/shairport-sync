#!/usr/bin/env bash
# Promote the tested pair only after validating the exact source tree on main.
set -euo pipefail

[[ $GITHUB_REPOSITORY == htx996/shairport-sync && $GITHUB_REF == refs/heads/main ]] || exit 1
[[ $GITHUB_EVENT_NAME == workflow_dispatch || $GITHUB_EVENT_NAME == schedule ]] || exit 1
[[ $# == 0 || ($# == 1 && $1 == --check) ]] || exit 1
[[ $GITHUB_EVENT_NAME != schedule || -n ${TESTED_SHA:-} ]] || exit 1
revision=${TESTED_SHA:-$GITHUB_SHA}
main=${RELEASE_SHA:-$GITHUB_SHA}
[[ $revision =~ ^[a-f0-9]{40}$ && $main =~ ^[a-f0-9]{40}$ ]] || exit 1
test "$(git rev-parse HEAD)" = "$main"
test "$(gh api "repos/$GITHUB_REPOSITORY/git/commits/$revision" --jq .tree.sha)" = "$(git rev-parse 'HEAD^{tree}')"
version=$(jq -er .shairport_sync.version upstream-versions.json)
commit=$(jq -er .shairport_sync.commit upstream-versions.json)
[[ $version =~ ^[0-9]+(\.[0-9]+){1,2}$ ]] || exit 1
[[ $RECEIVER_DIGEST =~ ^sha256:[0-9a-f]{64}$ && $PANEL_DIGEST =~ ^sha256:[0-9a-f]{64}$ ]] || exit 1
upstream=repos/mikebrady/shairport-sync
test "$(gh api "$upstream/releases/latest" --jq .tag_name)" = "$version"
test "$(gh api "$upstream/commits/$version" --jq .sha)" = "$commit"

check_main() {
  test "$(gh api "repos/$GITHUB_REPOSITORY/branches/main" --jq .commit.sha)" = "$main"
}
check_main
names=(airplay airplay-panel)
previous=("$RECEIVER_DIGEST" "$PANEL_DIGEST")
release="$version-${main:0:8}"
rollback="rollback-$release"
digest() {
  docker buildx imagetools inspect --format '{{.Manifest.Digest}}' "$1"
}
point() {
  docker buildx imagetools create --prefer-index=false --tag "$1:$2" "$1@$3"
  test "$(digest "$1:$2")" = "$3"
}
for i in 0 1; do
  repo="hanfu1997/${names[i]}"
  test "$(digest "$repo:latest")" = "${previous[i]}"
  image="${names[i]}-ci:stable"
  test "$(docker inspect -f '{{.Os}}/{{.Architecture}}' "$image")" = linux/amd64
  test "$(docker inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")" = "$revision"
  test "$(docker inspect -f '{{index .Config.Labels "org.opencontainers.image.version"}}' "$image")" = "$version"
done

if [[ ${1:-} == --check ]]; then
  echo "Rehearsal passed: $version, tested revision $revision, main $main. No tags written."
  exit 0
fi
printf '%s' "${DOCKERHUB_TOKEN:?}" | docker login -u "${DOCKERHUB_USERNAME:?}" --password-stdin
unset DOCKERHUB_TOKEN

# A unique build tag avoids overwriting a previous rollback point on a retry.
rollback="$rollback-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
for i in 0 1; do
  repo="hanfu1997/${names[i]}"
  image="${names[i]}-ci:stable"
  point "$repo" "$rollback" "${previous[i]}"
  docker tag "$image" "$repo:$release"
  docker push "$repo:$release"
  candidate[i]=$(digest "$repo:$release")
  [[ ${candidate[i]} =~ ^sha256:[0-9a-f]{64}$ ]] || exit 1
  docker pull --platform linux/amd64 "$repo@${candidate[i]}"
  test "$(docker inspect -f '{{.Id}}' "$image")" = "$(docker inspect -f '{{.Id}}' "$repo@${candidate[i]}")"
done

# Docker Hub has no two-repository transaction. Restore only our own writes.
restore() {
  local i repo current
  trap - EXIT INT TERM
  set +e
  for i in 1 0; do
    repo="hanfu1997/${names[i]}"
    current=$(digest "$repo:latest")
    if [[ $current == "${candidate[i]}" ]]; then
      point "$repo" latest "${previous[i]}" || echo "::error::Check $repo:$rollback"
    fi
  done
  exit 1
}
check_main
trap restore EXIT
trap "exit 1" INT TERM
for i in 0 1; do
  repo="hanfu1997/${names[i]}"
  test "$(digest "$repo:latest")" = "${previous[i]}"
  point "$repo" latest "${candidate[i]}"
done
for i in 0 1; do
  repo="hanfu1997/${names[i]}"
  test "$(digest "$repo:latest")" = "${candidate[i]}"
  test "$(digest "$repo:$rollback")" = "${previous[i]}"
  point "$repo" previous "${previous[i]}"
  echo "$repo:$release and latest verified at ${candidate[i]}, previous tag $rollback" | tee -a "$GITHUB_STEP_SUMMARY"
done
trap - EXIT INT TERM
