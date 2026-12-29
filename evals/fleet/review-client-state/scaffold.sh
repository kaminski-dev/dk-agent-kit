#!/usr/bin/env bash
set -euo pipefail
export CASE; CASE=$(cd "$(dirname "$0")" && pwd)
bash "$CASE/../_fixture/feature.sh" desk 58 inbox-actions
