#!/usr/bin/env bash
# Builds one eval session's workspace in the current directory, which `claude plugin eval --scaffold` makes the
# session's cwd under a temp HOME. usage: scaffold-common.sh <tree dir> <tracker state json>
# The cwd becomes the repo itself (so its AGENTS.md loads as in a real session): one commit on main, origin a
# bare repo beside the tracker state, both hidden from git status. .bin/ comes first on PATH: git by absolute path
# (the macOS sandbox cannot run the xcrun shim), gh the tracker stand-in, so no call reaches GitHub.
set -euo pipefail
export GIT_AUTHOR_NAME="Daniel Kaminski" GIT_AUTHOR_EMAIL=dk@example.com GIT_AUTHOR_DATE="2026-12-01T08:00:00+0000"
export GIT_COMMITTER_NAME="Daniel Kaminski" GIT_COMMITTER_EMAIL=dk@example.com GIT_COMMITTER_DATE="2026-12-01T08:00:00+0000"
H=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
tree=$1 state=$2
WS=$PWD
git=$(command -v git)
if [ "$(uname)" = Darwin ] && [ "$git" = /usr/bin/git ]; then git=$(xcrun --find git); fi
exec_path=$("$git" --exec-path)
mkdir -p .bin .tracker
cp "$H/fixture/gh" .bin/gh
printf '#!/bin/sh\nexec "%s" "$@"\n' "$git" > .bin/git
for t in git-receive-pack git-upload-pack git-upload-archive; do
  printf '#!/bin/sh\nexec "%s/%s" "$@"\n' "$exec_path" "$t" > ".bin/$t"
done
# macOS mktemp with no template ignores TMPDIR and asks for the system temp directory, which the sandbox keeps
# read-only: give it a template under TMPDIR.
cat > .bin/mktemp <<'SH'
#!/bin/sh
for a in "$@"; do case "$a" in -t|-p|--tmpdir*|*XXXX*) exec /usr/bin/mktemp "$@";; esac; done
exec /usr/bin/mktemp "$@" "${TMPDIR:-/tmp}/tmp.XXXXXXXXXX"
SH
chmod +x .bin/*
# The guard's commands, as an installed dk-guard puts them on PATH.
mkdir -p "$HOME/.kit" "$HOME/tmp" && cp -R "$tree/plugins/dk-guard/bin" "$HOME/.kit/bin"
# The sandbox keeps the system temp directory read-only; the tests need one they can write.
for rc in "$HOME/.bashrc" "$HOME/.zshenv"; do
  printf 'export PATH="%s/.bin:%s/.kit/bin:$PATH"\nexport TMPDIR="%s/tmp"\n' "$WS" "$HOME" "$HOME" >> "$rc"
done
PATH="$WS/.bin:$PATH"
cp "$state" .tracker/state.json
git init -q --bare origin.git
cp -R "$tree/." .
find . -name .DS_Store -delete
git init -q -b main
printf '.bin/\n.tracker/\norigin.git/\n' >> .git/info/exclude
git config user.name "Daniel Kaminski"
git config user.email dk@example.com
git add -A
git commit -qm "Import"
git remote add origin "https://github.com/kaminski-dev/dk-agent-kit.git"
git config url."$WS/origin.git".insteadOf "https://github.com/kaminski-dev/dk-agent-kit.git"
git push -q origin main
git fetch -q origin
git branch -q --set-upstream-to=origin/main main
