"""Li et al. (Nature 2024) case inputs with assumed brackets and a phenomenological water response."""
from dataclasses import replace
from fractions import Fraction as F
from itertools import product
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys
import tempfile

from formalchemgen.intervals import RatInterval as I
from formalchemgen.inversion import InversionBudget
from formalchemgen.model import (LinearConstraint, MechanisticModel, ObservableSpec, Observation,
                                 OperatingVariable, ParameterSpec, Reaction, SafetySpec, Species,
                                 exact_point)

DOI = "10.1038/s41586-024-07276-5"
DELTA = {"FE": I("-0.03", "0.03"), "V_cell": I("-0.25", "0.25")}
CONV, HER, WATER, V0 = "theta_conv", "theta_her", "theta_w", "theta_V0"


def point(**updates):
    return exact_point(dict(j_on=6, t_on=60, t_rest=413, c_EtOH=43, c_H2O="6.5",
                            L_gap=4, p_gas=1, p_liq=1, T=298) | updates)


def observations():
    def obs(label, u, lo, hi, source, name="FE"):
        return Observation(label, name, u, I(lo, hi), "1" if name == "FE" else "V",
                           "assumed", "hard_bound", None, DOI, "license unverified", source)

    high = point(j_on=60, t_on=1, t_rest="7.79", c_EtOH=172, L_gap=1)
    training = (obs("cycling", point(t_rest=60), ".344", ".356", "Table S1 DG cycling"),
                obs("controlled", point(), ".691", ".703", "Table S1 DG controlled cycling"),
                obs("water", point(c_H2O=21), ".06", ".08", "Water challenge"),
                obs("voltage", point(), "3.9", "4.1", "Short run", "V_cell"))
    holdout = (obs("300h", point(c_H2O=14), ".63", ".65", "Table S5, assumed 413 s rest"),
               obs("high_V", high, "4.2", "4.4", "Methods: -60 mA/cm2 on Cu/SSC (1 mm central electrolyte chamber)", "V_cell"),
               obs("high_FE", high, ".58", ".66", "Methods: -60 mA/cm2 on Cu/SSC (1 mm central electrolyte chamber)"))
    return training, holdout


def chemistry():
    species = (Species("Li+", (("Li", 1),), 1), Species("e-", (), -1),
               Species("Li", (("Li", 1),)), Species("N2", (("N", 2),)),
               Species("Li3N", (("Li", 3), ("N", 1))),
               Species("EtOH", (("C", 2), ("H", 6), ("O", 1))),
               Species("NH3", (("N", 1), ("H", 3))),
               Species("LiOEt", (("Li", 1), ("O", 1), ("C", 2), ("H", 5))),
               Species("H2", (("H", 2),)), Species("H+", (("H", 1),), 1))
    reactions = (
        Reaction("plating", (("Li+", 1), ("e-", 1)), (("Li", 1),)),
        Reaction("nitridation", (("Li", 6), ("N2", 1)), (("Li3N", 2),)),
        Reaction("protonation", (("Li3N", 1), ("EtOH", 3)), (("NH3", 1), ("LiOEt", 3))),
        Reaction("HOR", (("H2", 1),), (("H+", 2), ("e-", 2))),
        Reaction("regeneration", (("LiOEt", 1), ("H+", 1)), (("Li+", 1), ("EtOH", 1))))
    return species, reactions


def _narrow(box, key, interval):
    # Grid rounding is outward only, to limit denominator growth across sweeps.
    if interval is None:
        return False
    box[key] = box[key].intersect(interval.outward_round())
    return box[key] is not None


WATER_POWER = 12
C_ETOH_REF_MM = F(43)  # Reference ethanol concentration in Table S1 (mM)
OHMIC_CONDUCTIVITY_SCALE = F(43)  # 10 mm/cm * 4.3 mS/cm measured electrolyte conductivity (mA*mm/(cm2*V))


def build_model(water_power=WATER_POWER):
    def factors(u):
        a = u["j_on"] * u["t_on"] * C_ETOH_REF_MM / (u["t_rest"] * u["c_EtOH"])
        return a, F(1, 2) + u["c_EtOH"] / (2 * C_ETOH_REF_MM), (u["c_H2O"] / 18) ** water_power

    def fe(p, u):
        a, b, c = factors(u)
        return 1 / ((1 + a / p[CONV]) * (1 + b * p[HER] + c * p[WATER]))

    def contract(box, u, admissible):
        a, b, c = factors(u)
        target = admissible.intersect(fe(box, u))
        if target is None:
            return None
        # Back-propagate reciprocal product, then isolate each positive factor.
        second = 1 + b * box[HER] + c * box[WATER]
        ratio = (1 / target / second - 1).intersect(a / box[CONV])
        if ratio is None or not _narrow(box, CONV, a / ratio):
            return None
        loss = 1 / target / (1 + a / box[CONV]) - 1
        if not _narrow(box, HER, (loss - c * box[WATER]) / b):
            return None
        if c and not _narrow(box, WATER, (loss - b * box[HER]) / c):
            return None
        return box

    def ohmic(u):
        return u["j_on"] * u["L_gap"] / OHMIC_CONDUCTIVITY_SCALE

    def voltage(p, u):
        return p[V0] + ohmic(u)

    def contract_voltage(box, u, adm):
        box[V0] = box[V0].intersect(adm - ohmic(u))
        return box if box[V0] else None

    def rate_umol(p, u):
        duty = u["t_on"] / (u["t_on"] + u["t_rest"])
        return u["j_on"] * duty * fe(p, u) * F(1000, 289455)

    signs = {CONV: 1, HER: -1, WATER: -1, V0: 0}
    observables = (
        ObservableSpec("FE", "1", fe, fe, signs, contract,
                       f"1/((1+j_on*t_on*43/(theta_conv*t_rest*c_EtOH))*"
                       f"(1+theta_her*(1/2+c_EtOH/86)+theta_w*(c_H2O/18)^{water_power}))"),
        ObservableSpec("V_cell", "V", voltage, voltage, {CONV: 0, HER: 0, WATER: 0, V0: 1},
                       contract_voltage, "theta_V0+j_on*L_gap/43"),
        ObservableSpec("r_NH3_umol", "umol/s/cm2", rate_umol, monotonic_signs=signs,
                       equation="j_on*t_on/(t_on+t_rest)*FE*1000/289455"),
        ObservableSpec("r_NH3", "nmol/s/cm2", lambda p, u: 1000 * rate_umol(p, u),
                       monotonic_signs=signs, equation="1000*r_NH3_umol"),
        ObservableSpec("EE", "1", lambda p, u: F(117, 100) * fe(p, u) / voltage(p, u),
                       monotonic_signs=signs | {V0: -1}, equation="1.17*FE/V_cell"))
    variables = tuple(OperatingVariable(k, I(l, h), unit) for k, l, h, unit in (
        ("p_gas", 0, 10, "bar"), ("p_liq", 0, 10, "bar"), ("T", 273, 353, "K"),
        ("c_H2O", 0, 30, "mM"), ("L_gap", 1, 4, "mm"), ("j_on", 1, 60, "mA/cm2"),
        ("t_on", 1, 120, "s"), ("t_rest", 1, 600, "s"), ("c_EtOH", 10, 200, "mM")))
    constraints = (
        LinearConstraint("gas_over", (("p_gas", 1), ("p_liq", -1)), "1/25", is_barrier=True),
        LinearConstraint("liquid_over", (("p_liq", 1), ("p_gas", -1)), "1/25", is_barrier=True),
        LinearConstraint("water_limit", (("c_H2O", 1),), "16.1"))
    params = tuple(ParameterSpec(k, I(l, h), unit, "assumed prior") for k, l, h, unit in (
        (CONV, 1, 20, "mA/cm2"), (HER, "1/50", 2, "1"), (WATER, 0, 12, "1"), (V0, "2.6", "3.8", "V")))
    return MechanisticModel("Li 2024 Li-NRR", "li_nrr", ("LiBF4", "DG", "PtAu_HOR", "SSC"),
                            ("anode", "cathode", "electrolyte"), *chemistry(), params, variables,
                            constraints, (SafetySpec("voltage_limit", "V_cell", "4.5"),), observables,
                            (DOI, "1 M LiBF4/DG, 25 cm2 316 SSC GDE, 30 um pores, PtAu/SSC HOR"),
                            ("SEI aging and transport dynamics omitted",
                             "Water exponent compared against 300 h data during model selection",
                             "Assumed brackets and operating conditions require source verification"),
                            ("T=298 K, common pressure=1 bar, 300 h rest=413 s assumed",))


def grid():
    for gap, j in product((1, 2, 4), (6, 12, 18, 24, 30, 40, 60)):
        yield point(L_gap=gap, j_on=j, t_on=2, t_rest=32, c_EtOH=86)
    for ethanol, rest in product((43, 86, 172), (1, 8, 20)):
        yield point(L_gap=1, j_on=30, t_on=1, t_rest=rest, c_EtOH=ethanol)
    yield point(p_gas="1.08")
    yield point(c_H2O=25)


def hypotheses(model):
    for label, conv, her in (("HER", I("5.1", "5.2"), I(".245", ".255")),
                             ("clearance", I("3.6", "3.7"), I(".135", ".145"))):
        bounds = {CONV: conv, HER: her, WATER: I("1.6", "1.8")}
        yield replace(model, name=model.name + " " + label, parameters=tuple(
            replace(p, prior=bounds.get(p.name, p.prior)) for p in model.parameters))


def high_current_bound(model, training, holdout):
    """Additional analytic bound specialized to the two DG pulses and the high-current point."""
    cycling, controlled = training[:2]
    high = next(o for o in holdout if o.observation_id == "high_FE")
    low = (cycling.measured_interval - DELTA["FE"]).lower
    upper = (controlled.measured_interval - DELTA["FE"]).upper

    def load(obs):
        u = obs.operating_point
        return u["j_on"] * u["t_on"] * C_ETOH_REF_MM / (u["t_rest"] * u["c_EtOH"])

    a, k, h = map(load, (cycling, controlled, high))
    ethanol = F(1, 2) + high.operating_point["c_EtOH"] / (2 * C_ETOH_REF_MM)
    # z = 1/conv. The two training points share B = 1 + her + water_loss.
    # low*(1+a*z) <= upper*(1+k*z), B >= 1/(upper*(1+k*z)).
    z_max = (upper - low) / (low * a - upper * k)
    water = next(p for p in model.parameters if p.name == WATER)
    loss = water.prior.upper * (high.operating_point["c_H2O"] / 18) ** WATER_POWER
    if not (h > k > 0 and z_max > 0 and ethanol >= 1
            and all(o.operating_point["c_EtOH"] == C_ETOH_REF_MM for o in (cycling, controlled))
            and all(o.operating_point["c_H2O"] == high.operating_point["c_H2O"]
                    for o in (cycling, controlled))):
        raise ValueError("inapplicable DG pulse bound")

    def denominator(z):
        return (1 + h * z) * (ethanol / (upper * (1 + k * z)) - (ethanol - 1) * (1 + loss))

    # The rational term (1+h*z)/(1+k*z) is concave for h>k; its affine
    # correction preserves concavity. A lower bound occurs at an endpoint.
    minimum = min(denominator(F(0)), denominator(z_max))
    if minimum <= 0:
        raise ValueError("nonpositive denominator bound")
    ceiling = 1 / minimum + DELTA["FE"].upper
    return dict(upper_with_delta=str(ceiling), inconsistent=ceiling < high.measured_interval.lower)


def discrepancy_sensitivity(report):
    def adjusted(e):
        u = e.operating_point
        fe = e.intervals["FE"] + DELTA["FE"]
        voltage = e.intervals["V_cell"] + DELTA["V_cell"]
        rate = fe * (u["j_on"] * u["t_on"] / (u["t_on"] + u["t_rest"]) * F(10**6, 289455))
        return fe, voltage, rate

    baseline = adjusted(report.baseline_eval)[2].upper
    candidates = []
    for e in report.dominating_candidates:
        fe, voltage, rate = adjusted(e)
        if fe.lower >= F(1, 2) and voltage.upper <= F("4.5") and rate.lower > baseline:
            candidates.append(dict(point={k: str(v) for k, v in e.operating_point.items()},
                                   baseline_best=str(baseline), worst_rate=str(rate.lower),
                                   worst_FE=str(fe.lower), max_V=str(voltage.upper)))
    return sorted(candidates, key=lambda row: F(row["worst_rate"]), reverse=True)


def run(out, *, live_openalex=False, formalchem_root=None):
    from formalchemgen.workflow import run_v2_pipeline

    model = build_model()
    training, holdout = observations()
    bound = high_current_bound(model, training, holdout)
    high_fe = I(0, F(bound["upper_with_delta"]) - DELTA["FE"].upper)
    result = run_v2_pipeline(model, training, holdout_prediction_bounds={"high_FE": high_fe}, discrepancy_delta=DELTA, holdout_observations=holdout,
        candidate_points=grid(), baseline_point=point(), objective_name="r_NH3", failure_observable="FE",
        failure_threshold=F(2, 5), extra_min_bounds={"FE": F(1, 2)}, out_dir=out, budget=InversionBudget(max_leaves=2048),
        oed_models=tuple(hypotheses(model)), oed_observable="FE", formalchem_root=formalchem_root)
    if "lab" in result:
        diagnostics = dict(high_FE=bound,
                           discrepancy_adjusted=discrepancy_sensitivity(result["optimization"]))
        result["diagnostics"] = diagnostics
        (Path(out) / "diagnostics.json").write_text(json.dumps(diagnostics, indent=2))
        result["roundtrip"] = lab_roundtrip(model, result["lab"]["system_ref"], live_openalex)
        (Path(out) / "roundtrip.json").write_text(json.dumps(result["roundtrip"], indent=2))
    return result


# Runs exclusively under the sibling interpreter. JSON files are the only interchange.
_LAB = r"""
import json
from pathlib import Path
from formalchemlab.assumptions import AssumptionLedger
from formalchemlab.bridge.formalchemgen_sidecar import (
    read_system_ref_v2, reconcile_system_ref_with_protocol, emit_discovery_feedback)
from formalchemlab.bridge.pair_evidence import collect_pair_evidence_openalex
from formalchemlab.contracts import sha256_anchor
from formalchemlab.engines.protocols import electrochem_cell as ec

request = json.loads(Path("request.json").read_text())
ref, counter = (read_system_ref_v2(request[k]) for k in ("ref", "counter"))
steps = [ec.electrolyte_dosing("1"), ec.electrode_conditioning("60"),
         ec.chronopotentiometry("0.006", "60"), ec.safe_cell_shutdown()]
def protocol(salt):
    return ec.compile_protocol(steps, system_id="li-nrr", spec_id="cell", cert_id="static",
        contract_id=salt, provenance_tier="simulated_benchmark", domain_profile="li_nrr",
        operating_setpoints=dict(current_density_A_cm2="0.006", temperature_K="298",
                                 feed_electrolyte=salt + "/DG"),
        cell_voltage_V=("3.65", "4.35"), voltage_ceiling_V="4.5", horizon_s=60, dwell_s=1,
        feed_material_ids=[salt, "DG"], electrode_material_ids=["PtAu_HOR", "SSC"],
        max_transmembrane_dp_bar="1/25")[2]

actual = reconcile_system_ref_with_protocol(ref, protocol("LiBF4"))
ag = protocol("LiNTf2")
challenge = reconcile_system_ref_with_protocol(counter, ag)
challenge["incompatibility_evidence"] = [row for row in challenge["incompatibility_evidence"]
                                         if row["pair_id"] == "LiNTf2::PtAu_HOR"]
fixture = dict(results=[dict(title="Synthetic fixture LiNTf2 PtAu_HOR poisoning",
                             doi="10.0000/simulated-benchmark", abstract_inverted_index={})])
live = request["live"]
evidence = collect_pair_evidence_openalex(
    challenge,
    domain_context="lithium-mediated ammonia synthesis",
    material_aliases={"LiNTf2": ["LiTFSI", "LiNTf2", "TFSI"], "PtAu_HOR": ["PtAu", "hydrogen oxidation", "HOR"]},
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
Path("response.json").write_text(json.dumps(dict(actual=actual, counterfactual=review, feedback=packet)))
"""


def lab_roundtrip(model, ref, live=False):
    from formalchemgen.lab_bridge import export_system_ref_v2, ingest_discovery_feedback_v2

    root = Path(os.environ.get("FORMALCHEMLAB_ROOT", Path(__file__).resolve().parents[3] / "FormalChemLab"))
    python = Path(os.environ.get("FORMALCHEMLAB_PYTHON", root / ".venv/bin/python")).absolute()
    if not python.is_file():
        return dict(status="not_run", reason="Lab interpreter unavailable")
    counter = replace(model, name="LiNTf2 counterfactual", material_ids=("DG", "LiNTf2", "PtAu_HOR", "SSC"),
                      literature_conditions=())
    other = export_system_ref_v2(counter, cert_result=None, screen_status="unknown")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        (path / "request.json").write_text(json.dumps(dict(ref=ref, counter=other, live=live)))
        subprocess.run([python, "-B", "-c", _LAB], cwd=path, timeout=90, check=True,
                       env=dict(os.environ, PYTHONPATH=str(root.resolve() / "src")))
        response = json.loads((path / "response.json").read_text())
    ingestion = ingest_discovery_feedback_v2(response["feedback"], system_ref=other)
    return dict(status="ok", live=live, ingestion=ingestion, **response)


def summary(result):
    s = result["feasible_set"]
    output = dict(status=s.status, stop=s.stop_reason, inner=len(s.inner), boundary=len(s.boundary),
                  inner_ratio=float(s.inner_volume_ratio), outer_ratio=float(s.outer_volume_ratio),
                  pruned_ratio=float(s.pruned_volume_ratio))
    if "optimization" not in result:
        return output
    report, cert, oed = result["optimization"], result["certificate"], result["oed"]
    best = next(iter(report.dominating_candidates), None)
    lab = result["roundtrip"]
    diagnostics = result["diagnostics"]
    output.update(high_FE_ceiling=float(F(diagnostics["high_FE"]["upper_with_delta"])),
                  high_FE_inconsistent=diagnostics["high_FE"]["inconsistent"],
                  discrepancy_adjusted=[{k: (v if k == "point" else float(F(v))) for k, v in row.items()}
                                        for row in diagnostics["discrepancy_adjusted"]],
                  holdout={r.observation_id: [float(r.predicted_interval.lower),
                  float(r.predicted_interval.upper), r.consistent] for r in result["holdout"]},
                  baseline_best=float(report.baseline_eval.objective_interval.upper),
                  winners=len(report.dominating_candidates), kinetic=len(report.kinetic_failure_controls),
                  hardware=len(report.hardware_infeasible_controls), oed_gap=float(oed.max_gap),
                  oed_point={k: str(v) for k, v in oed.recommended_point.items()},
                  lean=cert.cert_status, axioms=cert.axioms_by_theorem, lint=cert.lint_warnings,
                  lab=lab["status"], blocked=lab.get("ingestion", {}).get("has_blocking_falsification"))
    if best:
        output.update(worst_rate_nmol=float(best.objective_interval.lower),
                      worst_FE=float(best.intervals["FE"].lower), max_V=float(best.intervals["V_cell"].upper),
                      recommended={k: str(v) for k, v in best.operating_point.items()})
    return output


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("outputs/nature2024"))
    parser.add_argument("--live-openalex", action="store_true")
    parser.add_argument("--formalchem-root")
    args = parser.parse_args(argv)
    result = run(args.out, live_openalex=args.live_openalex, formalchem_root=args.formalchem_root)
    print(json.dumps(summary(result), indent=2))
    return int("certificate" not in result)


if __name__ == "__main__":
    sys.exit(main())
