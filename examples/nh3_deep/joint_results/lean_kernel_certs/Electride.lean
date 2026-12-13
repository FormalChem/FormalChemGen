import Papers.NH3SynthesisDeepTheory.Statement

open Papers.NH3SynthesisDeepTheory
open Papers.NH3SynthesisDeepTheory.CertifiedIntervalKernel
  (Vec2 End2 box2 rhoD rowBound expandedBand separated)
open scoped NNReal

set_option autoImplicit false
set_option relaxedAutoImplicit false

namespace NH3Deep.Electride
noncomputable section

-- v0.4 electride at 0.75 bar H2, 0.25 bar N2, K_H=1/12, K_N=1/100.
-- With ideal adsorption and no product, the two balances are affine.
private def m : Vec2 := ![(19 / 100), (1 / 25)]
private def D : Vec2 := ![(1 / 50), (1 / 100)]
private def q : ℝ≥0 := ⟨(1 / 10), by norm_num⟩
private def linear (a : Fin 2 → Vec2) : End2 :=
  ContinuousLinearMap.pi fun i =>
    a i 0 • ContinuousLinearMap.proj 0 + a i 1 • ContinuousLinearMap.proj 1
private def J : End2 := linear ![![(5 / 4), (1 / 4)], ![(1 / 20), (21 / 20)]]
private def Y : End2 := linear ![![(4 / 5), (0)], ![(0), (20 / 21)]]
private def F (x : Vec2) : Vec2 := J x - ![1 / 4, 1 / 20]

theorem physical_residual (x : Vec2) :
    F x = ![x 0 - (1 - x 0 - x 1) / 4, x 1 - (1 - x 0 - x 1) / 20] := by
  ext i
  fin_cases i <;> norm_num [F, J, linear] <;> ring

theorem residual_at_center : F m = ![(-1 / 400), (3 / 2000)] := by
  ext i
  fin_cases i <;> norm_num [F, J, linear, m]

theorem unique_site_root : ∃! x, x ∈ box2 m D ∧ F x = 0 := by
  apply krawczyk_2d_normalized_contraction_sound F (fun _ => J) m D Y q
  · intro i
    fin_cases i <;> norm_num [D]
  · intro x y h
    ext i
    have hi := congrFun h i
    fin_cases i <;> norm_num [Y, linear] at hi ⊢ <;> linarith
  · change ((1 / 10) : ℝ) < 1
    norm_num
  · intro x _
    exact J.hasFDerivAt.sub_const _
  · intro x hx i
    have h₀ := abs_le.mp (hx 0)
    have h₁ := abs_le.mp (hx 1)
    apply abs_le.mpr
    simp only [physical_residual]
    fin_cases i <;> norm_num [linear, Y, D, m, Matrix.vecHead, Matrix.vecTail] at h₀ h₁ ⊢ <;>
      constructor <;> linarith
  · intro x _
    norm_num [rhoD, rowBound, Fin.sum_univ_two, LinearMap.toMatrix'_apply,
      J, Y, linear, D, Pi.single_apply]
    change (1 / 10 : ℝ) ≤ (1 / 10)
    norm_num

-- K_cage * sqrt(K_H p_H2) = 1 for the same witness.
theorem unique_cage_root : ∃! z : ℝ, z ∈ Set.Icc (0 : ℝ) 1 ∧ 2 * z - 1 = 0 := by
  apply krawczyk_1d_root_exists_unique (fun z => 2 * z - 1) (fun _ => 2) 0 1 (1/2) 0
  · norm_num
  · norm_num
  · norm_num
  · intro x _
    simpa using (((hasDerivWithinAt_id x (Set.Icc (0 : ℝ) 1)).const_mul 2).sub_const 1)
  · intro x _
    change 0 ≤ x - 1 / 2 * (2 * x - 1) ∧ x - 1 / 2 * (2 * x - 1) ≤ 1
    constructor <;> linarith
  · intro x _
    norm_num

#print axioms physical_residual
#print axioms residual_at_center
#print axioms unique_site_root
#print axioms unique_cage_root
end
end NH3Deep.Electride
