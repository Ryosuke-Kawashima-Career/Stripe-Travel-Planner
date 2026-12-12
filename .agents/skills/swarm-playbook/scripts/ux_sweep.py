# ux_sweep.py: a sweep for agy's run_workflow that uses the running project the way its users
# would (a UI, a CLI, an API or a library: whatever "How to test" describes) and files what
# it finds as GitHub issues. The swarm fixes them.
#
#   run_workflow(ScriptPath="<repo>/.agents/skills/swarm-playbook/scripts/ux_sweep.py",
#                Description="UX sweep", Args={})
#
# It reads <repo>/.agents/swarm/sweep.md: a "## How to test" section (how to reach the app,
# which tools to use), a "## Journeys" list ("- ..." lines, one journey group each) and an
# optional "## Real-service checks" list: requests that go through a non-deterministic
# service the tests replace with fakes (an LLM, a live API), each asked several times and in
# several wordings, reported as passes out of tries. It
# starts one test agent per journey group (at most `agents`, default 10; `after_seeds`,
# default 5, once the seed backlog is done, rotating through the groups), each filing
# user-visible problems as `ux-found` issues (`regression` when a recent merge broke
# something that worked).
#
# Limits, enforced here rather than left to the coordinator:
# - At most one sweep per `gap_minutes` (80), or per `empty_gap_minutes` (30) when no issue
#   is ready. A sweep that comes too soon ends at once with {"skipped": ...}. The last start
#   is kept in <repo>/.agents/swarm/.sweep_last (git-ignored).
# - At most `per_hour` (15) new ux-found issues per hour across all agents.
# - Each agent gets `minutes` (25) and first re-tests the issues of its group closed since
#   the last sweep, reopening those that still fail.
# Each start, skip and result is also appended to the swarm event log that swarm-dash reads
# (see event() below); SWARM_EVENTS=/dev/null turns it off.
# Primitives (agent, parallel, log, args, WORKSPACES) come from run_workflow.
import asyncio
import datetime
import hashlib
import json
import os
import pathlib
import re
import subprocess
import time

REPO = pathlib.Path(WORKSPACES[0] if WORKSPACES else ".").resolve()
CONFIG = REPO / ".agents/swarm/sweep.md"
STATE = REPO / ".agents/swarm/.sweep_last"
AGENTS = int(args.get("agents", 10))
AFTER_SEEDS = int(args.get("after_seeds", 5))
SECONDS = int(float(args.get("minutes", 25)) * 60)
GAP_S = float(args.get("gap_minutes", 80)) * 60
EMPTY_GAP_S = float(args.get("empty_gap_minutes", 30)) * 60
PER_HOUR = int(args.get("per_hour", 15))
FOUND = {"owner-request", "ux-found", "regression", "spec-gap"}
RESULT = {
    "type": "object",
    "properties": {
        "filed": {"type": "array", "items": {"type": "integer"}},
        "summary": {"type": "string"},
    },
    "required": ["filed", "summary"],
}
t0 = time.time()


def event(kind, **extra):
    """One line in the swarm event log (the key land.sh uses for its lock); never raises."""
    try:

        def git(*a):
            r = subprocess.run(
                ("git",) + a, capture_output=True, text=True, timeout=10, cwd=REPO
            )
            return r.stdout.strip()

        key = hashlib.sha1(git("remote", "get-url", "origin").encode()).hexdigest()
        path = os.environ.get("SWARM_EVENTS") or os.path.expanduser(
            f"~/.cache/agy-swarm/{key[:12]}/events.jsonl"
        )
        worker = os.environ.get("SWARM_WORKER") or git("branch", "--show-current")
        rec = {"t": round(time.time(), 3), "kind": kind, "issue": None, "worker": worker}
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a") as f:
            f.write(json.dumps({**rec, **extra}) + "\n")
    except Exception:
        pass


def read_config():
    text = CONFIG.read_text()
    how = re.search(r"^## How to test\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    jour = re.search(r"^## Journeys\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    real = re.search(r"^## Real-service checks\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    groups = [
        m.group(1).strip()
        for m in re.finditer(
            r"^\s*(?:-|\d+\.)\s+(.+)$", jour.group(1) if jour else "", re.M
        )
    ]
    real_text = re.sub(r"<!--.*?-->", "", real.group(1), flags=re.S).strip() if real else ""
    return (how.group(1).strip() if how else ""), groups, real_text


def gh_json(*a):
    r = subprocess.run(
        ("gh",) + a, capture_output=True, text=True, timeout=120, cwd=REPO
    )
    if r.returncode:
        raise RuntimeError(f"gh {' '.join(a[:3])}: {r.stderr.strip()[:200]}")
    return json.loads(r.stdout or "[]")


def created(i):
    try:
        return datetime.datetime.fromisoformat(
            i["createdAt"].replace("Z", "+00:00")
        ).timestamp()
    except (KeyError, ValueError, AttributeError):
        return 0


def queue():
    """(ready issues, open seed issues)."""
    issues = gh_json(
        "issue",
        "list",
        "--state",
        "open",
        "--limit",
        "500",
        "--json",
        "number,labels,body",
    )
    open_ = {i["number"] for i in issues}
    ready = seeds = 0
    for i in issues:
        names = {x["name"] for x in i["labels"]}
        seeds += not (names & FOUND)
        if "spec-gap" in names or any(n.startswith("claimed:") for n in names):
            continue
        line = next(
            (
                x
                for x in (i.get("body") or "").splitlines()
                if x.startswith("Blocked by:")
            ),
            "",
        )
        if {int(x) for x in re.findall(r"#(\d+)", line)} & open_:
            continue
        ready += 1
    return ready, seeds


def filed_last_hour():
    issues = gh_json(
        "issue",
        "list",
        "--state",
        "all",
        "--label",
        "ux-found",
        "--limit",
        "300",
        "--json",
        "number,createdAt",
    )
    return sum(created(i) > time.time() - 3600 for i in issues)


def prompt(how, group, cap, tag, since, real):
    fresh = (
        f"Test the latest main, not whatever this directory has checked out: make a working copy of your own "
        f"(`git fetch origin && git worktree add --detach /tmp/{tag} origin/main`, then work in /tmp/{tag}) "
        f"and run the project from there, unless \"How to test\" names a deployment of main to use instead. "
        f"Say in each issue and comment which commit you tested (`git rev-parse --short HEAD`). "
        f"When you finish, remove the working copy (`git worktree remove --force /tmp/{tag}`). "
    )
    retest = (
        f"First, re-test the issues closed since {since} UTC that belong to this group "
        f'(`gh issue list --state closed --search "closed:>={since}"`, then `gh issue view N --comments`): '
        "repeat each one's steps on the project built from the latest main and reopen any that still fail "
        '(`gh issue reopen N --comment "..."`), saying what you did and saw. '
    )
    live = (
        "Real-service checks: these requests go through a non-deterministic service (a model or a live API) "
        "that the project's tests replace with fakes, so passing tests prove nothing about them. Run the ones "
        "that belong to this journey group against the real service, each at least 3 times and in the wordings "
        "listed (vary language, phrasing and context), and count passes. File or reopen when any try fails, "
        "and write the count (for example \"2 of 5 passed\") with each failing input and what came back. "
        "Keep these checks short: they use a shared quota.\n" + real + "\n\n"
    ) if real else ""
    return f"""UX check: {group}

You are one tester in a UX sweep of this repository. Use the project the way its users would, through whatever it offers them (a UI, a command line, an HTTP API, a library), with ordinary inputs; do not inject or fake data or errors. Compare what you see with spec/ (and its screenshots or examples, if any).

How to test this app:
{how}

{fresh}

{retest}
{live}File each user-visible problem against the spec as one GitHub issue labeled `ux-found` and `P2` (`P1` only when a core task of the spec fails; at most 2 P1 from you). Something that worked before and a recent merge broke is labeled `regression` and `P1` instead, naming the commit if you can tell. Write behavior only: what you did, what you expected (cite the spec), what you saw, and the evidence (a screenshot path, the command and its output, or the request and the response); no guesses about the cause, no code. End every issue body with the line `Found by: {tag}`. Search first (`gh issue list --state all --search "<words>"`) and never file a duplicate. File at most {cap} issues. Do not change code. You have about {SECONDS // 60} minutes: file each problem as soon as you have confirmed it, stop any background process you started, and call `finish` before the time is up with {{"filed": [<issue numbers>], "summary": "<one line>"}}."""


async def one(job):
    how, group, cap, tag, since, real = job
    try:
        return await asyncio.wait_for(
            agent(
                prompt(how, group, cap, tag, since, real), RESULT, role=f"UX: {group[:40]}"
            ),
            SECONDS + 60,
        )
    except Exception as e:  # one failed agent must not cancel the others
        try:
            mine = gh_json(
                "issue", "list", "--state", "all", "--search", tag, "--json", "number"
            )
        except Exception:
            mine = []
        return {
            "filed": [i["number"] for i in mine],
            "summary": f"ended early: {str(e)[:120]}",
        }


how, groups, real = read_config()
if not groups:
    event("sweep_skipped", reason="no journeys in sweep.md")
    raise SystemExit(f"no journeys: add a '## Journeys' list to {CONFIG}")
try:
    last = json.loads(STATE.read_text())
except (OSError, ValueError):
    last = {}
ago = time.time() - float(last.get("start", 0))
ready, seeds = await asyncio.to_thread(queue)
left = PER_HOUR - await asyncio.to_thread(filed_last_hour)
skip = ""
if ready == 0 and ago < EMPTY_GAP_S:
    skip = f"the last sweep began {ago / 60:.0f} min ago (nothing is ready; next after {EMPTY_GAP_S / 60:.0f} min)"
elif ready and ago < GAP_S:
    skip = f"the last sweep began {ago / 60:.0f} min ago and {ready} issues are ready (next after {GAP_S / 60:.0f} min)"
elif left <= 0:
    skip = f"{PER_HOUR} ux-found issues were already filed in the last hour"
if skip:
    log(f"sweep skipped: {skip}")
    event("sweep_skipped", reason=skip)
    print(json.dumps({"filed": [], "skipped": skip}))
else:
    n = max(1, min(AGENTS if seeds else AFTER_SEEDS, len(groups), left))
    k = int(last.get("next", 0)) % len(groups)
    jobs = [groups[(k + j) % len(groups)] for j in range(n)]
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"start": time.time(), "next": (k + n) % len(groups)}))
    since = time.strftime(
        "%Y-%m-%dT%H:%M:%SZ",
        time.gmtime(float(last.get("start") or time.time() - 3 * 3600)),
    )
    cap = max(1, left // n)
    stamp = time.strftime("%H%M", time.gmtime())
    log(
        f"sweep: {n} agents, at most {cap} new issues each ({ready} ready, {seeds} seed issues open)"
    )
    event("sweep_start", agents=n, ready=ready, seeds_open=seeds)
    results = await parallel(
        [(how, g, cap, f"sweep-{stamp}-{x + 1}", since, real) for x, g in enumerate(jobs)],
        one,
    )
    for g, r in zip(jobs, results):
        log(f"{g[:50]}: filed {r.get('filed')}: {str(r.get('summary'))[:100]}")
    event(
        "sweep_filed",
        issues=sorted({i for r in results for i in r.get("filed", [])}),
        minutes=round((time.time() - t0) / 60),
    )
    print(
        json.dumps(
            {
                "filed": sorted({i for r in results for i in r.get("filed", [])}),
                "agents": n,
                "minutes": round((time.time() - t0) / 60),
            }
        )
    )
