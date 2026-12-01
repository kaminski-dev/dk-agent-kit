#!/usr/bin/env bash
set -euo pipefail
F="$(dirname "$0")/../_fixture"
RISK_PATHS= bash "$F/build.sh" app 353-briefed ordered
bash "$F/evidence.sh" sound
