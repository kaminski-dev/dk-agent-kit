#!/usr/bin/env bash
# usage: build_trees.sh <commit>   builds trees/<task>-<A|B|C> from the commit, each task's fix reverted
set -euo pipefail
E=$(cd "$(dirname "$0")" && pwd); RV=$E/../rv; commit=$1
cd "$RV" && git reset -q --hard && git clean -fdq && rm -rf "$E/trees" && mkdir -p "$E/trees"
for t in t1 t2; do
  git checkout -q --detach "$commit" && git reset -q --hard
  git apply -3 --index "$E/revert-$t.patch" >/dev/null 2>&1
  if [ $t = t2 ]; then python3 "$E/readme_t2.py" && git add -A; fi
  git checkout-index -a --prefix="$E/trees/$t-A/"
  for c in B C; do cp -R "$E/trees/$t-A" "$E/trees/$t-$c" && python3 "$E/mkcond.py" "$E/trees/$t-$c" $c >/dev/null; done
  git reset -q --hard
done
ls "$E/trees"
