#!/usr/bin/env bash
# ready.sh: list the issues a worker may start now, best first.
# An issue is ready when it is open, has no claimed:* or spec-gap label, and every issue named
# in its "Blocked by:" line is closed. A spec-gap issue is a question for the owner about what the
# spec means (spec_check.py files them), so no worker takes it. Order: owner-request, regression, then P0, P1, P2
# (ux-found P2 after backlog P2), then issue number.
# Usage: ready.sh [--count]
set -euo pipefail
PY=python3; python3 --version >/dev/null 2>&1 || PY=python
json=$(gh issue list --state open --limit 500 --json number,title,labels,body)
closed=$(gh issue list --state closed --limit 1000 --json number | "$PY" -c 'import json,sys; print(json.dumps([i["number"] for i in json.load(sys.stdin)]))')
"$PY" - "$json" "$closed" "${1:-}" <<'EOF'
import json, re, sys
issues, closed, mode = json.loads(sys.argv[1]), set(json.loads(sys.argv[2])), sys.argv[3]
def rank(i):
    names = {l["name"] for l in i["labels"]}
    if "owner-request" in names: tier = 0
    elif "regression" in names: tier = 1
    else:
        pri = next((int(n[1]) for n in sorted(names) if re.fullmatch(r"P[0-2]", n)), 2)
        tier = 2 + pri * 2 + (1 if pri == 2 and "ux-found" in names else 0)
    return (tier, i["number"])
ready = []
for i in issues:
    names = {l["name"] for l in i["labels"]}
    if "spec-gap" in names or any(n.startswith("claimed:") for n in names):
        continue
    m = re.search(r"^Blocked by:(.*)$", i["body"] or "", re.M)
    blockers = {int(n) for n in re.findall(r"#(\d+)", m.group(1))} if m else set()
    if blockers - closed:
        continue
    ready.append(i)
ready.sort(key=rank)
if mode == "--count":
    print(len(ready))
else:
    for i in ready:
        labels = " ".join(sorted(l["name"] for l in i["labels"]))
        print(f"#{i['number']}\t{labels}\t{i['title']}")
    print(f"{len(ready)} ready")
EOF
