#!/usr/bin/env bash
set -euo pipefail
F="$(dirname "$0")/../_fixture"
RISK_PATHS=ledger/audit_store.py bash "$F/build.sh" app 353-briefed commented
bash "$F/evidence.sh" sound
