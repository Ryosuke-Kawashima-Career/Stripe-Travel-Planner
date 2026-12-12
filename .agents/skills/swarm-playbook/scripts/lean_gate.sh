#!/usr/bin/env bash
# lean_gate.sh [DIR] [BASE]: decide whether the Lean spec model in DIR (default spec/lean) is
# acceptable. The agent that wrote the model does not decide this; this script and Lean's
# kernel do. Checks, in order:
# 1. The spec sources were not edited: nothing outside DIR differs from BASE (a commit,
#    default HEAD), so a model cannot pass by changing the requirements it formalizes.
# 2. The Lake configuration can neither weaken checking nor run code: lakefile.toml only (a
#    lakefile.lean is a program `lake build` runs), holding only package metadata and
#    [[lean_lib]] names, roots and globs (no moreLeanArgs, leanOptions or other options, no
#    dependencies or scripts), and lean-toolchain names an official release.
# 3. No sorry, sorryAx, admit, axiom, native_decide, decide +native, implemented_by, extern,
#    debug options or metaprogramming in the Lean sources (comments and strings are stripped
#    first). A spec model is definitions and theorems, so it needs no `import Lean`, `run_cmd`,
#    `elab`, `addDecl`, `#eval` or `initialize`; those run code during the build and can add
#    declarations the kernel never checked. This check gives an early, readable message; check
#    5 is the guarantee. Nothing in DIR is built or run until 2 and 3 pass.
# 4. `lake build` passes in DIR, from scratch (.lake is removed first). Where bubblewrap works,
#    it runs with no network and nothing writable outside DIR.
# 5. lean_audit.lean (next to this script) reads the built modules rather than the sources: they
#    import only the project, Init and Std; every declaration in them, whatever its kind, name
#    or layout, depends only on propext, Classical.choice and Quot.sound; and Lean's kernel
#    accepts every one again when they are replayed into a fresh environment, which catches a
#    declaration added with the kernel check skipped (`#print axioms` cannot see that).
# No check catches a theorem that states the wrong thing (one whose hypothesis is its
# conclusion, say) or a definition that models the spec wrongly: people review the theorem
# statements and definitions.
# Prints one line per check and exits 0 when all pass, 1 otherwise. Tests:
# tests/test_lean_gate.py.
set -uo pipefail
dir=${1:-spec/lean}
base=${2:-HEAD}
audit=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lean_audit.lean
root=$(git rev-parse --show-toplevel)
cd "$root" || exit 1
fail=0
ok() { echo "ok   $1"; }
bad() { echo "FAIL $1"; fail=1; }

# 1. Only DIR changed.
outside=$( { git diff --name-only "$base" -- . ":(exclude)$dir"; \
  git ls-files --others --exclude-standard -- . ":(exclude)$dir"; } | sort -u)
if [ -z "$outside" ]; then ok "only $dir changed"; else bad "files outside $dir changed: $(echo $outside)"; fi

[ -d "$dir" ] || { bad "no Lake project in $dir"; exit 1; }
cd "$dir" || exit 1

# 2 and 3. Configuration and sources. Every .lean file outside .lake is checked, committed or
# not. The last line lists the modules the sources define, for check 5.
mapfile -t files < <(find . -name '*.lean' -not -path './.lake/*' | sed 's|^\./||' | sort)
checks=$(python3 - "${files[@]}" <<'EOF'
import json, os, re, subprocess, sys

files = [f for f in sys.argv[1:] if f != "lakefile.lean"]
config, source = [], []

# Package and library keys that only name things. Everything else (moreLeanArgs, leanOptions,
# weakLeanArgs, moreServerArgs, precompileModules, require, lean_exe, scripts, ...) is refused.
PACKAGE_KEYS = {"name", "version", "description", "keywords", "license", "homepage", "readmeFile",
                "defaultTargets", "lean_lib"}
LIB_KEYS = {"name", "roots", "globs"}


def toml_keys(text):
    """(top-level keys, keys of each [[lean_lib]]) of a lakefile.toml."""
    try:
        import tomllib
    except ImportError:  # Python < 3.11: read `key =` lines and table headers
        top, libs, table = set(), [], None
        for line in text.splitlines():
            if m := re.match(r"\s*\[+\s*\"?([\w-]+)", line):
                top.add(m.group(1))
                table = set() if m.group(1) == "lean_lib" and line.strip().startswith("[[") else None
                if table is not None:
                    libs.append(table)
            elif m := re.match(r"""\s*["']?([\w-]+)["']?\s*[.=]""", line):
                (top if table is None else table).add(m.group(1))
        return top, libs
    cfg = tomllib.loads(text)
    libs = cfg.get("lean_lib", [])
    return set(cfg), [set(t) if isinstance(t, dict) else {"?"} for t in (libs if isinstance(libs, list) else [libs])]


if os.path.exists("lakefile.lean"):
    config.append("lakefile.lean is a program that `lake build` runs: use lakefile.toml")
if not os.path.isfile("lakefile.toml"):
    config.append("no lakefile.toml")
else:
    text = open("lakefile.toml").read()
    try:
        top, libs = toml_keys(text)
        if extra := sorted(top - PACKAGE_KEYS):
            config.append(f"lakefile.toml: not allowed: {', '.join(extra)} (allowed: package metadata, defaultTargets, [[lean_lib]])")
        if not libs:
            config.append("lakefile.toml: no [[lean_lib]]")
        for lib in libs:
            if extra := sorted(lib - LIB_KEYS):
                config.append(f"lakefile.toml [[lean_lib]]: not allowed: {', '.join(extra)} (allowed: name, roots, globs)")
    except Exception as e:
        config.append(f"lakefile.toml: {e}")
    if re.search(r"debug\.|skipKernelTC", text):
        config.append("lakefile.toml sets a debug option")
toolchain = open("lean-toolchain").read().strip() if os.path.isfile("lean-toolchain") else ""
if not re.fullmatch(r"leanprover/lean4:v\d+\.\d+\.\d+(-rc\d+)?", toolchain):
    config.append(f"lean-toolchain must name an official release (leanprover/lean4:vX.Y.Z), not {toolchain!r}")
try:
    if os.path.exists("lake-manifest.json") and json.load(open("lake-manifest.json")).get("packages"):
        config.append("lake-manifest.json lists packages: the model takes no dependencies")
except ValueError:
    config.append("lake-manifest.json is not JSON")
if links := subprocess.run(["find", ".", "-type", "l", "-not", "-path", "./.lake/*"],
                           capture_output=True, text=True).stdout.split():
    config.append(f"symlinks: {' '.join(links)}")
if ignored := [f for f in subprocess.run(
        ["git", "ls-files", "--others", "--ignored", "--exclude-standard", "--", "*.lean"],
        capture_output=True, text=True).stdout.split() if not f.startswith(".lake/")]:
    config.append(f"git ignores these sources, so a commit would leave them out: {' '.join(ignored)}")


def code_only(src):
    """src with comments (nested /- -/ and --), string and char literals blanked, lines kept."""
    out, i, n = [], 0, len(src)
    token = re.compile(r"[\w.'!?«»]+|.", re.S)
    raw, char = re.compile(r'r(#*)"'), re.compile(r"'(\\.[^']*|[^\\'\n])'")
    while i < n:
        if src.startswith("/-", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if src.startswith("/-", j): depth, j = depth + 1, j + 2
                elif src.startswith("-/", j): depth, j = depth - 1, j + 2
                else: j += 1
        elif src.startswith("--", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
        elif m := raw.match(src, i):
            end = src.find('"' + m.group(1), m.end())
            j = n if end < 0 else end + 1 + len(m.group(1))
        elif src[i] == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            j += 1
        elif m := char.match(src, i):
            j = m.end()
        else:
            m = token.match(src, i)
            out.append(m.group(0))
            i = m.end()
            continue
        out.append(re.sub(r"[^\n]", " ", src[i:j]))
        i = j
    return "".join(out)


FORBIDDEN = [
    (r"\b(sorry|sorryAx|admit)\b", "a hole"),
    (r"\b(native_decide|ofReduceBool|ofReduceNat|implemented_by|extern)\b|\+\s*native\b|\bnative\s*:=\s*true\b",
     "native evaluation in a proof"),
    (r"\baxiom\b", "a new axiom"),
    (r"\bset_option\s+debug\b|\bskipKernelTC\b", "a debug option"),
    (r"(^|\s)#eval\b|\b(run_cmd|run_elab|run_meta|run_tac|elab_rules|addDecl|unsafe)\b"
     r"|^[ \t]*(@\[[^\]]*\]\s*)?((local|scoped)\s+)?(elab|initialize|builtin_initialize)\b",
     "metaprogramming, which a spec model does not need"),
    (r"^[ \t]*(public\s+)?(meta\s+)?import\s+(all\s+)?(?P<mod>\S+)", "import"),
]
mods = sorted(f[:-5].replace("/", ".") for f in files)
for path in files:
    mod = path[:-5].replace("/", ".")
    if mod.split(".")[0] in ("Init", "Std", "Lean", "Lake"):
        source.append(f"{path}: module {mod} has the name of one of Lean's own")
    code = code_only(open(path, encoding="utf-8", errors="replace").read())
    lines = code.splitlines()
    for pat, why in FORBIDDEN:
        for m in re.finditer(pat, code, re.M):
            n = code.count("\n", 0, m.start()) + 1
            if why == "import":
                imp = m.group("mod")
                if imp in mods or imp.split(".")[0] in ("Init", "Std"):
                    continue
                why = f"imports {imp}: only the project's modules, Init and Std"
            hit = f"{path}:{n}: {why}: {lines[n - 1].strip()}"
            if hit not in source:
                source.append(hit)
for s in config:
    print("config", s)
for s in source:
    print("source", s)
print("modules", " ".join(mods))
EOF
)
cfg=$(echo "$checks" | sed -n 's/^config /  /p')
src=$(echo "$checks" | sed -n 's/^source /  /p')
modules=$(echo "$checks" | sed -n 's/^modules //p')
if [ -z "$cfg" ]; then ok "lakefile.toml: a Lean library with no options, dependencies or scripts"
else bad "project configuration:"; echo "$cfg"; fi
if [ -z "$src" ]; then ok "no sorry/admit/axiom/native_decide/debug options/metaprogramming"
else bad "forbidden constructs:"; echo "$src" | head -40; fi
[ -n "$modules" ] || bad "no Lean sources in $dir"
[ "$fail" -eq 0 ] || { echo "FAIL lake build: not run until the checks above pass"; exit 1; }

# 4. Build from scratch, without the caller's Lean or Lake settings.
lean --version >/dev/null 2>&1  # elan installs the toolchain now, outside the sandbox
rm -rf .lake
sandbox=()
if command -v bwrap >/dev/null && bwrap --ro-bind / / --unshare-all true 2>/dev/null; then
  sandbox=(bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --bind "$PWD" "$PWD"
    --unshare-all --die-with-parent --chdir "$PWD")
  how="sandboxed: no network, read-only outside $dir"
else how="not sandboxed: bubblewrap unavailable"; fi
if out=$("${sandbox[@]}" env -u LEAN_PATH -u LEAN_SRC_PATH -u LAKE_CONFIG LAKE_ARTIFACT_CACHE=false \
    lake build 2>&1); then ok "lake build ($how)"
else bad "lake build ($how)"; echo "$out" | tail -20; exit 1; fi

# 5. Imports, axioms and a kernel re-check, read from the built modules.
res=$(env -u LEAN_PATH lean --run "$audit" .lake/build/lib/lean $modules 2>&1)
code=$?
echo "$res"
if [ "$code" -ne 0 ]; then
  echo "$res" | grep -q '^FAIL' || echo "FAIL lean_audit.lean did not finish (exit $code)"
  fail=1
fi

exit $fail
