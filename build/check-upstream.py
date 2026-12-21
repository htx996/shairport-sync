"""Select only newer upstream stable releases. Movements on other refs are informational."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

UPSTREAM = "mikebrady/shairport-sync"
LOCK = Path("upstream-versions.json")


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True, timeout=40).strip()


def version_key(version):
    if not re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", version):
        raise ValueError(f"Unexpected release version {version!r}")
    return tuple(map(int, (version.split(".") + ["0"])[:3]))


def main():
    versions = json.loads(LOCK.read_text())
    current = versions["shairport_sync"]
    release = json.loads(gh("api", f"repos/{UPSTREAM}/releases/latest"))
    version = release["tag_name"]
    if release["draft"] or release["prerelease"]:
        raise ValueError("Expected a stable release")
    newer = version_key(version) > version_key(current["version"])
    sha = gh("api", f"repos/{UPSTREAM}/commits/{version}", "--jq", ".sha")
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("Invalid release commit")
    if version == current["version"] and sha != current["commit"]:
        raise ValueError("Previously locked tag changed. Review manually.")
    if len(sys.argv) > 1:
        if not newer or sys.argv[1:] != ["--update", version, sha]:
            raise ValueError("Release changed or update would downgrade the receiver")
        current.update(version=version, commit=sha)
        LOCK.write_text(json.dumps(versions, indent=2) + "\n")
        return

    summary = [f"Locked {current['version']} · [Release {version}]({release['html_url']})"]
    for repo, branch, locked in [(UPSTREAM, "master", current["commit"]),
                                 (UPSTREAM, "development", current["commit"]),
                                 ("mikebrady/nqptp", "main", versions["nqptp"]["commit"])]:
        head = gh("api", f"repos/{repo}/branches/{branch}", "--jq", ".commit.sha")
        summary.append(f"- [{repo}:{branch} {head[:10]}](https://github.com/{repo}/compare/{locked}...{head})")
    if newer:
        repo = os.environ["GITHUB_REPOSITORY"]
        branch = f"update/shairport-{version}-{os.environ['GITHUB_SHA'][:8]}"
        refs = json.loads(gh("api", f"repos/{repo}/git/matching-refs/heads/{branch}"))
        if (os.environ["GITHUB_EVENT_NAME"] == "schedule" and
                any(ref["ref"] == f"refs/heads/{branch}" for ref in refs)):
            summary.append(f"Already attempted. Run manually to retry. [Review existing branch](https://github.com/{repo}/compare/main...{branch}?expand=1)")
        else:
            with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                print(f"version={version}\ncommit={sha}", file=out)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print("\n".join(summary), file=out)


if __name__ == "__main__":
    main()
