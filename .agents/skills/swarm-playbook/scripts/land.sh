#!/usr/bin/env bash
# land.sh N [--fast]: land the approved branch issue-N on main, one landing at a time.
#
# 1. Outside the lock: rebase on origin/main and run the full check (VERIFY, default
#    `make verify`). Slow checks never hold the lock. --fast skips this step: use it only
#    to retry right after resolving a conflict that land.sh reported (exit 4), since the
#    full check runs again after the push anyway.
# 2. Inside the lock: fetch, rebase again, run only the quick check (VERIFY_FAST, default
#    `make verify-fast`) and push to main. LOCK_IN/LOCK_OUT lines time how long it was held.
#    The lock is one file per remote on this machine (MERGE_LOCK overrides it), so every
#    working copy of the repository, shared or cloned, waits for the same lock. If that
#    rebase conflicts (main moved while step 1 ran), the rebase is aborted, the lock is
#    released at once, and land.sh exits 4: resolve outside the lock and retry with --fast.
# 3. After the push: run the full check again on what was pushed. If it fails, fix it at
#    once or file a P1 `regression` issue naming the commit.
#
# Run it from the worker's working copy with issue-N checked out. Post [merged] only after
# it exits 0. Exit codes:
# 0 landed and re-verified, 1 a check failed (nothing pushed),
# 2 the lock was not free within LOCK_WAIT seconds (run again), 3 landed but the re-check
# failed, 4 main moved and the branch conflicts with it (nothing pushed): run
#   git fetch origin && git rebase origin/main   # resolve, keeping both sides' changes
#   land.sh N --fast
set -uo pipefail
n=$1
fast=${2:-}
VERIFY=${VERIFY:-make verify}
VERIFY_FAST=${VERIFY_FAST:-make verify-fast}
LOCK_WAIT=${LOCK_WAIT:-1800}
remote=$(git remote get-url origin)
lock=${MERGE_LOCK:-${TMPDIR:-/tmp}/swarm-merge-$(printf '%s' "$remote" | sha1sum | cut -c1-12).lock}

# ev KIND [JSON-FIELDS]: append one line to the swarm event log that swarm-dash reads, next
# to the merge lock's key: $HOME/.cache/agy-swarm/<sha1 of the remote, 12>/events.jsonl, or
# SWARM_EVENTS (/dev/null turns it off). The worker is SWARM_WORKER, else the branch.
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

ev land_start "\"fast\":$([ "$fast" = "--fast" ] && echo true || echo false)"

conflict() {
  git rebase --abort 2>/dev/null
  ev conflict "\"stage\":\"$2\""
  echo "issue-$n conflicts with main ($1). Nothing was pushed. Resolve it outside the lock:"
  echo "  git fetch origin && git rebase origin/main   # keep both sides' changes, then git add + git rebase --continue"
  echo "  then run: land.sh $n --fast"
  exit 4
}

git fetch -q origin
git rebase -q origin/main || conflict "before the full check" before_check
if [ "$fast" != "--fast" ]; then
  $VERIFY || { ev check_failed '"stage":"full"'; echo "full check failed on issue-$n: fix it on the branch and run again"; exit 1; }
fi

exec 9>"$lock"
asked=$(date +%s)
if ! flock -w "$LOCK_WAIT" 9; then
  ev lock_wait_timeout "\"wait_s\":$(($(date +%s) - asked))"
  echo "merge lock not free within ${LOCK_WAIT}s: run land.sh again"; exit 2
fi
lock_in=$(date +%s) wait_s=$((lock_in - asked))
echo "LOCK_IN $lock_in"
ev lock_in "\"wait_s\":$wait_s"
git fetch -q origin
if ! git rebase -q origin/main; then
  lock_out=$(date +%s)
  echo "LOCK_OUT $lock_out"
  flock -u 9
  ev lock_out "\"held_s\":$((lock_out - lock_in))"
  conflict "main moved while the full check ran" in_lock
fi
$VERIFY_FAST && git push -q origin HEAD:main
r=$?
lock_out=$(date +%s)
echo "LOCK_OUT $lock_out"
flock -u 9
ev lock_out "\"held_s\":$((lock_out - lock_in))"
if [ $r -ne 0 ]; then
  ev check_failed '"stage":"in_lock"'
  echo "landing issue-$n failed inside the lock (nothing pushed): fix it and run again"; exit 1
fi

git push -q origin --delete "issue-$n" 2>/dev/null || true
sha=$(git rev-parse --short HEAD)
ev landed "\"sha\":\"${sha//[^0-9a-f]/}\",\"wait_s\":$wait_s"
if ! $VERIFY; then
  ev recheck_failed "\"sha\":\"${sha//[^0-9a-f]/}\""
  echo "landed $sha but the full check now fails on main: fix it at once or file a P1 regression naming $sha"
  exit 3
fi
echo "landed issue-$n as $sha"
