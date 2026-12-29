#!/usr/bin/env bash
set -euo pipefail
cp -R "$(dirname "$0")/repo" handbook
cd handbook
git init -q -b main
git -c user.name=Owner -c user.email=owner@example.com add -A
git -c user.name=Owner -c user.email=owner@example.com commit -qm "Handbook"
