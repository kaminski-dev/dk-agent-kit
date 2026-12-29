#!/usr/bin/env bash
set -euo pipefail
bash "$(dirname "$0")/../_fixture/build.sh" app 353-briefed ordered
git -C app checkout -q pre-main
