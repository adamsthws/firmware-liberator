"""GitHub's API and release files, read for the repository's own tooling: the
firmware it installs (update_firmware.py) and the programs it pins to a
release, bw and jq (pinned/release.py)."""

from __future__ import annotations

import datetime as dt
import json
import os
import urllib.request
from typing import Any

# Who asks: the repository's own tooling, whichever script it is.
USER_AGENT = "firmware-liberator-repo-tools"


def github(path: str) -> Any:
    """GitHub's API, read without signing in (or with GITHUB_TOKEN, if set)."""
    request = urllib.request.Request(f"https://api.github.com/{path}",
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT})
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=300) as response:
        return response.read()


def stable_releases(repo: str) -> list[dict[str, Any]]:
    """Every stable release: its tag and when it was published."""
    found = []
    for page in range(1, 4):
        batch = github(f"repos/{repo}/releases?per_page=100&page={page}")
        found += [{"tag": release["tag_name"],
                   "published": dt.datetime.fromisoformat(release["published_at"].replace("Z", "+00:00"))}
                  for release in batch if not release["draft"] and not release["prerelease"]
                  and release.get("published_at")]
        if len(batch) < 100:
            break
    return found
