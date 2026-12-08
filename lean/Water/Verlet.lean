/-!
# Velocity Verlet is exact under a uniform field

`water/mechanics.py` advances a body by `x' = x + v h + a h²/2`, `v' = v + a h`.
With a constant acceleration `a` (gravity, no contacts, joints or fluids) the
integrator reproduces the closed-form trajectory at every step, for any `h`.
Positions are carried doubled (`X = 2x`) so the statement stays in `Int`.
-/

namespace Water.Verlet

/-- One step on `(2x, v)`. -/
def step (a h : Int) : Int × Int → Int × Int
  | (x2, v) => (x2 + 2 * v * h + a * h * h, v + a * h)

def run (a h : Int) : Nat → Int × Int → Int × Int
  | 0, s => s
  | n + 1, s => step a h (run a h n s)

/-- After `n` steps of size `h`: `2x = 2x₀ + 2v₀t + a t²` and `v = v₀ + a t`, with `t = n h`. -/
theorem run_exact (a h x2 v : Int) (n : Nat) :
    run a h n (x2, v) = (x2 + 2 * v * (n * h) + a * (n * h) * (n * h), v + a * (n * h)) := by
  induction n with
  | zero => simp [run]
  | succ n ih =>
    simp only [run, ih, step]
    push_cast
    simp only [Prod.mk.injEq]
    constructor <;> grind

/-- Splitting a run is the same as one run: the integrator has no hidden state. -/
theorem run_add (a h : Int) (m n : Nat) (s : Int × Int) : run a h (m + n) s = run a h n (run a h m s) := by
  induction n with
  | zero => rfl
  | succ n ih => exact congrArg (step a h) ih

end Water.Verlet
