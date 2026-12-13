import Papers.NH3SynthesisDeepTheory.Statement

open Papers.NH3SynthesisDeepTheory
open Papers.NH3SynthesisDeepTheory.CertifiedIntervalKernel
  (Vec2 End2 box2 rhoD rowBound expandedBand separated)
open scoped NNReal

set_option autoImplicit false
set_option relaxedAutoImplicit false

namespace NH3Deep.Nitrogenase

-- Translate signed rationals by the same offset before natural multiplication.
private theorem crossNat (a b : ℚ) (u d v e : ℕ) (offset : ℚ)
    (hd : 0 < d) (he : 0 < e)
    (ha : a = (u : ℚ) / d - offset) (hb : b = (v : ℚ) / e - offset)
    (hlt : u * e < v * d) : ratLT a b = true := by
  rw [ratLT_iff, ha, hb, sub_lt_sub_iff_right]
  apply (div_lt_div_iff₀ (by exact_mod_cast hd : (0 : ℚ) < d)
    (by exact_mod_cast he : (0 : ℚ) < e)).2
  exact_mod_cast hlt

-- H2 electron fraction, ATP/e (lower bound clipped to the root), HD/D2.
-- Uncoupled 6e comparator without a hydrogen branch or coupled isotope exchange.
private noncomputable def model (x : Fin 1 → ℝ) : Fin 3 → ℝ := ![0, x 0, 0]

private def root : RatBox 1 := fun _ => ⟨(2), (4), by decide +kernel⟩
private def obs : Fin 3 → RatInterval := ![⟨(9 / 40), (321 / 1000), by decide +kernel⟩, ⟨(2), (4), by decide +kernel⟩, ⟨(2), (2), by decide +kernel⟩]
private def delta : Fin 3 → ℚ := ![(0), (0), (0)]
private theorem nonneg (j : Fin 3) : 0 ≤ delta j := by fin_cases j <;> decide +kernel

private def coverTree : CertTree 1 3 :=
  (.split 0 (3)
    (.leaf 0 ⟨(0), (0), by decide +kernel⟩)
    (.leaf 0 ⟨(0), (0), by decide +kernel⟩))

theorem excluded  :
    ¬ ∃ x, InBox root x ∧ ∀ j,
      InInterval (expandedBand (obs j) (delta j) (nonneg j)) (model x j) := by
  apply joint_multi_observable_certTree_falsification coverTree root model obs delta nonneg
  unfold coverTree
  refine ⟨by decide +kernel, by decide +kernel, ?_, ?_⟩
  refine ⟨?_, ?_⟩
  · intro x hx
    have h := hx 0
    norm_num [InInterval, root, CertTree.lower, CertTree.upper, model] at h ⊢
  · rw [separated, Bool.or_eq_true]
    apply Or.inl
    apply crossNat _ _ 0 1 9 40 0 <;> decide +kernel
  refine ⟨?_, ?_⟩
  · intro x hx
    have h := hx 0
    norm_num [InInterval, root, CertTree.lower, CertTree.upper, model] at h ⊢
  · rw [separated, Bool.or_eq_true]
    apply Or.inl
    apply crossNat _ _ 0 1 9 40 0 <;> decide +kernel

#print axioms excluded
end NH3Deep.Nitrogenase
