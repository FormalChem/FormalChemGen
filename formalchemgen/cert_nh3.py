"""Graph-bound NH3 certificates and optional conditional Tier B witnesses."""

import json
from pathlib import Path
import tempfile
from textwrap import indent

import z3

from . import nh3_electro_models as electro
from . import nh3_thermal_models as thermal
from .certificate import (
    _foundations_open, _lean_run, _matrix, _surface_open, preflight_lean_env, resolve_formalchem_root,
)
from .intervals import RatInterval
from .lean_backend import (
    DEFAULT_V04_BACKEND, NH3_ALLOWED_LOGICAL_MODULES, extract_logical_module,
    import_line, parent_namespaces, qualify_root_namespace,
)
from .schema import (
    ELECTRIC_POTENTIAL, MOLAR_CHARGE, MOLAR_ENERGY, MOLAR_ENTROPY, TEMPERATURE,
    required_theorems_for_mechanism,
)


# Architecture v2.1, Table 0.4. Only import the subset needed by this graph.
ALLOWED_MODULES = frozenset(
    DEFAULT_V04_BACKEND.qualify_module(module) for module in NH3_ALLOWED_LOGICAL_MODULES
)


def _nh3_import(module, backend):
    line = import_line(module, backend=backend, allowed=NH3_ALLOWED_LOGICAL_MODULES)
    if extract_logical_module(line) not in NH3_ALLOWED_LOGICAL_MODULES:
        raise ValueError(f"unapproved NH3 import: {line}")
    return line


def _imports(is_thermal, mvk, backend):
    modules = ["Composition.PetriNet", "Composition.PlaceInvariants", "Composition.TInvariants",
               "Foundations.Stoichiometry", "Foundations.Units", "SurfaceAndCatalysis.Simplex"]
    if is_thermal:
        modules.extend(["Kinetics.ArrheniusLaw", "SurfaceAndCatalysis.FowlerGuggenheim"])
        if mvk:
            modules.append("SurfaceAndCatalysis.MarsVanKrevelen")
    else:
        modules.extend(["Electrochemistry.ButlerVolmer", "Electrochemistry.NernstEquation"])
    return "\n".join(_nh3_import(module, backend) for module in modules)


def _open(spec, backend):
    surface = ["SurfaceAndCatalysis.Simplex"]
    if spec.family == "nh3_thermal":
        surface.append("SurfaceAndCatalysis.FowlerGuggenheim")
        if spec.site_pool_layout == "metal_lattice_mvk":
            surface.append("SurfaceAndCatalysis.MarsVanKrevelen")
        extra = qualify_root_namespace("Kinetics.ArrheniusLaw", backend=backend) + " FowlerGuggenheim"
    else:
        parents = parent_namespaces("Electrochemistry.ButlerVolmer", "Electrochemistry.NernstEquation", backend=backend)
        extra = parents + " NernstEquation"
    return f"""{_surface_open(backend)}
{_foundations_open(backend)}
open {parent_namespaces(*surface, backend=backend)}
open {extra}"""


def _vector(values):
    return "![" + ", ".join(map(str, values)) + "]"


def ammonia_cycle(graph):
    """Solve the full integer balance. A surface T-invariant alone admits HER."""
    names = [s.name for s in graph.species]
    target = {"N2": -1, "NH3": 2}
    if graph.kinetic_spec.family == "nh3_thermal":
        target["H2"] = -3
    else:
        target.update(e_minus=-6, H_plus=-6)
    steps = graph.all_reactions()
    if not steps or not target.keys() <= set(names):
        raise ValueError("missing species or steps for ammonia main cycle")
    inputs = [[r.reactant_map().get(s, 0) for r in steps] for s in names]
    outputs = [[r.product_map().get(s, 0) for r in steps] for s in names]
    net = tuple(target.get(s, 0) for s in names)
    ctx = z3.Context()
    counts = [z3.Int(f"f{i}", ctx) for i in range(len(steps))]
    solver = z3.Optimize(ctx=ctx)
    solver.add(*(x >= 0 for x in counts))
    for ins, outs, change in zip(inputs, outputs, net, strict=True):
        solver.add(z3.Sum([(b-a)*x for a, b, x in zip(ins, outs, counts)]) == change)
    if "e_minus" in target:
        solver.add(z3.Sum([a*x for a, x in zip(inputs[names.index("e_minus")], counts)]) == 6)
    # A lexicographic tie-break also fixes the selected parallel cleavage branch.
    solver.minimize(z3.Sum(counts))
    for x in counts:
        solver.minimize(x)
    if solver.check() != z3.sat:
        raise ValueError("no full-species ammonia main cycle")
    model = solver.model()
    return tuple(model[x].as_long() for x in counts), net, inputs, outputs


def _network(graph):
    counts, net, inputs, outputs = ammonia_cycle(graph)
    pools = thermal.site_pools(graph)
    surface = graph.surface_species
    names = [s.name for s in graph.species]
    n, t = len(surface), len(counts)
    defs = f"""def fullNet : Net (Fin {len(net)}) (Fin {t}) where
  input := {_matrix(inputs)}
  output := {_matrix(outputs)}
def surfacePlace : Fin {n} → Fin {len(net)} := {_vector(names.index(s) for s in surface)}
def internalNet : Net (Fin {n}) (Fin {t}) where
  input := fun p t => fullNet.input (surfacePlace p) t
  output := fun p t => fullNet.output (surfacePlace p) t
def counts : Fin {t} → ℕ := {_vector(counts)}
def flux : Fin {t} → ℤ := fun i => counts i
"""
    for i, pool in enumerate(pools):
        weights = _vector(int(s in pool) for s in surface)
        defs += f"def w{i} : Fin {n} → ℤ := {weights}\n"
    site = "IsPInvariant internalNet w0 ∧ w0 ≠ 0"
    site_proof = f"""constructor
· funext t
  fin_cases t <;> decide
· exact fun h => absurd (congrFun h {surface.index(pools[0][0])}) (by decide)"""
    if len(pools) == 2:
        site = ("IsPInvariant internalNet w0 ∧ IsPInvariant internalNet w1 ∧ "
                "LinearIndependent ℤ ![w0, w1]")
        site_proof = f"""refine ⟨?_, ?_, ?_⟩
· funext t
  fin_cases t <;> decide
· funext t
  fin_cases t <;> decide
· rw [Fintype.linearIndependent_iff]
  intro g h i
  rw [Fin.sum_univ_two] at h
  fin_cases i
  · simpa [w0, w1] using congrFun h {surface.index(pools[0][0])}
  · simpa [w0, w1] using congrFun h {surface.index(pools[1][0])}"""
    cycle = f"""flux ≠ 0 ∧ IsTInvariant internalNet flux ∧ CyclicallyRealizable internalNet counts ∧
(incidence fullNet).mulVec flux = {_vector(net)}"""
    electron = graph.kinetic_spec.family == "nh3_electro"
    if electron:
        cycle += f" ∧ fullNet.input.mulVec counts {names.index('e_minus')} = 6"
    cycle_proof = f"""have ht : IsTInvariant internalNet flux := by
  funext p
  fin_cases p <;> decide
refine ⟨fun h => absurd (congrFun h {next(i for i, v in enumerate(counts) if v)}) (by decide), ht,
  (cyclicallyRealizable_iff counts).mpr ht, ?_{', by decide' if electron else ''}⟩
funext p
fin_cases p <;> decide"""
    return defs, (site, site_proof), (cycle, cycle_proof)


_THERMAL_POS = ("""∀ A E R T P logPhi : ℝ, 0 < A → 0 < R → 0 < T → 0 < P →
  0 < arrhenius A E R T ∧ 0 < P * Real.exp logPhi""",
"""intro A E R T P logPhi hA _ _ hP
exact ⟨arrhenius_pos hA, mul_pos hP (Real.exp_pos _)⟩""")

_ELECTRO_POS = ("""∀ R T F k α η : ℝ, 0 < R → 0 < T → 0 < F → 0 < k →
  0 < nernstSlope R T 1 F ∧ 0 < bvForward k α (F/(R*T)) (-η)""",
"""intro R T F k α η hR hT hF hk
exact ⟨nernst_slope_pos hR hT (by norm_num) hF, bvForward_pos hk ..⟩""")

_SIMPLEX = """(∀ (n : ℕ) (θ : Fin n → ℝ), ReducedClosedSimplex θ →
  ClosedSimplex _ (withVacancy θ)) ∧
"""
_THERMAL_RANGE = (_SIMPLEX + """∀ a : ℝ, -4 ≤ a → StrictMonoOn (logActivity a) (Set.Ioo 0 1)""",
"""exact ⟨fun _ θ => (withVacancy_closed_iff θ).2, fun a => (strictMonoOn_iff a).2⟩""")

_ELECTRO_RANGE = (_SIMPLEX + """∀ j side : ℝ, 0 ≤ j → 0 ≤ side → j / (j + side) ∈ Set.Icc (0 : ℝ) 1""",
"""refine ⟨fun _ θ => (withVacancy_closed_iff θ).2, ?_⟩
intro j side hj hs
rcases hj.eq_or_lt with h | h
· simp [← h]
exact ⟨by positivity, (div_le_one (by positivity)).2 (by linarith)⟩""")


def _weak_nitrogen(kind):
    # Orders in the dilute-N, ideal-gas reduction only. In the full 2D
    # system, clearing a nitrogen-rich surface can reverse the sign.
    m, power, sites = {
        thermal.PURE: (0, 0, 2), thermal.PARALLEL: (0, 0, 2),
        thermal.ASSISTED: (1, 1, 2), thermal.DISTAL: (3, 1, 2),
        thermal.ALTERNATING: (4, 2, 3),
    }[kind]
    ceiling = ("0", "1/2", "", "3/2", "2")[m]
    penalty = ("b", "a+b", "2*a+b")[power]
    # The precursor contributes one explicit H2 in the two associative laws.
    explicit = (m-power)//2
    defs = f"""-- Forward order only (net order at Q = 0). Weak N, negligible precursor coverage, v = 1-h.
def weakNBeta (h a b : ℝ) : ℝ :=
  {explicit} + ({power} - {sites}*h - b*h*(1-h)) / (2*(1+a*h*(1-h)))
"""
    return defs, (f"""∀ h a b : ℝ, 0 < h → h < 1 → 0 ≤ a → 0 ≤ {penalty} →
  weakNBeta h a b < {ceiling}""",
f"""intro h a b hh hu ha hb
have hv := sub_pos.mpr hu
have hd : 0 < 2*(1+a*h*(1-h)) := by positivity
unfold weakNBeta
rw [← lt_sub_iff_add_lt', div_lt_iff₀ hd]
linarith [mul_pos hh (show 0 < {sites} + ({penalty})*(1-h) from
  add_pos_of_pos_of_nonneg (by norm_num) (mul_nonneg hb hv.le))]""")


def _mvk(spec, kind):
    m = int(kind == thermal.VACANCY)
    defs = """-- Forward orders. The same ideal-gas net correction cancels in beta + 3/2 gamma
-- and in differences between branches at a common thermodynamic state.
def betaV (ν v : ℝ) := 3*ν/2*(1-v)
def gammaV (ν v : ℝ) := -ν*(1-v)
def beta (m ν v b : ℝ) := m/2 + betaV ν v + b
def gamma (ν v g : ℝ) := gammaV ν v + g
"""
    stmt = f"""(∀ z : ℝ, 0 < z → MarsVanKrevelen.steadyOx 1 z ∈ Set.Ioo (0 : ℝ) 1) ∧
(∀ v : ℝ, 0 < v → v < 1 →
  betaV 1 v ∈ Set.Ioo (0 : ℝ) (3/2) ∧ gammaV 1 v ∈ Set.Ioo (-1 : ℝ) 0 ∧
  betaV 2 v ∈ Set.Ioo (0 : ℝ) 3 ∧ gammaV 2 v ∈ Set.Ioo (-2 : ℝ) 0) ∧
(∀ ν v b g : ℝ, beta {m} ν v b + 3/2 * gamma ν v g = {m}/2 + b + 3/2*g) ∧
(∀ ν v₁ v₂ b g : ℝ, beta 0 ν v₁ b = beta 1 ν v₂ b →
  gamma ν v₂ g - gamma ν v₁ g = 1/3)"""
    proof = """refine ⟨?_, ?_, ?_, ?_⟩
· intro z hz
  unfold MarsVanKrevelen.steadyOx
  exact ⟨by positivity, (div_lt_one (by positivity)).2 (by linarith)⟩
· intro v hp hu
  simp only [betaV, gammaV, Set.mem_Ioo]
  exact ⟨⟨by linarith, by linarith⟩, ⟨by linarith, by linarith⟩,
    ⟨by linarith, by linarith⟩, ⟨by linarith, by linarith⟩⟩
· intros
  unfold beta gamma betaV gammaV
  ring
· intro ν v₁ v₂ b g he
  unfold beta betaV at he
  unfold gamma gammaV
  linarith"""
    if spec.vacancy_pinned:
        hydrogen = " * Real.sqrt p" if m else ""
        limit = "0" if m else "η*k*f*v^" + str(spec.vacancy_order)
        defs += f"""def nier (η k f v p : ℝ) := η*k*f*v^{spec.vacancy_order}{hydrogen}
"""
        stmt = f"""({stmt}) ∧
∀ η k f v : ℝ, 0 < η → 0 < k → 0 < f → 0 < v →
  Filter.Tendsto (nier η k f v) (nhdsWithin 0 (Set.Ioi 0)) (nhds ({limit})) ∧
  {'nier η k f v 0 = 0' if m else '0 < nier η k f v 0'}"""
        proof = "constructor\n· " + indent(proof, "  ").lstrip() + """
· intro η k f v hη hk hf hv
  have hc : Continuous (nier η k f v) := by unfold nier; fun_prop
  constructor
  · simpa [nier] using (hc.continuousWithinAt (x := 0) (s := Set.Ioi 0)).tendsto
  · """ + ("simp [nier]" if m else "unfold nier; positivity")
    return defs, (stmt, proof)


_ELECTRIDE = ("""(∀ x y : ℝ, 0 ≤ x → x < y → x/(1+x) < y/(1+y)) ∧
∃ h v n u s K φ : ℝ, 0 < h ∧ 0 < v ∧ 0 < n ∧ 0 < u ∧ 0 < s ∧ 0 < K ∧
  h+v+n+u = 1 ∧ h * Real.exp (0*h) = s*v ∧
  φ = K*s/(1+K*s) ∧ 0 < φ ∧ φ < 1 ∧ 1/2 < (1-φ)/2 + (2-3*h)/(2*(1+0*h*(1-h)))""",
"""constructor
· intro x y hx h
  rw [div_lt_div_iff₀ (by linarith) (by linarith)]
  nlinarith
· refine ⟨1/5, 2/5, 1/5, 1/5, 1/2, 2, 1/2, ?_⟩
  norm_num""")

_AQUEOUS = ("""∀ j k c ε : ℝ, 0 < j → 0 < k → 0 < c → 0 < ε →
  j*(1-ε)/(ε*k) < c → j/(j+k*c) < ε""",
"""intro j k c ε hj hk hc he h
rw [div_lt_iff₀ (by positivity)] at h ⊢
linarith""")

# Without stored Li, the NRR current cannot exceed the deposition current.
_BULK = ("""(∀ U E jDep jN side : ℝ, E < U → (0 < jDep → U ≤ E) →
  0 ≤ jN → jN ≤ jDep → jN = 0 ∧ jN/(jN+side) = 0) ∧
(∀ jN jLoss : ℚ, 0 < jN → (8/100)*jN ≤ jLoss →
  jN/(jN+jLoss) ≤ 25/27 ∧ (25/27 : ℚ) < 94/100)""",
"""constructor
· intro U E jDep jN side hu hdep hn hbalance
  have hd : jDep ≤ 0 := not_lt.mp fun h => (not_le.mpr hu) (hdep h)
  have hz : jN = 0 := le_antisymm (hbalance.trans hd) hn
  exact ⟨hz, by simp [hz]⟩
· intro jN jLoss hn hl
  have hd : 0 < jN+jLoss := by linarith
  exact ⟨(div_le_iff₀ hd).2 (by linarith), by norm_num⟩""")

_ALLOY = ("""∀ R T F a E k supply side : ℝ, 0 < R → 0 < T → 0 < F → 0 < a → a < 1 →
  0 < k → 0 < supply → 0 ≤ side →
  let shift := R*T/F * Real.log (1/a)
  0 < shift ∧ ∃ U : ℝ, E < U ∧ U < E+shift ∧ 0 < (k*supply)/(k*supply+side)""",
"""intro R T F a E k supply side hR hT hF ha hu hk hsup hs shift
have hl := Real.log_pos ((lt_div_iff₀ ha).2 (show 1*a < 1 by simpa using hu))
have hp : 0 < shift := mul_pos (by positivity) hl
exact ⟨hp, E+shift/2, by linarith, by linarith, by positivity⟩""")

_LIH = ("""∀ rN rH loss side : ℝ, 0 < rN → 0 < rH → 0 < loss → loss ≤ 1 → 0 ≤ side →
  let j := 3*rN
  let d := 2*rH
  j/(j+loss*d+side) ≤ j/(j+loss*d) ∧ j/(j+loss*d) < 1 ∧
  ∀ x y : ℝ, 0 < x → x < y → 1/(1+loss*y) < 1/(1+loss*x)""",
"""intro rN rH loss side hn hh hl _ hs j d
have hj : 0 < j := by unfold j; positivity
have hd : 0 < d := by unfold d; positivity
refine ⟨div_le_div_of_nonneg_left hj.le (by positivity) (by linarith),
  (div_lt_one (by positivity)).2 (by linarith [mul_pos hl hd]), ?_⟩
intro x y hx h
exact one_div_lt_one_div_of_lt (by positivity) (by linarith [mul_lt_mul_of_pos_left h hl])""")


def _electro_law(kind):
    """Keep the original conditional bounds and bind the new flux reduction."""
    if kind in (electro.ASSOCIATIVE, electro.DISSOCIATIVE):
        base = _AQUEOUS
        # x is proton activity times the cathodic nitrogen BV factor.
        expr = "k*a*x" if kind == electro.ASSOCIATIVE else "k*a*x/(a+x)"
        defs = f"def aqueousCycles (k a x : ℝ) := {expr}\n"
        stmt = """∀ k a x : ℝ, 0 < k → 0 < a → 0 < x →
  aqueousCycles k a 0 = 0 ∧ 0 < aqueousCycles k a x"""
        proof = """intro k a x hk ha hx
unfold aqueousCycles
exact ⟨by simp, by positivity⟩"""
    else:
        base = {electro.ALLOY: _ALLOY, electro.BULK: _BULK, electro.LIH: _LIH}[kind]
        defs = """-- n and h include the BV and adsorption coefficients, n includes N2 activity.
def seiCommon (e c KH KN a : ℝ) := c*e/(1 + KH*c*e + KN*a)
def ammoniaFlux (n e c KH KN a : ℝ) := 2*n*seiCommon e c KH KN a
def hydrogenFlux (h e c KH KN a : ℝ) := h*c*e*seiCommon e c KH KN a
"""
        stmt = """∀ n h e c KH KN a : ℝ, 0 < n → 0 < h → 0 < e → 0 < c →
  0 < KH → 0 < KN → 0 < a →
  ammoniaFlux n e 0 KH KN a = 0 ∧ hydrogenFlux h e 0 KH KN a = 0 ∧
  0 < ammoniaFlux n e c KH KN a ∧ 0 < hydrogenFlux h e c KH KN a"""
        proof = """intro n h e c KH KN a hn hh he hc hKH hKN ha
unfold ammoniaFlux hydrogenFlux seiCommon
exact ⟨by simp, by simp, by positivity, by positivity⟩"""
    return defs, (f"({base[0]}) ∧\n({stmt})",
                  "constructor\n· " + indent(base[1], "  ").lstrip() + "\n· " + indent(proof, "  ").lstrip())


def _structural_law(graph):
    spec = graph.kinetic_spec
    if spec.family == "nh3_thermal":
        kind = thermal.parent_kind(spec)
        thermal._parameter_box(graph, None, thermal._steps(kind), thermal._bounds(spec))
        if kind in (thermal.DIRECT, thermal.VACANCY):
            return _mvk(spec, kind)
        if kind == thermal.ELECTRIDE:
            return "", _ELECTRIDE
        return _weak_nitrogen(kind)
    kind = electro._ALIASES.get(spec.mechanism_kind, spec.mechanism_kind)
    thermal._parameter_box(graph, None, electro._steps(kind), electro._bounds(spec))
    return _electro_law(kind)


def _claims(graph, matrices, wires):
    is_thermal = graph.kinetic_spec.family == "nh3_thermal"
    network, invariant, cycle = _network(graph)
    defs, law = _structural_law(graph)
    identities = [(MOLAR_ENTROPY, TEMPERATURE, MOLAR_ENERGY)]
    if not is_thermal:
        identities.append((MOLAR_CHARGE, ELECTRIC_POTENTIAL, MOLAR_ENERGY))
    physical = [f"{x.to_lean_expr()} + {y.to_lean_expr()} = {z.to_lean_expr()}" for x, y, z in identities]
    balance = ("ElementBalanced elemMatrix stoichMatrix", "intro e r\nfin_cases e <;> fin_cases r <;> decide")
    ports = (" ∧\n".join([*wires, *physical]), """repeat' apply And.intro
all_goals
  funext i
  cases i <;> norm_num [base, Pi.add_apply, Pi.smul_apply, Pi.zero_apply]""")
    return matrices + "\n" + network + defs, (
        balance, ports, _THERMAL_POS if is_thermal else _ELECTRO_POS,
        _THERMAL_RANGE if is_thermal else _ELECTRO_RANGE, invariant, cycle, law,
    )


def render_statement(graph, matrices, wires, *, backend=DEFAULT_V04_BACKEND):
    spec = graph.kinetic_spec
    is_thermal = spec.family == "nh3_thermal"
    defs, claims = _claims(graph, matrices, wires)
    statements = "\n\n".join(f"def {name} : Prop :=\n{indent(stmt, '  ')}"
                             for (_, name), (stmt, _) in zip(required_theorems_for_mechanism(graph), claims, strict=True))
    return f"""{_imports(is_thermal, spec.site_pool_layout == 'metal_lattice_mvk', backend)}
import Mathlib.Data.Fin.VecNotation

noncomputable section
{_open(spec, backend)}

-- {spec.mechanism_kind}, full parent: {thermal.parent_kind(spec)}
{defs}
{statements}
end
"""


def render_proof(graph, module_prefix, *, backend=DEFAULT_V04_BACKEND):
    _, claims = _claims(graph, "", [])
    proofs = []
    for (name, statement), (_, proof) in zip(required_theorems_for_mechanism(graph), claims, strict=True):
        header = f"theorem {name} : {statement} := by"
        if len(header) > 100:
            header = f"theorem {name} :\n    {statement} := by"
        proofs.append("set_option maxHeartbeats 2000000 in\n"
                      "-- Keep the certificate elaboration budget as the reaction graph grows.\n"
                      f"{header}\n  unfold {statement}\n{indent(proof, '  ')}\n"
                      f"#print axioms {name}\n")
    return f"""import {module_prefix}
import Mathlib.Tactic.FinCases

{_open(graph.kinetic_spec, backend)}

""" + "\n".join(proofs)


def verify_disjointness_lean_witness(envelopes, observation: RatInterval, output_path=None, *,
                                     formalchem_root=None):
    """Check rational endpoints and conditional exclusion, never Python interval arithmetic."""
    boxes = (envelopes,) if isinstance(envelopes, RatInterval) else tuple(envelopes)
    if not boxes or not all(isinstance(b, RatInterval) and b.is_disjoint(observation) for b in boxes):
        raise ValueError("expected nonempty closed envelopes disjoint from the observation")
    root = resolve_formalchem_root(formalchem_root)
    if output_path is not None:
        path = Path(output_path)
        if path.resolve().is_relative_to(root) or path.suffix != ".lean":
            raise ValueError("expected a .lean destination outside FormalChem")
    env = preflight_lean_env(root)
    n = len(boxes)
    source = f"""import Mathlib.Data.Fin.VecNotation
import Mathlib.Tactic.FinCases
{_nh3_import("SurfaceAndCatalysis.FowlerGuggenheim", env["backend"])}

-- Tier B_rational_disjointness_witness
-- External premises: Tier A python_interval coverage and model enclosures.
def L : Fin {n} → ℚ := {_vector(x.lower for x in boxes)}
def H : Fin {n} → ℚ := {_vector(x.upper for x in boxes)}
def yLo : ℚ := {observation.lower}
def yHi : ℚ := {observation.upper}

theorem box_exclusion {{P : Type*}} (domain : Set P) (box : Fin {n} → Set P) (model : P → ℝ)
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
"""
    with tempfile.TemporaryDirectory() as tmp:
        run = _lean_run(env, Path(tmp), ["--json", "--stdin"], source)
    messages = [json.loads(line) for line in run.stdout.splitlines() if line]
    header = "'box_exclusion' depends on axioms: ["
    audit = [m["data"] for m in messages if m.get("severity") == "information"]
    if run.returncode or len(audit) != 1 or not audit[0].startswith(header) or not audit[0].endswith("]"):
        raise ValueError("Lean witness verification failed: " + run.stdout + run.stderr)
    axioms = sorted(a.strip() for a in audit[0][len(header):-1].split(","))
    if not set(axioms) <= {"propext", "Classical.choice", "Quot.sound"}:
        raise ValueError(f"unexpected witness axioms: {axioms}")
    if output_path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / path.name
            staged.write_text(source, encoding="utf-8")
            staged.replace(path)
    return dict(tier="B_rational_disjointness_witness", status="verified", axioms=axioms,
                external_premises={"tier": "A", "checker_backend": "python_interval",
                                   "assumptions": ["cover", "enclose"]}, box_count=n)
