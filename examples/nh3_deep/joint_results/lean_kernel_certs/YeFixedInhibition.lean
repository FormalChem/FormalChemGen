import Papers.NH3SynthesisDeepTheory.Statement

open Papers.NH3SynthesisDeepTheory
open Papers.NH3SynthesisDeepTheory.CertifiedIntervalKernel
  (Vec2 End2 box2 rhoD rowBound expandedBand separated)
open scoped NNReal

set_option autoImplicit false
set_option relaxedAutoImplicit false

namespace NH3Deep.YeFixedInhibition

-- Translate signed rationals by the same offset before natural multiplication.
private theorem crossNat (a b : ℚ) (u d v e : ℕ) (offset : ℚ)
    (hd : 0 < d) (he : 0 < e)
    (ha : a = (u : ℚ) / d - offset) (hb : b = (v : ℚ) / e - offset)
    (hlt : u * e < v * d) : ratLT a b = true := by
  rw [ratLT_iff, ha, hb, sub_lt_sub_iff_right]
  apply (div_lt_div_iff₀ (by exact_mod_cast hd : (0 : ℚ) < d)
    (by exact_mod_cast he : (0 : ℚ) < e)).2
  exact_mod_cast hlt

-- Ye bulk sensitivity control, m=0, nu=2, K_H=16/9, K_NH3=500.
-- x is K_V. The Shomate correction s is (Q/Kp)/(1-Q/Kp).
private noncomputable def model (s : ℝ) (x : Fin 1 → ℝ) : Fin 2 → ℝ :=
  ![3 * (1 / (1 + 3375 / 4 * x 0)) - 1 / 4 + 3 * s,
    -2 * (1 / (1 + 3375 / 4 * x 0)) - 1 / 5 - 2 * s]

private def root : RatBox 1 := fun _ => ⟨(1 / 5000), (1 / 500), by decide +kernel⟩
private def obs : Fin 2 → RatInterval := ![⟨(7 / 5), (7 / 5), by decide +kernel⟩, ⟨(-9 / 5), (-9 / 5), by decide +kernel⟩]
private def delta : Fin 2 → ℚ := ![(3 / 20), (1 / 4)]
private theorem nonneg (j : Fin 2) : 0 ≤ delta j := by fin_cases j <;> decide +kernel

private def coverTree : CertTree 1 2 :=
  (.split 0 (11 / 10000)
    (.split 0 (13 / 20000)
    (.leaf 0 ⟨(388216367259757 / 222846230304332), (302996651 / 127766356), by decide +kernel⟩)
    (.leaf 1 ⟨(-2660307127289 / 1740976308445), (-220900335568021 / 173431034432105), by decide +kernel⟩))
    (.leaf 1 ⟨(-1380619497343 / 1083937822715), (-11852475588239 / 12086765770795), by decide +kernel⟩))

theorem excluded (s : ℝ) (hs : (1024000000 / 56217515213) ≤ s ∧ s ≤ (6400000 / 351357479)) :
    ¬ ∃ x, InBox root x ∧ ∀ j,
      InInterval (expandedBand (obs j) (delta j) (nonneg j)) ((model s) x j) := by
  apply joint_multi_observable_certTree_falsification coverTree root (model s) obs delta nonneg
  unfold coverTree
  refine ⟨by decide +kernel, by decide +kernel, ?_, ?_⟩
  refine ⟨by decide +kernel, by decide +kernel, ?_, ?_⟩
  refine ⟨?_, ?_⟩
  · intro x hx
    have h := hx 0
    obtain ⟨hlo, hhi⟩ := hs
    norm_num [InInterval, root, CertTree.lower, CertTree.upper, model] at h ⊢
    have hp : 0 < 1 + 3375 / 4 * x 0 := by linarith
    have hl : (640 / 991) ≤ 1 / (1 + 3375 / 4 * x 0) := (le_div_iff₀ hp).2 (by linarith)
    have hu : 1 / (1 + 3375 / 4 * x 0) ≤ (160 / 187) := (div_le_iff₀ hp).2 (by linarith)
    simp only [one_div] at hl hu
    constructor <;> linarith only [hlo, hhi, hl, hu]
  · rw [separated, Bool.or_eq_true]
    apply Or.inr
    apply crossNat _ _ 31 20 388216367259757 222846230304332 0 <;> decide +kernel
  refine ⟨?_, ?_⟩
  · intro x hx
    have h := hx 0
    obtain ⟨hlo, hhi⟩ := hs
    norm_num [InInterval, root, CertTree.lower, CertTree.upper, model] at h ⊢
    have hp : 0 < 1 + 3375 / 4 * x 0 := by linarith
    have hl : (320 / 617) ≤ 1 / (1 + 3375 / 4 * x 0) := (le_div_iff₀ hp).2 (by linarith)
    have hu : 1 / (1 + 3375 / 4 * x 0) ≤ (640 / 991) := (div_le_iff₀ hp).2 (by linarith)
    simp only [one_div] at hl hu
    constructor <;> linarith only [hlo, hhi, hl, hu]
  · rw [separated, Bool.or_eq_true]
    apply Or.inr
    apply crossNat _ _ 9 20 821645489601 1740976308445 2 <;> decide +kernel
  refine ⟨?_, ?_⟩
  · intro x hx
    have h := hx 0
    obtain ⟨hlo, hhi⟩ := hs
    norm_num [InInterval, root, CertTree.lower, CertTree.upper, model] at h ⊢
    have hp : 0 < 1 + 3375 / 4 * x 0 := by linarith
    have hl : (16 / 43) ≤ 1 / (1 + 3375 / 4 * x 0) := (le_div_iff₀ hp).2 (by linarith)
    have hu : 1 / (1 + 3375 / 4 * x 0) ≤ (320 / 617) := (div_le_iff₀ hp).2 (by linarith)
    simp only [one_div] at hl hu
    constructor <;> linarith only [hlo, hhi, hl, hu]
  · rw [separated, Bool.or_eq_true]
    apply Or.inr
    apply crossNat _ _ 9 20 787256148087 1083937822715 2 <;> decide +kernel

#print axioms excluded
end NH3Deep.YeFixedInhibition
