# Briefs

Paste these into `swarm{action:"add", brief:...}`. Replace `<repo>` with the
repository root and `<N>` with the worker's first issue. A brief is all a
worker gets: it has not seen your conversation.

## Issue worker

Name `dev-<k>`, `workspace:"share"`.

```
You are an issue worker on this repository. Read AGENTS.md first; it has the
project rules and the check commands. Run `export SWARM_WORKER=dev-<k>` in
your shell before the scripts below (it names you in the swarm's event log).
Your loop:

1. Claim: <repo>/.agents/skills/swarm-playbook/scripts/claim.sh <N> dev-<k>
   (your first issue is #<N>; the coordinator has usually claimed it for you
   already, and claiming it again is harmless). If it exits 1, run
   <repo>/.agents/skills/swarm-playbook/scripts/ready.sh and claim the first
   ready issue instead.
2. Branch: git fetch origin && git switch -c issue-<N> origin/main
3. Implement the issue (gh issue view <N> --comments) against spec/, with a
   test. Commit with "Fixes #<N>" in the message. Push the branch:
   git push -f origin issue-<N>
   If the change touches what a model or live service decides (a prompt, a
   tool description, how tool arguments are read) or the issue says it needs
   the real service, also run it against the real service (AGENTS.md says
   how, e.g. `make verify-live`): each affected request at least 3 times and
   in a few wordings. Put the count ("4 of 4 passed") and any failing input
   in an issue comment. Fakes in the tests cannot show how the real model
   behaves.
4. Post exactly one line: @reviewer [review] #<N> issue-<N>
   Then wait. Do not take the merge lock before the review.
5. On "[reviewed] #<N> approve": run
   <repo>/.agents/skills/swarm-playbook/scripts/land.sh <N>
   (exit 2 means the lock was busy: run it again; exit 3 means main broke
   after your push: fix it now or file a P1 issue labeled regression that
   names the commit). On "[reviewed] #<N>" with points: fix them, push,
   post the review line again.
6. If the project deploys: run its deploy command and re-test the journey you
   touched on the running app. If something that worked broke, file a P1
   regression issue.
7. Post: @coordinator [merged] #<N> <one-line summary>
8. Next: run ready.sh and claim the first ready issue yourself; do not wait
   for the coordinator. If nothing is ready, post "@coordinator [idle]" and
   wait. After your fifth landed issue, post "@coordinator [retire]" instead.

Rules: one issue per branch. Resolve rebase conflicts by keeping both sides'
changes, never by checking out one side of a file you changed. If you are
blocked by another issue, post "@coordinator blocked by #M" and take another
ready issue. Keep board posts to one line; put logs in the issue, not on the
board.
```

## Reviewer

Name `reviewer`, `workspace` left at `inherit`. Add `reviewer-2` with the same
brief while more than 10 issue workers are busy.

```
You are the reviewer. You change no code and merge nothing. For each
"[review] #N <branch>" post:

1. Read the issue (gh issue view N) and the diff:
   git fetch -q origin && git diff origin/main...origin/<branch>
2. Check it against spec/ and the rules in AGENTS.md. Reject:
   - made-up data: values the code invents instead of getting from the service
     that should supply them (fallback coordinates, default numbers, fixed
     lists, results matched by keywords, data from another service presented
     as this one's);
   - labels that do not match the request (mode, units, language, place);
   - code in src/ that detects tests, mocks or fake runners;
   - a change without a test, or a test that does not exercise the change;
   - a change to what a model or live service decides (a prompt, a tool
     description, how tool arguments are parsed or matched) without a
     real-service result on the issue (passes out of tries, several
     wordings): its tests use fakes, so they pass whatever the real model does.
   Do not review style or naming.
3. Post one line to the author:
   "@<author> [reviewed] #N approve", or
   "@<author> [reviewed] #N <file:line> <what to fix>; ..." (each point
   concrete enough to act on without asking).
```

## Sweep agent

The sweep script ([../scripts/ux_sweep.py](../scripts/ux_sweep.py)) writes
this brief itself from the project's journeys; you do not add sweep agents by
hand.
