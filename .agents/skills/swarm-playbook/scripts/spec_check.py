# spec_check.py: a workflow for agy's run_workflow that formalizes the project's spec in Lean 4
# and checks that it is well defined, before workers build from it and whenever it changes.
#
#   run_workflow(ScriptPath="<repo>/.agents/skills/swarm-playbook/scripts/spec_check.py",
#                Description="Spec check", Args={})
#
# It reads <repo>/.agents/swarm/spec_check.md: a "## Sources" list (the files that are the spec,
# with the sections in scope) and an optional "## Out of scope" list. An agent writes a Lean
# model of the sources in a working copy of its own: the rules as definitions, and as theorems
# the properties a well-defined spec has (each state has exactly one meaning, two rules never
# require opposite things, numbers in different places agree). A theorem the spec does not
# support is a gap, written to spec/lean/GAPS.md, never weakened into something provable.
#
# The agent does not decide whether its model passes: lean_gate.sh does (lake build, no sorry,
# admit, axiom, native_decide or metaprogramming, only Lean's standard axioms in every
# declaration, a second kernel check, and no file outside spec/lean changed). A failing gate goes back to the agent with the gate's output, up to `rounds` times.
#
# A passing model is committed on a branch `spec-check-<time>`, and the result names it; the
# working copy is removed. Publishing (a pull request for the owner to review the theorem statements, and one
# `spec-gap` issue per gap) is spec_publish.py's job, run by the coordinator, so this script needs
# no GitHub write access. A spec that changed since the last check is checked again from the
# existing model in spec/lean: the agent updates it rather than starting over, and the theorems
# that already passed show whether the change broke something that held before.
#
# Args: rounds (3), minutes (40, per round), base ("origin/main"), dir ("spec/lean").
# Primitives (agent, log, args, WORKSPACES) come from run_workflow.
import asyncio
import json
import pathlib
import re
import subprocess
import time

REPO = pathlib.Path(WORKSPACES[0] if WORKSPACES else ".").resolve()
CONFIG = REPO / ".agents/swarm/spec_check.md"
GATE = REPO / ".agents/skills/swarm-playbook/scripts/lean_gate.sh"
ROUNDS = int(args.get("rounds", 3))
SECONDS = int(float(args.get("minutes", 40)) * 60)
BASE = args.get("base", "origin/main")
DIR = args.get("dir", "spec/lean")
STAMP = time.strftime("%Y%m%d-%H%M", time.gmtime())
WORK = pathlib.Path(f"/tmp/spec-check-{STAMP}")
BRANCH = f"spec-check-{STAMP}"
RESULT = {
    "type": "object",
    "properties": {
        "gaps": {"type": "array", "items": {"type": "string"}},
        "theorems": {"type": "integer"},
        "summary": {"type": "string"},
    },
    "required": ["gaps", "theorems", "summary"],
}


def run(*cmd, cwd=None, timeout=600):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd or REPO)
    return r.returncode, (r.stdout + r.stderr).strip()


def section(text, name):
    m = re.search(rf"^## {name}\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    body = re.sub(r"<!--.*?-->", "", m.group(1), flags=re.S).strip() if m else ""
    return body


def read_config():
    text = CONFIG.read_text()
    return section(text, "Sources"), section(text, "Out of scope")


def prompt(sources, scope_out, existing, feedback):
    start = (
        f"{DIR} already holds a model of an earlier version of the spec. Read it and {DIR}/GAPS.md "
        f"first, then update the model for what changed (`git log -p` on the sources since the commit that "
        f"last changed {DIR} shows it). Keep every theorem that still holds; a theorem that no longer "
        "holds because the spec changed is a new gap, not a theorem to delete. Close gaps the change resolved."
        if existing
        else f"There is no model yet. Create a Lake project in {DIR} (Lean 4, no Mathlib: lean-toolchain "
        "with the toolchain `lean --version` reports, lakefile.toml with one lean_lib)."
    )
    retry = f"\n\nThe gate rejected the last attempt. Its output:\n```\n{feedback}\n```\nFix what it reports. Do not work around it." if feedback else ""
    return f"""Spec check: formalize this project's spec in Lean 4 and find where it is not well defined.

Work only in {WORK} (a working copy on branch {BRANCH}). Read the sources in full:
{sources}

Out of scope (say so in GAPS.md, do not model): {scope_out or "anything that is not a rule or a state: visual design, wording, the quality of a model's answers."}

{start}

What to write, all under {DIR}/:
- The rules as Lean definitions. Put the quoted requirement in a comment above each one, with its id or section. Where the text decides a value, write a function. Where it does not, make the undecided choice an explicit parameter and mark it `-- GAP: <id>`.
- Theorems for what a well-defined spec must satisfy: every state has exactly one meaning (for example one status, one owner, one next action), two rules never require opposite things, names and numbers repeated in different places agree, orderings are total, limits are consistent with each other. Prove them; use `decide` on small finite models where it fits.
- GAPS.md: one entry per gap or contradiction, each with: a heading `### <short title>`, the requirement id or section, the exact quoted sentence(s), what the spec does not decide or where two rules disagree (with a concrete case), the Lean definition or theorem that shows it, and a one-line suggested wording. A theorem you cannot prove because the spec does not support it goes here, and in Lean only in a corrected form with the missing assumption as an explicit hypothesis. End GAPS.md with what you left out of scope and why.

Rules: change no file outside {DIR} (the gate checks). No sorry, admit, axiom, native_decide, implemented_by or extern. No metaprogramming: import only Init, Std and your own modules (no `import Lean`, `run_cmd`, `elab`, `#eval` or `set_option debug.*`). lakefile.toml holds only the package name, defaultTargets and [[lean_lib]] name/roots/globs: no options, dependencies or lakefile.lean. Commit your work on {BRANCH} when `bash {GATE} {DIR} {BASE}` passes; the gate, not you, decides whether the model is acceptable. Do not push.{retry}

Call `finish` with {{"gaps": [<GAPS.md headings>], "theorems": <count>, "summary": "<one line>"}} before about {SECONDS // 60} minutes are up."""


sources, scope_out = read_config()
if not sources:
    raise SystemExit(f"no sources: add a '## Sources' list to {CONFIG}")
run("git", "fetch", "-q", "origin")
code, out = run("git", "worktree", "add", "-q", "-b", BRANCH, str(WORK), BASE)
if code:
    raise SystemExit(f"git worktree add failed: {out}")
existing = (WORK / DIR).is_dir()
(WORK / DIR).mkdir(parents=True, exist_ok=True)
ignore = WORK / DIR / ".gitignore"
if ".lake/" not in (ignore.read_text() if ignore.exists() else ""):
    ignore.write_text((ignore.read_text() if ignore.exists() else "") + ".lake/\n")
log(f"spec check in {WORK} on {BRANCH} ({'update' if existing else 'new model'})")
feedback, result, passed = "", {}, False
for n in range(1, ROUNDS + 1):
    try:
        result = await asyncio.wait_for(
            agent(prompt(sources, scope_out, existing, feedback), RESULT, role=f"Spec check {n}"),
            SECONDS + 60,
        )
    except Exception as e:
        result = {"gaps": [], "theorems": 0, "summary": f"ended early: {str(e)[:120]}"}
    run("git", "add", "-A", DIR, cwd=WORK)
    code, gate = run("bash", str(GATE), DIR, BASE, cwd=WORK, timeout=1800)
    log(f"round {n}: gate {'passed' if code == 0 else 'failed'}")
    if code == 0:
        passed = True
        run("git", "-c", "commit.gpgsign=false", "commit", "-q", "-m",
            f"Spec check: Lean model of the spec ({len(result.get('gaps', []))} gaps)", cwd=WORK)
        break
    feedback = gate[-3000:]
code, head = run("git", "log", "--oneline", "-1", BRANCH)
run("git", "worktree", "remove", "--force", str(WORK))  # the branch keeps the model
print(json.dumps({
    "passed": passed,
    "branch": BRANCH,
    "dir": DIR,
    "commit": head if passed else None,
    "gaps": result.get("gaps", []),
    "theorems": result.get("theorems", 0),
    "summary": result.get("summary", ""),
    "gate": None if passed else feedback[-1500:],
}))
