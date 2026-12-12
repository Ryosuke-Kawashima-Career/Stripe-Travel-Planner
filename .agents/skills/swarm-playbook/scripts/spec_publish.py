#!/usr/bin/env python3
"""spec_publish.py RESULT_JSON: publish what spec_check.py found.

Run by the coordinator (or the owner) after a spec check passes, with the JSON line the
workflow printed (or a file holding it):

    python3 .agents/skills/swarm-playbook/scripts/spec_publish.py '<spec_check output>'

1. Pushes the check's branch and opens a pull request with the Lean model. The owner reviews
   the theorem statements (what the model claims the spec says), not the proofs: Lean's kernel
   checked those. Merging it makes the model the baseline the next check starts from, and puts
   its theorems into `make verify`, if the project's Makefile runs lean_gate.sh.
2. Files one `spec-gap` issue per entry in GAPS.md that has no open issue with the same title,
   addressed to the owner. ready.sh skips `spec-gap` issues: a gap is a question about what the
   spec means, which workers must not answer by guessing. The owner answers by changing the
   spec (or the issue says why it stays), then closes the issue.

Prints the PR URL and the issue numbers. Does nothing when the check did not pass.
"""

import json
import pathlib
import re
import subprocess
import sys


def run(*cmd, cwd=None):
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if r.returncode:
        raise SystemExit(f"{' '.join(cmd[:3])} failed: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def gaps(text):
    """(title, body) per '### ' entry of GAPS.md, up to the first '## ' section after them."""
    out = []
    for m in re.finditer(r"^### (.+?)\n(.*?)(?=^### |^## |\Z)", text, re.S | re.M):
        out.append((m.group(1).strip(), m.group(2).strip()))
    return out


arg = sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read()
res = json.loads(pathlib.Path(arg).read_text() if pathlib.Path(arg).is_file() else arg)
if not res.get("passed"):
    raise SystemExit("the spec check did not pass the gate: nothing to publish")
# The workflow's working copy may be gone (a sandboxed /tmp); the branch is in the repository.
work = run("git", "rev-parse", "--show-toplevel")
branch, model = res["branch"], res.get("dir", "spec/lean")
found = gaps(run("git", "show", f"{branch}:{model}/GAPS.md", cwd=work))

run("git", "push", "-q", "origin", branch, cwd=work)
body = (
    f"Lean model of the spec from a spec check: {res.get('theorems', 0)} theorems, "
    f"{len(found)} gaps.\n\n"
    "Review the theorem statements and the definitions' comments: they are what the model claims "
    "the spec says. The proofs need no review; `lean_gate.sh` checked that they build, use no "
    "sorry, axiom or native_decide, depend only on Lean's standard axioms, and pass a second "
    "kernel check.\n\n"
    f"Gaps (filed as `spec-gap` issues): see `{model}/GAPS.md`.\n"
)
pr = run("gh", "pr", "create", "--head", branch, "--title",
         f"Spec check: Lean model of the spec ({len(found)} gaps)", "--body", body, cwd=work)

run("gh", "label", "create", "spec-gap", "--color", "D4C5F9", "--force",
    "--description", "The spec does not decide this: the owner answers by changing the spec", cwd=work)
titles = {i["title"] for i in json.loads(run(
    "gh", "issue", "list", "--state", "open", "--label", "spec-gap", "--limit", "500",
    "--json", "title", cwd=work))}
filed = []
for title, text in found:
    t = f"Spec gap: {title}"
    if t in titles:
        continue
    url = run("gh", "issue", "create", "--title", t, "--label", "spec-gap", "--body",
              f"{text}\n\nFound by: {branch} ({pr})", cwd=work)
    filed.append(int(url.rstrip("/").rsplit("/", 1)[1]))
print(json.dumps({"pr": pr, "spec_gap_issues": filed}))
