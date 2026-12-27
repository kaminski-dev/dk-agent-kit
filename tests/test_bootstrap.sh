#!/usr/bin/env bash
# bootstrap.sh against fixture settings: merge keeps existing values, adds
# missing array entries once, never duplicates, and a second run is a no-op.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$tmp/settings.json" <<'EOF'
{
  "model": "opus",
  "env": { "BASH_DEFAULT_TIMEOUT_MS": "1800000", "KEEP_ME": "1" },
  "permissions": { "defaultMode": "auto", "deny": ["Bash(git push * main)", "Bash(rm -rf /)"],
                   "allow": ["Bash(npm test)", "Bash(git push -u origin HEAD)"] },
  "autoMode": { "soft_deny": ["$defaults", "Bash(psql:*) needs confirmation"], "environment": ["kept as is"] }
}
EOF
echo '{"autoMode": {"environment": ["private line"]}}' > "$tmp/private.json"

# a test HOME, so the zsh step never reaches the real ~/.zshenv
mkdir -p "$tmp/home"
printf 'export PATH="$HOME/.bun/bin:$PATH"\n' > "$tmp/home/.zshenv"
cp "$tmp/home/.zshenv" "$tmp/zshenv.orig"
# a user skill with a name no dk skill has, and a link to one: no shadow, every run below passes
mkdir -p "$tmp/home/.claude/skills/own-skill" "$tmp/agents/linked-skill"
echo '---' > "$tmp/home/.claude/skills/own-skill/SKILL.md"
echo '---' > "$tmp/agents/linked-skill/SKILL.md"
ln -s "$tmp/agents/linked-skill" "$tmp/home/.claude/skills/linked-skill"
unset ZDOTDIR CLAUDE_CONFIG_DIR
export HOME="$tmp/home" CLAUDE_SETTINGS="$tmp/settings.json" DK_PRIVATE_SETTINGS="$tmp/private.json"

# A claude stub on PATH for every run, so none reaches the real claude CLI or
# ~/.claude.json. It logs each call, keeps the user-scope servers in the config
# file as claude 2.1 does, and hides env values in `mcp get`, as 2.1.355 does.
mkdir -p "$tmp/bin"
cat > "$tmp/bin/claude" <<EOF
#!/usr/bin/env bash
echo "claude \$*" >> "$tmp/claude.log"
config="\${CLAUDE_CONFIG_DIR:-\$HOME}/.claude.json"
edit() { jq "\$@" "\$config" > "\$config.new" && mv "\$config.new" "\$config"; }
case "\$1 \$2" in
  "mcp get")
    jq -e --arg n "\$3" '.mcpServers[\$n]' "\$config" >/dev/null 2>&1 || { echo "No MCP server named \\"\$3\\"."; exit 1; }
    jq -r --arg n "\$3" '.mcpServers[\$n] | "\(\$n):", "  Scope: User config (available in all your projects)",
      "  Type: \(.type // "stdio")", "  Command: \(.command)", "  Args: \(.args | join(" "))", "  Environment:",
      (.env // {} | keys[] | "    \(.)=[REDACTED]"), ""' "\$config" ;;
  "mcp remove") edit --arg n "\$3" 'del(.mcpServers[\$n])' ;;
  "mcp add-json") edit --arg n "\$5" --argjson new "\$6" '.mcpServers[\$n] = \$new' ;;
  "plugin marketplace") [[ "\$3" != add ]] || printf '%s' "\$4" > "$tmp/marketplace" ;;
esac
EOF
chmod +x "$tmp/bin/claude"
# A zsh stub, so the alias step never reads the real ~/.zshrc: it prints a
# startup banner, as an interactive zshrc may, then one marked line per name
# in $tmp/aliases.
printf 'gs\ng\nll\n' > "$tmp/aliases"
cat > "$tmp/bin/zsh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$tmp/zsh.log"
echo "Welcome back"
[[ -f "$tmp/zsh.fails" ]] && exit 1
sed 's/^/dk-alias:/' "$tmp/aliases"
EOF
chmod +x "$tmp/bin/zsh"
export PATH="$tmp/bin:$PATH"
aliases_file="$tmp/home/.config/dk-agent-kit/zsh-aliases"
mcp_writes() { grep -cE '^claude mcp (remove|add)' "$tmp/claude.log" || true; }
mcp_config="$tmp/home/.claude.json"
mcp_set() { jq -n --argjson server "$1" '{mcpServers: {playwright: $server}}' > "$mcp_config"; }
mcp_set '{"command":"npx","args":["-y","@playwright/mcp@latest","--note","two words"],"env":{"PW_TOKEN":"stand-in=secret"},"timeout":9}'

out=$("$root/bootstrap.sh")
grep -q '^+.*docker container prune' <<<"$out" || fail "dry run shows no added deny rule"
[[ "$(jq -r .model "$tmp/settings.json")" == opus ]] || fail "dry run changed the file"
grep -q '^+setopt NO_NOMATCH' <<<"$out" || fail "dry run shows no zsh block"
cmp -s "$tmp/home/.zshenv" "$tmp/zshenv.orig" || fail "dry run changed .zshenv"
grep -Eq -- '^\+.*--isolated' <<<"$out" || fail "dry run shows no --isolated change: $out"
[[ "$(mcp_writes)" == 0 ]] || fail "dry run changed the MCP server: $(cat "$tmp/claude.log")"
! grep -q 'stand-in=secret' <<<"$out" || fail "dry run printed an MCP env value: $out"
grep -qx -- '+gs' <<<"$out" || fail "dry run shows no alias names: $out"
[[ ! -e "$aliases_file" ]] || fail "dry run wrote the alias list"
grep -q -- '-ic .*(k)aliases' "$tmp/zsh.log" || fail "bootstrap did not ask an interactive zsh for the alias names: $(cat "$tmp/zsh.log")"

printf /an/older/checkout > "$tmp/marketplace"
out=$("$root/bootstrap.sh" --apply)
[[ "$(cat "$tmp/marketplace")" == "$root" ]] || fail "--apply left the marketplace at $(cat "$tmp/marketplace")"
! grep -q 'stand-in=secret' <<<"$out" || fail "--apply printed an MCP env value: $out"
mcp_bak=$(ls "$tmp"/playwright-mcp.json.bak-*) || fail "--apply kept no copy of the old MCP server"
[[ "$(jq -c '[.args, .env]' "$mcp_bak")" == '[["-y","@playwright/mcp@latest","--note","two words"],{"PW_TOKEN":"stand-in=secret"}]' ]] || fail "MCP backup is not the old server: $(cat "$mcp_bak")"
[[ -n "$(find "$mcp_bak" -perm 600)" ]] || fail "MCP backup is not mode 600: $(ls -l "$mcp_bak")"
grep -qF "$mcp_bak" <<<"$out" || fail "--apply does not name the MCP backup: $out"
[[ "$(grep -v '^#' "$aliases_file" | tr '\n' ' ')" == 'g gs ll ' ]] || fail "alias list is not the sorted names: $(cat "$aliases_file")"
! grep -q 'Welcome' "$aliases_file" || fail "the startup banner reached the alias list"
cp "$aliases_file" "$tmp/aliases.applied"

s="$tmp/settings.json"
[[ "$(jq -r .model "$s")" == opus ]] || fail "model lost"
# a Bash call with no timeout stops at 10 minutes; one that needs longer names its timeout, up to 30
[[ "$(jq -c '[.env.BASH_DEFAULT_TIMEOUT_MS, .env.BASH_MAX_TIMEOUT_MS, .env.DK_GATE_WORKERS, .env.KEEP_ME]' "$s")" == '["600000","1800000","4","1"]' ]] ||
  fail "Bash timeouts not set from the fragment: $(jq -c .env "$s")"
[[ "$(jq -r .permissions.defaultMode "$s")" == auto ]] || fail "defaultMode lost"
# The maintainer wants no "Generated with Claude Code" line in PR bodies (2026-11-27); commits keep their trailer.
[[ "$(jq -c .attribution "$s")" == '{"pr":""}' ]] || fail "PR attribution not turned off: $(jq -c .attribution "$s")"
[[ "$(jq '[.permissions.deny[] | select(. == "Bash(git push * main)")] | length' "$s")" == 1 ]] || fail "deny entry duplicated"
jq -e '.permissions.deny | index("Bash(rm -rf /)")' "$s" >/dev/null || fail "existing deny entry lost"
jq -e '.permissions.deny | index("Bash(docker container prune *)")' "$s" >/dev/null || fail "fragment deny missing"
allow='["Bash(npm test)","Bash(git push -u origin HEAD)","Bash(dk-assets push *)","Bash(dk-comment-edit *)","Bash(dk-comment-review *)","Bash(dk-unslop *)","Bash(git push origin HEAD:pre-main)","Bash(git push)"]'
[[ "$(jq -c .permissions.allow "$s")" == "$allow" ]] || fail "allow rules not merged once: $(jq -c .permissions.allow "$s")"
[[ "$(jq -r '.autoMode.hard_deny[0]' "$s")" == '$defaults' ]] || fail "hard_deny must start with \$defaults"
# Comment and label writes in the maintainer's own repos pass the auto-mode classifier, in loops too (#177).
[[ "$(jq -r '.autoMode.allow[0]' "$s")" == '$defaults' ]] || fail "autoMode.allow must start with \$defaults"
jq -e '[.autoMode.allow[] | select(test("comment") and test("label") and test("kaminski-dev") and test("loop"))] | length == 1' "$s" >/dev/null ||
  fail "autoMode.allow lacks the line for comment and label writes in kaminski-dev's repos: $(jq -c .autoMode.allow "$s")"
[[ "$(jq -c .autoMode.soft_deny "$s")" == '["$defaults","Bash(psql:*) needs confirmation"]' ]] || fail "soft_deny changed"
[[ "$(jq -c .autoMode.environment "$s")" == '["kept as is","private line"]' ]] || fail "private overlay not merged"
grep -q "plugin install dk-guard@dk-agent-kit" "$tmp/claude.log" || fail "plugin not installed"
grep -E '^claude mcp (remove|add)' "$tmp/claude.log" > "$tmp/mcp.log" || true
[[ "$(sed -n 1p "$tmp/mcp.log")" == 'claude mcp remove playwright -s user' ]] || fail "--apply did not remove the user-scope server first: $(cat "$tmp/mcp.log")"
grep -q '^claude mcp add-json -s user playwright ' <(sed -n 2p "$tmp/mcp.log") || fail "--apply did not add the server back at user scope: $(cat "$tmp/mcp.log")"
[[ "$(wc -l < "$tmp/mcp.log")" -eq 2 ]] || fail "--apply ran more MCP changes than remove and add: $(cat "$tmp/mcp.log")"
[[ "$(jq -c '.mcpServers.playwright | [.command, .args, .env, .timeout]' "$mcp_config")" == '["npx",["-y","@playwright/mcp@latest","--note","two words","--isolated"],{"PW_TOKEN":"stand-in=secret"},9]' ]] ||
  fail "re-registered server lost a part of its definition: $(cat "$mcp_config")"
ls "$tmp"/settings.json.bak-* >/dev/null || fail "no backup written"
z="$tmp/home/.zshenv"
head -1 "$z" | grep -q '.bun/bin' || fail "existing .zshenv line lost"
[[ "$(grep -c '^# >>> dk-agent-kit zsh options >>>$' "$z")" == 1 ]] || fail "zsh block marker not written once"
grep -qx 'setopt NO_NOMATCH' "$z" && grep -qx 'unsetopt EQUALS' "$z" || fail "zsh options missing"
cmp -s "$(ls "$z".bak-* | head -1)" "$tmp/zshenv.orig" || fail "no .zshenv backup written"

: > "$tmp/claude.log"
out=$("$root/bootstrap.sh")
grep -q "already up to date" <<<"$out" || fail "second run not idempotent"
grep -q "playwright already runs with --isolated" <<<"$out" || fail "second run does not say the server is isolated: $out"
grep -q "zsh alias list already up to date" <<<"$out" || fail "second run does not say the alias list is current: $out"
cp "$z" "$tmp/zshenv.applied"
"$root/bootstrap.sh" --apply >/dev/null
[[ "$(mcp_writes)" == 0 ]] || fail "second run changed the MCP server: $(cat "$tmp/claude.log")"
cmp -s "$aliases_file" "$tmp/aliases.applied" || fail "second --apply changed the alias list"
# a new alias shows in the next dry run
echo co >> "$tmp/aliases"
grep -qx -- '+co' <<<"$("$root/bootstrap.sh")" || fail "dry run does not show a new alias"
# a zsh that fails keeps the current list, so the guard's alias rule stays on
touch "$tmp/zsh.fails"
out=$("$root/bootstrap.sh" --apply)
grep -q "zsh failed, alias list kept" <<<"$out" || fail "a failing zsh is not reported: $out"
cmp -s "$aliases_file" "$tmp/aliases.applied" || fail "a failing zsh changed the alias list: $(cat "$aliases_file")"
rm "$tmp/zsh.fails"

# servers bootstrap cannot rewrite are left as they are, and it says so
left_alone() {
  cp "$mcp_config" "$tmp/mcp.before"
  : > "$tmp/claude.log"
  out=$("$root/bootstrap.sh" --apply)
  grep -q "$1" <<<"$out" || fail "the run does not say \"$1\": $out"
  [[ "$(mcp_writes)" == 0 ]] || fail "\"$1\", but the MCP server changed: $(cat "$tmp/claude.log")"
  cmp -s "$mcp_config" "$tmp/mcp.before" || fail "\"$1\", but the config file changed"
}
mcp_set '{"command":"npx","args":["@playwright/mcp@latest"],"env":{"PW_TOKEN":"[REDACTED]"}}'
left_alone 'reads \[REDACTED\], left as is'
mcp_set '{"type":"http","url":"http://localhost:1/mcp"}'
left_alone 'not a stdio server, left as is'
echo '{"projects":{"/x":{"mcpServers":{"playwright":{"command":"npx","args":[]}}}}}' > "$mcp_config"
left_alone 'no user-scope playwright MCP server'
echo '{"mcpServers":' > "$mcp_config"
left_alone 'cannot read .*\.claude\.json, MCP server not checked'
cmp -s "$z" "$tmp/zshenv.applied" || fail "second --apply changed .zshenv"
[[ "$(jq -c .permissions.allow "$s")" == "$allow" ]] || fail "second --apply changed the allow rules"

# a hand-written block without the marker
mkdir -p "$tmp/home2"
printf '# Agent-friendly zsh\nsetopt NO_NOMATCH\nunsetopt EQUALS\n' > "$tmp/home2/.zshenv"
cp "$tmp/home2/.zshenv" "$tmp/zshenv2.orig"
# and no config file: bootstrap says so and never adds a server
: > "$tmp/claude.log"
out=$(HOME="$tmp/home2" "$root/bootstrap.sh" --apply)
grep -q "no user-scope playwright MCP server" <<<"$out" || fail "no-server run does not say so: $out"
[[ "$(mcp_writes)" == 0 ]] || fail "no-server run changed the MCP servers: $(cat "$tmp/claude.log")"
cmp -s "$tmp/home2/.zshenv" "$tmp/zshenv2.orig" || fail "hand-written zsh options duplicated"
# neither file yet: the dry run writes nothing, --apply creates both, the block at the top of .zshenv
mkdir -p "$tmp/home3/.claude"
s3="$tmp/home3/.claude/settings.json"
HOME="$tmp/home3" CLAUDE_SETTINGS="$s3" "$root/bootstrap.sh" >/dev/null
[[ ! -e "$s3" ]] || fail "dry run created the settings file"
[[ ! -e "$tmp/home3/.zshenv" ]] || fail "dry run created .zshenv"
HOME="$tmp/home3" CLAUDE_SETTINGS="$s3" "$root/bootstrap.sh" --apply >/dev/null
jq -e '.permissions.deny | index("Bash(docker container prune *)")' "$s3" >/dev/null || fail "--apply did not create the settings"
[[ "$(head -1 "$tmp/home3/.zshenv")" == '# >>> dk-agent-kit zsh options >>>' ]] || fail "new .zshenv does not start with the block: $(head -3 "$tmp/home3/.zshenv")"
# CLAUDE_CONFIG_DIR moves the settings file, into a folder that does not exist yet too
mkdir -p "$tmp/home5"
(unset CLAUDE_SETTINGS; HOME="$tmp/home5" CLAUDE_CONFIG_DIR="$tmp/cfg5" "$root/bootstrap.sh" --apply >/dev/null) ||
  fail "--apply failed with CLAUDE_CONFIG_DIR set"
jq -e '.permissions.deny | index("Bash(docker container prune *)")' "$tmp/cfg5/settings.json" >/dev/null ||
  fail "the deny rules are not in CLAUDE_CONFIG_DIR's settings file"
[[ ! -e "$tmp/home5/.claude/settings.json" ]] || fail "--apply wrote ~/.claude/settings.json although CLAUDE_CONFIG_DIR is set"
# and the config file that holds the MCP server
echo '{"mcpServers":{"playwright":{"command":"npx","args":[]}}}' > "$tmp/cfg5/.claude.json"
(unset CLAUDE_SETTINGS; HOME="$tmp/home5" CLAUDE_CONFIG_DIR="$tmp/cfg5" "$root/bootstrap.sh" --apply >/dev/null)
[[ "$(jq -c .mcpServers.playwright.args "$tmp/cfg5/.claude.json")" == '["--isolated"]' ]] ||
  fail "the server in CLAUDE_CONFIG_DIR's config file was not isolated: $(cat "$tmp/cfg5/.claude.json")"
# a user skill named like a dk skill shadows it (/retro resolves to the user copy):
# a directory or a link fails the run, names each path, and nothing is written
mkdir -p "$tmp/home4/.claude/skills/retro" "$tmp/agents/tdd"
echo '---' > "$tmp/home4/.claude/skills/retro/SKILL.md"
echo '---' > "$tmp/agents/tdd/SKILL.md"
ln -s "$tmp/agents/tdd" "$tmp/home4/.claude/skills/tdd"
s4="$tmp/home4/.claude/settings.json"
for mode in "" --apply; do
  : > "$tmp/claude.log"
  rc=0
  out=$(HOME="$tmp/home4" CLAUDE_SETTINGS="$s4" "$root/bootstrap.sh" $mode 2>&1) || rc=$?
  [[ $rc != 0 ]] || fail "a shadowing user skill did not fail the run${mode:+ ($mode)}: $out"
  grep -qF "$tmp/home4/.claude/skills/retro" <<<"$out" || fail "the shadowing directory is not named: $out"
  grep -qF "$tmp/home4/.claude/skills/tdd" <<<"$out" || fail "the shadowing link is not named: $out"
  grep -qF "$tmp/agents/tdd" <<<"$out" || fail "the link's target is not named: $out"
  [[ ! -e "$s4" && ! -e "$tmp/home4/.zshenv" ]] || fail "a shadowed run wrote files${mode:+ ($mode)}"
  ! grep -q 'plugin install' "$tmp/claude.log" || fail "a shadowed run installed plugins"
done
echo "bootstrap: all checks passed"
