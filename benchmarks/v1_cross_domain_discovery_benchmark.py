"""Discover six independently specified topologies, then certify the discovered systems."""
from fractions import Fraction as F
import math
from pathlib import Path
import tempfile

import formalchemgen as f
from benchmarks.v1_kernel_security_benchmark import benchmark_cli, check


def topology(catalog, nodes, edges):
    return f.seed_system("candidate", "cross_domain", {k: catalog.get(m) for k, m in nodes.items()},
                         [f.Wire(*edge, "scalar") for edge in edges])


def families():
    yield ("transport", dict(film="membrane_conductance", sink="smoluchowski", junction="series_uptake",
                             fluid="stokes_einstein"),
           [("film", "conductance", "junction", "film"), ("sink", "conductance", "junction", "particle"),
            ("fluid", "diffusivity", "sink", "diffusivity")],
           "sink", "collins_kimball", "stokes_einstein", ("stokes_einstein", "diffusivity", "film", "diffusivity"))
    yield ("electrode", dict(potential="nernst", slope="tafel_slope", barrier="tafel_activation_barrier", rate="eyring"),
           [("potential", "potential", "barrier", "equilibrium"), ("slope", "slope", "barrier", "slope"),
            ("barrier", "barrier", "rate", "barrier")],
           "rate", "arrhenius", "chemical_equilibrium", ("chemical_equilibrium", "Q", "potential", "Q"))
    yield ("binding", dict(decay="first_order_decay", occupancy="adair_2site"),
           [("decay", "activity", "occupancy", "activity")], "occupancy", "adair_1site",
           "perrin_mixture", ("occupancy", "coverage", "perrin_mixture", "coverage"))


def discovered(catalog, family):
    label, nodes, edges, slot, alternate, extension, wire = family
    seed = topology(catalog, nodes, edges)
    archive = {}
    class Archive(f.StructuralEvaluator):
        def evaluate(self, system):
            archive.setdefault(system.structural_sha256(), system)
            return super().evaluate(system)
    run = f.run_discovery((seed,), catalog, proposer=f.RuleBasedProposer(), evaluator=Archive(),
                          objective_directions=(("coverage", "maximize"), ("complexity", "minimize")),
                          budget=f.DiscoveryBudget(max_rounds=2, max_candidates=180), verify_certificates=False)
    results = []
    for mid in (nodes[slot], alternate):
        expected = topology(catalog, nodes | {slot: mid, extension: extension}, [*edges, wire])
        key = expected.structural_sha256()
        check(key in archive and key != seed.structural_sha256(), (label, mid, run.stop_reason, len(archive)))
        actual = archive[key]
        check(len({m.domain_tag for _, m in actual.nodes}) >= 3, actual.name)
        results.append(actual)
    check(any(s.lineage.op_kind == "substitution" for s in archive.values()), "missing substitution")
    return results


# Compact constructors for the frozen Lean AST. All expressions below are typed IR.
R = f.LeanConst("Real")
Z, O, TWO = map(f.LeanRat, (0, 1, 2))
V, B = f.LeanVar, f.LeanBinOp


def app(fn, *args):
    return f.LeanApp(f.LeanConst(fn) if isinstance(fn, str) else fn, args)


def forall(names, body):
    return f.LeanForall(tuple((name, R) for name in names.split()), body)


def chain(op, *xs):
    result = xs[-1]
    for x in reversed(xs[:-1]):
        result = B(op, x, result)
    return result


def pos(x):
    return B("<", Z, x)


def mul(*xs):
    result = xs[0]
    for x in xs[1:]:
        result = B("*", result, x)
    return result


def transport_obligations():
    a, b, c, feed, x, y = map(V, ("a", "b", "c", "feed", "x", "y"))
    def concentration(v, resistance):
        return B("/", mul(feed, B("+", mul(b, v), resistance)), B("+", mul(B("+", a, b), v), resistance))
    monotone = forall("a b c feed x y", chain("→", *map(pos, (a, b, c, feed, x)), B("<", x, y),
                                               B("<", concentration(y, c), concentration(x, c))))
    limit = forall("a b feed x", chain("→", *map(pos, (a, b, feed, x)),
                   B("=", concentration(x, Z), B("/", mul(feed, b), B("+", a, b)))))
    module = ("ChemicalEngineering.FickDiffusion",)
    return (f.ProofObligation("viscosity", "interface_decreases", monotone, "emergent_auto", "algebra", module,
                ("intro a b c feed x y ha hb hc hf hx hxy", "have hy : 0 < y := lt_trans hx hxy",
                 "apply (div_lt_div_iff₀ (by positivity) (by positivity)).2",
                 "nlinarith [mul_pos (mul_pos (mul_pos hf ha) hc) (sub_pos.mpr hxy)]")),
            f.ProofObligation("perfect", "perfect_absorption", limit, "emergent_auto", "algebra", module,
                ("intro a b feed x ha hb hf hx", "field_simp", "ring")))


def electrode_obligation():
    # The full log-rate derivative at fixed applied potential; the result contains no log Q.
    temp, gas, charge, alpha, q, energy, voltage, trans, kb, h, ref = map(
        V, "temp gas charge alpha q energy voltage trans kb h ref".split())
    def barrier(t):
        eta = B("+", voltage, mul(B("/", mul(gas, t), charge), app("Real.log", q)))
        return B("-", energy, mul(alpha, charge, eta))
    t = V("t")
    # z=0,m=1 gives the Eyring prefactor; z=1,m=0 gives a constant Arrhenius prefactor.
    m, z = V("m"), V("z")
    def prefactor(t):
        return B("+", z, mul(m, t))
    ratio = B("/", mul(B("/", mul(trans, kb, prefactor(t)), h),
                        app("Real.exp", B("/", B("-", Z, barrier(t)), mul(gas, t)))), ref)
    rate = f.LeanLam((("t", R),), app("Real.log", ratio))
    slope = B("+", B("/", m, prefactor(temp)), B("/", B("-", energy, mul(alpha, charge, voltage)),
              mul(gas, B("^", temp, TWO))))
    hyps = [*map(pos, (temp, gas, charge, alpha, q, energy, trans, kb, h, ref)), B("<", alpha, O), pos(barrier(temp)), pos(prefactor(temp))]
    stmt = forall("temp gas charge alpha q energy voltage trans kb h ref m z", chain("→", *hyps,
                  app("HasDerivAt", rate, slope, temp)))
    return f.ProofObligation("temperature", "fixed_potential_derivative", stmt, "emergent_ref", "analysis",
                             ("Electrochemistry.NernstEquation", "Kinetics.TransitionStateTheory"))


def binding_obligation():
    beta, s, free, bound, k, c, t = map(V, "beta s free bound k c t".split())
    x = app(c, t)
    sx = mul(s, x)
    s2x2 = mul(B("^", s, TWO), B("^", x, TWO))
    one = B("/", sx, B("+", O, sx))
    two = B("/", B("+", mul(beta, x), mul(TWO, B("^", s, TWO), B("^", x, TWO))),
            mul(TWO, B("+", B("+", O, mul(beta, x)), s2x2)))
    def readout(occ):
        return B("+", free, mul(occ, B("-", bound, free)))
    delta = V("delta")
    star = V("star")
    value = app(delta, t)
    claims = chain("∧", pos(star), B("=", app(delta, star), Z),
                   forall("t", B("↔", B("=", value, Z), B("=", t, star))),
                   forall("t", B("→", B("<", t, star), pos(value))),
                   forall("t", B("→", B("<", star, t), B("<", value, Z))), f.LeanTendstoAtTop(delta, Z))
    body = f.LeanLet("delta", f.LeanLam((("t", R),), B("-", readout(two), readout(one))),
                     f.LeanLet("star", B("/", app("Real.log", mul(s, app(c, Z))), k), claims))
    mod = "Kinetics.FirstOrderRateLaws"
    stmt = forall("beta s free bound k", f.LeanForall((("c", B("→", R, R)),), chain("→",
            app("Chemlib." + mod + ".IsSolution", k, c), pos(k), pos(app(c, Z)), pos(s), pos(beta),
            B("<", beta, mul(TWO, s)), B("<", free, bound), B("<", O, mul(s, app(c, Z))), body)))
    return f.ProofObligation("crossing", "bench3_unique_zero_and_sign", stmt, "emergent_ref", "analysis",
                ("Biochemistry.ProteinLigandBindingAdair", mod, "SpectroscopyAndPhotochemistry.FluorescenceAnisotropy"))


BINDING_LEMMAS = """open Chemlib.Biochemistry.ProteinLigandBindingAdair
open Chemlib.Kinetics.FirstOrderRateLaws
open Chemlib.SpectroscopyAndPhotochemistry.FluorescenceAnisotropy
open Filter Topology

noncomputable def occ2 (β₁ s x : ℝ) : ℝ :=
  (β₁ * x + 2 * s ^ 2 * x ^ 2) / (2 * (1 + β₁ * x + s ^ 2 * x ^ 2))

noncomputable def occ1 (s x : ℝ) : ℝ :=
  (s * x) / (1 + s * x)

noncomputable def deltaAnisotropy (β₁ s r_f r_b : ℝ) (c : ℝ → ℝ) (t : ℝ) : ℝ :=
  (r_f + occ2 β₁ s (c t) * (r_b - r_f)) - (r_f + occ1 s (c t) * (r_b - r_f))

lemma occ2_sub_occ1 {β₁ s x : ℝ} (hβ1 : 0 < β₁) (hs : 0 < s) (hx : 0 < x) :
    occ2 β₁ s x - occ1 s x =
    (2 * s - β₁) * x * (s * x - 1) / (2 * (1 + β₁ * x + s ^ 2 * x ^ 2) * (1 + s * x)) := by
  unfold occ2 occ1
  have d1 : 2 * (1 + β₁ * x + s ^ 2 * x ^ 2) ≠ 0 := by positivity
  have d2 : 1 + s * x ≠ 0 := by positivity
  field_simp [d1, d2]
  ring

theorem binding_crossing_aux
    {β₁ s r_f r_b k : ℝ} {c : ℝ → ℝ}
    (hc : IsSolution k c) (hk : 0 < k) (hc0 : 0 < c 0)
    (hs : 0 < s) (hβ1_pos : 0 < β₁) (hβ1_lt : β₁ < 2 * s)
    (hr : r_f < r_b) (hinit : 1 < s * c 0) :
    let tStar := Real.log (s * c 0) / k
    0 < tStar ∧
    deltaAnisotropy β₁ s r_f r_b c tStar = 0 ∧
    (∀ t, deltaAnisotropy β₁ s r_f r_b c t = 0 ↔ t = tStar) ∧
    (∀ t, t < tStar → 0 < deltaAnisotropy β₁ s r_f r_b c t) ∧
    (∀ t, tStar < t → deltaAnisotropy β₁ s r_f r_b c t < 0) ∧
    Tendsto (deltaAnisotropy β₁ s r_f r_b c) atTop (nhds 0) := by
  intro tStar
  have hlog_pos : 0 < Real.log (s * c 0) := Real.log_pos hinit
  have htStar_pos : 0 < tStar := div_pos hlog_pos hk
  have hformula : ∀ t, deltaAnisotropy β₁ s r_f r_b c t =
      (r_b - r_f) * ((2 * s - β₁) * c t * (s * c t - 1)) /
        (2 * (1 + β₁ * c t + s ^ 2 * (c t) ^ 2) * (1 + s * c t)) := by
    intro t
    have hct : 0 < c t := concentration_pos hc hc0 t
    unfold deltaAnisotropy
    have h1 : (r_f + occ2 β₁ s (c t) * (r_b - r_f)) - (r_f + occ1 s (c t) * (r_b - r_f)) =
        (r_b - r_f) * (occ2 β₁ s (c t) - occ1 s (c t)) := by ring
    rw [h1, occ2_sub_occ1 hβ1_pos hs hct]
    ring
  have hct_star : s * c tStar = 1 := by
    rw [integrated_rate_law hc tStar]
    have hmul : -k * tStar = -Real.log (s * c 0) := by
      dsimp [tStar]; field_simp [ne_of_gt hk]
    rw [hmul, Real.exp_neg, Real.exp_log (by linarith)]
    field_simp [ne_of_gt hs, ne_of_gt hc0]
  have hsign : ∀ t, (0 < deltaAnisotropy β₁ s r_f r_b c t ↔ 1 < s * c t) ∧
                    (deltaAnisotropy β₁ s r_f r_b c t = 0 ↔ s * c t = 1) ∧
                    (deltaAnisotropy β₁ s r_f r_b c t < 0 ↔ s * c t < 1) := by
    intro t
    have hct : 0 < c t := concentration_pos hc hc0 t
    have hcoef : 0 < (r_b - r_f) * ((2 * s - β₁) * c t /
        (2 * (1 + β₁ * c t + s ^ 2 * (c t) ^ 2) * (1 + s * c t))) := by
      have h1 : 0 < r_b - r_f := sub_pos.mpr hr
      have h2 : 0 < 2 * s - β₁ := sub_pos.mpr hβ1_lt
      positivity
    have hrew : deltaAnisotropy β₁ s r_f r_b c t =
        ((r_b - r_f) * ((2 * s - β₁) * c t /
          (2 * (1 + β₁ * c t + s ^ 2 * (c t) ^ 2) * (1 + s * c t)))) * (s * c t - 1) := by
      rw [hformula t]; ring
    refine ⟨?_, ?_, ?_⟩
    · rw [hrew, mul_pos_iff_of_pos_left hcoef, sub_pos]
    · rw [hrew, mul_eq_zero, or_iff_right (ne_of_gt hcoef), sub_eq_zero]
    · rw [hrew]
      constructor
      · intro hneg
        by_contra hge
        push Not at hge
        linarith [mul_nonneg (le_of_lt hcoef) (sub_nonneg.mpr hge)]
      · intro hlt; exact mul_neg_of_pos_of_neg hcoef (sub_neg.mpr hlt)
  have hzero : deltaAnisotropy β₁ s r_f r_b c tStar = 0 := (hsign tStar).2.1.mpr hct_star
  have hgt : ∀ t, t < tStar → 0 < deltaAnisotropy β₁ s r_f r_b c t := by
    intro t ht
    apply (hsign t).1.mpr
    have hdec : c tStar < c t := concentration_strictAnti hc hk hc0 ht
    nlinarith
  have hlt : ∀ t, tStar < t → deltaAnisotropy β₁ s r_f r_b c t < 0 := by
    intro t ht
    apply (hsign t).2.2.mpr
    have hdec : c t < c tStar := concentration_strictAnti hc hk hc0 ht
    nlinarith
  have huniq : ∀ t, deltaAnisotropy β₁ s r_f r_b c t = 0 ↔ t = tStar := by
    intro t
    constructor
    · intro hz
      rcases lt_trichotomy t tStar with h1 | rfl | h2
      · linarith [hgt t h1]
      · rfl
      · linarith [hlt t h2]
    · rintro rfl; exact hzero
  have htend : Tendsto (deltaAnisotropy β₁ s r_f r_b c) atTop (nhds 0) := by
    have hc0_lim : Tendsto c atTop (nhds 0) := concentration_tendsto_zero hc hk
    have hnum : Tendsto
        (fun t => (r_b - r_f) * ((2 * s - β₁) * c t * (s * c t - 1))) atTop (nhds 0) := by
      have prod := (hc0_lim.const_mul (2 * s - β₁)).mul ((hc0_lim.const_mul s).sub_const 1)
      have := prod.const_mul (r_b - r_f)
      simpa using this
    have hden : Tendsto
        (fun t => 2 * (1 + β₁ * c t + s ^ 2 * (c t) ^ 2) * (1 + s * c t)) atTop (nhds 2) := by
      have base := (tendsto_const_nhds (x := (1 : ℝ))).add (hc0_lim.const_mul β₁)
      have h1 := base.add ((hc0_lim.pow 2).const_mul (s ^ 2))
      have h2 := (tendsto_const_nhds (x := (1 : ℝ))).add (hc0_lim.const_mul s)
      have := (h1.const_mul 2).mul h2
      simpa using this
    have hdiv : Tendsto (fun t => (r_b - r_f) * ((2 * s - β₁) * c t * (s * c t - 1)) /
        (2 * (1 + β₁ * c t + s ^ 2 * (c t) ^ 2) * (1 + s * c t))) atTop (nhds 0) := by
      simpa [Pi.div_def, zero_div] using hnum.div hden (by norm_num)
    exact hdiv.congr (fun t => (hformula t).symm)
  exact ⟨htStar_pos, hzero, huniq, hgt, hlt, htend⟩

"""

ELECTRODE_PROOF = """by
  unfold fixed_potential_derivative_stmt
  intro T R n a Q G V trans kb h ref m z hT hR hn ha hQ hG htrans hkb hh href ha1 hbar hpf
  let barrier := fun t : ℝ => G - a * n * (V + R * t / n * Real.log Q)
  have dt := hasDerivAt_id T
  have de := (((dt.const_mul R).div_const n).mul_const (Real.log Q)).const_add V
  have db := (de.const_mul (a * n)).const_sub G
  have db' : HasDerivAt barrier (0 - (a * n * (R * 1 / n * Real.log Q))) T := by
    simpa [barrier] using db
  have dex := ((db'.const_sub 0).div (dt.const_mul R) (mul_ne_zero hR.ne' hT.ne')).exp
  have pref := ((dt.const_mul m).const_add z).const_mul (trans * kb)
  have dp := (((pref.div_const h).mul dex).div_const ref)
  have hp : 0 < trans * kb * (z + m * T) / h * Real.exp ((0 - barrier T) / (R * T)) / ref := by
    positivity
  have dl := dp.log (ne_of_gt hp)
  apply dl.congr_deriv
  simp only [Pi.mul_apply, Pi.div_apply, id_eq, barrier]
  field_simp [hpf.ne']
  ring"""

BINDING_PROOF = """by
  unfold bench3_unique_zero_and_sign_stmt
  intro beta s free bound k c hc hk hc0 hs hb hb' hr hi
  exact binding_crossing_aux hc hk hc0 hs hb hb' hr hi"""

# Statement bytes include all structural obligations of each independently discovered topology.
REFERENCE_HASHES = {
    "binding": {"eac580d1d16f89d3ccd69181068c45afd94a147e76a8941d1f4eb26be1daf968"},
    "electrode": {"c680b3501709e0e977da923cb0f386fb7ae3ad23c4160cb5edfa9f19b661c30a",
                  "834fd22f7546bebceb4c6c507d3bbe0baced3745b7c59f7a16b3c90231874c86"},
}


def wiring_obligation(system, slot):
    module = "Composition.WiringDiagrams"
    namespace = "Chemlib." + module + "."
    d, e, outer, inner = map(V, ("d", "e", "outer", "inner"))
    index = f.LeanRat([k for k, _ in system.nodes].index(slot))
    n = f.LeanRat(len(system.nodes))
    def wd(name, *args):
        return app(namespace + name, *args)
    binders = (("shell", f.LeanConst(namespace + "Interface")),
               ("d", wd("Diagram", app("Fin", n), V("shell"))),
               ("e", wd("Diagram", f.LeanConst("Unit"), wd("Branch.box", app(d, index)))),
               ("outer", wd("Assignment", d)), ("inner", wd("Assignment", e)))
    lhs = wd("eval", wd("substitute", d, index, e), wd("paste", d, index, e, outer, inner))
    rhs = wd("eval", d, app("Function.update", outer, index, wd("eval", e, inner)))
    return f.ProofObligation("slot", "wiring_substitution", f.LeanForall(binders, B("=", lhs, rhs)),
               "structural", "reachability", (module,), ("intro shell d e outer inner",
               f"rw [{namespace}eval_substitute]", "congr 1", "funext j",
               f"by_cases hj : j = {index.render()} <;> simp [Function.update, hj]"))


def study_obligations(system, label):
    obligations = {"transport": transport_obligations, "electrode": lambda: (electrode_obligation(),),
                   "binding": lambda: (binding_obligation(),)}[label]()
    slot = {"transport": "sink", "electrode": "rate", "binding": "occupancy"}[label]
    return (wiring_obligation(system, slot), *obligations)


def certify(root, catalog, system, label):
    obligations = study_obligations(system, label)
    digest = system.canonical_sha256()
    bundle = f.build_proof_bundle(system, "M" + digest[:12], extra_obligations=obligations)
    strategy = None
    if label != "transport":
        backend = f.detect_lean_library_backend(f.resolve_formalchem_root(root))
        source = f.render_initial_proof_lean(bundle, backend=backend)
        body = BINDING_PROOF if label == "binding" else ELECTRODE_PROOF
        reference = source.replace("by sorry", body)
        if label == "binding":
            header, rest = reference.split("\n", 1)
            reference = header + "\n\n" + BINDING_LEMMAS + rest
        strategy = f.OfflineTacticProver({key: reference for key in REFERENCE_HASHES[label]})
    with tempfile.TemporaryDirectory() as tmp:
        run = f.run_discovery((system,), catalog, extra_obligations_fn=lambda candidate: obligations,
                              proof_strategy=strategy, formalchem_root=root, cert_dir=tmp,
                              budget=f.DiscoveryBudget(max_rounds=0, max_repair_attempts=1))
        directory = Path(tmp) / digest
        if run.pareto_front != (digest,) or run.cert_verified_count != 1:
            result = f.verify_certificate(directory, directory / "certificate_manifest.json", bundle, formalchem_root=root)
            raise AssertionError((label, run.stop_reason, result.checks))
        ok, messages = f.lint_proof_lean(directory, bundle, formalchem_root=root)
        check(ok and not messages, messages)


def numerical():
    from scipy.integrate import quad, solve_ivp
    from scipy.optimize import approx_fprime, brentq
    import numpy as np
    a, b, feed = F(3), F(2), F(7)
    for surface in (F(0), F(4)):
        values = []
        for eta in (F(1), F(2), F(5)):
            film, particle = 1/(a*eta), 1/(b*eta+surface)
            root = f.solve_krawczyk(lambda box: ((film*(feed-box[0])-particle*box[0],), ((-film-particle,),)),
                                    (f.RatInterval(0, feed),))
            expected = feed*(b*eta+surface)/((a+b)*eta+surface)
            check(root.status == "certified_unique" and root.leaves[0].enclosure[0] == f.RatInterval(expected, expected),
                  "flux balance enclosure")
            values.append(expected)
        check(values[0] > values[1] > values[2] if surface else len(set(values)) == 1, values)
    yield "exact interval flux balance, viscosity and perfect-absorption limit"
    gas, energy, voltage, charge, alpha = 8.314, 42000, .12, 96485, .4
    errors = []
    for q in (.5, 1., 4.):
        for power in (0, 1):
            def log_rate(t):
                eta = voltage + gas*t/charge*np.log(q)
                barrier = energy - alpha*charge*eta
                return np.log(.87*t**power*np.exp(-barrier/(gas*t)))
            t = 300.
            # Center two finite differences, then cancel the quadratic truncation term.
            def central(step):
                return approx_fprime([t-step], log_rate, 2*step).item()
            derivative = (4*central(.1) - central(.2)) / 3
            expected = power/t + (energy-alpha*charge*voltage)/(gas*t*t)
            errors.append(abs(derivative-expected))
    check(max(errors) < 1e-9, errors)
    yield f"electrode log-rate derivative max error {max(errors):.3g}"
    beta, s, x0, k, free, bound = 1., 2., 2., .7, .1, .35
    sol = solve_ivp(lambda t,x: -k*x, (0, 6), [x0], method="DOP853", dense_output=True,
                    rtol=3e-14, atol=1e-15)
    def difference(t):
        x = sol.sol(t)[0]
        occ2 = (beta*x+2*s*s*x*x)/(2*(1+beta*x+s*s*x*x))
        # Quadrature independently evaluates the one-site occupancy from its differential response.
        occ1 = quad(lambda z: s/(1+s*z)**2, 0, x, epsabs=1e-14)[0]
        return (free + occ2*(bound-free)) - (free + occ1*(bound-free))
    error = abs(brentq(difference, 0., 6., xtol=1e-14) - math.log(s*x0)/k)
    check(sol.success and error < 1e-10, error)
    yield f"anisotropy crossing absolute error {error:.3g} s"


def cross_domain(root):
    catalog = f.load_default_catalog()
    for family in families():
        for system in discovered(catalog, family):
            certify(root, catalog, system, family[0])
            yield f"{family[0]} {system.structural_sha256()} verified, zero lint warnings"
    yield from numerical()


if __name__ == "__main__":
    benchmark_cli(cross_domain)
