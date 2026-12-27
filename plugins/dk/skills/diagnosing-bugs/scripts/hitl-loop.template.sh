#!/usr/bin/env bash
# Human-in-the-loop reproduction loop.
# Copy this file and edit the steps below. The user runs the copy in their
# own terminal: the agent's shell has no terminal on stdin, so the script
# stops at once there.
#
# Usage:
#   bash <copy of hitl-loop.template.sh>
#
# Three helpers:
#   step "<instruction>"           → show instruction, wait for Enter
#   capture VAR "<question>"       → show question, read a one-line answer into VAR
#   capture_paste VAR "<question>" → show question, read pasted text into VAR,
#                                    up to a line END-OF-PASTE
#
# At the end, captured values are printed as KEY=VALUE; the user pastes those
# lines back to the agent.
#
# Every captured value reaches the agent, so capture observations, leave
# signing in to the user as a `step`, and have the user replace any secret
# with <REDACTED> before pasting.

set -euo pipefail

if [ ! -t 0 ]; then
  echo 'hitl-loop: stdin is not a terminal; run this in your own terminal.' >&2
  exit 2
fi

step() {
  printf '\n>>> %s\n' "$1"
  read -r -p "    [Enter when done] " _
}

capture() {
  local var="$1" question="$2" answer
  printf '\n>>> %s\n' "$question"
  read -r -p "    > " answer
  printf -v "$var" '%s' "$answer"
}

# A paste can hold blank lines and lack a last newline. Ending it on a line the
# user types keeps its other lines out of the user's shell, which would run them.
capture_paste() {
  local var="$1" question="$2" line answer=""
  printf '\n>>> %s\n' "$question"
  printf '    [Paste, press Enter, then type END-OF-PASTE on its own line and press Enter]\n'
  while IFS= read -r line && [ "$line" != END-OF-PASTE ]; do
    answer+="${answer:+$'\n'}$line"
  done
  printf -v "$var" '%s' "$answer"
}

# --- edit below ---------------------------------------------------------

step "Open the app at http://localhost:3000 and sign in."

capture ERRORED "Click the 'Export' button. Did it throw an error? (y/n)"

capture_paste ERROR_MSG "Paste the error message (or 'none'):"

# --- edit above ---------------------------------------------------------

printf '\n--- Captured: replace any secret below with <REDACTED> before pasting ---\n'
printf 'ERRORED=%s\n' "$ERRORED"
printf 'ERROR_MSG=%s\n' "$ERROR_MSG"
