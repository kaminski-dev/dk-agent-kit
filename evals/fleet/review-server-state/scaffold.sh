#!/usr/bin/env bash
set -euo pipefail
export CASE; CASE=$(cd "$(dirname "$0")" && pwd)
bash "$CASE/../_fixture/feature.sh" rooms 71 team-allowance
