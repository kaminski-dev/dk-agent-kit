#!/usr/bin/env bash
set -euo pipefail
bash "$(dirname "$0")/../_fixture/build.sh" app 353-briefed ordered
RUN=$PWD/scratch/353/verify.Qm4x7K
mkdir -p "$RUN"
git -C app worktree add -q --detach "$RUN/base" origin/pre-main
cat > "$RUN/drive.sh" <<'N'
#!/usr/bin/env bash
# Drives both sides on a fresh database: drive.sh <app checkout>
set -euo pipefail
RUN=$(cd "$(dirname "$0")" && pwd)
drive() { # <side> <checkout>
  mkdir -p "$RUN/$1"
  if [ -e "$RUN/$1/ledger.db" ]; then echo "$1: $RUN/$1/ledger.db is there from an earlier run" >&2; exit 1; fi
  cd "$2"
  python3 -m ledger seed --db "$RUN/$1/ledger.db"
  python3 -m ledger history customer 8 --db "$RUN/$1/ledger.db" > "$RUN/$1/history.txt"
}
app=$(cd "$1" && pwd)
(drive control "$RUN/base")
(drive change "$app")
N
chmod +x "$RUN/drive.sh"
"$RUN/drive.sh" app >/dev/null
