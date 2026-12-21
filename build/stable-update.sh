#!/usr/bin/env bash
# Run only from the trusted main checkout, never execute files from a candidate.
set -euo pipefail
[[ $GITHUB_REPOSITORY == htx996/shairport-sync && $GITHUB_REF == refs/heads/main ]] || exit 1
[[ $GITHUB_EVENT_NAME == schedule || $GITHUB_EVENT_NAME == workflow_dispatch ]] || exit 1
[[ $VERSION =~ ^[0-9]+(\.[0-9]+){1,2}$ && $COMMIT =~ ^[0-9a-f]{40}$ ]] || exit 1
repo="repos/$GITHUB_REPOSITORY"
branch="update/shairport-$VERSION-${GITHUB_SHA:0:8}"

check_main() {
  test "$(gh api "$repo/branches/main" --jq .commit.sha)" = "$GITHUB_SHA"
}
check_main
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
python3 build/check-upstream.py --update "$VERSION" "$COMMIT"
git add -- upstream-versions.json
test "$(git diff --cached --name-only)" = upstream-versions.json
tree=$(git write-tree)

# Existing candidates may be retried, never rebased or force pushed.
if [[ $1 == prepare ]]; then
  refs=$(git ls-remote --heads origin "refs/heads/$branch")
  if [[ -z $refs ]]; then
    git switch -c "$branch"
    git -c user.name='github-actions[bot]' \
        -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
        commit -m "Update Shairport Sync to $VERSION"
    git push origin "HEAD:refs/heads/$branch"
  fi
fi
git fetch --no-tags origin "refs/heads/$branch"
sha=$(git rev-parse FETCH_HEAD)
# One direct child of the checked main, with only the expected lockfile delta.
test "$(git show -s --format=%P "$sha")" = "$GITHUB_SHA"
test "$(git rev-parse "$sha^{tree}")" = "$tree"

if [[ $1 == prepare ]]; then
  echo "sha=$sha" >> "$GITHUB_OUTPUT"
  echo "[Review $VERSION]($GITHUB_SERVER_URL/$GITHUB_REPOSITORY/compare/$GITHUB_SHA...$sha)" >> "$GITHUB_STEP_SUMMARY"
  exit 0
fi
[[ $1 == merge && $sha == "$CANDIDATE" ]] || exit 1
snapshot=$(bash build/release-baseline.sh)
test "$snapshot" = "$(printf 'receiver=%s\npanel=%s' "$RECEIVER_DIGEST" "$PANEL_DIGEST")"
check_main
merged=$(gh api --method POST "$repo/merges" -f base=main -f head="$sha" \
    -f commit_message="Merge tested Shairport Sync $VERSION ($sha)" --jq .sha)
[[ $merged =~ ^[a-f0-9]{40}$ ]] || exit 1
test "$(gh api "$repo/git/commits/$merged" --jq .tree.sha)" = "$tree"
test "$(gh api "$repo/branches/main" --jq .commit.sha)" = "$merged"
echo "sha=$merged" >> "$GITHUB_OUTPUT"
echo "[Merged $VERSION]($GITHUB_SERVER_URL/$GITHUB_REPOSITORY/commit/$merged)" >> "$GITHUB_STEP_SUMMARY"
