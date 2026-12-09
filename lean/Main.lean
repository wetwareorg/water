import Water

open Lean Water

def checkFile (path : String) : IO Bool := do
  let text ← IO.FS.readFile path
  match Json.parse text >>= Node.ofJson? with
  | .error e =>
    IO.println s!"{path}: unreadable: {e}"
    return false
  | .ok root =>
    let errs := errors root
    for e in errs do IO.println s!"{path}: {e}"
    if errs.isEmpty then IO.println s!"{path}: ok"
    return errs.isEmpty

def main (args : List String) : IO UInt32 := do
  if args.isEmpty then
    IO.eprintln "usage: water-check TREE.json..."
    return 2
  let mut ok := true
  for p in args do
    ok := (← checkFile p) && ok
  return if ok then 0 else 1
