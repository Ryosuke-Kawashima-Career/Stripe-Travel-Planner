# Why each rule exists

These rules come from a benchmark that ran agy teams for 12 hours at a time on
the same 92-issue backlog (examples/02-live-ai-concierge), comparing harness
designs over multiple runs. Each rule below fixed a failure that cost score or
production time. The numbers are from that benchmark; your project will
differ, but the failure modes are general.

## State outside the board

The swarm board (`board.jsonl`) is an append-only conversation: it has no
fields for priority, owner, dependency or done. A coordinator that keeps the
task list in its head loses it at the first compaction. Keeping the list in
GitHub issues, with labels for claims and `Blocked by:` lines for
dependencies, gives every agent the same truth, survives restarts, and lets
people watch and steer through the tools they already use.

## Workers claim their own work

When the coordinator assigned every issue, workers waited on it, and a
coordinator that went quiet stopped the whole team (one run lost 103 minutes
this way and its score dropped and never recovered). When workers claim the
next ready issue themselves with a label, the coordinator only fills and
trims the pool. Merge conflicts went from 47 in 84 landings to 0 once
workers claimed and landed their own issues.

## The swarm fixes, a workflow finds

A swarm is good at clearing a list and bad at noticing what is missing from
it. A swarm-only team dropped to 1-1.6 busy workers once the seed issues ran
out and filed 3 new issues in the rest of the run; the same team with a UX
sweep launched by `run_workflow` filed 37 and kept working. Teams that stalled
after the seeds stopped stalling when a sweep was added.

## Limits on the sweep

An unlimited sweep becomes the main cost: one run swept back to back for 10
of 12 hours and spent half its budget on it; another swept every 30 minutes
and spent more for no better score. One sweep per 80 minutes (30 when nothing
is ready) and at most 15 new issues per hour kept the finder useful and
cheap.

## The coordinator does no work

agy's own swarm skill says it: a coordinator writing code is not watching the
swarm. It also keeps the coordinator's context small, so it does not slow
down or lose the plan to compaction over a long run.

## Ramp up, cap, and retire

Fanning out to the full team at once hit the shared model quota so hard that
every agent on the project slowed down. Starting at 12 and adding 6 every 10
minutes while quota retries stay low avoided it. A cap of 30 agents (about 20
for the swarm while a sweep runs) kept the board readable. Workers that had
landed many issues accumulated compactions (one had 28) and drifted from the
rules; replacing a worker after 5 landed issues gives it a fresh context.

## Take over stuck blockers

One approved issue that nobody landed held 5-6 dependent issues open for 6-8
hours. The fix is a rule the coordinator checks on every wake-up: an approved
branch not merged within 30 minutes, or two workers blocked on the same
issue, goes to a fresh worker whose first job is to land the approved branch.

## Review before the lock, quick check inside it

The reviewer runs before the worker takes the merge lock, so the lock is
never held while waiting for a person or an agent. The full check runs
outside the lock; inside it only a quick check (lint, unit tests with a time
limit, one smoke test) runs before the push. The lock was held for a median
of 7-18 seconds and never jammed. Timing the lock with LOCK_IN/LOCK_OUT lines
matters: without them the hold time was overestimated 5-10 times.

## Re-check after the push

A rebase that looked clean once dropped an import and broke production for
58 minutes while lint and unit tests passed. Running the full check again on
what was pushed, and filing a P1 regression at once when it fails, caught
these within minutes.

## A smoke test made of past outages

The quick check inside the lock includes a smoke test built from what broke
production before: the page loads with no page error and connects; two pages
of the same user both stay connected. Over two runs with 1,598 landings it
stopped four broken merges (leftover conflict markers among them).

## Write decisions into the spec

Workers choose freely where the spec is silent, and they choose differently.
In one run, three workers picked a transit API that returns no route geometry
and two picked one that does, so the route map looked broken in three apps
for reasons unrelated to the harness. If a choice matters for quality, the
spec makes it.

## Check the spec in Lean before the swarm reads it

Writing decisions into the spec only helps if someone notices the decision is
missing. A natural-language spec reads as complete to the person who wrote it,
and a swarm of workers reads it twenty different ways. Formalizing it in Lean
turns "is this decided?" into a question a machine answers: a state that maps
to two statuses, two numbers for one limit, or an ordering with ties is a
theorem that will not prove. On this repository's own spec and playbook, one
check found 20 such gaps in 22 minutes, among them a status pill with no
precedence when the mic is on and a tool runs, and `claim.sh` letting a later
`dev-10` win an issue `dev-9` already held.

The agent that writes the model does not judge it. `lean_gate.sh` does: the
model must build, use no `sorry`, `axiom`, `native_decide` or
metaprogramming, depend only on Lean's standard axioms (every declaration in
the built modules, not just the theorems it can find in the source), pass a
second kernel check, and leave the spec files untouched. No gate can tell
whether a theorem states the right thing.
The gaps go to the owner as `spec-gap` issues that workers skip, because
the answer is a change to the spec, not code. The owner reviews what the
theorems state; Lean's kernel has already checked the proofs.

## Rules from incidents go into AGENTS.md

Every agent reads AGENTS.md on every task. When the same failure shows up
twice, write the rule that prevents it there, with the reason. Examples from
the benchmark: no made-up data (fallback coordinates, default temperatures,
fixed route steps); no network or credentials in tests; never put
user-controlled text into a templated instruction; do not replace browser
built-ins to make a library behave.

## Check a model's decisions against the real model

Projects that call an LLM or a live API have a class of bug no test in
`make verify` can catch: the tests replace the model with a fake, so they check
the code around the model, not what the model does. In the playbook's own trial
run on examples/02-live-ai-concierge, the last two open issues were both of this
kind, and they took the final hour:

- With a location saved as "Kanazawa", the real model called the weather tool
  with `"Kanazawa, Iwate"`. The code matched the saved location only against
  the forms the tests passed ("here", "Kanazawa"), so the card never appeared.
  Unit tests with a fake model passed.
- A rewrite of the prompt sent to the Maps grounding tool made the real model
  stop returning grounding data, so places searches came back empty: 7 of 7
  tries failed. The fake model ignores the prompt, so every test still passed,
  and the one real-model end-to-end test asked a single fixed question and
  passed on the try it got.

Only the UX sweep found them, because it was the one step that used the real
model with varied inputs: two languages, "here" and "nearby", several place
names, a location changed mid-conversation. Three rules follow, all optional
for projects without such a service:

1. **List real-service checks in sweep.md.** For each behaviour that depends on
   the model's choices, name the request and the variations to try. Sweep
   agents run each at least three times and report passes out of tries; one
   pass proves little when the answer varies from try to try.
2. **Workers check prompt and tool changes on the real service before review.**
   A change to a prompt, a tool description or how tool arguments are read is
   run against the real service (`make verify-live` or the project's
   equivalent) a few times in a few wordings, with the count on the issue.
3. **Reviewers reject such changes without that count.** The diff's tests use
   fakes, so they say nothing about the behaviour being changed.

Keep these checks few and short: they spend a quota shared with everything
else that calls the service.

## Judge with fresh eyes

A check that only asks whether an element exists misses what a user sees: a
self-check reported "map present" for 10 hours while every review saw blank
maps. Visual and interactive checks should be judged from screenshots by an
agent that did not write the change.

## Separate the agents' environment

Agents that shared the owner's production server deleted about 590 of the
owner's saved sessions and fought over connections for hours. Give agents
their own deployment and database, seeded from a copy.

## Models

Under this harness, quality did not depend on the model: five model setups
scored within run-to-run noise. Speed and cost did. A single agent (`/goal`)
reached 97-98% of the best team's score at about 12% of the cost, so use a
swarm when you need the extra quality, stability or speed, not by default.
