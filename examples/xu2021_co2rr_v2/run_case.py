"""Xu et al. pulsed CO2RR MEA, with a paired comparison at fixed model parameters."""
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
                                 exact_point)
from formalchemgen.optimize import evaluate_robust
from formalchemgen.workflow import run_v2_pipeline

DOI = "10.1021/acsenergylett.0c02401"
FE, SALT, RATE = "FE_C2H4", "c_CO3_peak", "j_C2H4_avg"
PEAK, LOW, HIGH, ACC = "theta_peak", "theta_low", "theta_high", "theta_salt"
DELTA = {FE: I("-0.03", "0.03"), SALT: I("-0.5", "0.5")}
META = dict(cathode_material="Cu_PTFE", anode_material="IrO2_Ti", membrane="Sustainion_37_AEM",
            anolyte="0.1M_KHCO3", V_regen_V="2.0", gas_flow_sccm="80")
V_PEAK = F("3.8")


def point(**updates):
    return exact_point(dict(V_op=V_PEAK, t_op=60, t_regen=30, p_gas=1, p_liq=1, T=293) | updates)


def observations():
    # IDs separate literature rows for splitting. Experimental batch IDs are unavailable.
    def row(label, voltage, lo, hi, figure=None, regen=30):
        return Observation(label, SALT if figure else FE, point(V_op=voltage, t_regen=regen),
                           I(lo, hi), "M" if figure else "1", "assumed" if figure else "replicate_spread",
                           "hard_bound", None, DOI, "license unverified",
                           figure or "Table S2 Cu-PTFE", batch_id="row-" + label,
                           evidence_tier="literature", conditions_meta=META,
                           evidence_strength="single_trace" if figure else "descriptive_spread")

    training = (row("xu_34V", "3.4", ".213", ".291"), row("xu_38V", "3.8", ".512", ".622"),
                row("xu_42V", "4.2", ".260", ".382"),
                row("xu_co3_30s", "3.8", "3.1", "3.7", "Fig 2d COMSOL"))
    holdout = (row("xu_holdout_36V", "3.6", ".334", ".408"),
               row("xu_holdout_40V", "4.0", ".358", ".502"),
               row("xu_holdout_co3_20s", "3.8", "5.5", "6.5", "Fig S5 COMSOL", 20))
    return training, holdout


def external_references():
    return (
        ExternalReference("huang2021_acid", "1200 mA/cm2 x 31%, SPCE 77.4%", RATE, I(372, 372),
                          "mA/cm2", "cross_structure_ceiling",
                          ("1 M H3PO4 + 3 M KCl", "Nafion 117 PEM", "Cu-NP/PFSA CAL"),
                          F(12 * 3600), None, False, "10.1126/science.abg6582"),
        ExternalReference("she2024_apma", "300 mA/cm2 x 43%; separate 6-cell 10 A stack >1000 h",
                          RATE, I(129, 129), "mA/cm2", "long_term_cross_structure_ceiling",
                          ("pure water", "APMA-MEA AEM+PEM", "SS-Cu", "60 deg C"),
                          None, None, False, "10.1038/s41560-023-01415-4"))  # single-cell sweep duration unreported


def chemistry():
    species = (Species("CO2", (("C", 1), ("O", 2))), Species("H2O", (("H", 2), ("O", 1))),
               Species("e-", (), -1), Species("C2H4", (("C", 2), ("H", 4))),
               Species("OH-", (("O", 1), ("H", 1)), -1), Species("CO", (("C", 1), ("O", 1))),
               Species("H2", (("H", 2),)), Species("CO3_2-", (("C", 1), ("O", 3)), -2),
               Species("O2", (("O", 2),)))
    reactions = (
        Reaction("co2_to_c2h4", (("CO2", 2), ("H2O", 8), ("e-", 12)), (("C2H4", 1), ("OH-", 12))),
        Reaction("co2_to_co", (("CO2", 1), ("H2O", 1), ("e-", 2)), (("CO", 1), ("OH-", 2))),
        Reaction("her", (("H2O", 2), ("e-", 2)), (("H2", 1), ("OH-", 2))),
        Reaction("carbonate_formation", (("CO2", 1), ("OH-", 2)), (("CO3_2-", 1), ("H2O", 1))),
        Reaction("oer", (("OH-", 4),), (("O2", 1), ("H2O", 2), ("e-", 4))))
    return species, reactions


def j_op(u):
    return 172 * (1 + (u["V_op"] - V_PEAK) / F(".8"))


def scale(u):
    return j_op(u) * u["t_op"] / (u["t_op"] + u["t_regen"])


BASE = point()


def build_model():
    def slope(u):
        offset = u["V_op"] - V_PEAK
        return (LOW if offset < 0 else HIGH), abs(offset)

    def denominator(p, u):
        key, distance = slope(u)
        return 1 + p[key] * distance

    def fe(p, u):
        return p[PEAK] / denominator(p, u)

    def contract_fe(box, u, admissible):
        target = admissible.intersect(fe(box, u))
        if target is None:
            return None
        box[PEAK] = box[PEAK].intersect(target * denominator(box, u))
        if box[PEAK] is None:
            return None
        key, distance = slope(u)
        if distance:
            box[key] = box[key].intersect((box[PEAK] / target - 1) / distance)
            if box[key] is None:
                return None
        return box

    def load(u):
        return j_op(u) / 172 * u["t_op"] / u["t_regen"]

    def contract_salt(box, u, admissible):
        box[ACC] = box[ACC].intersect(admissible / load(u))
        return box if box[ACC] is not None else None

    signs = {PEAK: 1, LOW: -1, HIGH: -1, ACC: 0}
    observables = (
        ObservableSpec(FE, "1", fe, fe, signs, contract_fe,
                       "theta_peak/(1+theta_low*max(0,3.8-V_op)+theta_high*max(0,V_op-3.8))"),
        ObservableSpec(SALT, "M", lambda p, u: p[ACC] * load(u),
                       monotonic_signs={PEAK: 0, LOW: 0, HIGH: 0, ACC: 1}, contract_box=contract_salt,
                       equation="theta_salt*(1+(V_op-3.8)/0.8)*t_op/t_regen"),
        ObservableSpec(RATE, "mA/cm2", lambda p, u: scale(u) * fe(p, u), monotonic_signs=signs,
                       equation="172*(1+(V_op-3.8)/0.8)*t_op/(t_op+t_regen)*FE_C2H4",
                       discrepancy_propagation=lambda x, d, u: scale(u) * (x[FE] + d.get(FE, I(0, 0)))))
    variables = tuple(OperatingVariable(k, I(lo, hi), unit) for k, lo, hi, unit in (
        ("V_op", "3.4", "4.2", "V"), ("t_op", 10, 300, "s"), ("t_regen", 5, 120, "s"),
        ("p_gas", 0, 10, "bar"), ("p_liq", 0, 10, "bar"), ("T", 273, 333, "K")))
    params = tuple(ParameterSpec(k, I(lo, hi), unit, "assumed prior") for k, lo, hi, unit in (
        (PEAK, ".3", ".9", "1"), (LOW, ".5", 10, "1/V"), (HIGH, ".5", 10, "1/V"), (ACC, ".5", 4, "M")))
    constraints = (
        LinearConstraint("gas_over", (("p_gas", 1), ("p_liq", -1)), "1/20", is_barrier=True),
        LinearConstraint("liquid_over", (("p_liq", 1), ("p_gas", -1)), "1/20", is_barrier=True))
    return MechanisticModel("Xu 2021 pulsed CO2RR", "co2rr_mea", ("CO2", "KHCO3", "Cu_PTFE", "IrO2_Ti"),
                            ("cathode", "anode", "anolyte"), *chemistry(), params, variables, constraints,
                            (SafetySpec("k2co3_solubility_limit", SALT, "8.03"),), observables,
                            (DOI, "5 cm2 MEA, Sustainion 37 AEM, 0.1 M KHCO3, 80 sccm CO2, 2 V regeneration"),
                            ("Linear polarization approximation anchored at 172 mA/cm2 at 3.8 V",
                             "COMSOL carbonate anchors with assumed bounds; no transient precipitation model",
                             "Duty-independent volcano selectivity and zero regeneration production assumed"),
                            ("293 K; common pressure 1 bar",))


def grid():
    for v, on, regen in product(("3.4", "3.6", "3.7", "3.8", "3.85", "3.9", "4.0", "4.2"),
                                (30, 60, 75, 90), (10, 15, 20, 25, 30)):
        yield point(V_op=v, t_op=on, t_regen=regen)
    # Additional pulse between the grid ratios 3 (insufficient gain) and 3.6 (unsafe).
    yield point(t_op=70, t_regen=20)
    yield point(p_gas="1.10")


def hypotheses(model):
    for label, low, high in (("dimerization", I(4, "4.1"), I("1.2", "1.3")),
                             ("HER and transport", I(2, "2.1"), I(3, "3.1"))):
        bounds = {PEAK: I(".56", ".57"), LOW: low, HIGH: high}
        yield replace(model, name=model.name + " " + label, parameters=tuple(
            replace(p, prior=bounds.get(p.name, p.prior)) for p in model.parameters))


def pipeline(model, training, holdout, out, formalchem_root=None, skip_lean=False):
    return run_v2_pipeline(model, training, external_references=external_references(),
        discrepancy_delta=DELTA, holdout_observations=holdout, candidate_points=grid(),
        baseline_point=BASE, objective_name=RATE, failure_observable=FE, failure_threshold=F(".4"),
        dominance_mode="paired", paired_refinement_budget=2048,
        extra_min_bounds={FE: F(".45")}, out_dir=out, budget=InversionBudget(max_leaves=4096),
        oed_models=tuple(hypotheses(model)), oed_observable=FE, formalchem_root=formalchem_root,
        skip_lean=skip_lean)


def diagnostics(model, training, result):
    silver = replace(training[1], observation_id="xu_ag", batch_id="row-xu_ag",
                     measured_interval=I(".002", ".002"), source="Table S2 Ag-carbon",
                     conditions_meta=dict(META, cathode_material="Ag_carbon"))
    with tempfile.TemporaryDirectory() as tmp:
        try:
            pipeline(model, (*training, silver), (), tmp)
        except ValueError as exc:
            if "unmodeled varying conditions" not in str(exc) or "cathode_material" not in str(exc):
                raise
            rejection = str(exc)
        else:
            raise AssertionError("mixed cathodes admitted")
    sodium = replace(model, name="Na2CO3 threshold only", material_ids=("CO2", "NaHCO3", "Cu_PTFE", "IrO2_Ti"),
                     literature_conditions=(), safety_specs=(SafetySpec("na2co3_solubility_limit", SALT, "2.90"),))
    counter = evaluate_robust(sodium, result["feasible_set"], BASE, objective_name=RATE)
    report = result["optimization"]
    eligible = [e for e in report.evaluations if e.admissible and e.intervals[FE].lower >= F(".45")]
    upper = report.baseline_eval.intervals[RATE].upper
    return dict(ag_rejection=rejection, sodium_violations=counter.safety_violations,
                unpaired_winners=sum(e.intervals[RATE].lower > upper for e in eligible),
                best_unpaired_lower=str(max(e.intervals[RATE].lower for e in eligible)),
                baseline_upper=str(upper))


# Runs exclusively under the sibling interpreter. JSON files are the only interchange.
_LAB = r"""
import json
from pathlib import Path
from formalchemlab.assumptions import AssumptionLedger
from formalchemlab.bridge.formalchemgen_sidecar import (
    read_system_ref_v2, reconcile_system_ref_with_protocol, emit_discovery_feedback)
from formalchemlab.bridge.pair_evidence import collect_pair_evidence_openalex
from formalchemlab.contracts import sha256_anchor, validate_contract
from formalchemlab.engines.protocols import electrochem_cell as ec

if not hasattr(ec, "pulsed_chronoamperometry"):
    Path("response.json").write_text(json.dumps(dict(
        status="not_run", reason="Lab pulsed_chronoamperometry primitive unavailable")))
    raise SystemExit(0)

request = json.loads(Path("request.json").read_text())
ref, counter = (read_system_ref_v2(request[k]) for k in ("ref", "counter"))
for record in request["records"]:
    validate_contract(record, system_id="co2rr")
settings = request["settings"]
steps = [ec.electrolyte_dosing("1"), ec.electrode_conditioning("60"),
         ec.pulsed_chronoamperometry(settings["V_op"], settings["t_op"], settings["V_regen"],
                                    settings["t_regen"], settings["cycles"]),
         ec.safe_cell_shutdown()]
def protocol(salt):
    return ec.compile_protocol(steps, system_id="co2rr", spec_id="cell", cert_id="static",
        contract_id=salt, provenance_tier="simulated_benchmark", domain_profile="co2rr_mea",
        operating_setpoints=dict(temperature_K=settings["T"], feed_electrolyte=salt),
        measured_telemetry_channels=("cell_voltage_V", "current_density_A_cm2"),
        cell_voltage_V=(settings["V_regen"], settings["V_op"]), voltage_ceiling_V="4.2",
        horizon_s=settings["horizon_s"], dwell_s="1",
        runtime_assumptions=("cell_voltage_V envelope bounds allowed operating and regeneration potentials, "
                             "not a continuous time trajectory",),
        feed_material_ids=["CO2", salt], electrode_material_ids=["Cu_PTFE", "IrO2_Ti"],
        max_transmembrane_dp_bar="1/20")

spec, _, handoff = protocol("KHCO3")
actual = reconcile_system_ref_with_protocol(ref, handoff)
_, _, ag = protocol("KOH")
challenge = reconcile_system_ref_with_protocol(counter, ag)
challenge["incompatibility_evidence"] = [row for row in challenge["incompatibility_evidence"]
                                         if row["pair_id"] == "Cu_PTFE::KOH"]
fixture = dict(results=[dict(title="Synthetic fixture copper PTFE KOH carbonate fouling",
                             doi="10.0000/simulated-benchmark", abstract_inverted_index={})])
live = request["live"]
evidence = collect_pair_evidence_openalex(
    challenge,
    domain_context="CO2 electroreduction gas diffusion electrode carbonate salt precipitation flooding",
    material_aliases={"Cu_PTFE": ["copper", "PTFE", "gas diffusion electrode", "GDE"],
                      "KOH": ["KOH", "potassium hydroxide", "alkaline", "carbonate"]},
    negative_terms=["fouling", "precipitation", "flooding", "degradation", "failure"],
    fetcher=None if live else lambda _: json.dumps(fixture),
    promote_falsified=not live,
)
review = reconcile_system_ref_with_protocol(counter, ag, evidence_cache=evidence["cache"])
packet = dict(schema="discovery_feedback@2", feedback_id="pair-review", target_consumer="FormalChemGen",
              candidate_id=counter["system_ref_id"], candidate_revision=counter["system_sha256"],
              system_id=ag["system_id"], provenance_tier="simulated_benchmark",
              evidence_ref=evidence["collected"][0]["evidence_ref"] or
                           dict(doi="10.0000/simulated-benchmark", manifest_sha256=sha256_anchor(evidence)),
              delta_bound=dict(value=dict(num=3, den=100), unit="1", delta_space="linear",
                               delta_semantics="observable_residual"),
              falsified_mechanisms=[], non_identifiability_witnesses=[], runtime_breach_events=[],
              incompatibility_evidence=review["incompatibility_evidence"])
packet["evidence_ref"] = {k: packet["evidence_ref"][k] for k in ("doi", "manifest_sha256")}
ledger = AssumptionLedger(dict(schema="assumption_ledger@2", ledger_id="simulated-conditions",
    system_id=packet["system_id"], provenance_tier=packet["provenance_tier"], parameters=[], mechanisms=[],
    candidates=[{k: packet[k] for k in ("candidate_id", "candidate_revision")}],
    operating_windows=[], hypotheses=[], delta_bound=packet["delta_bound"]))
packet["assumption_ledger_ref"] = ledger.reference
packet = json.loads(emit_discovery_feedback(packet, ledger))
Path("response.json").write_text(json.dumps(dict(actual=actual, counterfactual=review, feedback=packet,
                                               protocol=spec, handoff=handoff,
                                               records=request["records"], settings=settings, pair=evidence["collected"][0])))
"""


def lab_roundtrip(model, result, live=False):
    from formalchemgen.lab_bridge import export_system_ref_v2, ingest_discovery_feedback_v2

    from formalchemgen.lab_bridge import export_experiment_observation_v2, import_experiment_observation_v2

    ref = result["lab"]["system_ref"]
    report = result["optimization"]
    best = next(iter(report.dominating_candidates), None)
    if best is None:
        return dict(status="not_run", reason="no admissible candidate for Lab protocol")
    u = best.operating_point
    settings = dict(V_op=str(u["V_op"]), V_regen=META["V_regen_V"], T=str(u["T"]),
                    t_op=str(u["t_op"]), t_regen=str(u["t_regen"]), cycles="1",
                    horizon_s=str(u["t_op"] + u["t_regen"]), voltage=[META["V_regen_V"], str(u["V_op"])],
                    nominal_current_density_A_cm2=str(j_op(u) / 1000),
                    scope="Dual-potential pulsed chronoamperometry (operating + regeneration phases)")
    simulated = []
    params = {k: v.mid for k, v in result["feasible_set"].inner[0].items()}
    for i, row in enumerate(result["next_calibration_experiments"]):
        point = row["operating_point"]
        value = model.observable(FE).evaluate_point(params, point)
        simulated.append(Observation(f"simulation-{i}", FE, point, I(value, value), "1",
            "simulated_benchmark", "hard_bound", None, "unpublished simulation", "generated",
            row["purpose"], evidence_tier="simulated_benchmark", conditions_meta=META))
    records = [export_experiment_observation_v2(o, model, system_id="co2rr",
               provenance_tier="simulated_benchmark") for o in simulated]
    root = Path(os.environ.get("FORMALCHEMLAB_ROOT", Path(__file__).resolve().parents[3] / "FormalChemLab"))
    python = Path(os.environ.get("FORMALCHEMLAB_PYTHON", root / ".venv/bin/python")).absolute()
    if not python.is_file():
        return dict(status="not_run", reason="Lab interpreter unavailable")
    counter = replace(model, name="KOH counterfactual", material_ids=("CO2", "KOH", "Cu_PTFE", "IrO2_Ti"),
                      literature_conditions=())
    other = export_system_ref_v2(counter, cert_result=None, screen_status="unknown")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        (path / "request.json").write_text(json.dumps(dict(ref=ref, counter=other, live=live,
                                                          settings=settings, records=records)))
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
    s = result["feasible_set"]
    output = dict(status=s.status, stop=s.stop_reason, inner=len(s.inner), boundary=len(s.boundary),
                  pruned_ratio=float(s.pruned_volume_ratio))
    if "optimization" not in result:
        return output
    report, cert, oed = result["optimization"], result["certificate"], result["oed"]
    lab = result["roundtrip"]
    output.update(evidence_stage=result["evidence_stage"], recommendation_status=result["recommendation_status"],
                  recommended_operating_point=result["recommended_operating_point"],
                  claim_scope=result["lab"]["system_ref"]["claim_scope"],
                  holdout={r.observation_id: [float(r.predicted_interval.lower), float(r.predicted_interval.upper),
                                              r.consistent] for r in result["holdout"]},
                  external_comparisons=[r.to_canonical_dict() for r in report.external_comparisons],
                  diagnostics=result["diagnostics"], paired_winners=len(report.dominating_candidates),
                  kinetic=len(report.kinetic_failure_controls),
                  salt_violations=sum(bool(e.safety_violations) for e in report.evaluations),
                  pressure_violations=sum(bool(e.unsat_core) for e in report.evaluations),
                  oed_gap=float(oed.max_gap), oed_point={k: str(v) for k, v in (oed.recommended_point or {}).items()},
                  lean="not_run" if cert is None else cert.cert_status,
                  axioms={} if cert is None else cert.axioms_by_theorem,
                  lint=[] if cert is None else cert.lint_warnings,
                  lab=lab["status"], protocol=lab.get("settings"), simulated_records=len(lab.get("records", [])),
                  live=lab.get("live"), pair_status=lab.get("pair", {}).get("status"))
    if report.dominating_candidates:
        best = report.dominating_candidates[0]
        output.update(diagnostic_point={k: str(v) for k, v in best.operating_point.items()},
                      paired_gain_interval=best.paired_gain_interval.to_canonical_dict(),
                      intervals={k: [float(v.lower), float(v.upper)] for k, v in best.intervals.items()})
    return output
