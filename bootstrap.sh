#!/usr/bin/env bash
# Merges the kit's user-settings fragment into ~/.claude/settings.json
# ($CLAUDE_CONFIG_DIR/settings.json when set), adds the zsh options block to
# ~/.zshenv, writes the names of your zsh aliases for dk-guard, installs the
# kit's plugins from this checkout and adds --isolated to an existing
# user-scope playwright MCP server. A plugin cannot ship permission rules,
# autoMode settings, shell options or MCP arguments, so those travel this way.
#
#   ./bootstrap.sh            show the settings, .zshenv, alias list and MCP diffs, write nothing
#   ./bootstrap.sh --apply    back up both files, write them and the alias list, install plugins,
#                             re-register the playwright server
#
# Objects merge key by key, arrays gain the entries they lack (nothing is
# removed or reordered), scalars from the fragment win. A private overlay at
# ~/.config/dk-agent-kit/private.json (client-specific autoMode.environment,
# for example) is merged last and never lives in this public repo.
set -euo pipefail

repo=$(cd "$(dirname "$0")" && pwd)
settings=${CLAUDE_SETTINGS:-${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json}
private=${DK_PRIVATE_SETTINGS:-$HOME/.config/dk-agent-kit/private.json}
plugins=(dk-guard dk)

command -v jq >/dev/null || { echo "bootstrap: jq is required" >&2; exit 1; }

# A user skill named like a dk skill wins its bare name over the dk one. A
# directory or link counts when it holds a SKILL.md (links followed); the run
# stops before anything is written.
user_skills=${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills
shadows=()
for skill in "$repo"/plugins/dk/skills/*/SKILL.md; do
  name=$(basename "$(dirname "$skill")")
  p=$user_skills/$name
  [[ -f "$p/SKILL.md" ]] || continue
  printf -v q '%q' "$p"
  if [[ -L "$p" ]]; then
    shadows+=("$p -> $(readlink "$p")  (rm $q)")
  else
    shadows+=("$p  (rm -r $q)")
  fi
done
if ((${#shadows[@]})); then
  echo "bootstrap: these user skills are named like dk skills and shadow them; remove them, then rerun:" >&2
  printf '  %s\n' "${shadows[@]}" >&2
  exit 1
fi
# a missing settings file merges as {}; only --apply writes it
current='{}'
[[ -f "$settings" ]] && current=$(cat "$settings")

layers=("$repo/settings/user.fragment.json")
[[ -f "$private" ]] && layers+=("$private")

merged=$(jq -s '
  def merge($a; $b):
    if ($a | type) == "object" and ($b | type) == "object" then
      reduce ($b | keys_unsorted[]) as $k ($a; .[$k] = merge($a[$k]; $b[$k]))
    elif ($a | type) == "array" and ($b | type) == "array" then
      $a + [$b[] as $x | select($a | any(. == $x) | not) | $x]
    elif $b == null then $a
    else $b end;
  reduce .[1:][] as $layer (.[0]; merge(.; $layer))
' <(printf '%s\n' "$current") "${layers[@]}")

if diff -u --label "$settings" --label "$settings (merged)" <(printf '%s\n' "$current") <(printf '%s\n' "$merged"); then
  echo "bootstrap: settings already up to date"
  changed=0
else
  changed=1
fi

# The Bash tool runs zsh, and agents write bash: this block in the zsh
# environment file stops the glob and =word errors that mismatch causes.
zshenv=${ZDOTDIR:-$HOME}/.zshenv
zsh_block='# >>> dk-agent-kit zsh options >>>
# An unmatched glob (--include=*.go) is passed through literally, and a word
# starting with = (echo ====) is not expanded to a command path.
setopt NO_NOMATCH
unsetopt EQUALS
# <<< dk-agent-kit zsh options <<<'
zsh_current=$(cat "$zshenv" 2>/dev/null || true)
# A block written by hand (no marker) counts when it sets both options.
zsh_opt() { grep -Eiq "^[[:space:]]*($1)[[:space:]]*(#.*)?\$" <<<"$zsh_current"; }
if grep -qxF '# >>> dk-agent-kit zsh options >>>' <<<"$zsh_current" ||
  { zsh_opt 'setopt[[:space:]]+no_?nomatch|unsetopt[[:space:]]+nomatch' &&
    zsh_opt 'unsetopt[[:space:]]+equals|setopt[[:space:]]+no_?equals'; }; then
  echo "bootstrap: zsh options already in $zshenv"
  zsh_changed=0
else
  zsh_merged=$zsh_block
  [[ -n "$zsh_current" ]] && zsh_merged=$(printf '%s\n\n%s' "$zsh_current" "$zsh_block")
  diff -u --label "$zshenv" --label "$zshenv (merged)" \
    <(printf '%s\n' "$zsh_current") <(printf '%s\n' "$zsh_merged") || true
  zsh_changed=1
fi

# zsh refuses a function named like an alias ("defining function based on
# alias"), and agents write helpers such as g(){ ... }. dk-guard denies those
# names, read from this list beside the private overlay, where the hook finds
# it from HOME alone. Names only: the alias bodies never leave the shell.
aliases_file=$HOME/.config/dk-agent-kit/zsh-aliases
alias_changed=0
if ! command -v zsh >/dev/null; then
  echo "bootstrap: no zsh on PATH, alias list not written"
else
  # the marker keeps anything the interactive startup files print out of the list
  alias_out=$(zsh -ic 'print -rl -- dk-alias:${^${(k)aliases}}' </dev/null 2>/dev/null) && zsh_ok=1 || zsh_ok=0
  alias_names=$(sed -n 's/^dk-alias://p' <<<"$alias_out" | LC_ALL=C sort -u)
  alias_new=$(printf '# zsh alias names, written by dk-agent-kit bootstrap.sh for dk-guard\n%s' "$alias_names")
  alias_current=$(cat "$aliases_file" 2>/dev/null || true)
  if ((!zsh_ok)); then
    # an empty list would turn the guard's alias rule off without a word
    echo "bootstrap: zsh failed, alias list kept as it is in $aliases_file"
  elif [[ "$alias_current" == "$alias_new" ]]; then
    echo "bootstrap: zsh alias list already up to date"
  else
    diff -u --label "$aliases_file" --label "$aliases_file (new)" \
      <(printf '%s\n' "$alias_current") <(printf '%s\n' "$alias_new") || true
    alias_changed=1
  fi
fi

# Without --isolated, two sessions started from one directory share the
# Playwright MCP browser profile and the second gets "Browser is already in
# use". The server is read from Claude Code's own config file: `claude mcp get`
# prints env values as [REDACTED] and splits an arg that holds a space.
mcp_changed=0
mcp_config=${CLAUDE_CONFIG_DIR:-$HOME}/.claude.json
shell_quote() { local q="'\\''"; printf "'%s'" "${1//\'/$q}"; }
if ! command -v claude >/dev/null; then
  echo "bootstrap: no claude CLI on PATH, playwright MCP server not checked"
elif [[ ! -f "$mcp_config" ]]; then
  echo "bootstrap: no user-scope playwright MCP server (no $mcp_config), none added"
elif ! mcp_old=$(jq -c '.mcpServers.playwright // empty' "$mcp_config" 2>/dev/null); then
  echo "bootstrap: cannot read $mcp_config, MCP server not checked"
elif [[ -z "$mcp_old" ]]; then
  echo "bootstrap: no user-scope playwright MCP server in $mcp_config, none added"
elif ! jq -e '(.command | type) == "string"' <<<"$mcp_old" >/dev/null; then
  echo "bootstrap: the playwright MCP server is not a stdio server, left as is"
elif jq -e 'any(.. | strings; contains("[REDACTED]"))' <<<"$mcp_old" >/dev/null; then
  echo "bootstrap: a value of the playwright MCP server reads [REDACTED], left as is; set the real value in $mcp_config"
elif jq -e 'any(.args[]?; test("^--isolated(=|$)"))' <<<"$mcp_old" >/dev/null; then
  echo "bootstrap: playwright already runs with --isolated"
else
  mcp_new=$(jq -c '.args += ["--isolated"]' <<<"$mcp_old")
  diff -u --label "playwright args" --label "playwright args (merged)" \
    <(jq '.args // []' <<<"$mcp_old") <(jq .args <<<"$mcp_new") || true
  mcp_changed=1
fi

if [[ "${1:-}" != "--apply" ]]; then
  echo
  echo "bootstrap: dry run. --apply writes this and runs:"
  echo "  claude plugin marketplace add $repo"
  for p in "${plugins[@]}"; do echo "  claude plugin install $p@dk-agent-kit"; done
  if ((mcp_changed)); then
    echo "  claude mcp remove playwright -s user"
    echo "  claude mcp add-json -s user playwright $(shell_quote "$(jq -c '.env |= ((. // {}) | map_values("<hidden>"))' <<<"$mcp_new")")"
  fi
  exit 0
fi

if ((changed)); then
  backup=
  if [[ -f "$settings" ]]; then
    backup="$settings.bak-$(date +%Y%m%d-%H%M%S)"
    cp "$settings" "$backup"
  fi
  mkdir -p "$(dirname "$settings")"
  printf '%s\n' "$merged" > "$settings"
  echo "bootstrap: wrote $settings${backup:+ (backup: $backup)}"
fi

if ((zsh_changed)); then
  if [[ -f "$zshenv" ]]; then
    zsh_backup="$zshenv.bak-$(date +%Y%m%d-%H%M%S)"
    cp "$zshenv" "$zsh_backup"
    echo "bootstrap: backed up $zshenv to $zsh_backup"
  fi
  printf '%s\n' "$zsh_merged" > "$zshenv"
  echo "bootstrap: wrote the zsh options block to $zshenv"
fi

if ((alias_changed)); then
  mkdir -p "$(dirname "$aliases_file")"
  printf '%s\n' "$alias_new" > "$aliases_file"
  echo "bootstrap: wrote $(grep -vc '^#' "$aliases_file" || true) zsh alias names to $aliases_file"
fi

# repoints a marketplace added from another checkout; for this one it changes nothing
claude plugin marketplace add "$repo"
for p in "${plugins[@]}"; do
  claude plugin install "$p@dk-agent-kit"
done

if ((mcp_changed)); then
  # the env may hold credentials: kept in a private file, never printed
  mcp_backup="$(dirname "$settings")/playwright-mcp.json.bak-$(date +%Y%m%d-%H%M%S)"
  (umask 077 && printf '%s\n' "$mcp_old" > "$mcp_backup")
  echo "bootstrap: re-registering playwright with --isolated; if the add fails, restore it with"
  echo "  claude mcp add-json -s user playwright \"\$(cat $(shell_quote "$mcp_backup"))\""
  claude mcp remove playwright -s user
  claude mcp add-json -s user playwright "$mcp_new"
  echo "bootstrap: playwright now runs with --isolated in sessions started from now on"
fi
echo "bootstrap: done. Run /reload-plugins in open sessions."
