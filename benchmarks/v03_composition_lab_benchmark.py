"""Run the fourteen v0.3 Composition, interval and lab-bridge benchmark cases."""

import argparse
from dataclasses import replace
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.v03_lab_bridge.run_v03_demo import (
    audit_certificate, competing_pair, interval_inputs, synthetic_feedback_inputs,
)
from formalchemgen import (
    ParameterIntervalSpec, RatInterval, apply_falsification_feedback, check_interval_encloses_nominal,
    exp_interval, export_model_discrepancy_cert, generate_certificate, lab_canonical_sha256,
    outward_round, predict_interval, run_discovery, screen_mechanism, structural_sha256, validate_lab_bundle,
)
from formalchemgen.discover import generate_her_candidates, her_objectives
from formalchemgen.her_models import build_langmuir_tafel_parent
from formalchemgen.intervals import exp_rat_bounds
from formalchemgen.oer_models import build_oer_parent
from formalchemgen.reactor_models import build_catalytic_reactor_parent
from formalchemgen.schema import (
    CHECK_SCREEN_PORT_TYPE, STATUS_CERT_VERIFIED, STATUS_SCREEN_REJECTED, certificate_module_prefix,
)


def rejects(message, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError as exc:
        return message in str(exc)
    return False


def fingerprint_case(vh, low_drive, vht, vt):
    node, *others = vh.nodes
    duplicated = replace(node, derived_constraints=(*node.derived_constraints, node.derived_constraints[0]))
    screened = screen_mechanism(replace(vh, nodes=(duplicated, *others)))
    return (structural_sha256(low_drive) == structural_sha256(vh)
            and low_drive.canonical_sha256() != vh.canonical_sha256()
            and len({structural_sha256(g) for g in (vh, vht, vt)}) == 3
            and (screened.status, screened.failed_check_id) == (STATUS_SCREEN_REJECTED, CHECK_SCREEN_PORT_TYPE))


def interval_case(graphs):
    for graph in graphs:
        box, delta = interval_inputs(graph)
        baseline = predict_interval(graph, param_intervals=box)
        pred = predict_interval(graph, param_intervals=box, discrepancy=delta)
        model = RatInterval(baseline.model_lower, baseline.model_upper)
        if delta.delta_space == "linear":
            expected = model + RatInterval(-delta.delta_bound, delta.delta_bound)
        else:
            factors = RatInterval(exp_rat_bounds(-delta.delta_bound).lower, exp_rat_bounds(delta.delta_bound).upper)
            expected = outward_round(model * factors)
        if not (check_interval_encloses_nominal(graph, pred)
                and (pred.model_lower, pred.model_upper) == (model.lower, model.upper)
                and (pred.total_lower, pred.total_upper) == (expected.lower, expected.upper)
                and pred.parameter_box_width == model.width > 0
                and pred.discrepancy_width_increment == expected.width - model.width > 0):
            return False
    return True


def manifold_case(oer):
    for free_axis, dependent, unit in (("Ea_fwd_0", "Ea_rev_3", "J/mol"), ("A_fwd_0", "A_rev_3", "s^-1")):
        free, fixed = (oer.param_map()[k] for k in (free_axis, dependent))
        box = (ParameterIntervalSpec(free_axis, free - 1, free + 1, unit, "assumed", "Synthetic free axis"),
               ParameterIntervalSpec(dependent, fixed, fixed, unit, "assumed", "Synthetic coupled axis"))
        if not rejects("Wegscheider manifold closure", predict_interval, oer, param_intervals=box):
            return False
    return True


def thermal_case(reactor):
    pred = predict_interval(reactor, observable="thermal_margin")
    psi = reactor.param_map()["semenov_psi"]
    reference = exp_interval(RatInterval(-1, -1)) - RatInterval.from_point(psi)
    float_check = Fraction(math.exp(-1.0) - float(psi))
    return (isinstance(pred.model_lower, Fraction) and isinstance(pred.model_upper, Fraction)
            and pred.model_lower <= reference.lower < reference.upper <= pred.model_upper
            and pred.model_lower < float_check < pred.model_upper)


def raw_digest_case(graph, exported):
    # Simulate an external producer whose original rational spelling must survive validation.
    item = exported["ensemble"]["candidates"][0]
    ref, params = item["mechanism_ref"], item["parameter_intervals"]
    datum = dict(value_lower="2/4", value_upper="2/4")
    box, delta = interval_inputs(graph)
    pred = predict_interval(graph, param_intervals=box, discrepancy=delta)
    eta = str(graph.param_map()["eta"])
    domain = {"eta": dict(lower=eta, upper=eta, unit="V")}
    obs = dict(schema="observable_observation@1", observation_id="external-synthetic-1", **datum,
               quantity=pred.observable_quantity, unit=pred.observable_unit, operating_conditions=domain,
               uncertainty_type="simulated_benchmark", bound_interpretation="hard_bound", coverage_factor=None,
               dataset_doi="none (generated example)", dataset_license="CC0-1.0",
               source="Synthetic external record", data_sha256=lab_canonical_sha256(datum))
    raw = json.dumps([obs], sort_keys=True, separators=(",", ":")).encode("utf-8")
    raw_digest = hashlib.sha256(raw).hexdigest()
    cert = export_model_discrepancy_cert(ref, params, [obs], pred, cert_id="raw-external", operating_domain=domain)
    validate_lab_bundle(ref, params, [obs], cert)
    normalized = dict(obs, value_lower="1/2", value_upper="1/2")
    return (raw == json.dumps([obs], sort_keys=True, separators=(",", ":")).encode("utf-8")
            and cert["input_digests"]["observations_sha256"] == raw_digest != lab_canonical_sha256([normalized])
            and rejects("input digest mismatch", validate_lab_bundle, ref, params, [normalized], cert))


def false_proof_case(graph, exported, directory):
    member = exported["ensemble"]["candidates"][0]
    box, delta = interval_inputs(graph)
    pred = predict_interval(graph, param_intervals=box, discrepancy=delta)
    args = (member["mechanism_ref"], member["parameter_intervals"], [], pred)
    # Use existing files so each forged claim fails on the backend or the suffix.
    lean_file = directory / "unverified.lean"
    lean_file.write_text("-- Synthetic benchmark fixture\n", encoding="utf-8")
    for backend, path in (("python_interval", lean_file), ("lean4_rat", Path(__file__))):
        if not rejects("verified requires a Lean checker", export_model_discrepancy_cert, *args,
                       cert_id="synthetic-claim", operating_domain={}, checker_backend=backend,
                       lean_certificate_path=path, proof_status="verified"):
            return False
    return True


def oed_case(exported, overlapping):
    for bundle, degenerate in ((exported, False), (overlapping, True)):
        ensemble = bundle["ensemble"]
        left, right = (m["predictions"] for m in ensemble["candidates"])
        gaps = []
        for first, second, row in zip(left, right, ensemble["separations"], strict=True):
            lo1, hi1 = (Fraction(first[k]) for k in ("total_lower", "total_upper"))
            lo2, hi2 = (Fraction(second[k]) for k in ("total_lower", "total_upper"))
            gap = max(Fraction(0), lo1 - hi2, lo2 - hi1)
            if row["pairwise_separation"] != [["0", str(gap)], [str(gap), "0"]]:
                return False
            gaps.append(gap)
        index = gaps.index(max(gaps))
        if not (ensemble["recommended_grid_index"] == index
                and ensemble["recommended_witness_condition"] == ensemble["condition_grid"][index]
                and ensemble["degenerate_separation"] is degenerate and (max(gaps) == 0) == degenerate):
            return False
    return True


def feedback_case(report, vh, exported):
    ref_id = exported["ensemble"]["candidate_ref_ids"][0]
    for kind, claim, with_evidence, expected in (
        ("hard_bound", False, True, "falsified_hard_bound"),
        ("expanded_uncertainty", True, True, "inconsistent_at_coverage"),
        ("hard_bound", True, False, "claimed_falsified_unverified"),
    ):
        inputs = synthetic_feedback_inputs(vh, exported, interpretation=kind, claim=claim)
        if not with_evidence:
            inputs = {"discrimination_result": inputs["discrimination_result"]}
        overlay = apply_falsification_feedback(report, **inputs)
        status = next(c.status for c in overlay.candidate_statuses if c.mechanism_ref_id == ref_id)
        if status != expected or ref_id in overlay.surviving_ids:
            return False
    return True


def immutability_case(report, vh, exported, directory):
    if report.cert_verified_count != 2 or any(c.cert_status != STATUS_CERT_VERIFIED for c in report.candidates):
        return False
    before = report.to_canonical_json().encode("utf-8")
    artifacts = {p: p.read_bytes() for p in directory.rglob("*") if p.is_file()}
    inputs = synthetic_feedback_inputs(vh, exported)
    overlay = apply_falsification_feedback(report, **inputs)
    ref = inputs["mechanism_refs"][0]["mechanism_ref_id"]
    candidate = next(c for c in overlay.candidate_statuses if c.mechanism_ref_id == ref)
    return (candidate.status == "falsified_hard_bound" and candidate.cert_status == STATUS_CERT_VERIFIED
            and overlay.certificates_untouched is True and before == report.to_canonical_json().encode("utf-8")
            and bool(artifacts) and all(path.read_bytes() == data for path, data in artifacts.items()))


def run_benchmark(directory, formalchem_root):
    her = {g.name: g for g in generate_her_candidates()}
    vh, vt, vht = (her[name] for name in ("VolmerHeyrovsky", "VT", "VHT"))
    oer, reactor = build_oer_parent(), build_catalytic_reactor_parent()
    results = []

    def record(case, matched):
        results.append(dict(case=case, matched=matched))

    def generate(graph):
        return generate_certificate(graph, directory / graph.name, certificate_module_prefix(graph),
                                    formalchem_root=formalchem_root)

    for case, graph in (("her_7theorem_vht_verified", vht), ("oer_7theorem_open_network_verified", oer),
                        ("reactor_7theorem_wiring_verified", reactor)):
        manifest = generate(graph)
        verified = audit_certificate(graph, manifest.parent, manifest, formalchem_root)
        record(case, verified.status == STATUS_CERT_VERIFIED)

    record("fault_langmuir_tafel_no_surface_cycle",
           rejects("no nonzero nonnegative surface T-invariant", generate, build_langmuir_tafel_parent()))
    unwired = replace(reactor, wires=tuple(w for w in reactor.wires if w.carrier != "k_eff"))
    record("fault_reactor_unwired_keff_rejected", rejects("missing reactor sizing connection from k_eff",
                                                          generate, unwired))
    record("multiscale_structural_fingerprint_invariance", fingerprint_case(vh, her["VH_LowDrive"], vht, vt))
    record("interval_nominal_enclosure_and_delta_decomposition", interval_case((vh, oer, reactor)))
    record("fault_oer_wegscheider_manifold_violation", manifold_case(oer))
    record("reactor_thermal_margin_exact_rational_exp_neg1", thermal_case(reactor))
    exported = competing_pair((vh, vt))
    record("lab_contract_raw_nonreduced_rat_digest", raw_digest_case(vh, exported))
    record("fault_python_interval_verified_claim_rejected", false_proof_case(vh, exported, directory))
    record("competing_ensemble_oed_and_degenerate_flag", oed_case(exported, competing_pair((vh, vht))))
    cert_dir = directory / "feedback"
    report = run_discovery((vh, vt), objectives_fn=her_objectives, maximize_keys=("abs_current",),
                           cert_dir=cert_dir, formalchem_root=formalchem_root)
    record("falsification_three_tier_and_omitted_claim", feedback_case(report, vh, exported))
    record("certificate_immutability_under_falsification", immutability_case(report, vh, exported, cert_dir))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formalchem-root", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        results = run_benchmark(Path(directory), args.formalchem_root)
    matched = sum(row["matched"] for row in results)
    if args.json:
        print(json.dumps(results, indent=2, sort_keys=True))
    else:
        for row in results:
            print(f"{row['case']}: {'matched' if row['matched'] else 'failed'}")
        print(f"{matched}/14 cases matched")
    return int(len(results) != 14 or matched != 14)


if __name__ == "__main__":
    sys.exit(main())
