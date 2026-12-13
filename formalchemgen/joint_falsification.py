"""Joint tests on declared boxes. A witness must satisfy every constraint at once.

Inner interval failures, partial covers and endpoint contact never imply
exclusion.  External search hints only propose points for exact re-evaluation.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction as Q
import json
from pathlib import Path
from typing import Callable

from . import nh3_thermal_models as thermal
from .nh3_deep_models import evaluate_dynamic_sei_and_non_che, evaluate_nitrogenase_lt, wigner_secant_shift
from .krawczyk_interval import Budget, Enclosure, I, bounded, iv, mid

MAX_PARAM_BOXES = 2048
INNER = Budget(max_leaves=512, max_bits=4096)
WITNESS = "joint_consistent_witness"
EXCLUDED = "joint_excluded_on_box"
UNKNOWN = "inconclusive_budget"
SHARED = "conditional_on_shared_parameters"
RESTRICTED = "restricted_rate_law"
Box = dict[str, I]


def endpoints(x):
    return [str(x.lower), str(x.upper)]


def encode(box):
    return {k: endpoints(v) for k, v in box.items()}


@dataclass(frozen=True)
class Target:
    source: str
    key: str
    unit: str
    reported: I
    tier: int
    kind: str = "interval"
    delta: Q = Q(0)
    coverage_factor: str | None = None

    def __post_init__(self):
        if self.kind not in {"interval", "point_only", "lower_bound", "mechanistic_constraint"} or self.delta < 0:
            raise ValueError("invalid target")

    @property
    def lower(self):
        return self.reported.lower - self.delta

    @property
    def upper(self):
        return None if self.kind == "lower_bound" else self.reported.upper + self.delta

    def accepts(self, x):
        return self.lower <= x.lower and (self.upper is None or x.upper <= self.upper)

    def excludes(self, x):
        return self.kind in {"interval", "lower_bound"} and (
            x.upper < self.lower or (self.upper is not None and self.upper < x.lower))

    def record(self):
        return dict(observation_id=self.source, observable=self.key, unit=self.unit,
                    reported=[str(self.reported.lower), None if self.upper is None
                              else str(self.reported.upper)], model_delta=str(self.delta),
                    lower=str(self.lower), upper=None if self.upper is None else str(self.upper),
                    evidence_tier=self.tier, bound_kind=self.kind, coverage_factor=self.coverage_factor)


@dataclass(frozen=True)
class Candidate:
    name: str
    box: Box
    predict: Callable[[Box], Box | Enclosure]
    hints: tuple[dict[str, Q], ...] = ()
    # Optional partitions for exporting a nontrivial, replayable proof.
    initial_splits: int = 0


def _prediction(model, box, targets, budget):
    def compute():
        result = model.predict({k: iv(v) for k, v in box.items()})
        if isinstance(result, Enclosure):
            if result.status != "certified":
                raise ArithmeticError(result.reason or result.status)
            result = result.observables
        if not isinstance(result, dict) or any(t.key not in result for t in targets):
            raise ArithmeticError("incomplete_prediction")
        return {t.key: iv(result[t.key]) for t in targets}

    result = bounded(compute, budget)
    if isinstance(result, Enclosure):
        raise ArithmeticError(result.reason)
    return result


def _children(box, axis, cut):
    x = box[axis]
    if not x.lower < cut < x.upper:
        raise ValueError("not an interior cut")
    return box | {axis: I(x.lower, cut)}, box | {axis: I(cut, x.upper)}


def _leaf(targets, prediction):
    for j, target in enumerate(targets):
        value = prediction[target.key]
        if target.excludes(value):
            return dict(observable_index=j, enclosure=endpoints(value))
    return None


def verify_tree(model, targets, tree, *, budget=INNER, max_param_boxes=MAX_PARAM_BOXES):
    """Rebuild both sides of every cut from the trusted root, including leaves."""
    remaining = max_param_boxes

    def visit(node, box):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or type(node) is not dict:
            return False
        if set(node) == {"observable_index", "enclosure"}:
            expected = _leaf(targets, _prediction(model, box, targets, budget))
            return type(node["observable_index"]) is int and expected == node
        if set(node) != {"axis", "cut", "left", "right"} or type(node["cut"]) is not str:
            return False
        left, right = _children(box, node["axis"], Q(node["cut"]))
        return visit(node["left"], left) and visit(node["right"], right)

    try:
        return bool(targets and model.box) and visit(tree, model.box)
    except (ArithmeticError, KeyError, TypeError, ValueError, RecursionError):
        return False


def verify_witness(model, targets, witness, *, budget=INNER):
    """Re-evaluate a reported point on the shared domain, without search hints."""
    try:
        point = {k: iv(Q(v)) for k, v in witness["parameters"].items()}
        if (not targets or not point or point.keys() != model.box.keys()
                or any(not model.box[k].contains(x.lower) for k, x in point.items())):
            return False
        y = _prediction(model, point, targets, budget)
        return witness["predictions"] == encode(y) and all(t.accepts(y[t.key]) for t in targets)
    except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError):
        return False


def solve_joint(model, targets, *, max_param_boxes=MAX_PARAM_BOXES, budget=INNER):
    if not model.box or not targets or type(max_param_boxes) is not int or max_param_boxes < 0:
        raise ValueError("expected nonempty problem and nonnegative box budget")
    calls = 0
    witness = None

    def evaluate(box):
        nonlocal calls
        if calls >= max_param_boxes:
            raise ArithmeticError("max_param_boxes")
        calls += 1
        return _prediction(model, box, targets, budget)

    def try_point(params):
        nonlocal witness
        if params.keys() != model.box.keys() or any(
                not model.box[k].contains(x) for k, x in params.items()):
            raise ValueError("candidate outside parameter domain")
        y = evaluate({k: iv(x) for k, x in params.items()})
        if all(t.accepts(y[t.key]) for t in targets):
            witness = dict(parameters={k: str(x) for k, x in params.items()}, predictions=encode(y))
            return True
        return False

    def search(box, depth=0):
        if depth > 64:
            raise ArithmeticError("parameter_depth")
        y = evaluate(box)
        if depth >= model.initial_splits and (leaf := _leaf(targets, y)):
            return leaf
        center = {k: mid(x) for k, x in box.items()}
        if depth and try_point(center):
            return None
        axes = [k for k, x in box.items() if x.width]
        if not axes:
            raise ArithmeticError("unresolved_enclosure")
        axis = max(axes, key=lambda k: box[k].width/model.box[k].width)
        cut = center[axis]
        left, right = _children(box, axis, cut)
        a = search(left, depth+1)
        if a is None:
            return None
        b = search(right, depth+1)
        return None if b is None else dict(axis=axis, cut=str(cut), left=a, right=b)

    row = dict(model=model.name, root_box=encode(model.box), verdict=UNKNOWN)
    try:
        center = {k: mid(x) for k, x in model.box.items()}
        tree = None
        if not any(try_point(p) for p in (*model.hints, center)):
            tree = search(model.box)
        if witness is not None:
            row.update(verdict=WITNESS, witness=witness)
        elif verify_tree(model, targets, tree, budget=budget, max_param_boxes=max_param_boxes):
            row.update(verdict=EXCLUDED, cert_tree=tree)
        else:
            row.update(reason="failed_replay")
    except ArithmeticError as failure:
        row.update(reason=str(failure))
    row["parameter_evaluations"] = calls
    return row


def _legacy(root, ident, key):
    """Read frozen v0.4 literature, applying its discrepancy exactly once."""
    name = "obs_" + ident
    obs = json.loads((root / "observations" / (name+".json")).read_text())
    src = json.loads((root / "sources" / (name+".excerpt.json")).read_text())
    if (obs["observation_id"] != name or obs["quantity"] != key or src["quantity"] != key
            or obs["unit"] != "1" or obs["dataset_doi"] != src["doi"]
            or any("provenance" in x for x in (obs, src))):
        raise ValueError("unexpected legacy observation")
    return Target(name, key, "1", I(Q(obs["value_lower"]), Q(obs["value_upper"])),
                  2 if src["uncertainty_type"] == "assumed" else 1, delta=Q(src["model_delta"]),
                  coverage_factor=obs["coverage_factor"])


def _component(docs, ident, key, unit="1"):
    doc = docs["obs_"+ident]
    c = doc["components"][key]
    rec = c["record"]
    if rec["unit"] != unit or doc["provenance"] != "lab_measured_literature":
        raise ValueError("unexpected unit or provenance")
    lo = Q(rec["value_lower"])
    hi = lo if c["bound_kind"] == "lower_bound" else Q(rec["value_upper"])
    return Target(doc["observation_id"], key, unit, I(lo, hi), c["evidence_tier"], c["bound_kind"],
                  coverage_factor=rec["coverage_factor"])


YE_FEED = dict(T_temp=Q("673.15"), p_N2=43700, p_H2=56250, p_NH3=50)
KITANO_FEED = dict(T_temp=633, p_N2=25000, p_H2=75000, p_NH3=0)


def _surface_candidates(feed, *, full, export=False):
    # Conditional v0.4 ideal-gas kinetics, K_H fixes sqrt(K_H p_H2) = 1.
    for label, kind, weak in (("weak_N_pure", thermal.PURE, True),
                              ("full_N_pure", thermal.PURE, False),
                              ("H_assisted", thermal.ASSISTED, True)):
        if not weak and not full:
            continue
        g = thermal.build_nh3_thermal(kind, **feed, weak_nitrogen=weak, a_HH=0,
                                      K_H=Q(100000, feed["p_H2"]))
        yield Candidate(label, {"a_TS": I(-1, 4)}, lambda b, g=g: thermal.evaluate_thermal(g, b),
                        initial_splits=int(export and label == "weak_N_pure"))


def _mvk_candidates(targets):
    # h=1/2, ammonia inhibition 9/10. Invert both net order equations
    # for z = nu (1 - phi_V) to suggest a common point. The original
    # nonlinear rate law then certifies it, including uncertainty in Kp.
    n, h, a = (Q(YE_FEED[k], 100000) for k in ("p_N2", "p_H2", "p_NH3"))
    approach = a**2/(n*h**3*thermal.equilibrium_kp(YE_FEED["T_temp"]))
    shift = mid(approach/(1-approach))
    for m, kind in enumerate((thermal.DIRECT, thermal.VACANCY)):
        for nu in (1, 2):
            g = thermal.build_nh3_thermal(kind, **YE_FEED, a_HH=0, vacancy_order=nu)
            domain = dict(K_V=I(Q(1, 10**7), 1), K_H=I(Q(1, 10), 10), K_NH3=I(1, 50000))
            z = I(Q(1, 1000), nu-Q(1, 1000))
            for t in targets:
                y = I(t.lower, t.upper)
                admissible = ((y-Q(m, 2)+Q(1, 4)-3*shift)*Q(2, 3) if t.key == "beta_H2"
                              else -y-Q(9, 10)-2*shift)
                z = z.intersect(admissible)
                if z is None:
                    break
            hints = ()
            if z is not None:
                kv = (nu-mid(z))/mid(z)*a/Q(3, 4)**3
                hints = (dict(K_V=kv, K_H=1/h, K_NH3=9/a),)
            yield Candidate(f"MvK_m{m}_nu{nu}", domain,
                            lambda b, g=g: thermal.evaluate_thermal(g, b), hints)


def _electride():
    graph = thermal.NH3_Electride_HStorage(**KITANO_FEED, a_HH=0)
    return Candidate("electride_H_transfer",
                     dict(K_H=I(Q(1, 100), 1), K_cage=I(1, 10), K_N=I(Q(1, 1000), 1)),
                     lambda b: thermal.evaluate_thermal(graph, b),
                     (dict(K_H=Q(1, 12), K_cage=4, K_N=Q(1, 100)),))


def _waluyo(b):
    # Endpoint secants over the two reported temperature ranges. Individual
    # RAIRS rates and regression weights were not available. Energies in kJ/mol.
    def effective(E, c, low):
        R = Q("0.008314462618")
        u, v = 1/(R*390), 1/(R*low)
        return E-wigner_secant_shift(beta1=u, beta2=v, c=c)

    h = effective(b["E_H"], b["c_H"], 320)
    d = effective(b["E_H"]+b["delta_ZPE"], b["c_D"], 340)
    return dict(Ea_NH_form=h, Ea_ND_form=d, delta_Ea_D_minus_H=d-h)


def _sei(b):
    # Unmeasured experiment durations absorbed in the diffusion dose D*t.
    # Keep separate coordinates for different electrolytes and experiments.
    def thickness(dose):
        return evaluate_dynamic_sei_and_non_che(L0=b["L0"], D=dose, t=1)["sei_thickness"]

    # eta accounts for ALL non-product electron sinks in this ledger;
    # h accounts only for uncollected product equivalents.
    fe = evaluate_dynamic_sei_and_non_che(eta=b["eta"], h=b["h"])["cumulative_fe_bound"]
    odds = b["lif_odds"]*b["ethanol_multiplier"]
    return {"faradaic_efficiency": fe,
            "no_ethanol": thickness(b["dose_no"]),
            "with_ethanol_Ar": thickness(b["dose_ethanol"]),
            "0mM_EtOH": b["lif_odds"]/(1+b["lif_odds"]),
            "17mM_EtOH": odds/(1+odds)}


def _sei_candidates():
    domain = dict(eta=I(0, Q(1, 10)), h=I(0, Q(1, 10)), L0=I(Q("1e-9"), Q("6e-9")),
                  dose_no=I(Q("1e-18"), Q("1e-16")), dose_ethanol=I(Q("1e-16"), Q("2e-15")),
                  lif_odds=I(1, 2), ethanol_multiplier=I(1, 5))
    # An explicit interpolation, not an empirical diffusion coefficient.
    point = dict(eta=Q(1, 25), h=0, L0=Q("4e-9"), dose_no=Q("24e-18"),
                 dose_ethanol=Q("1242e-18"), lif_odds=Q(56, 44),
                 ethanol_multiplier=Q(81, 19)/Q(56, 44))
    yield Candidate("stratified_electron_ledger", domain, _sei, (point,))
    yield Candidate("Du_high_loss", domain | {"eta": I(Q("0.08"), Q("0.10"))}, _sei)


def problems(docs, legacy: Path):
    """Yield (id, scope, assumptions, target vector, candidate models)."""
    ye = {}
    for morphology in ("bulk", "np"):
        prefix = f"ye2020_nilan_{morphology}"
        ye[morphology] = tuple(_legacy(legacy, prefix+"_"+key.lower(), key)
                               for key in ("beta_H2", "gamma_NH3"))
    ye["cross_morphology"] = ye["bulk"] + ye["np"]
    for morphology, ts in ye.items():
        yield (f"ye2020_nilan_{morphology}_joint",
               SHARED if morphology == "cross_morphology" else RESTRICTED,
               dict(assumed_feed_SI={k: str(v) for k, v in YE_FEED.items()},
                    feed_basis="v0.4 illustrative composition; scan partial pressures unavailable",
                    model="ideal gas, net orders, a_HH=0, single-metal K_H=16/9; remaining v0.4 defaults"),
               ts, [*_surface_candidates(YE_FEED, full=True, export=morphology == "bulk"),
                    *_mvk_candidates(ts)])

    kitano = tuple(_legacy(legacy, "kitano2015_ru_c12a7_"+k.lower()+"_assumed", k)
                   for k in ("alpha_N2", "beta_H2"))
    yield ("kitano2015_ru_c12a7_joint", RESTRICTED,
           dict(feed_SI=KITANO_FEED, model="ideal gas, assumed zero NH3, a_HH=0, single-metal K_H=4/3"),
           kitano, [*_surface_candidates(KITANO_FEED, full=False), _electride()])

    nitrogenase = tuple(_component(docs, ident, key) for ident, key in (
        ("simpson1984_nitrogenase_h2_flux", "h2_electron_flux_fraction"),
        ("yang2023_nitrogenase_atp_per_e", "atp_per_electron"),
        ("lukoyanov2016_d2_to_2hd", "hd_per_d2_stoichiometry")))
    yield ("nitrogenase_femoco_joint", SHARED,
           dict(shared="cross-study stoichiometric constraints; no pooled assay kinetics",
                hd_per_d2_stoichiometry="Mechanistic prediction used for consistency only. "
                                        "No independent measurement or exclusion from HD/D2 alone.",
                comparator="six productive electrons, no H2 branch or coupled D2 exchange"),
           nitrogenase, [
               Candidate("uncoupled_6e", {"atp_per_electron": I(2, 4)},
                         lambda b: evaluate_nitrogenase_lt(**b, uncoupled=True), initial_splits=1),
               Candidate("LT_E4_re_oa", dict(f=I(0, 2), atp_per_electron=I(2, 4)),
                         lambda b: evaluate_nitrogenase_lt(**b),
                         (dict(f=0, atp_per_electron=2),))])

    waluyo = tuple(_component(docs, "waluyo2013_ru0001_nh_nd_delta_ea", k, "kJ*mol^-1")
                   for k in ("Ea_NH_form", "Ea_ND_form", "delta_Ea_D_minus_H"))
    energies = dict(E_H=I(60, 85), delta_ZPE=I(0, 30))
    yield ("waluyo2013_ru0001_multiT_kie_joint", RESTRICTED,
           dict(estimator="endpoint secant proxy; separate NH [320,390] and ND [340,390] K",
                delta="derived contrast, not an independent replicate",
                box="free effective ZPE in kJ/mol; Wigner c in (kJ/mol)^2; slopes alone cannot identify curvature"),
           waluyo, [
               Candidate("classical_ZPE_only", energies | dict(c_H=iv(0), c_D=iv(0)), _waluyo),
               Candidate("Wigner", energies | dict(c_H=I(1, 2), c_D=I(Q(1, 4), Q(3, 4))), _waluyo)])

    sei = (_legacy(legacy, "du2022_linrr_highfe", "faradaic_efficiency"),
           *(_component(docs, "steinberg2023_cryoem_sei_thickness", k, "m")
             for k in ("no_ethanol", "with_ethanol_Ar")),
           *(_component(docs, "westhead2025_sei_lif_ratio", k)
             for k in ("0mM_EtOH", "17mM_EtOH")))
    yield ("linrr_sei_joint", SHARED,
           dict(strata={"Du": ["eta", "h"], "Steinberg": ["L0", "dose_no", "dose_ethanol"],
                        "Westhead": ["lif_odds", "ethanol_multiplier"]},
                ledger="attainable ceiling with all electron sinks in eta and all recovery losses in h",
                thickness="shared initial L0 (m), separate D*t (m^2) by ethanol condition",
                lif="odds multiplier at 17 mM. Point without spread used only for interpolation",
                inference="product of study-specific constraints; no transfer of conditions or FE"),
           sei, list(_sei_candidates()))


def scorecard(docs, legacy, *, max_param_boxes=MAX_PARAM_BOXES, budget=INNER):
    if len(docs) != 12 or any(d.get("provenance") not in {
            "lab_measured_literature", "in_silico_mlip_md"} for d in docs.values()):
        raise ValueError("expected 12 audited literature records")
    groups = {}
    for name, scope, assumptions, targets, models in problems(docs, legacy):
        groups[name] = dict(exclusion_scope=scope, evidence_tier=max(t.tier for t in targets),
                            assumptions=assumptions, constraints=[t.record() for t in targets],
                            results=[solve_joint(m, targets, max_param_boxes=max_param_boxes, budget=budget)
                                     for m in models])
    return dict(schema="joint_falsification_scorecard@1", producer="FormalChemGen@0.5.0",
                checker_backend="python_interval", max_param_boxes=max_param_boxes,
                expanded_uncertainty="For coverage_factor=2 use twice the quoted ± as the half-width. "
                                     "This convention assigns no confidence level.",
                inner_budget=vars(budget), groups=groups)
