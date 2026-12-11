"""Lean statements and proofs for the four-step OER cycle and catalytic reactor."""

from .schema import (
    DIMENSIONLESS, ELECTRIC_POTENTIAL, FIRST_ORDER_RATE, MOLAR_CHARGE, MOLAR_ENERGY,
    MOLAR_ENTROPY, PRESSURE, RECIPROCAL_PRESSURE, TEMPERATURE, TIME_DIM,
    MechanismGraph, required_theorems_for_mechanism,
)


_OER_STATEMENTS = """def oer_nernst_arrhenius_bv_pos_stmt : Prop :=
  ∀ (R T F Q Eapp E0 : ℝ) (Af Ar Eaf Ear alpha : Fin 4 → ℝ),
    0 < R → 0 < T → 0 < F → 0 < Q → (∀ i, 0 < Af i) → (∀ i, 0 < Ar i) →
    let eta := Eapp - nernst E0 R T 4 F Q
    let f := F / (R * T)
    0 < nernstSlope R T 4 F ∧ ∀ i,
      let a := arrhenius (Af i) (Eaf i) R T
      let b := arrhenius (Ar i) (Ear i) R T
      0 < a ∧ 0 < b ∧ 0 < bvForward a (alpha i) f eta ∧ 0 < bvReverse b (alpha i) f eta ∧
      bvForward a (alpha i) f eta / bvReverse b (alpha i) f eta = a / b * Real.exp (f * eta)

-- With edges i → i+1, each term is a directed spanning tree pointing into i.
-- Arithmetic on Fin 4 supplies the periodic indexing.
def oerTreeWeight (u v : Fin 4 → ℝ) (i : Fin 4) : ℝ :=
  u (i+1) * u (i+2) * u (i+3) + v i * u (i+2) * u (i+3) +
  v i * v (i+1) * u (i+3) + v i * v (i+1) * v (i+2)

def oerDenom (u v : Fin 4 → ℝ) : ℝ := ∑ i, oerTreeWeight u v i

def oerSteady (u v : Fin 4 → ℝ) (i : Fin 4) : ℝ := oerTreeWeight u v i / oerDenom u v

def oerEdgeFlux (u v θ : Fin 4 → ℝ) (i : Fin 4) : ℝ := u i * θ i - v i * θ (i+1)

def oerVF (u v θ : Fin 4 → ℝ) (i : Fin 4) : ℝ :=
  oerEdgeFlux u v θ (i-1) - oerEdgeFlux u v θ i

def oerNetFlux (u v : Fin 4 → ℝ) : ℝ := ((∏ i, u i) - ∏ i, v i) / oerDenom u v

def oer_king_altman_simplex_and_steady_stmt : Prop :=
  ∀ u v : Fin 4 → ℝ, (∀ i, 0 < u i) → (∀ i, 0 < v i) →
    OpenSimplex (Fin 4) (oerSteady u v) ∧ ClosedSimplex (Fin 4) (oerSteady u v) ∧
    (∀ i, oerEdgeFlux u v (oerSteady u v) i = oerNetFlux u v) ∧ oerVF u v (oerSteady u v) = 0 ∧
    (∀ z : Fin 4 → ℝ, ClosedSimplex (Fin 4) z → oerVF u v z = 0 → z = oerSteady u v)

def oer_equilibrium_zero_flux_stmt : Prop :=
  ∀ u v : Fin 4 → ℝ, (∀ i, 0 < u i) → (∀ i, 0 < v i) →
    ((∏ i, u i) = (∏ i, v i) → oerNetFlux u v = 0) ∧
    ((∏ i, v i) < (∏ i, u i) → 0 < oerNetFlux u v)
end
"""


_OER_PROOFS = """theorem oer_nernst_arrhenius_bv_pos : oer_nernst_arrhenius_bv_pos_stmt := by
  intro R T F Q Eapp E0 Af Ar Eaf Ear alpha hR hT hF _hQ hAf hAr
  refine ⟨NernstEquation.nernst_slope_pos hR hT (by norm_num) hF, ?_⟩
  intro i
  have ha := arrhenius_pos (Ea := Eaf i) (R := R) (T := T) (hAf i)
  have hb := arrhenius_pos (Ea := Ear i) (R := R) (T := T) (hAr i)
  exact ⟨ha, hb, bvForward_pos ha .., bvReverse_pos hb .., bv_ratio ..⟩

private theorem tree_pos {u v : Fin 4 → ℝ} (hu : ∀ i, 0 < u i) (hv : ∀ i, 0 < v i)
    (i : Fin 4) : 0 < oerTreeWeight u v i := by
  unfold oerTreeWeight
  repeat' first | apply add_pos | apply mul_pos | apply hu | apply hv

private theorem denom_pos {u v : Fin 4 → ℝ} (hu : ∀ i, 0 < u i) (hv : ∀ i, 0 < v i) :
    0 < oerDenom u v :=
  Finset.sum_pos (fun i _ => tree_pos hu hv i) Finset.univ_nonempty

private theorem edge_numerator (u v : Fin 4 → ℝ) (i : Fin 4) :
    u i * oerTreeWeight u v i - v i * oerTreeWeight u v (i+1) =
    (∏ j, u j) - ∏ j, v j := by
  fin_cases i <;> simp only [oerTreeWeight, Fin.prod_univ_four] <;> ring!

-- The three adjacent flux differences vanish at stationarity. Expanding
-- the first column of the four-state balance system gives these cofactors.
private theorem stationary_tree_identity (u v z : Fin 4 → ℝ) (hVF : oerVF u v z = 0)
    (i : Fin 4) : z i * oerDenom u v = (∑ j, z j) * oerTreeWeight u v i := by
  have h (j : Fin 4) : oerVF u v z j = 0 := congrFun hVF j
  linear_combination (norm := skip)
    (u (i+1) * (u (i+2) + v (i+2) + u (i+3)) +
      v (i+1) * (v (i+2) + u (i+3)) + u (i+2) * u (i+3)) * h (i+1) +
    ((v i + u (i+1)) * (u (i+2) + v (i+2) + u (i+3)) +
      v (i+1) * (v (i+2) + u (i+3))) * h (i+2) +
    (v i * (v (i+1) + u (i+2) + v (i+2)) + u (i+1) * (u (i+2) + v (i+2)) +
      v (i+1) * v (i+2)) * h (i+3)
  fin_cases i <;> simp only [oerDenom, Fin.sum_univ_four, oerVF, oerEdgeFlux, oerTreeWeight] <;> ring!

theorem oer_king_altman_simplex_and_steady : oer_king_altman_simplex_and_steady_stmt := by
  intro u v hu hv
  have hd := denom_pos hu hv
  have hp (i) : 0 < oerSteady u v i := div_pos (tree_pos hu hv i) hd
  have hs : ∑ i, oerSteady u v i = 1 := by
    simp only [oerSteady, ← Finset.sum_div]
    exact div_self hd.ne'
  have he (i) : oerEdgeFlux u v (oerSteady u v) i = oerNetFlux u v := by
    simp only [oerEdgeFlux, oerSteady, oerNetFlux, ← mul_div_assoc, ← sub_div, edge_numerator]
  refine ⟨⟨hp, hs⟩, ⟨fun i => (hp i).le, hs⟩, he, ?_, ?_⟩
  · funext i
    simp [oerVF, he]
  · intro z hz hVF
    funext i
    apply (eq_div_iff hd.ne').2
    rw [← one_mul (oerTreeWeight u v i), ← hz.2]
    exact stationary_tree_identity u v z hVF i

theorem oer_equilibrium_zero_flux : oer_equilibrium_zero_flux_stmt := by
  intro u v hu hv
  constructor
  · intro heq
    simp [oerNetFlux, heq]
  · intro h
    exact div_pos (sub_pos.mpr h) (denom_pos hu hv)
"""


_REACTOR_STATEMENTS = """-- The two adsorbates are A (0) and I (1).
def reactor_arrhenius_langmuir_bounds_stmt : Prop :=
  ∀ (A Ea R T : ℝ) (K p : Fin 2 → ℝ),
    0 < A → 0 < Ea → 0 < R → 0 < T → (∀ i, 0 < K i) → (∀ i, 0 ≤ p i) →
    0 < arrhenius A Ea R T ∧ arrhenius A Ea R T < A ∧
    ∑ i, competitiveCoverage K p i < 1

def reactorKEff (A Ea R T : ℝ) (K p : Fin 2 → ℝ) (p_ref : ℝ) : ℝ :=
  arrhenius A Ea R T * (K 0 * p_ref / (1 + K 0 * p 0 + K 1 * p 1))

def reactor_pfr_beats_ncstr_stmt : Prop :=
  ∀ (A Ea R T : ℝ) (K p : Fin 2 → ℝ) (p_ref X : ℝ) (N : ℕ),
    0 < A → (∀ i, 0 < K i) → (∀ i, 0 ≤ p i) → 0 < p_ref → X ∈ Set.Ioo 0 1 → 1 ≤ N →
    let kEff := reactorKEff A Ea R T K p p_ref
    0 < kEff ∧ tauPFRFirstOrder kEff X < tauNCSTRFirstOrder kEff N X

def reactor_semenov_runaway_boundary_stmt : Prop :=
  (∀ θ : ℝ, θ * Real.exp (-θ) ≤ semenovCrit) ∧
  (∀ ψ : ℝ, semenovCrit < ψ → ∀ θ : ℝ, θ < ψ * Real.exp θ) ∧
  (∀ ψ : ℝ, ψ = semenovCrit →
    (∀ θ, 0 ≤ semenovResidual ψ θ) ∧
    (∀ θ, ψ * Real.exp θ = θ ↔ θ = 1) ∧ HasDerivAt (semenovResidual ψ) 0 1) ∧
  (∀ ψ : ℝ, 0 < ψ → ψ < semenovCrit →
    ∃ lo ∈ Set.Ioo (0 : ℝ) 1, ∃ hi ∈ Set.Ioi (1 : ℝ), ∀ θ : ℝ,
      (semenovResidual ψ θ = 0 ↔ θ = lo ∨ θ = hi) ∧
      (0 < semenovResidual ψ θ ↔ θ < lo ∨ hi < θ) ∧
      (semenovResidual ψ θ < 0 ↔ lo < θ ∧ θ < hi))
end
"""


_REACTOR_PROOFS = """theorem reactor_arrhenius_langmuir_bounds : reactor_arrhenius_langmuir_bounds_stmt := by
  intro A Ea R T K p hA hEa hR hT hK hp
  refine ⟨arrhenius_pos hA, arrhenius_lt_preExp hA hEa hR hT, ?_⟩
  by_cases h : ∀ i, 0 < p i
  · exact competitiveCoverage_sum_lt_one hK h
  · unfold competitiveCoverage
    rw [← Finset.sum_div]
    have hs : 0 ≤ ∑ i, K i * p i := Finset.sum_nonneg fun i _ => mul_nonneg (hK i).le (hp i)
    exact (div_lt_one (by positivity)).2 (by linarith)

theorem reactor_pfr_beats_ncstr : reactor_pfr_beats_ncstr_stmt := by
  intro A Ea R T K p p_ref X N hA hK hp href hX hN
  have hEff : 0 < reactorKEff A Ea R T K p p_ref :=
    mul_pos (arrhenius_pos hA) (div_pos (mul_pos (hK 0) href)
      (add_pos_of_pos_of_nonneg (add_pos_of_pos_of_nonneg zero_lt_one (mul_nonneg (hK 0).le (hp 0)))
        (mul_nonneg (hK 1).le (hp 1))))
  exact ⟨hEff, tauPFRFirstOrder_lt_tauNCSTRFirstOrder hEff hX hN⟩

theorem reactor_semenov_runaway_boundary : reactor_semenov_runaway_boundary_stmt :=
  ⟨semenov_mul_exp_le, fun _ h => semenov_no_steady_of_gt h,
    fun _ h => semenov_unique_steady_of_eq h, fun _ h hc => semenov_two_steady_of_lt h hc⟩
"""


_OER_IMPORTS = """import ChemPaperLib.SurfaceAndCatalysis.Simplex
import ChemPaperLib.Electrochemistry.ButlerVolmer
import ChemPaperLib.Electrochemistry.NernstEquation"""

_OER_OPEN = """open ChemPaperLib.SurfaceAndCatalysis ChemPaperLib.Electrochemistry
open ChemPaperLib.Kinetics.ArrheniusLaw NernstEquation"""

_REACTOR_IMPORTS = """import ChemPaperLib.SurfaceAndCatalysis.LangmuirIsotherm
import ChemPaperLib.ChemicalEngineering.Reactors"""

_REACTOR_OPEN = """open ChemPaperLib.SurfaceAndCatalysis.LangmuirIsotherm
open ChemPaperLib.Kinetics.ArrheniusLaw ChemPaperLib.ChemicalEngineering.Reactors"""


def render_statement(graph: MechanismGraph, matrices: str, wires: list[str]) -> str:
    family = graph.kinetic_spec.family
    (_, balance_stmt), (_, ports_stmt) = required_theorems_for_mechanism(graph)[:2]
    thermal_energy = (MOLAR_ENTROPY, TEMPERATURE, MOLAR_ENERGY)
    if family == "oer_surface":
        imports, namespaces, statements = _OER_IMPORTS, _OER_OPEN, _OER_STATEMENTS
        identities = ((MOLAR_CHARGE, ELECTRIC_POTENTIAL, MOLAR_ENERGY), thermal_energy)
    elif family == "catalytic_reactor":
        imports, namespaces, statements = _REACTOR_IMPORTS, _REACTOR_OPEN, _REACTOR_STATEMENTS
        identities = ((RECIPROCAL_PRESSURE, PRESSURE, DIMENSIONLESS),
                      (FIRST_ORDER_RATE, TIME_DIM, DIMENSIONLESS), thermal_energy)
    else:
        raise ValueError(f"unsupported mechanism family: {family!r}")
    physical = [f"{a.to_lean_expr()} + {b.to_lean_expr()} = {c.to_lean_expr()}"
                for a, b, c in identities]
    dimensions = " ∧\n  ".join([*wires, *physical])
    return f"""import ChemPaperLib.Foundations.Units
import ChemPaperLib.Foundations.Stoichiometry
import ChemPaperLib.Kinetics.ArrheniusLaw
{imports}
import Mathlib.Algebra.BigOperators.Group.Finset.Basic
import Mathlib.Data.Fin.VecNotation

noncomputable section
open ChemPaperLib.Foundations.Units ChemPaperLib.Foundations.Stoichiometry
{namespaces}

{matrices}

def {balance_stmt} : Prop := ElementBalanced elemMatrix stoichMatrix

def {ports_stmt} : Prop :=
  {dimensions}

{statements}"""


def render_proof(graph: MechanismGraph, module_prefix: str) -> str:
    family = graph.kinetic_spec.family
    (balance, balance_stmt), (ports, ports_stmt) = required_theorems_for_mechanism(graph)[:2]
    if family == "oer_surface":
        namespaces, proofs = _OER_OPEN, _OER_PROOFS
    elif family == "catalytic_reactor":
        namespaces, proofs = _REACTOR_OPEN, _REACTOR_PROOFS
    else:
        raise ValueError(f"unsupported mechanism family: {family!r}")
    return f"""import {module_prefix}Statement
import Mathlib.Tactic.FinCases
import Mathlib.Tactic.LinearCombination

open ChemPaperLib.Foundations.Units
{namespaces}

theorem {balance} : {balance_stmt} := by
  intro e r
  fin_cases e <;> fin_cases r <;> decide

theorem {ports} : {ports_stmt} := by
  unfold {ports_stmt}
  repeat' apply And.intro
  all_goals funext i <;> cases i <;>
    norm_num [base, Pi.add_apply, Pi.smul_apply, Pi.zero_apply]

{proofs}"""
