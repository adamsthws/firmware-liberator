"""The emulators' images: each one's folder, and its pin of the upstream
project it is built from (UPSTREAM, which its image.sh pin writes)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Each image's own folder: its image.sh, its Dockerfile named after it, its
# pin (UPSTREAM) and its patches. bekensim's is the ESP8266 emulator's and the
# Beken emulator's, so it is kept apart from both families.
EMULATORS = {"espressif": ROOT / "tools/espressif/emulator", "bekensim": ROOT / "tools/bekensim"}


def upstream_pin(folder: Path) -> dict[str, str]:
    """An emulator's UPSTREAM: its fields (repo, commit, archive, sha256); none where it has none."""
    path = folder / "UPSTREAM"
    if not path.is_file():
        return {}
    return dict(line.split(" ", 1) for line in path.read_text(encoding="utf-8").splitlines()
                if line and not line.startswith("#"))
