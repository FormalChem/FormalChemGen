import Mathlib.Data.Fin.VecNotation
import Mathlib.Tactic.FinCases
import ChemPaperLib.SurfaceAndCatalysis.FowlerGuggenheim

-- Tier B_rational_disjointness_witness
-- External premises: Tier A python_interval coverage and model enclosures.
def L : Fin 1 → ℚ := ![4500/4861]
def H : Fin 1 → ℚ := ![4500/4861]
def yLo : ℚ := 47/50
def yHi : ℚ := 1

theorem box_exclusion {P : Type*} (domain : Set P) (box : Fin 1 → Set P) (model : P → ℝ)
    (cover : ∀ p ∈ domain, ∃ k, p ∈ box k)
    (enclose : ∀ k, ∀ p ∈ box k, model p ∈ Set.Icc (L k : ℝ) (H k : ℝ)) :
    ∀ p ∈ domain, model p ∉ Set.Icc (yLo : ℝ) (yHi : ℝ) := by
  have sep : ∀ k, H k < yLo ∨ yHi < L k := by
    intro k
    fin_cases k <;> norm_num [L, H, yLo, yHi]
  intro p hp obs
  obtain ⟨k, hk⟩ := cover p hp
  obtain ⟨lo, hi⟩ := enclose k p hk
  rcases sep k with h | h
  · exact (not_lt_of_ge (obs.1.trans hi)) (by exact_mod_cast h)
  · exact (not_lt_of_ge (lo.trans obs.2)) (by exact_mod_cast h)

#print axioms box_exclusion
