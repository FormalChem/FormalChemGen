import Papers.NH3SynthesisDeepTheory.Statement

open Papers.NH3SynthesisDeepTheory
open Papers.NH3SynthesisDeepTheory.CertifiedIntervalKernel
  (Vec2 End2 box2 rhoD rowBound expandedBand separated)
open scoped NNReal

set_option autoImplicit false
set_option relaxedAutoImplicit false

namespace NH3Deep.YeBulk

-- Translate signed rationals by the same offset before natural multiplication.
private theorem crossNat (a b : ℚ) (u d v e : ℕ) (offset : ℚ)
    (hd : 0 < d) (he : 0 < e)
    (ha : a = (u : ℚ) / d - offset) (hb : b = (v : ℚ) / e - offset)
    (hlt : u * e < v * d) : ratLT a b = true := by
  rw [ratLT_iff, ha, hb, sub_lt_sub_iff_right]
  apply (div_lt_div_iff₀ (by exact_mod_cast hd : (0 : ℚ) < d)
    (by exact_mod_cast he : (0 : ℚ) < e)).2
  exact_mod_cast hlt

-- beta_H2 and gamma_NH3 at theta_H=1/2, a_HH=0. The variable x is a_TS.
-- Conditional on the Shomate enclosure for s = (Q/Kp)/(1-Q/Kp).
private noncomputable def model (s : ℝ) (x : Fin 1 → ℝ) : Fin 2 → ℝ :=
  ![-1 / 2 - x 0 / 8 + 3 * s, -2 * s]

private def root : RatBox 1 := fun _ => ⟨(-1), (4), by decide +kernel⟩
private def obs : Fin 2 → RatInterval := ![⟨(7 / 5), (7 / 5), by decide +kernel⟩, ⟨(-9 / 5), (-9 / 5), by decide +kernel⟩]
private def delta : Fin 2 → ℚ := ![(3 / 20), (1 / 4)]
private theorem nonneg (j : Fin 2) : 0 ≤ delta j := by fin_cases j <;> decide +kernel

private def coverTree : CertTree 1 2 :=
  (.split 0 (3 / 2)
    (.leaf 0 ⟨(-569240667343 / 899480243408), (-900472437 / 2810859832), by decide +kernel⟩)
    (.leaf 0 ⟨(-53145515213 / 56217515213), (-3557732269 / 5621719664), by decide +kernel⟩))

theorem excluded (s : ℝ) (hs : (1024000000 / 56217515213) ≤ s ∧ s ≤ (6400000 / 351357479)) :
    ¬ ∃ x, InBox root x ∧ ∀ j,
      InInterval (expandedBand (obs j) (delta j) (nonneg j)) ((model s) x j) := by
  apply joint_multi_observable_certTree_falsification coverTree root (model s) obs delta nonneg
  unfold coverTree
  refine ⟨by decide +kernel, by decide +kernel, ?_, ?_⟩
  refine ⟨?_, ?_⟩
  · intro x hx
    have h := hx 0
    obtain ⟨hlo, hhi⟩ := hs
    norm_num [InInterval, root, CertTree.lower, CertTree.upper, model] at h ⊢
    constructor <;> linarith
  · rw [separated, Bool.or_eq_true]
    apply Or.inl
    apply crossNat _ _ 1910387395 2810859832 9 4 1 <;> decide +kernel
  refine ⟨?_, ?_⟩
  · intro x hx
    have h := hx 0
    obtain ⟨hlo, hhi⟩ := hs
    norm_num [InInterval, root, CertTree.lower, CertTree.upper, model] at h ⊢
    constructor <;> linarith
  · rw [separated, Bool.or_eq_true]
    apply Or.inl
    apply crossNat _ _ 2063987395 5621719664 9 4 1 <;> decide +kernel

#print axioms excluded
end NH3Deep.YeBulk
