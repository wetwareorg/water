import Lean.Data.Json
import Water.Tree

/-!
# `.blue`: the immutable scratchpad

A `.blue` file is an append-only log of verbs (`read`, `make`, `set`, `assume`,
`fix`, `drop`, `unread`, `write`). The tree is the fold of the verbs; a `write`
at line `i` commits the hash of lines `1..i-1` and the tree they replay to.

`append_keeps_commits`: appending lines never changes what an earlier `write`
commits, for any hash and any step function. So a `.blue` file is edited only by
appending, and an edit of an earlier line is caught by every later `write`.

`replay` is a second reader of `.blue`, written apart from `water/blue.py`;
CI requires both to replay the same tree at every `write`.
-/

open Lean

namespace Water.Blue

/-- What a `write` after the first `i` lines commits: their hash and their replayed state. -/
def commits {α σ δ : Type} (H : List α → δ) (step : σ → α → σ) (s₀ : σ) (log : List α) (i : Nat) : δ × σ :=
  (H (log.take i), (log.take i).foldl step s₀)

theorem append_keeps_commits {α σ δ : Type} (H : List α → δ) (step : σ → α → σ) (s₀ : σ)
    (a b : List α) (i : Nat) (h : i ≤ a.length) :
    commits H step s₀ (a ++ b) i = commits H step s₀ a i := by
  simp [commits, List.take_append_of_le_length h]

/-- Replay is a fold: the state after `a ++ b` is `b` replayed from the state after `a`. -/
theorem replay_append {α σ : Type} (step : σ → α → σ) (s₀ : σ) (a b : List α) :
    (a ++ b).foldl step s₀ = b.foldl step (a.foldl step s₀) := List.foldl_append

/-! ## Replay -/

structure State where
  tree : Option Node := none

partial def Node.toJson (n : Node) : Json :=
  Json.mkObj [("kind", n.kind), ("id", n.id), ("attrs", n.attrs),
    ("children", Json.arr (n.children.map Node.toJson).toArray)]

/-- Apply `f` to the first node with id `nid`, in preorder. -/
partial def modify (n : Node) (nid : String) (f : Node → Node) : Option Node :=
  if n.id == nid then some (f n) else
  let rec go : List Node → Option (List Node)
    | [] => none
    | c :: cs => match modify c nid f with
      | some c' => some (c' :: cs)
      | none => (go cs).map (c :: ·)
  (go n.children).map fun cs => { n with children := cs }

/-- Remove the first non-root node with id `nid`, in preorder. -/
partial def remove (n : Node) (nid : String) : Option Node :=
  let rec go : List Node → Option (List Node)
    | [] => none
    | c :: cs => if c.id == nid then some cs else match remove c nid with
      | some c' => some (c' :: cs)
      | none => (go cs).map (c :: ·)
  (go n.children).map fun cs => { n with children := cs }

/-- One JSON value at the head of `cs`: a string, a bracketed array/object, or a bare token. -/
partial def token (cs : List Char) : List Char × List Char :=
  let rec str (acc : List Char) : List Char → List Char × List Char
    | '\\' :: c :: r => str (c :: '\\' :: acc) r
    | '"' :: r => ('"' :: acc, r)
    | c :: r => str (c :: acc) r
    | [] => (acc, [])
  let rec nest (d : Nat) (acc : List Char) : List Char → List Char × List Char
    | '"' :: r => let (acc', r') := str ('"' :: acc) r; nest d acc' r'
    | c :: r =>
      if c == '[' || c == '{' then nest (d + 1) (c :: acc) r
      else if c == ']' || c == '}' then (if d == 1 then (c :: acc, r) else nest (d - 1) (c :: acc) r)
      else nest d (c :: acc) r
    | [] => (acc, [])
  match cs with
  | '"' :: r => let (acc, r') := str ['"'] r; (acc.reverse, r')
  | c :: r =>
    if c == '[' || c == '{' then let (acc, r') := nest 1 [c] r; (acc.reverse, r')
    else (cs.takeWhile (· ≠ ' '), cs.dropWhile (· ≠ ' '))
  | [] => ([], [])

partial def values (cs : List Char) : Except String (List Json) := do
  match cs.dropWhile (· == ' ') with
  | [] => return []
  | cs =>
    let (t, rest) := token cs
    if !(rest.isEmpty || rest.head? == some ' ') then
      throw s!"a space must follow {String.ofList t}"
    let v ← Json.parse (String.ofList t)
    return v :: (← values rest)

def words (cs : List Char) : List String :=
  ((String.ofList cs).splitOn " ").filter (· ≠ "")

/-- `<id>.<attr>`, split at the last dot. -/
def path (p : String) : Except String (String × String) :=
  let r := p.toList.reverse
  let key := (r.takeWhile (· ≠ '.')).reverse
  let nid := (r.dropWhile (· ≠ '.')).drop 1 |>.reverse
  if nid.isEmpty || key.isEmpty || key.length == p.length then .error s!"{p} is not <id>.<attr>"
  else if !(key.head!.isAlpha || key.head! == '_') || !key.all (fun c => c.isAlphanum || c == '_') then
    .error s!"{String.ofList key} is not an attribute name ([A-Za-z_][A-Za-z0-9_]*)"
  else if key == ['i', 'd'] || key == "assumed".toList || key == "text".toList then .error s!"{String.ofList key} is not an attribute; it is part of every node"
  else .ok (String.ofList nid, String.ofList key)

def step (s : State) (line : String) : Except String State := do
  let cs := line.toList
  let verb := String.ofList (cs.takeWhile (· ≠ ' '))
  let rest := (cs.dropWhile (· ≠ ' ')).drop 1
  match verb with
  | "write" | "unread" => return s
  | "read" => return {}
  | "make" =>
    match words rest, s.tree with
    | [kind, nid], none => return { tree := some { kind, id := nid, attrs := Json.mkObj [], children := [] } }
    | [_, _, _], none => throw "the first node made is the root; it has no parent"
    | ws, some root =>
      let (kind, nid, parent) ← match ws with
        | [k, i] => pure (k, i, root.id)
        | [k, i, p] => pure (k, i, p)
        | _ => throw "make <kind> <id> [<parent>]"
      let c : Node := { kind, id := nid, attrs := Json.mkObj [], children := [] }
      match modify root parent fun n => { n with children := n.children ++ [c] } with
      | some t => return { tree := some t }
      | none => throw s!"no parent {parent}"
    | _, none => throw "make <kind> <id> [<parent>]"
  | "drop" =>
    let nid := String.ofList rest
    match s.tree with
    | some root =>
      if root.id == nid then return {} else
      match remove root nid with
      | some t => return { tree := some t }
      | none => throw s!"no node {nid}"
    | none => throw s!"no node {nid}"
  | "set" | "assume" | "fix" =>
    let p := String.ofList (rest.takeWhile (· ≠ ' '))
    let (nid, key) ← path p
    let vs ← values (rest.dropWhile (· ≠ ' '))
    let v ← match verb, vs with
      | "set", [v, .str _] => pure v
      | "set", _ => throw "set <id>.<attr> <json> \"<words>\""
      | _, [v] => pure v
      | _, _ => throw s!"{verb} <id>.<attr> <json>"
    match s.tree.bind (modify · nid fun n => { n with attrs := n.attrs.setObjVal! key v }) with
    | some t => return { tree := some t }
    | none => throw s!"no node {nid}"
  | v => throw s!"unknown verb {v}"

/-- The tree at every `write`, as (line number, tree). -/
def replay (lines : List String) : Except String (List (Nat × Node)) := do
  let mut s : State := {}
  let mut out := #[]
  for (line, i) in lines.zip (List.range' 1 lines.length) do
    s ← (step s line).mapError (s!"line {i}: " ++ ·)
    if line.startsWith "write" then
      match s.tree with
      | some t => out := out.push (i, t)
      | none => throw s!"line {i}: write with no tree"
  return out.toList

end Water.Blue
