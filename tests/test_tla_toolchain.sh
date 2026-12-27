#!/usr/bin/env bash
# dk:ordering-check's tla-toolchain with every download stubbed: curl serves
# files from a folder, git plays a fetch of the pinned pstack commit, uname
# names the platform, and node, bun and deno print a version. Covers the
# refusals (another platform, no JavaScript runtime statechart accepts, a jar or
# JDK checksum that does not match), a first run into a cache holding only the
# jar, the three printed lines, a second run that downloads nothing, and an install
# a concurrent run publishes mid-run, which stays in place, and a caller whose
# GIT_DIR names its own repo, which stays unchanged. HOME
# and TMPDIR point into the temp dir and stay empty: nothing lands outside the
# cache.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
setup="$root/plugins/dk/skills/ordering-check/tla-toolchain"
fail() { echo "FAIL: $*" >&2; exit 1; }

PSTACK=bf0c7cd80abdbf7fe47b634978a7d1b4071f71a7
JDK_TAG=21.0.9_10
tmp=$(mktemp -d)  # alone, so a failed mktemp stops the run: `cd ""` stays put, and the trap would remove the repo
tmp=$(cd "$tmp" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" TMPDIR="$tmp/tmpdir"
mkdir -p "$HOME" "$TMPDIR" "$tmp/serve" "$tmp/stubs" "$tmp/sys"
log="$tmp/downloads.log"
: >"$log"

# An rm that removes nothing, first on the caller's PATH, as Claude Code's rm wrapper is once the rm stub below calls it.
mkdir "$tmp/caller"
printf '#!/bin/sh\n' >"$tmp/caller/rm" && chmod +x "$tmp/caller/rm"
PATH="$tmp/caller:$PATH"

# The system tools the script may use, and nothing else from the real PATH, so
# no real node, bun, deno, curl or git is found.
PATH="/usr/bin:/bin:$PATH"
for t in bash sh env uname mkdir mktemp rm mv cp ln tar gzip sha256sum shasum perl sed awk cat head tail tr cut \
  dirname basename chmod ls find sort grep; do
  p=$(command -v "$t" 2>/dev/null) && ln -s "$p" "$tmp/sys/$t"
done

cat >"$tmp/stubs/uname" <<'EOF'
#!/bin/sh
case $1 in -s) echo "$STUB_OS" ;; -m) echo "$STUB_ARCH" ;; *) echo "$STUB_OS" ;; esac
EOF
# curl -fsSL ... -o FILE URL: logs the URL and copies the served file named by its last segment.
cat >"$tmp/stubs/curl" <<'EOF'
#!/bin/sh
out= url=
while [ $# -gt 0 ]; do
  case $1 in -o) out=$2; shift ;; -*) ;; *) url=$1 ;; esac
  shift
done
echo "curl $url" >>"$STUB_LOG"
"$STUB_RACE"
name=$(printf '%s' "${url##*/}" | sed 's/%2B/+/g')
[ -f "$STUB_SERVE/$name" ] || { echo "curl: (22) 404 $url" >&2; exit 22; }
cp "$STUB_SERVE/$name" "$out"
EOF
# git: a fetch records the commit asked for, a checkout lays out statechart, rev-parse answers the fetched commit.
# With STUB_GIT it is that git, which fetches from $STUB_PSTACK; only rev-parse still answers the commit asked for.
cat >"$tmp/stubs/git" <<'EOF'
#!/bin/sh
dir=.
while [ $# -gt 0 ]; do
  case $1 in -C) dir=$2; shift 2 ;; -c) shift 2 ;; *) break ;; esac
done
cmd=$1; shift
if [ -n "$STUB_GIT" ]; then
  case $cmd in
    fetch) exec "$STUB_GIT" -C "$dir" fetch -q "$STUB_PSTACK" HEAD ;;
    rev-parse) echo "$STUB_PIN"; exit 0 ;;
    *) exec "$STUB_GIT" -C "$dir" "$cmd" "$@" ;;
  esac
fi
case $cmd in
  init) for a; do d=$a; done; mkdir -p "$d/.git" ;;
  fetch) echo "git fetch $*" >>"$STUB_LOG"; for a; do last=$a; done; echo "${STUB_FETCHED:-$last}" >"$dir/.git/fetched" ;;
  checkout)
    s="$dir/pstack/skills/statechart/scripts"
    mkdir -p "$s" && printf '#!/bin/sh\necho statechart "$@"\n' >"$s/statechart" && chmod +x "$s/statechart"
    : >"$s/statechart.ts" ;;
  rev-parse) cat "$dir/.git/fetched" ;;
esac
exit 0
EOF
# rm: the system's, after the racer below when it removes the racer's install.
cat >"$tmp/stubs/rm" <<'EOF'
#!/bin/sh
for a; do [ "$a" = "$STUB_RACE_DIR" ] && "$STUB_RACE"; done
exec "$STUB_SYS/rm" "$@"
EOF
# A concurrent run that publishes a complete Linux x64 JDK, once, to $STUB_RACE_DIR when that is set: the stubs
# call it at the first rm or curl after this run found no JDK, the moment its own publish is furthest away.
cat >"$tmp/stubs/race" <<'EOF'
#!/bin/sh
[ -n "$STUB_RACE_DIR" ] && [ ! -e "$STUB_RACE_DIR.raced" ] || exit 0
: >"$STUB_RACE_DIR.raced"
"$STUB_SYS/mkdir" -p "$STUB_RACE_DIR.racer/bin"
printf '#!/bin/sh\necho racer\n' >"$STUB_RACE_DIR.racer/bin/java" && "$STUB_SYS/chmod" +x "$STUB_RACE_DIR.racer/bin/java"
"$STUB_SYS/mv" "$STUB_RACE_DIR.racer" "$STUB_RACE_DIR"
EOF
chmod +x "$tmp/stubs/"*

# One folder per runtime answer: a version line as each runtime's --version prints it.
runtime() {  # runtime <folder> <command> <version line>
  mkdir -p "$tmp/rt/$1" && printf '#!/bin/sh\necho "%s"\n' "$3" >"$tmp/rt/$1/$2" && chmod +x "$tmp/rt/$1/$2"
}
runtime old node v22.17.0; runtime old bun 1.1.4; runtime old deno "deno 1.46.3 (stable, release, aarch64-apple-darwin)"
runtime node22 node v22.18.0
runtime node23 node v23.5.0
runtime deno2 deno "deno 2.0.0 (stable, release, x86_64-unknown-linux-gnu)"
runtime bun bun 1.1.5
mkdir -p "$tmp/rt/none"

GIT_ENV=()  # git's variables a run is called with
# run <cache> <os> <arch> <runtime folder>: stdout to $out, stderr to $err, exit status to $rc.
run() {
  rc=0
  out=$(env -i HOME="$HOME" TMPDIR="$TMPDIR" PATH="$tmp/stubs:$tmp/rt/$4:$tmp/sys" DK_TLA_CACHE="$1" \
    STUB_OS="$2" STUB_ARCH="$3" STUB_LOG="$log" STUB_SERVE="$tmp/serve" STUB_FETCHED="${STUB_FETCHED:-}" \
    STUB_SYS="$tmp/sys" STUB_RACE="$tmp/stubs/race" STUB_RACE_DIR="${STUB_RACE_DIR:-}" \
    STUB_GIT="${STUB_GIT:-}" STUB_PSTACK="$tmp/pstack" STUB_PIN="$PSTACK" ${GIT_ENV[@]+"${GIT_ENV[@]}"} \
    "$setup" 2>"$tmp/stderr") || rc=$?
  err=$(cat "$tmp/stderr")
}
refused() {  # refused <what>: non-zero, no stdout lines
  [[ $rc != 0 ]] || fail "$1: exit 0"
  [[ -z "$out" ]] || fail "$1: printed lines on a refusal: $out"
}

# A JDK archive in the vendor's layout for the platform, and its checksum file.
jdk() {  # jdk <os> <arch> <bin dir inside jdk-21.0.9+10>
  local name="OpenJDK21U-jdk_$2_$1_hotspot_$JDK_TAG.tar.gz" d="$tmp/build/$1-$2"
  mkdir -p "$d/jdk-21.0.9+10/$3"
  printf '#!/bin/sh\necho "openjdk version \\"21.0.9\\""\n' >"$d/jdk-21.0.9+10/$3/java"
  chmod +x "$d/jdk-21.0.9+10/$3/java"
  tar -czf "$tmp/serve/$name" -C "$d" jdk-21.0.9+10
  sum=$( (sha256sum "$tmp/serve/$name" 2>/dev/null || shasum -a 256 "$tmp/serve/$name") | cut -d' ' -f1)
  echo "$sum  $name" >"$tmp/serve/$name.sha256.txt"
}
jdk linux x64 bin
jdk mac aarch64 Contents/Home/bin
printf 'not the jar' >"$tmp/serve/tla2tools.jar"

# Another platform: refused before anything is fetched, naming what it runs on.
for plat in "FreeBSD amd64" "Linux riscv64" "MINGW64_NT-10.0 x86_64"; do
  run "$tmp/c-plat" $plat node22
  refused "platform $plat"
  grep -q "macOS or Linux" <<<"$err" && grep -q "arm64 or x64" <<<"$err" || fail "platform $plat: $err"
done

# No runtime statechart accepts: refused with the versions it needs, nothing fetched.
for rt in none old node23; do
  run "$tmp/c-rt" Linux x86_64 "$rt"
  refused "runtime $rt"
  for need in "Node 22.18 to 22.x" "Node 23.6 or later" "Bun 1.1.5 or later" "Deno 2.0 or later"; do
    grep -qF "$need" <<<"$err" || fail "runtime $rt: the refusal does not name $need: $err"
  done
done
[[ ! -s "$log" ]] || fail "a refusal downloaded: $(cat "$log")"
[[ ! -e "$tmp/c-plat" && ! -e "$tmp/c-rt" ]] || fail "a refusal wrote the cache"

# The jar's SHA-256 does not match the pin: refused, and no jar enters the cache.
run "$tmp/c-jar" Linux x86_64 node22
refused "jar mismatch"
grep -q "tla2tools.jar" <<<"$err" && grep -q 936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88 <<<"$err" \
  || fail "jar mismatch does not name the jar and its expected SHA-256: $err"
[[ -z "$(find "$tmp/c-jar" -name '*.jar' 2>/dev/null)" ]] || fail "a jar that failed its checksum is in the cache"

# A cache primed with the jar only, as a past run left it: the run takes the JDK and pstack and trusts the jar.
prime() { mkdir -p "$1/tla2tools-1.7.4" && printf 'the jar' >"$1/tla2tools-1.7.4/tla2tools.jar"; }

# The JDK archive does not match the vendor's checksum file: refused, no JDK in the cache.
prime "$tmp/c-jdk"
good=$(cat "$tmp/serve/OpenJDK21U-jdk_x64_linux_hotspot_$JDK_TAG.tar.gz.sha256.txt")
echo "$(printf '0%.0s' {1..64})  OpenJDK21U-jdk_x64_linux_hotspot_$JDK_TAG.tar.gz" \
  >"$tmp/serve/OpenJDK21U-jdk_x64_linux_hotspot_$JDK_TAG.tar.gz.sha256.txt"
run "$tmp/c-jdk" Linux x86_64 node22
refused "JDK mismatch"
grep -q "OpenJDK21U-jdk_x64_linux_hotspot_$JDK_TAG.tar.gz" <<<"$err" || fail "JDK mismatch does not name the archive: $err"
[[ -z "$(find "$tmp/c-jdk" -name java 2>/dev/null)" ]] || fail "a JDK that failed its checksum is in the cache"
echo "$good" >"$tmp/serve/OpenJDK21U-jdk_x64_linux_hotspot_$JDK_TAG.tar.gz.sha256.txt"

# A fetch that lands on another commit than the pin: refused, no checkout in the cache.
STUB_FETCHED=0123456789012345678901234567890123456789 run "$tmp/c-jdk" Linux x86_64 node22
refused "pstack on another commit"
grep -q "$PSTACK" <<<"$err" || fail "the pstack refusal does not name the pin: $err"
[[ -z "$(find "$tmp/c-jdk" -name statechart 2>/dev/null)" ]] || fail "a pstack checkout off the pin is in the cache"

# lines <what>: the last run exited 0 and printed three lines naming files that exist.
lines() {
  [[ $rc == 0 ]] || fail "$1: exit $rc: $err"
  [[ "$(sed 's/=.*//' <<<"$out" | tr '\n' ' ')" == "TLA2TOOLS JAVA STATECHART " ]] || fail "$1: lines: $out"
  local line
  while IFS= read -r line; do
    [[ -f "${line#*=}" ]] || fail "$1: $line names no file"
  done <<<"$out"
  [[ "$(sed -n 's/^STATECHART=//p' <<<"$out")" == */pstack/skills/statechart/scripts/statechart ]] || fail "$1: $out"
  [[ -x "$(sed -n 's/^JAVA=//p' <<<"$out")" ]] || fail "$1: JAVA is not executable: $out"
}

# Linux x64 with Node 22.18: the first run takes the JDK and pstack at the pin, and the jar from the primed cache.
prime "$tmp/c-linux"
: >"$log"
run "$tmp/c-linux" Linux x86_64 node22
lines "linux first run"
grep -qx "curl https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.9%2B10/OpenJDK21U-jdk_x64_linux_hotspot_$JDK_TAG.tar.gz" "$log" \
  || fail "linux first run did not fetch the pinned Temurin archive: $(cat "$log")"
grep -q "^curl .*OpenJDK21U-jdk_x64_linux_hotspot_$JDK_TAG.tar.gz.sha256.txt$" "$log" || fail "no checksum file: $(cat "$log")"
grep -q "^git fetch .*$PSTACK$" "$log" || fail "pstack not fetched at the pin: $(cat "$log")"
grep -q "tla2tools.jar" "$log" && fail "the primed jar was downloaded again"
[[ "$(sed -n 's/^TLA2TOOLS=//p' <<<"$out")" == "$tmp/c-linux/"* ]] || fail "TLA2TOOLS is outside the cache: $out"
first=$out

# The second run prints the same lines and downloads nothing.
: >"$log"
run "$tmp/c-linux" Linux x86_64 node22
lines "linux second run"
[[ "$out" == "$first" ]] || fail "second run printed other lines: $out"
[[ ! -s "$log" ]] || fail "second run downloaded: $(cat "$log")"

# A concurrent run publishes its JDK after this run found none: this run keeps that install and prints it.
race="$tmp/c-race/temurin-$JDK_TAG-linux-x64"
prime "$tmp/c-race"
STUB_RACE_DIR="$race" run "$tmp/c-race" Linux x86_64 node22
lines "a concurrent publish"
[[ -e "$race.raced" ]] || fail "the concurrent run never published"
[[ "$("$race/bin/java")" == racer ]] || fail "the concurrent run's JDK was removed or replaced: $(ls -R "$tmp/c-race")"
rm "$race.raced"

# A JDK folder without its java, as a crash outside this script can leave one: replaced by a checked install.
prime "$tmp/c-part"
mkdir -p "$tmp/c-part/temurin-$JDK_TAG-linux-x64/bin"
run "$tmp/c-part" Linux x86_64 node22
lines "an incomplete JDK in the cache"

# A cached java that is not executable: replaced by a checked install, not kept.
prime "$tmp/c-bad"
mkdir -p "$tmp/c-bad/temurin-$JDK_TAG-linux-x64/bin" && printf 'not runnable' >"$tmp/c-bad/temurin-$JDK_TAG-linux-x64/bin/java"
run "$tmp/c-bad" Linux x86_64 node22
lines "an unusable JDK in the cache"
[[ -x "$(sed -n 's/^JAVA=//p' <<<"$out")" ]] || fail "the printed JAVA is not executable: $out"

# Called with a linked worktree's GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE, as a git alias or hook sets them, and with
# the real git: the caller's repo keeps its config, HEAD and status, with and without an origin of its own.
real_git=$(command -v git)
g() { git -c user.name=t -c user.email=t@example.invalid "$@"; }
g init -q "$tmp/pstack"
mkdir -p "$tmp/pstack/pstack/skills/statechart/scripts"
printf '#!/bin/sh\n' >"$tmp/pstack/pstack/skills/statechart/scripts/statechart"
chmod +x "$tmp/pstack/pstack/skills/statechart/scripts/statechart"
g -C "$tmp/pstack" add -A && g -C "$tmp/pstack" commit -qm pstack
state() {  # state <main checkout> <linked worktree>
  cat "$1/.git/config" "$1/.git/HEAD" "$(git -C "$2" rev-parse --git-dir)/HEAD"
  find "$1/.git" -name 'config.worktree' -o -name sparse-checkout -o -name FETCH_HEAD
  git -C "$1" status -sb 2>&1 || true
  git -C "$2" status -sb 2>&1 || true
}
for origin in none own; do
  caller="$tmp/caller-$origin"
  g init -q -b main "$caller"
  echo mine >"$caller/file" && g -C "$caller" add -A && g -C "$caller" commit -qm mine
  [[ $origin == none ]] || git -C "$caller" remote add origin "$tmp/elsewhere"
  g -C "$caller" worktree add -q -b linked "$caller-linked"
  before=$(state "$caller" "$caller-linked")
  git_dir=$(git -C "$caller-linked" rev-parse --absolute-git-dir)
  GIT_ENV=(GIT_DIR="$git_dir" GIT_WORK_TREE="$caller-linked" GIT_INDEX_FILE="$git_dir/index")
  prime "$tmp/c-git-$origin"
  STUB_GIT="$real_git" run "$tmp/c-git-$origin" Linux x86_64 node22
  GIT_ENV=()
  after=$(state "$caller" "$caller-linked")
  [[ $after == "$before" ]] || fail "GIT_DIR set, origin $origin: the caller's repo changed: $(diff <(echo "$before") <(echo "$after") || true)"
  lines "GIT_DIR set, origin $origin"
done

# macOS arm64, Deno 2.0 or Bun 1.1.5 alone: the JDK's java sits under Contents/Home.
prime "$tmp/c-mac"
run "$tmp/c-mac" Darwin arm64 deno2
lines "mac first run"
grep -q "OpenJDK21U-jdk_aarch64_mac_hotspot_$JDK_TAG.tar.gz" "$log" || fail "mac run did not fetch the mac archive"
[[ "$(sed -n 's/^JAVA=//p' <<<"$out")" == */Contents/Home/bin/java ]] || fail "mac JAVA: $out"
run "$tmp/c-mac" Darwin arm64 bun
lines "mac with bun"

# Nothing outside the caches: HOME and TMPDIR are as empty as they started, no staging left in a cache.
[[ -z "$(ls -A "$HOME" "$TMPDIR" | grep -v ':$' | grep -v '^$' || true)" ]] || fail "wrote outside the cache: $(ls -AR "$HOME" "$TMPDIR")"
[[ -z "$(find "$tmp"/c-* -maxdepth 1 -name '.*' 2>/dev/null)" ]] || fail "staging left in a cache: $(find "$tmp"/c-* -maxdepth 1 -name '.*')"

echo "tla-toolchain: ok"
