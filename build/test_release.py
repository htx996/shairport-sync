"""Offline regression tests. Use a disposable Git remote, never live CI credentials."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class StableUpdate(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = dict(PATH=str(self.root) + os.pathsep + os.environ["PATH"],
                        HOME=temp.name, GITHUB_REPOSITORY="htx996/shairport-sync",
                        GITHUB_REF="refs/heads/main", GITHUB_EVENT_NAME="schedule",
                        GITHUB_SERVER_URL="https://example.invalid",
                        GITHUB_STEP_SUMMARY="summary", GITHUB_OUTPUT="outputs",
                        VERSION="5.10", COMMIT="a" * 40, RECEIVER_DIGEST="sha256:" + "1"*64,
                        PANEL_DIGEST="sha256:" + "2"*64)
        self.git("init", "-q", "-b", "main")
        self.git("init", "-q", "--bare", "remote.git")
        self.git("remote", "add", "origin", str(self.root / "remote.git"))
        (self.root / "build").mkdir()
        for name in ("check-upstream.py", "stable-update.sh", "release-baseline.sh"):
            shutil.copy(Path(__file__).with_name(name), self.root / "build")
        self.lock = self.root / "upstream-versions.json"
        self.lock.write_text(json.dumps({
            "shairport_sync": {"version": "5.9", "commit": "b"*40},
            "nqptp": {"commit": "c"*40}}))
        self.git("add", "build", self.lock.name)
        self.git("-c", "user.name=test", "-c", "user.email=test@example.invalid",
                 "commit", "-qm", "base")
        self.env["GITHUB_SHA"] = self.git("rev-parse", "HEAD")
        self.git("push", "origin", "main")
        self.stub("docker", """case "$*" in
            *airplay-panel:latest) echo "$PANEL_DIGEST" ;;
            *airplay:latest) echo "${CURRENT:-$RECEIVER_DIGEST}" ;;
            *) exit 1 ;;
        esac""")
        self.stub("gh", """case "$*" in
          *releases/latest*) printf '{"draft":false,"prerelease":false,"tag_name":"%s","html_url":"url"}' "${TAG:-$VERSION}" ;;
          *matching-refs*) echo '[]' ;;
          *mikebrady*commits/*) echo "${TARGET:-$COMMIT}" ;;
          *branches/main*) echo "${BASE:-$GITHUB_SHA}" ;;
          *branches/*) echo "$COMMIT" ;;
          *'POST '*'/merges '*)
            [[ "$*" == *"head=$CANDIDATE"* && "$*" == *"base=main"* ]] || exit 1
            touch merged; echo "$GITHUB_SHA" ;;
          *git/commits/*) git rev-parse 'FETCH_HEAD^{tree}' ;;
          *) exit 1 ;;
        esac""")

    def stub(self, name, body):
        target = self.root / name
        target.write_text("#!/bin/bash\nset -eu\n" + body)
        target.chmod(0o755)

    def call(self, *cmd, fail=False, **env):
        result = subprocess.run(cmd, cwd=self.root, env=self.env | env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode != 0, fail, result.stdout + result.stderr)
        return result.stdout.strip()

    def git(self, *args):
        return self.call("git", *args)

    def prepare(self):
        self.call("bash", "build/stable-update.sh", "prepare")
        self.env["CANDIDATE"] = self.git("rev-parse", "HEAD")
        self.assertEqual(self.git("diff", "--name-only", "main"), self.lock.name)
        self.assertEqual(json.loads(self.lock.read_text())["nqptp"]["commit"], "c"*40)
        self.git("switch", "main")

    def test_release_selection(self):
        out = self.root / "outputs"
        for tag in ("5.8.2", "5.9"):
            self.call("python3", "build/check-upstream.py", TAG=tag, TARGET="b"*40)
            self.assertFalse(out.exists())
        self.call("python3", "build/check-upstream.py", TAG="5.9", fail=True)
        self.call("python3", "build/check-upstream.py", TAG="5.10-dev", fail=True)
        self.call("python3", "build/check-upstream.py")
        self.assertIn("version=5.10", out.read_text())

    def test_only_exact_candidate_merges(self):
        self.prepare()
        self.call("bash", "build/stable-update.sh", "merge")
        self.assertTrue((self.root / "merged").exists())

    def test_stale_inputs_stop_merge(self):
        self.prepare()
        for override in (dict(BASE="d"*40), dict(CANDIDATE="e"*40),
                         dict(TARGET="f"*40), dict(CURRENT="sha256:"+"3"*64)):
            self.call("bash", "build/stable-update.sh", "merge", fail=True, **override)
            self.assertFalse((self.root / "merged").exists())
            self.git("restore", "--source=HEAD", "--staged", "--worktree", self.lock.name)

    def test_changed_branch_is_rejected(self):
        self.prepare()
        branch = "update/shairport-5.10-" + self.env["GITHUB_SHA"][:8]
        self.git("switch", branch)
        (self.root / "other").touch()
        self.git("add", "other")
        self.git("-c", "user.name=test", "-c", "user.email=test@example.invalid",
                 "commit", "-qm", "unrelated")
        self.git("push", "origin", branch)
        self.git("switch", "main")
        self.call("bash", "build/stable-update.sh", "merge", fail=True)
        self.assertFalse((self.root / "merged").exists())
