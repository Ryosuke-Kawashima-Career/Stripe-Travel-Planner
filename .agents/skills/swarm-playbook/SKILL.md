---
name: swarm-playbook
description: >-
  Run agy /swarm as a long-running development team over a GitHub issue
  backlog: a rolling pool of workers that claim their own issues with labels,
  land their own branches through a reviewer and a merge lock, and a separate
  UX sweep (run_workflow) that finds new work. Use when the user starts a
  /swarm to build or maintain a project from GitHub issues for more than a few
  minutes, or asks how to scale /swarm. The coordinator reads this skill; it
  briefs workers to read the worker, reviewer and sweep skills.
---

# Swarm playbook: the coordinator

You coordinate a team that works through this repository's open GitHub issues
until none are left, then keeps finding and fixing problems. The shape:

- **State lives in GitHub, not on the board.** Issues are the task list,
  `claimed:<name>` labels are the locks, `Blocked by: #N` lines are the
  dependencies, `Fixes #N` closes an issue. The board carries short signals.
- **Code decides the mechanics; models decide only what needs judgment.**
  Claiming, the merge order, the checks and deploys are scripts
  ([claim.sh](./scripts/claim.sh), [land.sh](./scripts/land.sh),
  [ready.sh](./scripts/ready.sh)). Workers implement, the reviewer judges.
- **The swarm fixes; a workflow finds.** Workers clear the backlog. A UX sweep
  launched with `run_workflow` tests the running app and files new issues.
- **Check the spec before building on it.** A spec check (`run_workflow`)
  writes the spec as a Lean model and files what the spec does not decide as
  `spec-gap` issues for the owner. Workers never take those: a gap is a
  question about what the spec means, not a task to guess at.
- **You do not do the work.** Brief, add and kill workers, end the turn. The
  board and the end of a sweep wake you.

## Start

1. Read `AGENTS.md` (the project's rules and its `make verify` /
   `make verify-fast` commands) and run [ready.sh](./scripts/ready.sh) to see
   how many issues are ready now.
2. Title the swarm after the project.
3. Add the reviewer (`reviewer`, `workspace` left at `inherit`) with the brief
   in [references/briefs.md](./references/briefs.md#reviewer).
4. Add one issue worker per ready issue, at most **12** at the start, named
   `dev-1`, `dev-2`, … (killed names cannot be reused: keep counting up), each
   with `workspace:"share"` and the worker brief from
   [references/briefs.md](./references/briefs.md#issue-worker). Claim its
   first issue for it before you add it (`claim.sh N dev-<k>`) and put the
   number in the brief; otherwise a busy worker's `ready.sh` can take the
   issue first and the new worker starts with nothing to do.
5. If the project has `.agents/swarm/spec_check.md`, launch a spec check:
   `run_workflow(ScriptPath="<repo>/.agents/skills/swarm-playbook/scripts/spec_check.py", Description="Spec check", Args={})`.
   Workers can start on issues the check is unlikely to touch; the check takes
   tens of minutes and does not hold them back.
6. If the project has a running app and a `journeys` list, launch the first
   sweep: `run_workflow(ScriptPath="<repo>/.agents/skills/swarm-playbook/scripts/ux_sweep.py", Description="UX sweep", Args={})`.
7. End the turn.

## Every time you wake up

Work through this list, then end the turn:

1. **Fill the pool.** Run `ready.sh`. While ready issues outnumber idle
   workers, add workers (ramp-up below), claiming each one's first issue for
   it before the `add`. A worker that posts `[idle]` found
   nothing ready: kill it. A worker that posts `[retire]` has landed 5 issues:
   kill it and add a fresh one if work is waiting (long-running workers
   accumulate compactions and drift).
2. **Unstick blockers.** When two workers report `blocked by #N` for the same
   N, or `#N` got `[reviewed] #N approve` more than 30 minutes ago with no
   `[merged] #N`, take it over: kill its worker if stuck, remove its
   `claimed:` label, and add a fresh worker whose first job is to land the
   approved branch `origin/issue-N` (not to re-implement it). One stuck issue
   can hold every issue that depends on it for hours.
3. **Second reviewer.** Keep one reviewer; add `reviewer-2` while more than
   10 issue workers are busy.
4. **Spec check.** When a spec check ends with `"passed": true`, run
   `python3 <repo>/.agents/skills/swarm-playbook/scripts/spec_publish.py '<its output>'`:
   it opens a pull request with the Lean model and files one `spec-gap` issue
   per gap. Tell the user on the board, naming the PR and the issues; do not
   merge the PR yourself (the owner reviews what the theorems claim). When it
   ends with `"passed": false`, post its `gate` output to the user. Launch a
   new spec check when the spec changes on main (a commit touching the files in
   `spec_check.md`) or when an `owner-request` issue changes what the spec
   asks for.
5. **Sweep.** When a sweep ends, add workers for the issues it filed. Start
   the next sweep when its time has come (the script skips one that comes too
   soon; a `skipped` result is normal).
6. **Clean up.** When you kill a worker, remove its `claimed:` label from any
   issue it did not land (`gh issue edit N --remove-label claimed:<name>`).

## Order of work

`spec-gap` issues are never worked on: they wait for the owner. Owner
requests (`owner-request`) first, then `regression`, then the backlog by
priority label (`P0`, `P1`, `P2`) respecting `Blocked by:`. `ux-found` issues
rank with the backlog of the same priority (P1 with P1); P2 `ux-found` comes
after the P2 backlog. A missing spec feature comes before polishing one that
exists.

## Limits

- **Ramp-up.** Start with at most 12 issue workers. Add at most 6 more every
  10 minutes, and only while the model has quota to spare
  (`swarm{action:"models"}` shows `quota_remaining`; stop growing when
  workers start hitting quota errors). Fanning out all at once slows every
  agent that shares the quota.
- **Ceiling.** At most 30 agents alive in all, sweep agents included; keep the
  swarm to about 20 while a sweep runs.
- **Sweeps.** At most one per 80 minutes (30 when no issue is ready). The
  script enforces the gap.
- **Models.** Leave `model` off: every worker runs on your model.

## What not to do

- Do not implement, test or merge yourself. Reading the board and
  `ready.sh` output is the job; anything longer goes to a worker.
- Do not paste one worker's report into another's message: refer to board
  posts by sequence number (`check #42`).
- Do not use `@all` for status. Every mention wakes the agent it names.
- Do not wait for design approvals when the change follows the spec; the spec
  is the approval. Ask the user only about things the spec does not decide.
- Do not stop when the backlog is empty: keep sweeping and fixing what the
  sweeps find, unless the user says the job is done.

More detail: [references/principles.md](./references/principles.md) (why
each rule exists) and [references/briefs.md](./references/briefs.md) (the
briefs to paste).
