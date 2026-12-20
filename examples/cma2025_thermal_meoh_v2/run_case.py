"""CMA 400 fixed-bed methanol synthesis, with a fourfold residence-time holdout."""
from dataclasses import replace
from fractions import Fraction as F
from itertools import product
from pathlib import Path
import json
import os
import subprocess
import tempfile

from formalchemgen.audit import ExternalReference
from formalchemgen.intervals import RatInterval as I
from formalchemgen.inversion import InversionBudget
from formalchemgen.model import (LinearConstraint, MechanisticModel, ObservableSpec, Observation,
                                 OperatingVariable, ParameterSpec, Reaction, SafetySpec, Species,
                                 exact_point, monotone_enclosure)
from formalchemgen.optimize import evaluate_paired_gain
from formalchemgen.workflow import run_v2_pipeline

DOI = "10.1021/acsomega.5c11195"
X_CO2, S_MEOH, STY, T_PEAK = "X_CO2", "S_MeOH", "STY_MeOH", "T_bed_peak"
X0, DX, S0, DS = "theta_X0", "theta_dX", "theta_S0", "theta_dS"
H2_CO2 = F("3.43")
STY_CONST = F("32.04") / ((1 + H2_CO2) * F(24465))
C_BED = F(35)
DELTA = {X_CO2: I("-0.01", "0.01"), S_MEOH: I("-0.015", "0.015"), T_PEAK: I(-4, 4)}
META = dict(catalyst_material="CuMn_Al2O3", calcination_temp_C="400", reactor_type="fixed_bed_tubular",
            feed_H2_CO2_ratio="3.43", analytics="online_GC_TCD_3x")
MIN_SELECTIVITY = F("0.20")


def point(**updates):
    return exact_point(dict(T_K=548, P_bar=85, GHSV=7000, T_cool_K=538, dP_bed_bar="0.5") | updates)


BASE = point()


def observations():
    # Group conversion and selectivity from one Table 3 row together. Batch IDs are unknown.
    def pair(label, temperature, flow, conversion, selectivity):
        u = point(T_K=temperature, GHSV=flow, T_cool_K=temperature - 10)
        return tuple(Observation(
            f"cma400_{label}{key}_{temperature - 273}_{flow // 1000}k", name, u,
            I(F(value) - radius, F(value) + radius), "1", "assumed", "hard_bound", None,
            DOI, "CC-BY-NC-ND 4.0", "PMC12902845 Table 3 CMA 400",
            batch_id=f"row-cma400-{temperature}-{flow}", evidence_tier="literature",
            evidence_strength="descriptive_spread", conditions_meta=META)
            for key, name, value, radius in (("x", X_CO2, conversion, F("0.005")),
                                              ("s", S_MEOH, selectivity, F("0.008"))))

    training = pair("", 548, 28000, "0.1686", "0.2451") + pair("", 573, 28000, "0.2422", "0.1227")
    return training, pair("holdout_", 548, 7000, "0.2398", "0.4022")


def external_references():
    return (
        ExternalReference("cma600_300c", "CMA 600 at 300 C, 85 bar, 28000 h-1 (S_MeOH=21.81%)",
                          STY, I("0.370", "0.370"), "g/g_cat/h", "cross_catalyst_calcination",
                          ("calcination_temp_C=600", "T_K=573"), None, 3, False, DOI + " Table 3"),
        ExternalReference("wang2017_zno_zro2",
                          "13% ZnO-ZrO2 solid solution (320 C, 50 bar, 24000 h-1, X=10%, S=86%, >500 h)",
                          STY, I("0.676", "0.738"), "g/g_cat/h", "long_term_cross_structure_ceiling",
                          ("ZnO-ZrO2 solid solution", "50 bar", "320 C", "H2/CO2=3:1",
                           "derived from X*S*GHSV over 24465-22414 cm3/mol"),
                          F(500 * 3600), None, False, "10.1126/sciadv.1701290"))


def chemistry():
    species = (Species("CO2", (("C", 1), ("O", 2))), Species("H2", (("H", 2),)),
               Species("CH3OH", (("C", 1), ("H", 4), ("O", 1))), Species("H2O", (("H", 2), ("O", 1))),
               Species("CO", (("C", 1), ("O", 1))), Species("CH4", (("C", 1), ("H", 4))))
    reactions = (
        Reaction("co2_to_meoh", (("CO2", 1), ("H2", 3)), (("CH3OH", 1), ("H2O", 1))),
        Reaction("rwgs", (("CO2", 1), ("H2", 1)), (("CO", 1), ("H2O", 1))),
        Reaction("methanation", (("CO2", 1), ("H2", 4)), (("CH4", 1), ("H2O", 2))))
    return species, reactions


def dt(u):
    return (u["T_K"] - 548) / F(25)


def arrh(alpha, offset):
    return 1 + alpha * offset if offset >= 0 else F(1) / (1 - alpha * offset)


def omega(u):
    return (u["P_bar"] / F(85)) * (F(28000) / u["GHSV"])


def phi(u):
    w = omega(u)
    return 2 * w / (1 + w)


def x_co2(p, u):
    r = p[X0] * arrh(p[DX], dt(u)) * phi(u)
    return r / (1 + r)


def s_meoh(p, u):
    return 1 / (1 + p[S0] * arrh(p[DS], dt(u)) * (F(3) / (2 + omega(u))))


def x_enclose(box, u):
    t = dt(u)
    signs = {X0: 1, DX: (t > 0) - (t < 0), S0: 0, DS: 0}
    return monotone_enclosure(lambda p: x_co2(p, u), box, signs)


def s_enclose(box, u):
    t = dt(u)
    signs = {X0: 0, DX: 0, S0: -1, DS: (t < 0) - (t > 0)}
    return monotone_enclosure(lambda p: s_meoh(p, u), box, signs)


def _contract_product(box, anchor, slope, t, target):
    """Back-propagate target = anchor * arrh(slope, t) on the positive prior."""
    # At the reference temperature the inverse is exact and independent of slope.
    # Rounding this fixed boundary would leave spurious slivers in every split.
    if not t:
        box[anchor] = box[anchor].intersect(target)
        return box if box[anchor] is not None else None
    iv = target / arrh(box[slope], t)
    box[anchor] = box[anchor].intersect(iv.outward_round())
    if box[anchor] is None:
        return None
    factor = target / box[anchor]
    iv = (factor - 1) / t if t > 0 else (1 - 1 / factor) / t
    box[slope] = box[slope].intersect(iv.outward_round())
    return box if box[slope] is not None else None


def contract_x(box, u, adm):
    x = adm.intersect(x_enclose(box, u))
    if x is None:
        return None
    return _contract_product(box, X0, DX, dt(u), (x / (1 - x)) / phi(u))


def contract_s(box, u, adm):
    s = adm.intersect(s_enclose(box, u))
    if s is None:
        return None
    return _contract_product(box, S0, DS, dt(u), (1 / s - 1) * (2 + omega(u)) / 3)


def sty(p, u):
    return u["GHSV"] * STY_CONST * x_co2(p, u) * s_meoh(p, u)


def sty_enclose(box, u):
    return u["GHSV"] * STY_CONST * x_enclose(box, u) * s_enclose(box, u)


def sty_prop(raw, delta, u):
    return u["GHSV"] * STY_CONST * (raw[X_CO2] + delta[X_CO2]) * (raw[S_MEOH] + delta[S_MEOH])


def t_peak(p, u):
    return u["T_K"] + C_BED * sty(p, u)


def t_peak_enclose(box, u):
    return u["T_K"] + C_BED * sty_enclose(box, u)


def t_peak_prop(raw, delta, u):
    return u["T_K"] + C_BED * sty_prop(raw, delta, u) + delta[T_PEAK]


def build_model():
    observables = (
        ObservableSpec(X_CO2, "1", x_co2, x_enclose, contract_box=contract_x,
                       equation="r/(1+r), r=theta_X0*arrh(theta_dX,dt)*2*omega/(1+omega)"),
        ObservableSpec(S_MEOH, "1", s_meoh, s_enclose, contract_box=contract_s,
                       equation="1/(1+theta_S0*arrh(theta_dS,dt)*3/(2+omega))"),
        ObservableSpec(STY, "g/g_cat/h", sty, sty_enclose, discrepancy_propagation=sty_prop,
                       equation="GHSV*32.04/((1+3.43)*24465)*X_CO2*S_MeOH"),
        ObservableSpec(T_PEAK, "K", t_peak, t_peak_enclose, discrepancy_propagation=t_peak_prop,
                       equation="T_K+35*STY_MeOH"))
    params = tuple(ParameterSpec(k, I(lo, hi), "1", "assumed prior") for k, lo, hi in (
        (X0, "0.05", 1), (DX, "0.05", 3), (S0, "0.5", 10), (DS, "0.05", 4)))
    variables = tuple(OperatingVariable(k, I(lo, hi), unit) for k, lo, hi, unit in (
        ("T_K", 523, 598, "K"), ("P_bar", 20, 100, "bar"), ("GHSV", 3000, 40000, "cm3/g_cat/h"),
        ("T_cool_K", 503, 598, "K"), ("dP_bed_bar", 0, 5, "bar")))
    constraints = (
        LinearConstraint("bed_dp_limit", (("dP_bed_bar", 1),), 2),
        LinearConstraint("pressure_design_limit", (("P_bar", 1),), 90),
        LinearConstraint("thermal_drive_upper", (("T_K", 1), ("T_cool_K", -1)), 20, is_barrier=True),
        LinearConstraint("thermal_drive_lower", (("T_cool_K", 1), ("T_K", -1)), 20, is_barrier=True))
    return MechanisticModel("CMA 400 thermal CO2 hydrogenation to methanol", "reactor_thermal",
        ("CO2", "H2", "CuMn_Al2O3"), ("fixed_bed", "coolant_jacket"), *chemistry(),
        params, variables, constraints, (SafetySpec("cu_sintering_bed_temp_limit", T_PEAK, "573"),),
        observables, (DOI, "Table 3 CMA 400, 85 bar, H2/CO2=3.43, online GC-TCD"),
        ("Pressure dependence extrapolated from a single pressure of 85 bar",
         "No catalyst sintering kinetics or long-term activity model",
         "Carbon-balance closure unresolved (-4.5% to +11.1% STY residual vs Table 3 at 24465 cm3/mol)",
         "Assumed radial bed heat-transfer scaling C_BED = 35 K per (g/g_cat/h)"),
        ("Assumed jacket temperature T_K - 10 K and bed pressure drop 0.5 bar for literature rows",))


def grid():
    for t, (p, flow) in product((528, 538, 543, 548, 558, 573),
                                ((20, 35000), (50, 28000), (85, 7000), (85, 14000),
                                 (85, 28000), (90, 35000))):
        yield point(T_K=t, P_bar=p, GHSV=flow, T_cool_K=t - 10)
    yield point(T_cool_K=520)
    yield point(dP_bed_bar="2.5")
    yield point(P_bar=95)


def hypotheses(model):
    # Fix a common 548 K selectivity so only RWGS temperature sensitivity differs.
    for label, slope in (("low_rwgs_penalty", I("1", "1.05")), ("high_rwgs_penalty", I("1.75", "1.8"))):
        bounds = {S0: I.from_point("3.08"), DS: slope}
        yield replace(model, name=model.name + " " + label, parameters=tuple(
            replace(p, prior=bounds.get(p.name, p.prior)) for p in model.parameters))


def pipeline(model, training, holdout, out, formalchem_root=None, skip_lean=False):
    return run_v2_pipeline(model, training, external_references=external_references(),
        discrepancy_delta=DELTA, holdout_observations=holdout, candidate_points=grid(),
        baseline_point=BASE, objective_name=STY, failure_observable=S_MEOH,
        failure_threshold=MIN_SELECTIVITY, extra_min_bounds={S_MEOH: MIN_SELECTIVITY},
        dominance_mode="uncoupled", out_dir=out, budget=InversionBudget(min_width_ratio=F(1, 32)),
        oed_models=tuple(hypotheses(model)), oed_observable=S_MEOH, formalchem_root=formalchem_root,
        skip_lean=skip_lean)


def table3_residuals():
    # Compare reported yields to the ambient-volume conversion only after fitting.
    training, held = observations()
    rows = (*training, *held)
    residuals = {}
    for x, s, reported in zip(rows[::2], rows[1::2], ("0.308", "0.249", "0.209"), strict=True):
        derived = x.operating_point["GHSV"] * STY_CONST * x.measured_interval.mid * s.measured_interval.mid
        residuals[x.batch_id] = dict(reported=reported, derived=str(derived),
                                     relative_error=str(derived / F(reported) - 1))
    return residuals


def diagnostics(model, training, result):
    cma600 = replace(training[-1], observation_id="cma600_s_300_28k", batch_id="row-cma600-573-28000",
                     measured_interval=I("0.2101", "0.2261"), source="PMC12902845 Table 3 CMA 600",
                     conditions_meta=dict(META, calcination_temp_C="600"))
    with tempfile.TemporaryDirectory() as tmp:
        try:
            pipeline(model, (*training, cma600), (), tmp)
        except ValueError as exc:
            rejection = str(exc)
            if "unmodeled varying conditions" not in rejection or "calcination_temp_C" not in rejection:
                raise
        else:
            raise AssertionError("mixed calcination temperatures admitted")
    report = result["optimization"]
    eligible = (e for e in report.evaluations if e.admissible and e.intervals[S_MEOH].lower >= MIN_SELECTIVITY)
    # Reuse the complete SIVIA cover without further subdivision for this diagnostic.
    paired = sum(evaluate_paired_gain(model, result["feasible_set"], e.operating_point, BASE,
                                      objective_name=STY, max_splits=0).lower > 0 for e in eligible)
    return dict(cma600_rejection=rejection, table3_sty_residuals=table3_residuals(), paired_winners=paired,
                uncoupled_winners=len(report.dominating_candidates))


# This code runs only under the sibling interpreter, with JSON as the sole interchange.
_LAB = r"""
import json
from pathlib import Path
from formalchemlab.engines.protocols import reactor_thermal as rt

if not hasattr(rt, "compile_fixed_bed_protocol"):
    Path("response.json").write_text(json.dumps(dict(
        status="not_run", reason="Lab fixed-bed reactor_thermal protocol compiler unavailable")))
    raise SystemExit(0)

from formalchemlab.assumptions import AssumptionLedger
from formalchemlab.bridge.formalchemgen_sidecar import (
    read_system_ref_v2, reconcile_system_ref_with_protocol, emit_discovery_feedback)
from formalchemlab.bridge.pair_evidence import collect_pair_evidence_openalex
from formalchemlab.contracts import sha256_anchor, validate_contract

request = json.loads(Path("request.json").read_text())
ref, counter = (read_system_ref_v2(request[k]) for k in ("ref", "counter"))
for record in request["records"]:
    validate_contract(record, system_id="thermal-meoh")
settings = request["settings"]
steps = [rt.catalyst_reduction("573", "3600", "1"), rt.pressurize_reactor(settings["P_bar"]),
         rt.fixed_bed_catalysis(settings["T_K"], settings["P_bar"], settings["GHSV"], "3600"),
         rt.depressurize_and_cool()]

def protocol(feeds, contract_id):
    return rt.compile_fixed_bed_protocol(steps, system_id="thermal-meoh", spec_id="bed", cert_id="static",
        contract_id=contract_id, provenance_tier="simulated_benchmark",
        operating_setpoints=dict(temperature_K=settings["T_K"], pressure_bar=settings["P_bar"],
                                 space_velocity_per_h=settings["GHSV"], jacket_setpoint_K=settings["T_cool_K"]),
        bed_temp_K=settings["bed_temp_K"], temp_ceiling_K="573", reduction_temp_ceiling_K="623",
        reactor_pressure_bar=("1", settings["P_bar"]), pressure_ceiling_bar="95",
        horizon_s="3600", dwell_s="60", max_thermal_drive_K="20",
        feed_material_ids=feeds, catalyst_material_ids=["CuMn_Al2O3"],
        runtime_assumptions=("bed_temp_K and reactor_pressure_bar define allowed operating envelopes; "
                             "cooldown and depressurization ramp rates are enforced by runtime interlocks",))

spec, cert, handoff = protocol(["CO2", "H2"], "clean-feed")
actual = reconcile_system_ref_with_protocol(ref, handoff)
if actual["material_mismatches"] or actual["barrier_gaps"] or actual["claim_scope"] != "partial_model_only":
    raise ValueError("unexpected fixed-bed reconciliation")
_, _, challenge = protocol(["CO2", "H2", "SO2"], "sulfur-challenge")
report = reconcile_system_ref_with_protocol(counter, challenge)
report["incompatibility_evidence"] = [row for row in report["incompatibility_evidence"]
                                      if row["pair_id"] == "CuMn_Al2O3::SO2"]
fixture = dict(results=[dict(title="Synthetic fixture SO2 poisoning of CuMn/Al2O3 in methanol synthesis",
                             doi="10.0000/simulated-benchmark", abstract_inverted_index={})])
live = request["live"]
evidence = collect_pair_evidence_openalex(
    report, domain_context="CO2 hydrogenation methanol catalyst poisoning",
    material_aliases={"CuMn_Al2O3": ["CuMn/Al2O3", "copper manganese"], "SO2": ["sulfur dioxide"]},
    negative_terms=["poisoning", "deactivation", "degradation"],
    fetcher=None if live else lambda _: json.dumps(fixture), promote_falsified=not live)
pair, = evidence["collected"]
review = reconcile_system_ref_with_protocol(counter, challenge, evidence_cache=evidence["cache"])
source = pair["evidence_ref"] or dict(doi="unavailable", manifest_sha256=sha256_anchor(evidence))
packet = dict(schema="discovery_feedback@2", feedback_id="sulfur-review", target_consumer="FormalChemGen",
              candidate_id=counter["system_ref_id"], candidate_revision=counter["system_sha256"],
              system_id=challenge["system_id"], provenance_tier="simulated_benchmark",
              evidence_ref={k: source[k] for k in ("doi", "manifest_sha256")},
              delta_bound=dict(value=dict(num=3, den=200), unit="1", delta_space="linear",
                               delta_semantics="observable_residual"),
              falsified_mechanisms=[], non_identifiability_witnesses=[], runtime_breach_events=[],
              incompatibility_evidence=[row for row in review["incompatibility_evidence"]
                                        if row["pair_id"] == pair["pair_id"]])
ledger = AssumptionLedger(dict(schema="assumption_ledger@2", ledger_id="simulated-conditions",
    system_id=packet["system_id"], provenance_tier=packet["provenance_tier"], parameters=[], mechanisms=[],
    candidates=[{k: packet[k] for k in ("candidate_id", "candidate_revision")}],
    operating_windows=[], hypotheses=[], delta_bound=packet["delta_bound"]))
packet["assumption_ledger_ref"] = ledger.reference
packet = json.loads(emit_discovery_feedback(packet, ledger))
Path("response.json").write_text(json.dumps(dict(actual=actual, counterfactual=review, feedback=packet,
    protocol=spec, certificate=cert, handoff=handoff, records=request["records"], settings=settings, pair=pair)))
"""


def lab_roundtrip(model, result, live=False):
    from formalchemgen.lab_bridge import (export_experiment_observation_v2, export_system_ref_v2,
                                         import_experiment_observation_v2, ingest_discovery_feedback_v2)

    root = Path(os.environ.get("FORMALCHEMLAB_ROOT", Path(__file__).resolve().parents[3] / "FormalChemLab"))
    python = Path(os.environ.get("FORMALCHEMLAB_PYTHON", root / ".venv/bin/python")).absolute()
    if not python.is_file():
        return dict(status="not_run", reason="Lab interpreter unavailable")
    if not result["diagnostic_candidates"]:
        return dict(status="not_run", reason="no admissible candidate for Lab protocol")
    best = result["diagnostic_candidates"][0]
    u = best.operating_point
    # The monitored envelope includes both the catalytic setpoint and the predicted hot spot.
    bed = best.intervals[T_PEAK].hull(I.from_point(u["T_K"]))
    settings = {k: str(v) for k, v in u.items()}
    settings["bed_temp_K"] = [str(bed.lower), str(bed.upper)]
    params = {k: v.mid for k, v in result["feasible_set"].inner[0].items()}
    simulated = []
    for i, row in enumerate(result["next_calibration_experiments"]):
        conditions = row["operating_point"]
        value = s_meoh(params, conditions)
        simulated.append(Observation(f"simulation-{i}", S_MEOH, conditions, I.from_point(value), "1",
            "simulated_benchmark", "hard_bound", None, "unpublished simulation", "generated",
            row["purpose"], evidence_tier="simulated_benchmark", conditions_meta=META))
    records = [export_experiment_observation_v2(o, model, system_id="thermal-meoh",
               provenance_tier="simulated_benchmark") for o in simulated]
    counter = replace(model, name="SO2 poisoning counterfactual", material_ids=("CO2", "H2", "SO2", "CuMn_Al2O3"),
                      literature_conditions=())
    other = export_system_ref_v2(counter, cert_result=None, screen_status="unknown")
    request = dict(ref=result["lab"]["system_ref"], counter=other, live=live, settings=settings, records=records)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        (path / "request.json").write_text(json.dumps(request))
        subprocess.run([python, "-B", "-c", _LAB], cwd=path, timeout=90, check=True,
                       env=dict(os.environ, PYTHONPATH=str(root.resolve() / "src")))
        response = json.loads((path / "response.json").read_text())
    if response.get("status") == "not_run":
        return response
    imported = tuple(import_experiment_observation_v2(r, conditions_meta=META) for r in response["records"])
    if imported != tuple(simulated):
        raise ValueError("observation round-trip mismatch")
    result["imported_observations"] = imported
    ingestion = ingest_discovery_feedback_v2(response["feedback"], system_ref=other)
    if not live and ingestion["falsified_pairs"] != ["CuMn_Al2O3::SO2"]:
        raise ValueError("missing simulated sulfur-poisoning counterexample")
    return dict(status="ok", live=live, ingestion=ingestion, **response)


def run(out, *, live_openalex=False, formalchem_root=None, skip_lean=False):
    model = build_model()
    training, holdout = observations()
    result = pipeline(model, training, holdout, out, formalchem_root, skip_lean=skip_lean)
    if "lab" in result:
        result["diagnostics"] = diagnostics(model, training, result)
        result["roundtrip"] = lab_roundtrip(model, result, live_openalex)
        for key in ("diagnostics", "roundtrip"):
            (Path(out) / (key + ".json")).write_text(json.dumps(result[key], indent=2))
    return result


def summary(result):
    feasible = result["feasible_set"]
    output = dict(status=feasible.status, stop=feasible.stop_reason, inner=len(feasible.inner),
                  boundary=len(feasible.boundary), pruned_ratio=str(feasible.pruned_volume_ratio))
    if "optimization" not in result:
        return output
    report, cert, oed = result["optimization"], result["certificate"], result["oed"]
    lab = result["roundtrip"]
    output.update(evidence_stage=result["evidence_stage"], recommendation_status=result["recommendation_status"],
                  recommended_operating_point=result["recommended_operating_point"],
                  claim_scope=result["lab"]["system_ref"]["claim_scope"],
                  holdout={r.observation_id: [str(r.predicted_interval.lower), str(r.predicted_interval.upper),
                                              r.consistent] for r in result["holdout"]},
                  baseline=report.baseline_eval.objective_interval.to_canonical_dict(),
                  external_comparisons=[r.to_canonical_dict() for r in report.external_comparisons],
                  diagnostics=result["diagnostics"], kinetic=len(report.kinetic_failure_controls),
                  sintering_violations=sum(bool(e.safety_violations) for e in report.evaluations),
                  z3_rejections=[e.unsat_core for e in report.evaluations if e.unsat_core],
                  oed_gap=str(oed.max_gap), oed_point={k: str(v) for k, v in (oed.recommended_point or {}).items()},
                  lean="not_run" if cert is None else cert.cert_status,
                  axioms={} if cert is None else cert.axioms_by_theorem,
                  lint=[] if cert is None else cert.lint_warnings,
                  lab=lab["status"], protocol=lab.get("settings"), simulated_records=len(lab.get("records", [])),
                  live=lab.get("live"), pair_status=lab.get("pair", {}).get("status"))
    if report.dominating_candidates:
        best = report.dominating_candidates[0]
        output.update(diagnostic_point={k: str(v) for k, v in best.operating_point.items()},
                      intervals={k: [str(v.lower), str(v.upper)] for k, v in best.intervals.items()})
    return output
