"""Lean statements and proofs for the four-step OER cycle and catalytic reactor."""

from textwrap import indent

from .certificate import (
    _CYCLE_PROOF, _foundations_open, _surface_header, _surface_open, _site_conservation,
    _site_conservation_proof, _surface_net,
)
from .lean_backend import DEFAULT_V04_BACKEND, import_line, parent_namespaces, qualify_root_namespace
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
  fin_cases i <;> simp only [oerDenom, Fin.sum_univ_four, oerVF, oerEdgeFlux, oerTreeWeight] <;>
    ring!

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

theorem reactor_semenov_runaway_boundary : reactor_semenov_runaway_boundary_stmt := by
  exact ⟨semenov_mul_exp_le, fun _ h => semenov_no_steady_of_gt h,
    fun _ h => semenov_unique_steady_of_eq h, fun _ h hc => semenov_two_steady_of_lt h hc⟩
"""


_OER_MODULES = ("Composition.OpenNetworks", "SurfaceAndCatalysis.Simplex",
                "Electrochemistry.ButlerVolmer", "Electrochemistry.NernstEquation")
_REACTOR_MODULES = ("Composition.WiringDiagrams", "SurfaceAndCatalysis.LangmuirIsotherm",
                    "ChemicalEngineering.Reactors")


def _oer_open(backend):
    parents = parent_namespaces(*_OER_MODULES[1:], backend=backend)
    arrhenius = qualify_root_namespace("Kinetics.ArrheniusLaw", backend=backend)
    return f"open {parents}\nopen {arrhenius} NernstEquation"


def _reactor_open(backend):
    langmuir = qualify_root_namespace("SurfaceAndCatalysis.LangmuirIsotherm", backend=backend)
    arrhenius = qualify_root_namespace("Kinetics.ArrheniusLaw", backend=backend)
    reactors = qualify_root_namespace("ChemicalEngineering.Reactors", backend=backend)
    return f"open {langmuir}\nopen {arrhenius} {reactors}"


_OER_COMPOSITION = f"""open OpenNetworks

def oerCoeff (s : Side) (t p : Fin 4) : ℕ :=
  match s with
  | .input => oerSurfaceNet.input p t
  | .output => oerSurfaceNet.output p t

abbrev oerHalf (offset : Fin 4) : Network (Fin 4) (Fin 4) where
  Place := Fin 4
  Transition := Fin 2
  stoich s t := Finsupp.equivFunOnFinite.symm (oerCoeff s (offset + Fin.castLE (by decide) t))
  inlet := Function.Embedding.refl _
  outlet := Function.Embedding.refl _

abbrev oerFirstHalf := oerHalf 0
abbrev oerSecondHalf := oerHalf 2
abbrev oerJoined := OpenNetworks.compose oerFirstHalf oerSecondHalf

def oer_surface_site_conservation_stmt : Prop :=
  {_site_conservation('oerSurfaceNet')}

-- The open-network coefficients and the Petri-net cycle are parallel claims.
-- This conjunction makes no identification of the two network formalisms.
def oer_open_network_composition_and_cycle_stmt : Prop :=
  (∀ (s : Side) (t : Fin 2 ⊕ Fin 2) (p : Fin 4),
    oerJoined.stoich s t (leftPlace oerFirstHalf oerSecondHalf p) =
      oerCoeff s (t.elim (fun i => (0 : Fin 4) + Fin.castLE (by decide) i)
                         (fun i => (2 : Fin 4) + Fin.castLE (by decide) i)) p) ∧
  CyclicallyRealizable oerSurfaceNet ![1, 1, 1, 1]
"""

_OER_COMPOSITION_PROOFS = f"""open OpenNetworks

theorem oer_surface_site_conservation : oer_surface_site_conservation_stmt := by
{indent(_site_conservation_proof('oerSurfaceNet'), '  ')}

theorem oer_open_network_composition_and_cycle : oer_open_network_composition_and_cycle_stmt := by
  constructor
  · intro s t p
    have h := OpenNetworks.compose_stoich oerFirstHalf oerSecondHalf s
    cases t with
    | inl i => exact (h.1 i p).trans (Finsupp.equivFunOnFinite_symm_apply_apply _ _)
    | inr i =>
      rw [show leftPlace oerFirstHalf oerSecondHalf p = rightPlace oerFirstHalf oerSecondHalf p from
        glue_boundary oerFirstHalf.outlet oerSecondHalf.inlet p]
      exact (h.2 i p).trans (Finsupp.equivFunOnFinite_symm_apply_apply _ _)
  · {indent(_CYCLE_PROOF, "    ").lstrip()}
"""

_WIRING_OPEN = """open WiringDiagrams CategoryTheory
attribute [local instance 2000] Classical.propDecidable"""

_REACTOR_COMPOSITION = f"""-- The active branch uses adsorb_A and surface_isom. The forward projection
-- has no return transition from the inhibited state reached by adsorb_I.
def reactor_surface_site_conservation_and_cycle_stmt : Prop :=
  ({_site_conservation('reactorSurfaceNet')}) ∧
  CyclicallyRealizable reactorSurfaceNet ![1, 0, 1]

{_WIRING_OPEN}

-- Input 0 is k_eff. Outputs 0 and 1 are tau_pfr and tau_ncstr.
abbrev sizingInterface : Interface := ⟨1, 2⟩
abbrev sizingShell : Diagram Unit sizingInterface :=
  fun _ => ⟨sizingInterface, 𝟙 _, 𝟙 _⟩
abbrev sizingBranches : Diagram (Fin 2) (sizingShell ()).box :=
  fun j => ⟨⟨1, 1⟩, singleWire (0 : Fin 1) 0, singleWire 0 j⟩
abbrev sizingSystems : Assignment sizingBranches := fun _ => singleWire 0 0
abbrev sizingPorts : System sizingInterface := .ofRel Set.univ
abbrev shellSystems : Assignment sizingShell := fun _ => sizingPorts
abbrev expandedSizing :=
  eval (substitute sizingShell () sizingBranches)
    (paste sizingShell () sizingBranches shellSystems sizingSystems)

-- Port reachability only. Dimensions and the Semenov boundary have separate theorems.
def reactor_wiring_reachability_stmt : Prop :=
  expandedSizing = WiringDiagrams.eval sizingShell shellSystems ∧
  ∀ y : Fin 2, ((0 : Fin 1), y) ∈ expandedSizing.rel
"""

_REACTOR_COMPOSITION_PROOFS = f"""theorem reactor_surface_site_conservation_and_cycle :
    reactor_surface_site_conservation_and_cycle_stmt := by
  constructor
  · {indent(_site_conservation_proof("reactorSurfaceNet"), "    ").lstrip()}
  · {indent(_CYCLE_PROOF, "    ").lstrip()}

{_WIRING_OPEN}

theorem reactor_wiring_reachability : reactor_wiring_reachability_stmt := by
  have hinner : eval sizingBranches sizingSystems = sizingPorts := by
    apply RelCat.Hom.ext
    ext ⟨x, y⟩
    constructor
    · intro _
      trivial
    · intro _
      exact ⟨y, 0, ⟨@Subsingleton.elim (Fin 1) inferInstance x 0, rfl⟩, 0, ⟨rfl, rfl⟩, rfl, rfl⟩
  have hu : Function.update shellSystems () (eval sizingBranches sizingSystems) = shellSystems := by
    funext i
    cases i
    rw [Function.update_self]
    exact hinner
  have h := WiringDiagrams.eval_substitute sizingShell () sizingBranches shellSystems sizingSystems
  rw [hu] at h
  refine ⟨h, ?_⟩
  rw [show expandedSizing = sizingPorts from h.trans (eval_identity sizingPorts)]
  intro y
  trivial
"""


def render_statement(graph: MechanismGraph, matrices: str, wires: list[str], *, backend=DEFAULT_V04_BACKEND) -> str:
    family = graph.kinetic_spec.family
    (_, balance_stmt), (_, ports_stmt) = required_theorems_for_mechanism(graph)[:2]
    thermal_energy = (MOLAR_ENTROPY, TEMPERATURE, MOLAR_ENERGY)
    if family == "oer_surface":
        modules, namespaces, statements = _OER_MODULES, _oer_open(backend), _OER_STATEMENTS
        net, composition = "oerSurfaceNet", _OER_COMPOSITION
        identities = ((MOLAR_CHARGE, ELECTRIC_POTENTIAL, MOLAR_ENERGY), thermal_energy)
    elif family == "catalytic_reactor":
        modules, namespaces, statements = _REACTOR_MODULES, _reactor_open(backend), _REACTOR_STATEMENTS
        net, composition = "reactorSurfaceNet", _REACTOR_COMPOSITION
        # Bind the named ports of the fixed Lean sizing diagram to this graph.
        driven = {w.target_node for w in graph.wires if w.target_port == w.carrier == "k_eff"}
        if not any(n.node_id in driven and {"tau_pfr", "tau_ncstr"}.issubset(p.name for p in n.outputs)
                   for n in graph.nodes):
            raise ValueError("missing reactor sizing connection from k_eff to tau_pfr and tau_ncstr")
        identities = ((RECIPROCAL_PRESSURE, PRESSURE, DIMENSIONLESS),
                      (FIRST_ORDER_RATE, TIME_DIM, DIMENSIONLESS), thermal_energy)
    else:
        raise ValueError(f"unsupported mechanism family: {family!r}")
    physical = [f"{a.to_lean_expr()} + {b.to_lean_expr()} = {c.to_lean_expr()}"
                for a, b, c in identities]
    dimensions = " ∧\n  ".join([*wires, *physical])
    imports = "\n".join(import_line(module, backend=backend) for module in modules)
    return f"""{_surface_header(backend)}
{import_line("Foundations.Units", backend=backend)}
{import_line("Foundations.Stoichiometry", backend=backend)}
{import_line("Kinetics.ArrheniusLaw", backend=backend)}
{imports}
import Mathlib.Algebra.BigOperators.Group.Finset.Basic
import Mathlib.Data.Fin.VecNotation

noncomputable section
{_foundations_open(backend)}
{namespaces}
{_surface_open(backend, modules[0])}

{matrices}

def {balance_stmt} : Prop := ElementBalanced elemMatrix stoichMatrix

def {ports_stmt} : Prop :=
  {dimensions}

{statements}
{_surface_net(graph, net)}

{composition}
end
"""


def render_proof(graph: MechanismGraph, module_prefix: str, *, backend=DEFAULT_V04_BACKEND) -> str:
    family = graph.kinetic_spec.family
    (balance, balance_stmt), (ports, ports_stmt) = required_theorems_for_mechanism(graph)[:2]
    if family == "oer_surface":
        modules, namespaces, proofs = _OER_MODULES, _oer_open(backend), _OER_PROOFS
        composition = _OER_COMPOSITION_PROOFS
    elif family == "catalytic_reactor":
        modules, namespaces, proofs = _REACTOR_MODULES, _reactor_open(backend), _REACTOR_PROOFS
        composition = _REACTOR_COMPOSITION_PROOFS
    else:
        raise ValueError(f"unsupported mechanism family: {family!r}")
    return f"""import {module_prefix}Statement
import Mathlib.Tactic.FinCases
import Mathlib.Tactic.LinearCombination

open {qualify_root_namespace("Foundations.Units", backend=backend)}
{namespaces}
{_surface_open(backend, modules[0])}

theorem {balance} : {balance_stmt} := by
  intro e r
  fin_cases e <;> fin_cases r <;> decide

theorem {ports} : {ports_stmt} := by
  unfold {ports_stmt}
  repeat' apply And.intro
  all_goals
    funext i
    cases i <;> norm_num [base, Pi.add_apply, Pi.smul_apply, Pi.zero_apply]

{proofs}
{composition}"""
