#!/usr/bin/env bash
# claim.sh N NAME: claim issue N for worker NAME with a claimed:NAME label.
# Exits 0 when NAME holds the claim, 1 when another worker holds it (NAME's label is removed).
# Two workers that claim the same issue at once both see two labels; the name that sorts
# first keeps it, so exactly one of them wins without talking to anyone.
set -euo pipefail
PY=python3; python3 --version >/dev/null 2>&1 || PY=python
n=$1 name=$2

# ev KIND [JSON-FIELDS]: append one line to the swarm event log that swarm-dash reads, next
# to the merge lock's key: $HOME/.cache/agy-swarm/<sha1 of the remote, 12>/events.jsonl, or
# SWARM_EVENTS (/dev/null turns it off). The worker is SWARM_WORKER, else the branch
# (claimed_for names the claimant, which differs when the coordinator claims for a new worker).
# Logging never changes the output or the exit code.
ev() {
  {
    local f=${SWARM_EVENTS:-} w=${SWARM_WORKER:-} i=${n//[^0-9]/}
    [[ -n $f ]] || f=${HOME:-}/.cache/agy-swarm/$(printf '%s' "$(git remote get-url origin)" | sha1sum | cut -c1-12)/events.jsonl
    [[ -n $w ]] || w=$(git branch --show-current)
    mkdir -p "$(dirname "$f")"
    printf '{"t":%s,"kind":"%s","issue":%s,"worker":"%s"%s}\n' "$(date +%s)" "$1" "${i:-null}" \
      "${w//[^A-Za-z0-9._\/-]/}" "${2:+,$2}" >>"$f"
  } 2>/dev/null || true
}
gh label create "claimed:$name" --color BFD4F2 --force >/dev/null
gh issue edit "$n" --add-label "claimed:$name" >/dev/null
sleep 2
first=$(gh issue view "$n" --json labels | "$PY" -c '
import json, sys
names = sorted(l["name"][8:] for l in json.load(sys.stdin)["labels"] if l["name"].startswith("claimed:"))
print(names[0] if names else "")')
if [[ $first == "$name" ]]; then
  ev claim_won "\"claimed_for\":\"${name//[^A-Za-z0-9._\/-]/}\""
  echo "claimed #$n as $name"
else
  gh issue edit "$n" --remove-label "claimed:$name" >/dev/null
  ev claim_lost "\"claimed_for\":\"${name//[^A-Za-z0-9._\/-]/}\",\"holder\":\"${first//[^A-Za-z0-9._\/-]/}\""
  echo "#$n is held by $first; pick another issue" >&2
  exit 1
fi
