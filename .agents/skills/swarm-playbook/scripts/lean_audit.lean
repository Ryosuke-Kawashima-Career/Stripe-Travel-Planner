/-
lean_audit.lean: the part of lean_gate.sh that reads the built Lean environment instead of the
sources. Run by the gate, never by the agent, from the model's directory after `lake build`:

  lean --run lean_audit.lean <build lib dir> <module>...

It imports the given modules from <build lib dir> (and the toolchain's own library, nothing
else) and prints one gate line per check, exiting 1 when any fails:
1. Imports: every module in the environment is one of the project's, or the toolchain's Init or
   Std. A spec model needs no metaprogramming, and without `Lean` it cannot run code that adds
   declarations (`run_cmd`, `elab`, `addDecl`).
2. Axioms: every constant declared in a project module, whatever its name or kind and however its
   source was written, depends only on propext, Classical.choice and Quot.sound. sorryAx (a
   hole), Lean.ofReduceBool (native evaluation) or any other axiom fails, with the declaration
   that reaches it.
3. Kernel: every project constant is checked again by Lean's kernel, replayed into an
   environment that holds only the project's Init and Std imports (what leanchecker does). A
   declaration added with the kernel check skipped (`debug.skipKernelTC`) fails here: `#print
   axioms` cannot see it, because it only walks dependencies.
-/
import Lean
open Lean

def allowedAxioms : List Name := [``propext, ``Classical.choice, ``Quot.sound]
def allowedRoots : List Name := [`Init, `Std]

unsafe def main (args : List String) : IO UInt32 := do
  let buildDir :: mods := args | IO.eprintln "usage: lean_audit.lean <build lib dir> <module>..."; return 2
  let sysroot ← findSysroot
  let sysLib ← IO.FS.realPath (sysroot / "lib" / "lean")
  let buildDir ← IO.FS.realPath buildDir
  searchPathRef.set ((← getBuiltinSearchPath sysroot) ++ [buildDir])
  let mut failed := false
  let ok (s : String) := IO.println s!"ok   {s}"
  let bad (s : String) := IO.println s!"FAIL {s}"

  let mut missing := #[]
  for m in mods do
    let p ← findOLean m.toName
    unless ← p.pathExists do missing := missing.push m
  unless missing.isEmpty do
    bad s!"not built by `lake build` (add them to the library's roots or imports): {" ".intercalate missing.toList}"
    return 1
  let env ← importModules (mods.toArray.map fun m => { module := m.toName }) {}

  -- 1. Imports. A module is the project's if its .olean is in the build directory.
  let names := env.header.moduleNames
  let mut project : NameSet := {}
  for m in names do
    let p := (← IO.FS.realPath (← findOLean m)).toString
    if p.startsWith (buildDir.toString ++ "/") then project := project.insert m
  let mut outside := #[]
  for m in names, d in env.header.moduleData do
    if project.contains m then
      for i in d.imports do
        unless project.contains i.module || allowedRoots.contains i.module.getRoot do
          outside := outside.push s!"{i.module} (imported by {m})"
    else
      let p := (← IO.FS.realPath (← findOLean m)).toString
      unless allowedRoots.contains m.getRoot && p.startsWith (sysLib.toString ++ "/") do
        outside := outside.push s!"{m} ({p})"
  if outside.isEmpty then ok "imports: only the project's modules, Init and Std"
  else bad s!"imports outside Init and Std: {", ".intercalate outside.toList}"; failed := true

  let moduleOf (c : Name) : Option Name := (env.getModuleIdxFor? c).bind fun i => names[i.toNat]?
  let mut consts : Std.HashMap Name ConstantInfo := {}
  for (c, ci) in env.constants.map₁.toList do
    if (moduleOf c).any project.contains then consts := consts.insert c ci

  -- 2. Axioms. Walk everything the project's constants use, remembering one project constant
  -- that reaches each, so a failure names a declaration the agent wrote.
  let mut via : NameMap Name := {}
  let mut todo := #[]
  for (c, _) in consts.toList do
    via := via.insert c c
    todo := todo.push c
  let mut badAxioms := #[]
  while h : todo.size > 0 do
    let c := todo.back
    todo := todo.pop
    let some ci := env.find? c
      | badAxioms := badAxioms.push s!"{via.getD c c} uses {c}, which is not in the environment"; continue
    if ci matches .axiomInfo _ then
      unless allowedAxioms.contains c && !(moduleOf c).any project.contains do
        badAxioms := badAxioms.push s!"{privateToUserName (via.getD c c)} depends on {c}"
    for d in ci.getUsedConstantsAsSet do
      unless via.contains d do
        via := via.insert d (via.getD c c)
        todo := todo.push d
  -- Theorems written in the sources (they have a source position; Lean's generated lemmas do
  -- not), for the summary line.
  let counted : CoreM Nat := consts.foldM (init := 0) fun n c ci => do
    if ci matches .thmInfo _ then
      if (← findDeclarationRanges? c).isSome && !(privateToUserName c).isInternalDetail then
        return n + 1
    return n
  let (theorems, _) ← counted.toIO { fileName := "", fileMap := default } { env }
  if !badAxioms.isEmpty then
    bad s!"declarations depend on axioms other than propext, Classical.choice, Quot.sound:"
    for s in badAxioms.qsort (· < ·) |>.toList.take 20 do IO.println s!"  {s}"
    failed := true
  else if theorems == 0 then bad "no theorems found"; failed := true
  else ok s!"axioms of {consts.size} declarations ({theorems} theorems): only propext, Classical.choice, Quot.sound"

  -- 3. Kernel. The base environment holds the project's non-project imports only; replay sends
  -- every project constant to the kernel in dependency order.
  let mut base : Array Import := #[]
  for m in names, d in env.header.moduleData do
    if project.contains m then
      for i in d.imports do
        unless project.contains i.module || base.any (·.module == i.module) do base := base.push i
  try
    let baseEnv ← importModules base {}
    discard <| baseEnv.toKernelEnv.replay consts
    ok s!"kernel re-check of {consts.size} declarations"
  catch e =>
    bad s!"kernel re-check: {e}"
    failed := true
  return if failed then 1 else 0
