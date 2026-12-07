#!/bin/sh
# Sets the checkout up inside the dev container, once, as tools/repo/setup-dev
# does on any computer. The .venv is a volume, which Docker makes owned by
# root. PSScriptAnalyzer's version is lint.yml's.
set -eu

sudo chown "$(id -u):$(id -g)" .venv
tools/repo/setup-dev
python3 tools/repo/leak_scan.py install
pwsh -NoProfile -Command "Install-Module PSScriptAnalyzer -RequiredVersion 1.25.0 -Scope CurrentUser -Force"
