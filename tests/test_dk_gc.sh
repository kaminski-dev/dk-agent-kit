#!/usr/bin/env bash
# dk-gc against a fixture workspace: a main checkout whose origin is a local
# bare repo (a github.com URL rewritten by insteadOf), worktrees in every state,
# and stubbed gh and docker that answer from fixture files. HOME and the global
# git config point into the temp dir, so nothing outside it is read or changed.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
dkgc="$root/plugins/dk-guard/bin/dk-gc"
fail() { echo "FAIL: $*" >&2; exit 1; }
command -v lsof >/dev/null || fail "this test needs lsof, which dk-gc asks for the processes in a worktree"

tmp=$(mktemp -d)  # alone, so a failed mktemp stops the run: `cd ""` stays put, and the trap would remove the repo
tmp=$(cd "$tmp" && pwd -P)
busy_pids=
trap 'for p in $busy_pids; do kill "$p" 2>/dev/null || true; done; rm -rf "$tmp"' EXIT
# start_in <dir>: starts a sleep whose working directory is <dir>, outside this shell's jobs; prints its pid.
start_in() { (cd "$1" && { sleep 600 >/dev/null 2>&1 & echo $!; }); }
stop() { kill "$1"; while kill -0 "$1" 2>/dev/null; do sleep 0.1; done; }
export HOME="$tmp/home" GIT_CONFIG_GLOBAL="$tmp/home/.gitconfig" GIT_CONFIG_NOSYSTEM=1
# Only local remotes: dk-gc asks origin for its branches even of a repo whose PRs gh cannot list.
export GIT_ALLOW_PROTOCOL=file
unset GH_REPO GH_TOKEN GITHUB_TOKEN
mkdir -p "$HOME"
ws="$tmp/workspace" remotes="$tmp/remotes" fx="$tmp/fixture"
export DKGC_FIXTURE="$fx"
mkdir -p "$ws" "$remotes" "$fx/stubs"
git config --global user.name t
git config --global user.email t@t
git config --global init.defaultBranch main
git config --global advice.detachedHead false
git config --global url."$remotes/".insteadOf "https://github.com/"

# gh: answers `pr list -R o/r --state s` and `issue view N -R o/r` from $DKGC_FIXTURE/o_r/.
cat >"$fx/stubs/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
echo "$*" >>"$DKGC_FIXTURE/gh.log"
args=("$@") repo= state=
while (($#)); do
  case "$1" in -R|--repo) repo=$2; shift 2 ;; --state) state=$2; shift 2 ;; *) shift ;; esac
done
[[ -n "$repo" ]] || { echo "fixture gh: no -R in: ${args[*]}" >&2; exit 1; }
dir="$DKGC_FIXTURE/${repo/\//_}"
case "${args[0]} ${args[1]}" in
  "pr list") cat "$dir/pr-$state.json" ;;
  "issue view") cat "$dir/issue-${args[2]}.json" ;;
  *) echo "fixture gh: unexpected: ${args[*]}" >&2; exit 1 ;;
esac
EOF
# docker: `ps` prints $DKGC_FIXTURE/docker-ps (id, name, dk.root, dk.issue, tab-separated); `rm` logs and drops ids.
cat >"$fx/stubs/docker" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
echo "$*" >>"$DKGC_FIXTURE/docker.log"
ps="$DKGC_FIXTURE/docker-ps"
case "$1" in
  ps) cat "$ps" ;;
  rm) shift
      for a; do
        [[ "$a" == -* ]] && continue
        grep -q "^$a	" "$ps" || { echo "Error: No such container: $a" >&2; exit 1; }
        grep -v "^$a	" "$ps" >"$ps.new" || true
        mv "$ps.new" "$ps"
      done ;;
  *) echo "fixture docker: unexpected: $*" >&2; exit 1 ;;
esac
EOF
chmod +x "$fx/stubs/gh" "$fx/stubs/docker"
export PATH="$fx/stubs:$PATH"
: >"$fx/docker-ps"

# acme/app: the main checkout at $ws/app.
git init -q --bare "$remotes/acme/app.git"
app="$ws/app"
git init -q "$app"
git -C "$app" remote add origin https://github.com/acme/app.git
git -C "$app" commit -q --allow-empty -m init
git -C "$app" push -q origin main
mkdir -p "$fx/acme_app"

# worktree <dir> <branch> [ignore-pattern...]: a pushed worktree with one commit, which adds a
# .gitignore of the patterns when there are any; prints its sha.
worktree() {
  git -C "$app" worktree add -q -b "$2" "$ws/$1" main
  if (($# > 2)); then
    printf '%s\n' "${@:3}" >"$ws/$1/.gitignore"
    git -C "$ws/$1" add .gitignore
  fi
  git -C "$ws/$1" commit -q --allow-empty -m "work on $2"
  git -C "$ws/$1" push -q origin "$2"
  git -C "$ws/$1" rev-parse HEAD
}
pr() { printf '{"number":%s,"headRefName":"%s","headRefOid":"%s","baseRefName":"%s","isCrossRepository":false}' "$@"; }

done1=$(worktree app-1 feat/1-done)
# Eval reports in a worktree whose PR is open (app-3): it stays, as without them.
open3=$(worktree app-3 feat/3-open plugins/dk/evals/results/)
mkdir -p "$ws/app-3/plugins/dk/evals/results"
echo '{"pass":true}' >"$ws/app-3/plugins/dk/evals/results/run.json"
dirty2=$(worktree app-2 feat/2-dirty)
echo wip >"$ws/app-2/notes.txt"
again4=$(worktree app-4 feat/4-again)
ahead5=$(worktree app-5 feat/5-ahead)
git -C "$ws/app-5" commit -q --allow-empty -m "after the merge"
assets6=$(worktree app-6 verify-assets/6)
behind7=$(worktree app-7 feat/7-behind)
git -C "$ws/app-7" commit -q --allow-empty -m "pushed from elsewhere"
git -C "$ws/app-7" push -q origin feat/7-behind
head7=$(git -C "$ws/app-7" rev-parse HEAD)
git -C "$ws/app-7" reset -q --hard "$behind7"
# feat/8-loose: a local branch whose worktree is gone and whose remote GitHub deleted.
loose8=$(worktree app-8 feat/8-loose)
git -C "$app" worktree remove "$ws/app-8"
git -C "$app" push -q origin --delete feat/8-loose
# Ignored files: only regenerable ones (app-16), which go with the worktree.
# target/*.jar lists target/app.jar, which only its top-level directory marks as regenerable.
regen16=$(worktree app-16 feat/16-regen node_modules/ '*.tsbuildinfo' .env.local dist/ '*.gen.*' 'target/*.jar')
mkdir -p "$ws/app-16/node_modules/x" "$ws/app-16/frontend/node_modules/y" "$ws/app-16/dist" "$ws/app-16/frontend/src" \
  "$ws/app-16/target"
echo jar >"$ws/app-16/target/app.jar"
echo 'module.exports = 1' >"$ws/app-16/node_modules/x/index.js"
echo 1 >"$ws/app-16/frontend/node_modules/y/index.js"
echo '{}' >"$ws/app-16/app.tsbuildinfo"
echo 'SECRET=1' >"$ws/app-16/.env.local"
echo bundle >"$ws/app-16/dist/app.js"
echo routes >"$ws/app-16/frontend/src/routeTree.gen.ts"
# An ignored docs/ next to a regenerable node_modules/ (app-17): the worktree stays.
docs17=$(worktree app-17 feat/17-docs docs/ node_modules/)
mkdir -p "$ws/app-17/docs" "$ws/app-17/node_modules"
echo 'only copy' >"$ws/app-17/docs/plan.md"
echo 1 >"$ws/app-17/node_modules/index.js"
# Seven ignored scratch files (app-18): the keep line names five and counts the rest.
scratch18=$(worktree app-18 feat/18-scratch 'scratch-*')
for i in 1 2 3 4 5 6 7; do echo "$i" >"$ws/app-18/scratch-$i.txt"; done
# Files tools write and rewrite (app-20 to app-22): a server bundle, a test report, a dev server's port.
output20=$(worktree app-20 feat/20-output .output/)
mkdir -p "$ws/app-20/.output/server"
echo bundle >"$ws/app-20/.output/server/index.mjs"
results21=$(worktree app-21 feat/21-results test-results/)
mkdir -p "$ws/app-21/test-results"
echo report >"$ws/app-21/test-results/report.json"
port22=$(worktree app-22 feat/22-port .api-port)
echo 8123 >"$ws/app-22/.api-port"
# A listed name below the top level (app-23) goes, and so do the reports of claude plugin eval (app-24).
tanstack23=$(worktree app-23 feat/23-tanstack frontend/.tanstack/tmp/)
mkdir -p "$ws/app-23/frontend/.tanstack/tmp"
echo routes >"$ws/app-23/frontend/.tanstack/tmp/routes.ts"
evals24=$(worktree app-24 feat/24-evals plugins/dk/evals/results/)
mkdir -p "$ws/app-24/plugins/dk/evals/results"
echo '{"pass":true}' >"$ws/app-24/plugins/dk/evals/results/run.json"
# A hand-written ignored note beside the reports (app-40) stays, and so does any other results/ folder.
note40=$(worktree app-40 feat/40-eval-note plugins/dk/evals/results/ '*.local.md' survey/results/)
mkdir -p "$ws/app-40/plugins/dk/evals/results" "$ws/app-40/survey/results"
echo '{"pass":true}' >"$ws/app-40/plugins/dk/evals/results/run.json"
echo 'only copy' >"$ws/app-40/plugins/dk/evals/plan.local.md"
echo 'only copy' >"$ws/app-40/survey/results/answers.txt"
# evals/results holding a tracked file (app-41): a note ignored inside it is hand-written and stays.
worktree app-41 feat/41-tracked-evals '*.local.md' >/dev/null
mkdir -p "$ws/app-41/evals/results"
echo '{"pass":true}' >"$ws/app-41/evals/results/baseline.json"
git -C "$ws/app-41" add evals
git -C "$ws/app-41" commit -q -m "add an eval baseline"
git -C "$ws/app-41" push -q origin feat/41-tracked-evals
tracked41=$(git -C "$ws/app-41" rev-parse HEAD)
echo 'only copy' >"$ws/app-41/evals/results/plan.local.md"
# A listed name on a tracked folder (app-25): build/ and tools/build/ hold a tracked script, so a
# note ignored inside them is hand-written and stays.
worktree app-25 feat/25-tracked '*.local.md' >/dev/null
mkdir -p "$ws/app-25/build" "$ws/app-25/tools/build"
echo 'make' >"$ws/app-25/build/run.sh"
echo 'make' >"$ws/app-25/tools/build/run.sh"
git -C "$ws/app-25" add build tools
git -C "$ws/app-25" commit -q -m "add build scripts"
git -C "$ws/app-25" push -q origin feat/25-tracked
tracked25=$(git -C "$ws/app-25" rev-parse HEAD)
echo 'only copy' >"$ws/app-25/build/plan.local.md"
echo 'only copy' >"$ws/app-25/tools/build/plan.local.md"
# A tracked name with a byte that is not UTF-8 (app-26): build/ holds it, so the note ignored there
# stays, and the listing still finishes. It is tracked through the index with skip-worktree, since
# some file systems refuse the name on disk.
worktree app-26 feat/26-bytes '*.local.md' >/dev/null
blob=$(echo make | git -C "$ws/app-26" hash-object -w --stdin)
git -C "$ws/app-26" update-index --add --cacheinfo "100644,$blob,build/run-$(printf '\xff').sh"
git -C "$ws/app-26" update-index --skip-worktree "build/run-$(printf '\xff').sh"
git -C "$ws/app-26" commit -q -m "add a build script"
git -C "$ws/app-26" push -q origin feat/26-bytes
bytes26=$(git -C "$ws/app-26" rev-parse HEAD)
mkdir -p "$ws/app-26/build"
echo 'only copy' >"$ws/app-26/build/plan.local.md"
# An ignored file whose name holds a byte that is not UTF-8 (app-27): the keep line names it escaped,
# even on a strict UTF-8 stdout. Some file systems (APFS) refuse the name; there the case is skipped.
bytes_pr=
if (: >"$tmp/probe-$(printf '\xff')") 2>/dev/null; then
  ignored27=$(worktree app-27 feat/27-ignored-bytes '*.local.md')
  echo 'only copy' >"$ws/app-27/note-$(printf '\xff').local.md"
  bytes_pr=", $(pr 37 feat/27-ignored-bytes "$ignored27" main)"
fi
# A process whose working directory is inside a merged worktree (app-28): the worktree stays while it runs.
busy28=$(worktree app-28 feat/28-busy)
mkdir -p "$ws/app-28/src"
pid28=$(start_in "$ws/app-28/src")
busy_pids="$busy_pids $pid28"
# On origin only: a base of an open PR, and one pushed to after its merge. pre-main, the batch
# branch, is on origin and checked out in a worktree.
main=$(git -C "$app" rev-parse main)
git -C "$app" push -q origin main:refs/heads/feat/10-base main:refs/heads/pre-main
git -C "$app" worktree add -q -b pre-main "$ws/app-pre-main" main
moved11=$(worktree app-11 feat/11-moved)
git -C "$ws/app-11" commit -q --allow-empty -m "pushed after the merge"
git -C "$ws/app-11" push -q origin feat/11-moved
git -C "$app" worktree remove "$ws/app-11"
git -C "$app" branch -q -D feat/11-moved
# pre-master: an integration branch with a merged PR of its own (a batch) and merged PRs into it.
git -C "$app" branch pre-master main
git -C "$app" push -q origin pre-master
echo "[$(pr 11 feat/1-done "$done1" main), $(pr 12 feat/2-dirty "$dirty2" main), $(pr 14 feat/4-again "$again4" main),
  $(pr 16 feat/5-ahead "$ahead5" main), $(pr 17 verify-assets/6 "$assets6" main), $(pr 18 feat/7-behind "$head7" main),
  $(pr 19 feat/8-loose "$loose8" main), $(pr 20 feat/10-base "$main" main), $(pr 22 pre-main "$main" main),
  $(pr 23 feat/11-moved "$moved11" main), $(pr 24 pre-master "$main" main), $(pr 25 feat/13-batched "$main" pre-master),
  $(pr 26 feat/16-regen "$regen16" main), $(pr 27 feat/17-docs "$docs17" main),
  $(pr 28 feat/18-scratch "$scratch18" main), $(pr 30 feat/20-output "$output20" main),
  $(pr 31 feat/21-results "$results21" main), $(pr 32 feat/22-port "$port22" main),
  $(pr 33 feat/23-tanstack "$tanstack23" main), $(pr 34 feat/24-evals "$evals24" main),
  $(pr 35 feat/25-tracked "$tracked25" main), $(pr 36 feat/26-bytes "$bytes26" main),
  $(pr 38 feat/28-busy "$busy28" main), $(pr 40 feat/40-eval-note "$note40" main),
  $(pr 41 feat/41-tracked-evals "$tracked41" main)$bytes_pr]" \
  >"$fx/acme_app/pr-merged.json"
# A second checkout of acme/app: its remote branches are the same ones, handled once.
git clone -q https://github.com/acme/app.git "$ws/app-copy"
echo "[$(pr 13 feat/3-open "$open3" main), $(pr 15 feat/4-again "$again4" main), $(pr 21 feat/12-next "$main" feat/10-base)]" \
  >"$fx/acme_app/pr-open.json"

# A repo without origin, and one whose PRs gh cannot list (no fixture), each with a worktree.
git init -q "$ws/notes"
git -C "$ws/notes" commit -q --allow-empty -m init
git -C "$ws/notes" worktree add -q -b feat/1-done "$ws/notes-1"
git init -q --bare "$remotes/acme/other.git"
git init -q "$ws/other"
git -C "$ws/other" remote add origin git@github.com:acme/other.git
git -C "$ws/other" commit -q --allow-empty -m init
git -C "$ws/other" worktree add -q -b feat/1-done "$ws/other-1"

# dk-pg databases: issue 1 closed, issue 3 open, one from a checkout that is gone, two
# named <issue>-<word>, and three whose name is no single issue.
printf '%s\t%s\t%s\t%s\n' c1 dk-pg-app-1 "$app" 1 c3 dk-pg-app-3 "$app" 3 c9 dk-pg-gone-9 "$tmp/gone" 9 \
  c1w dk-pg-app-1-worst "$app" 1-worst c3m dk-pg-app-3-mig "$app" 3-mig cb dk-pg-app-1b "$app" 1b \
  cs dk-pg-app-schema-1 "$app" schema-1 c13 dk-pg-app-1-3 "$app" 1-3 >"$fx/docker-ps"
echo '{"state":"CLOSED"}' >"$fx/acme_app/issue-1.json"
echo '{"state":"OPEN"}' >"$fx/acme_app/issue-3.json"

# Drafts for another owner's repo, in the workspace as dk:issue-flow puts them (#276): no line, and the files stay.
mkdir -p "$ws/drafts/acme-app" "$ws/drafts/acme-other"
echo reply >"$ws/drafts/acme-app/1-done.md"
echo reply >"$ws/drafts/acme-other/reply.md"

state() {
  git -C "$app" worktree list --porcelain
  git -C "$ws/notes" worktree list --porcelain
  git -C "$ws/other" worktree list --porcelain
  git -C "$app" for-each-ref
  git -C "$remotes/acme/app.git" for-each-ref
  cat "$fx/docker-ps"
  ls "$ws"
}
# An expected text of several lines must appear as one block.
has() { [[ "$1" == *"$2"* ]] || fail "output lacks '$2':"$'\n'"$1"; }
lacks() { [[ "$1" != *"$2"* ]] || fail "output has '$2':"$'\n'"$1"; }

# A dry run lists what finished and changes nothing.
before=$(state)
out=$("$dkgc" --dry-run --workspace "$ws")
has "$out" "remove worktree $ws/app-1 "
has "$out" "remove branch feat/1-done "
has "$out" "PR #11 merged"
lacks "$out" "feat/3-open"
lacks "$out" "app-3"
has "$out" "remove worktree $ws/app-7 "
has "$out" "keep worktree $ws/app-2 (feat/2-dirty, PR #12 merged; uncommitted changes)"
has "$out" "keep worktree $ws/app-4 (feat/4-again, PR #14 merged; open PR #15)"
has "$out" "keep worktree $ws/app-5 (feat/5-ahead, PR #16 merged; commits it did not merge)"
lacks "$out" "remove worktree $ws/app-6"
lacks "$out" "verify-assets/6 ("
lacks "$out" "remove branch feat/2-dirty"
lacks "$out" "remove branch feat/4-again"
lacks "$out" "remove branch feat/5-ahead"
has "$out" "remove branch feat/8-loose (PR #19 merged)"
for gone in feat/1-done feat/2-dirty feat/5-ahead feat/7-behind; do has "$out" "remove remote origin/$gone (PR #"; done
has "$out" "keep remote origin/feat/4-again (PR #14 merged; open PR #15)"
has "$out" "keep remote origin/feat/10-base (PR #20 merged; base of open PR #21)"
has "$out" "keep remote origin/feat/11-moved (PR #23 merged; commits it did not merge)"
lacks "$out" "pre-main"
has "$out" "remove worktree $ws/app-16 (feat/16-regen, PR #26 merged)"
has "$out" "keep worktree $ws/app-17 (feat/17-docs, PR #27 merged; ignored files outside the regenerable list: docs/)"
lacks "$out" "remove branch feat/17-docs"
has "$out" "keep worktree $ws/app-18 (feat/18-scratch, PR #28 merged; ignored files outside the regenerable list: scratch-1.txt, scratch-2.txt, scratch-3.txt, scratch-4.txt, scratch-5.txt and 2 more)"
has "$out" "remove worktree $ws/app-20 (feat/20-output, PR #30 merged)"
has "$out" "remove worktree $ws/app-21 (feat/21-results, PR #31 merged)"
has "$out" "remove worktree $ws/app-22 (feat/22-port, PR #32 merged)"
has "$out" "remove worktree $ws/app-23 (feat/23-tanstack, PR #33 merged)"
has "$out" "remove worktree $ws/app-24 (feat/24-evals, PR #34 merged)"
has "$out" "keep worktree $ws/app-40 (feat/40-eval-note, PR #40 merged; ignored files outside the regenerable list: plugins/dk/evals/plan.local.md, survey/results/)"
has "$out" "keep worktree $ws/app-41 (feat/41-tracked-evals, PR #41 merged; ignored files outside the regenerable list: evals/results/plan.local.md)"
has "$out" "keep worktree $ws/app-25 (feat/25-tracked, PR #35 merged; ignored files outside the regenerable list: build/plan.local.md, tools/build/plan.local.md)"
has "$out" "keep worktree $ws/app-26 (feat/26-bytes, PR #36 merged; ignored files outside the regenerable list: build/plan.local.md)"
has "$out" "keep worktree $ws/app-28 (feat/28-busy, PR #38 merged; in use by sleep (pid $pid28))"
lacks "$out" "remove branch feat/28-busy"
has "$out" "remove database dk-pg-app-1 (issue #1 closed)"
has "$out" "remove database dk-pg-app-1-worst (issue #1 closed)"
lacks "$out" "dk-pg-app-3"
has "$out" "keep database dk-pg-app-1b (issue 1b is no issue number)"
has "$out" "keep database dk-pg-app-1-3 (issue 1-3 is no issue number)"
has "$out" "keep database dk-pg-app-schema-1 (issue schema-1 is no issue number)"
has "$out" "keep database dk-pg-gone-9 (issue #9; no GitHub checkout at $tmp/gone)"
[[ "$(grep -c '^app ' <<<"$out")" == 1 ]] || fail "repo app listed in more than one group"
lacks "$out" "notes"
lacks "$out" "drafts"
has "$out" "other (acme/other)"$'\n'"  branches skipped: gh could not list its PRs"
lacks "$out" "other-1"
lacks "$out" "origin/main"
has "$out" "keep branch pre-master (PR #24 merged; base of PR #25)"
has "$out" "keep remote origin/pre-master (PR #24 merged; base of PR #25)"
[[ "$(grep -c "remove remote origin/feat/1-done " <<<"$out")" == 1 ]] || fail "remote branch listed once per checkout"
has "$out" "Dry run: nothing changed."
[[ "$(state)" == "$before" ]] || fail "dry run changed something"
if [[ -n "$bytes_pr" ]]; then
  out=$(PYTHONIOENCODING=utf-8:strict "$dkgc" --dry-run --workspace "$ws") || fail "dry run on a strict UTF-8 stdout failed"
  has "$out" "keep worktree $ws/app-27 (feat/27-ignored-bytes, PR #37 merged; ignored files outside the regenerable list: note-\xff.local.md)"
  has "$out" "Dry run: nothing changed."
  echo "dk-gc: the ignored name that is not UTF-8 ran"
else
  echo "dk-gc: skipped the ignored name that is not UTF-8: this file system refuses it"
fi

out=$("$dkgc" --help)
for name in node_modules evals/results '.env*'; do has "$out" "$name"; done

# Without --workspace, dk-gc cleans the repo it runs in: the same app lines as the workspace run, and
# nothing of another repo or of a database another checkout started. A worktree's checkout counts as its repo.
group() { awk -v head="$1" '/^[^ ]/ { on = index($0, head) == 1 } on && /^  /' <<<"$2"; }
wide=$("$dkgc" --dry-run --workspace "$ws")
for dir in "$app" "$ws/app-pre-main"; do
  out=$(cd "$dir" && "$dkgc" --dry-run) || fail "a dry run in $dir failed: $out"
  [[ "$(group "app (acme/app)" "$out")" == "$(group "app (acme/app)" "$wide")" ]] \
    || fail "a dry run in $dir listed other app lines than the workspace run:"$'\n'"$out"
  lacks "$out" "other (acme/other)"
  lacks "$out" "dk-pg-gone-9"
  has "$out" "Dry run: nothing changed."
done
[[ "$(state)" == "$before" ]] || fail "a dry run in one repo changed something"
# Outside any repo it stops and names the flag for the whole workspace.
out=$(cd "$ws" && "$dkgc" --dry-run 2>&1) && fail "a dry run outside any repo exited 0"
has "$out" "--workspace"
# --workspace with no folder scans ~/workspace.
out=$("$dkgc" --dry-run --workspace 2>&1) && fail "--workspace without a folder found a workspace in an empty HOME"
has "$out" "dk-gc: no workspace at $HOME/workspace"

# When lsof cannot run, no worktree goes on a guess.
mkdir -p "$fx/no-lsof"
printf '#!/bin/sh\nexit 1\n' >"$fx/no-lsof/lsof"
chmod +x "$fx/no-lsof/lsof"
out=$(PATH="$fx/no-lsof:$PATH" "$dkgc" --dry-run --workspace "$ws")
has "$out" "keep worktree $ws/app-1 (feat/1-done, PR #11 merged; cannot tell whether a process runs in it: lsof failed)"
lacks "$out" "remove worktree"
# Nor when lsof lists processes and then reports an error: the listing may be missing one.
real_lsof=$(command -v lsof)
mkdir -p "$fx/lsof-error"
printf '#!/bin/sh\n%s "$@"\nexit 1\n' "$real_lsof" >"$fx/lsof-error/lsof"
chmod +x "$fx/lsof-error/lsof"
out=$(PATH="$fx/lsof-error:$PATH" "$dkgc" --dry-run --workspace "$ws")
has "$out" "keep worktree $ws/app-1 (feat/1-done, PR #11 merged; cannot tell whether a process runs in it: lsof failed)"
lacks "$out" "remove worktree"

# Once the process is gone, the worktree is finished like any other.
stop "$pid28"
out=$("$dkgc" --dry-run --workspace "$ws")
has "$out" "remove worktree $ws/app-28 (feat/28-busy, PR #38 merged)"
before=$(state)

# Without a yes on stdin, nothing changes.
out=$("$dkgc" --workspace "$ws" </dev/null)
has "$out" "Nothing changed."
[[ "$(state)" == "$before" ]] || fail "an unconfirmed run changed something"

# Only the full --yes skips the question, so the guard's ask on it cannot be sidestepped with --y.
"$dkgc" --y --workspace "$ws" </dev/null >/dev/null 2>&1 && fail "an abbreviated --yes was accepted"
[[ "$(state)" == "$before" ]] || fail "an abbreviated --yes changed something"

# After confirmation it removes what it listed, and only that.
listed=$("$dkgc" --dry-run --workspace "$ws" | grep '^  remove ')
out=$(echo y | "$dkgc" --workspace "$ws")
[[ "$(grep '^  remove ' <<<"$out")" == "$listed" ]] || fail "confirmed run listed other items than the dry run"
[[ ! -e "$ws/app-1" ]] || fail "merged worktree app-1 still there"
git -C "$app" rev-parse -q --verify refs/heads/feat/1-done >/dev/null && fail "branch feat/1-done still there"
[[ -d "$ws/notes-1" && -d "$ws/other-1" ]] || fail "worktree of a repo without PRs removed"
[[ ! -e "$ws/app-7" ]] || fail "worktree behind its merged PR still there"
[[ ! -e "$ws/app-16" ]] || fail "worktree with only regenerable ignored files still there"
for gone in app-20 app-21 app-22 app-23 app-24; do [[ ! -e "$ws/$gone" ]] || fail "worktree $gone with only regenerable ignored files still there"; done
[[ ! -e "$ws/app-28" ]] || fail "worktree app-28 still there after its process ended"
git -C "$app" rev-parse -q --verify refs/heads/pre-master >/dev/null || fail "integration branch pre-master removed"
for kept in app-pre-main:pre-main app-2:feat/2-dirty app-3:feat/3-open app-4:feat/4-again app-5:feat/5-ahead app-6:verify-assets/6; do
  [[ -d "$ws/${kept%%:*}" ]] || fail "worktree ${kept%%:*} removed"
  git -C "$app" rev-parse -q --verify "refs/heads/${kept#*:}" >/dev/null || fail "branch ${kept#*:} removed"
done
[[ "$(cat "$ws/drafts/acme-app/1-done.md" "$ws/drafts/acme-other/reply.md")" == $'reply\nreply' ]] || fail "a draft lost"
[[ "$(cat "$ws/app-2/notes.txt")" == wip ]] || fail "uncommitted file in app-2 lost"
[[ "$(cat "$ws/app-17/docs/plan.md")" == 'only copy' ]] || fail "ignored docs/plan.md in app-17 lost"
[[ "$(cat "$ws/app-3/plugins/dk/evals/results/run.json")" == '{"pass":true}' ]] || fail "eval report in app-3, whose PR is open, lost"
[[ "$(cat "$ws/app-40/plugins/dk/evals/plan.local.md")" == 'only copy' ]] || fail "ignored note beside the eval reports in app-40 lost"
[[ "$(cat "$ws/app-40/survey/results/answers.txt")" == 'only copy' ]] || fail "ignored survey/results in app-40 lost"
[[ "$(cat "$ws/app-41/evals/results/plan.local.md")" == 'only copy' ]] || fail "ignored note under a tracked evals/results/ in app-41 lost"
[[ "$(cat "$ws/app-25/tools/build/plan.local.md")" == 'only copy' ]] || fail "ignored note under a tracked build/ in app-25 lost"
git -C "$app" rev-parse -q --verify refs/heads/feat/17-docs >/dev/null || fail "branch feat/17-docs removed"
[[ "$(cut -f1 "$fx/docker-ps" | tr '\n' ' ')" == "c3 c9 c3m cb cs c13 " ]] || fail "containers left: $(cut -f1 "$fx/docker-ps")"
grep -q '^rm -fv c1$' "$fx/docker.log" || fail "container c1 not removed with its volumes"
git -C "$app" rev-parse -q --verify refs/heads/feat/8-loose >/dev/null && fail "branch feat/8-loose still there"
remote_heads=$(git -C "$remotes/acme/app.git" for-each-ref --format='%(refname:short)' refs/heads | sort | tr '\n' ' ')
[[ "$remote_heads" == "feat/10-base feat/11-moved feat/3-open feat/4-again main pre-main pre-master verify-assets/6 " ]] \
  || fail "remote branches left: $remote_heads"
[[ "$(git -C "$app" rev-parse --abbrev-ref HEAD)" == main ]] || fail "main checkout moved"

out=$("$dkgc" --dry-run --workspace "$ws")
lacks "$out" "remove "

# Ignored work (app-19) or a process (app-29) that appears between the listing and the yes keeps the worktree.
late19=$(worktree app-19 feat/19-late docs/)
late29=$(worktree app-29 feat/29-late-busy)
sed -i.bak "s|]\$|, $(pr 29 feat/19-late "$late19" main), $(pr 39 feat/29-late-busy "$late29" main)]|" "$fx/acme_app/pr-merged.json"
{ for _ in $(seq 100); do grep -q 'Remove these' "$tmp/late.out" 2>/dev/null && break; sleep 0.1; done
  mkdir "$ws/app-19/docs"; echo late >"$ws/app-19/docs/plan.md"
  start_in "$ws/app-29" >"$tmp/late29.pid"; echo y; } |
  "$dkgc" --workspace "$ws" >"$tmp/late.out" 2>&1 && fail "a run that kept a listed worktree exited 0"
out=$(cat "$tmp/late.out")
has "$out" "remove worktree $ws/app-19 (feat/19-late, PR #29 merged)"
has "$out" "kept worktree $ws/app-19 (feat/19-late, PR #29 merged): ignored files outside the regenerable list: docs/ (new since the listing)"
[[ "$(cat "$ws/app-19/docs/plan.md")" == late ]] || fail "ignored docs/plan.md in app-19 lost"
pid29=$(cat "$tmp/late29.pid")
busy_pids="$busy_pids $pid29"
has "$out" "remove worktree $ws/app-29 (feat/29-late-busy, PR #39 merged)"
has "$out" "kept worktree $ws/app-29 (feat/29-late-busy, PR #39 merged): in use by sleep (pid $pid29) (new since the listing)"
[[ -d "$ws/app-29" ]] || fail "worktree app-29 removed under its process"
stop "$pid29"
# --in-use asks the same question of one worktree, for a removal by hand (no merged PR): it exits 0
# only when no process runs in it and lsof could tell.
pidn=$(start_in "$ws/notes-1")
busy_pids="$busy_pids $pidn"
out=$("$dkgc" --in-use "$ws/notes-1") && fail "--in-use exited 0 on a worktree a process runs in"
[[ "$out" == "$ws/notes-1: in use by sleep (pid $pidn)" ]] || fail "--in-use printed: $out"
stop "$pidn"
out=$("$dkgc" --in-use "$ws/notes-1") || fail "--in-use exited non-zero on a worktree no process runs in: $out"
[[ -z "$out" ]] || fail "--in-use printed on a free worktree: $out"
out=$(PATH="$fx/no-lsof:$PATH" "$dkgc" --in-use "$ws/notes-1") && fail "--in-use exited 0 when lsof could not tell"
has "$out" "$ws/notes-1: cannot tell whether a process runs in it: lsof failed"
[[ -d "$ws/notes-1" ]] || fail "--in-use removed something"
# A worktree path outside ASCII matches the process in it whatever the locale (lsof escapes it in C).
git -C "$ws/notes" worktree add -q -b feat/2-cafe "$ws/notes-2-café"
pidc=$(start_in "$ws/notes-2-café")
busy_pids="$busy_pids $pidc"
for loc in C en_US.UTF-8; do
  out=$(LC_ALL=$loc "$dkgc" --in-use "$ws/notes-2-café") && fail "--in-use under LC_ALL=$loc missed the process in a non-ASCII path"
  has "$out" "in use by sleep (pid $pidc)"
done
stop "$pidc"
# lsof escapes control characters and backslashes in a path (\n, ^A, \\); the match follows its escapes.
odd="$tmp/odd-a"$'\n'"b"$'\t'"c"$'\x01'"d"$'\x7f'"e\\f"
mkdir -p "$odd/src"
pido=$(start_in "$odd/src")
busy_pids="$busy_pids $pido"
out=$("$dkgc" --in-use "$odd") && fail "--in-use missed the process in a path with control characters"
has "$out" "in use by sleep (pid $pido)"
stop "$pido"
"$dkgc" --in-use "$odd" >/dev/null || fail "--in-use flagged a free path with control characters"
# A path that is no worktree is no all-clear: a typo stops the removal by hand.
out=$("$dkgc" --in-use "$ws/notes-9") && fail "--in-use exited 0 on a path that does not exist"
has "$out" "$ws/notes-9: no such directory"
# Nor is an empty path, as an unset variable gives it, in a checkout where dk-gc alone would clean up.
git init -q "$tmp/unset"
for args in "" --yes; do
  out=$(cd "$tmp/unset" && "$dkgc" ${args:+"$args"} --in-use "" </dev/null) && fail "${args:+$args }--in-use '' exited 0: $out"
  [[ "$out" == ": no such directory" ]] || fail "${args:+$args }--in-use '' printed: $out"
done

# Origin URL shapes, in a workspace of their own. gh has no o/r fixture, so a repo that names o/r shows
# as one whose PRs it cannot list; a repo that names none is listed only for its database.
shapes="$tmp/shapes" sfx="$tmp/shapes-fixture"
mkdir -p "$shapes" "$sfx"
with_repo=(caps=https://GitHub.com/o/r.git port=ssh://git@github.com:22/o/r.git token=https://x-access-token:t@github.com/o/r)
no_repo=(lookalike=https://notgithub.com/o/r.git pathhost=https://mirror.example/github.com/o/r.git
  pathuser=https://evil.example/x@github.com/o/r filepath=file:///srv/github.com/o/r
  query=https://evil.example?x@github.com/o/r fragment=https://evil.example#x@github.com/o/r
  scphost=evil.example:x@github.com/o/r localpath=/srv/x@github.com/o/r)
for spec in "${with_repo[@]}" "${no_repo[@]}"; do
  git init -q "$shapes/${spec%%=*}"
  git -C "$shapes/${spec%%=*}" remote add origin "${spec#*=}"
done
for spec in "${no_repo[@]}"; do
  repo=${spec%%=*}
  printf '%s\t%s\t%s\t%s\n' "c-$repo" "dk-pg-$repo-1" "$shapes/$repo" 1 >>"$sfx/docker-ps"
done
out=$(DKGC_FIXTURE="$sfx" "$dkgc" --dry-run --workspace "$shapes")
for spec in "${with_repo[@]}"; do
  has "$out" "${spec%%=*} (o/r)"$'\n'"  branches skipped: gh could not list its PRs"
done
for spec in "${no_repo[@]}"; do
  repo=${spec%%=*}
  has "$out" "$repo (no GitHub origin)"$'\n'"  keep database dk-pg-$repo-1 (issue #1; no GitHub checkout at $shapes/$repo)"
done
echo "dk-gc: all checks passed"
