import Water

open Lean Water

/-- Print `<line>\t<tree json>` for every `write` in each `.blue` file. -/
def main (args : List String) : IO UInt32 := do
  if args.isEmpty then
    IO.eprintln "usage: water-blue FILE.blue..."
    return 2
  let mut ok := true
  for p in args do
    let text ← IO.FS.readFile p
    if !text.isEmpty && !text.endsWith "\n" then
      IO.println s!"{p}: does not end with a newline"
      ok := false
      continue
    let lines := (text.splitOn "\n").dropLast
    match Blue.replay lines with
    | .error e =>
      IO.println s!"{p}: {e}"
      ok := false
    | .ok ws =>
      for (i, t) in ws do
        IO.println s!"{p}:{i}\t{(Blue.Node.toJson t).compress}"
  return if ok then 0 else 1
