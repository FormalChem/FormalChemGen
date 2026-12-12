"""Discover and certify mechanisms, select discriminating conditions and replay synthetic evidence."""

import argparse
from fractions import Fraction
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from formalchemgen import (
    ModelDiscrepancySpec, ParameterIntervalSpec, apply_falsification_feedback,
    check_interval_encloses_nominal, collect_multiscale_assumptions, export_competing_ensemble,
    export_model_discrepancy_cert, lab_canonical_sha256, predict_interval, run_discovery,
    screen_mechanism, structural_sha256, verify_certificate,
)
from formalchemgen.discover import (
    generate_her_candidates, generate_oer_candidates, generate_reactor_candidates,
    her_objectives, oer_objectives, reactor_objectives,
)
from formalchemgen.schema import (
    STATUS_CERT_VERIFIED, STATUS_SCREEN_FEASIBLE, STATUS_SIM_PASSED, candidate_artifact_dirname,
    required_theorems_for_mechanism,
)


def interval_inputs(graph):
    parameter, observable, space = {
        "her_surface": ("kV0", "net_current", "linear"),
        "oer_surface": ("A_fwd_0", "oer_current", "linear"),
        "catalytic_reactor": ("A0", "k_eff", "log"),
    }[graph.kinetic_spec.family]
    nominal = graph.param_map()[parameter]
    radius = nominal / 100
    box = ParameterIntervalSpec(parameter, nominal - radius, nominal + radius, "s^-1", "assumed",
                                "Synthetic example with a one percent parameter radius")
    delta = ModelDiscrepancySpec(Fraction(1, 1000), "observable_residual", space,
                                 observable, "s^-1", "Synthetic example at the reported conditions")
    return (box,), delta


def audit_certificate(graph, directory, manifest, root):
    verification = verify_certificate(directory, manifest, graph, formalchem_root=root)
    if verification.status != STATUS_CERT_VERIFIED:
        raise ValueError(f"{graph.name}: {verification.checks[-1].message}")
    required = tuple(name for name, _ in required_theorems_for_mechanism(graph))
    axioms = verification.axiom_map()
    allowed = {"propext", "Classical.choice", "Quot.sound"}
    if (len(required) != 7 or verification.verified_theorems != required or axioms.keys() != set(required)
            or any(set(used) - allowed for used in axioms.values())):
        raise ValueError(f"{graph.name}: incomplete theorem or axiom audit")
    return verification


def competing_pair(graphs, *, output_dir=None, screens=None, verifications=None):
    if graphs[0].kinetic_spec.family == "her_surface":
        axis, points = "eta", (Fraction(-1, 5), Fraction(-1, 10), Fraction(-1, 20))
    else:
        axis, points = "E_app", (Fraction(5, 4), Fraction(13, 10), Fraction(27, 20))
    inputs = {g.canonical_sha256(): interval_inputs(g) for g in graphs}
    return export_competing_ensemble(
        graphs, condition_domain={axis: (points[0], points[-1], "V")},
        condition_grid=[{axis: value} for value in points],
        param_intervals_by_graph={key: box for key, (box, _) in inputs.items()},
        discrepancy_by_graph={key: delta for key, (_, delta) in inputs.items()},
        screen_reports=screens, verifications=verifications, output_dir=output_dir,
    )


def synthetic_feedback_inputs(graph, exported, *, interpretation="hard_bound", claim=True):
    ensemble = exported["ensemble"]
    witness = ensemble["recommended_witness_condition"]
    member = next(candidate for candidate in ensemble["candidates"]
                  if candidate["mechanism_ref"]["graph_sha256"] == graph.canonical_sha256())
    ref = member["mechanism_ref"]
    parameters = member["parameter_intervals"]
    box, delta = interval_inputs(graph)
    point = {axis: Fraction(value["lower"]) for axis, value in witness.items()}
    prediction = predict_interval(graph, param_intervals=box, discrepancy=delta, operating_conditions=point)
    if json.loads(prediction.to_canonical_json()) != member["predictions"][ensemble["recommended_grid_index"]]:
        raise ValueError("Recomputed prediction differs from the recommended grid point")

    # A synthetic point strictly above the total envelope exercises the feedback contract.
    value = str(prediction.total_upper + 1)
    datum = dict(quantity=prediction.observable_quantity, unit=prediction.observable_unit,
                 operating_conditions=witness, value_lower=value, value_upper=value)
    obs = dict(schema="observable_observation@1", observation_id="synthetic-her-1", **datum,
               uncertainty_type="simulated_benchmark", bound_interpretation=interpretation,
               coverage_factor=None if interpretation == "hard_bound" else "2",
               dataset_doi="none (generated example)", dataset_license="CC0-1.0",
               data_sha256=lab_canonical_sha256(datum), source="Synthetic benchmark generated in memory")
    cert = export_model_discrepancy_cert(ref, parameters, [obs], prediction, cert_id="synthetic-her-delta",
                                         operating_domain=witness, discrepancy=delta)
    result = dict(exported["discrimination_task"], schema="discrimination_result@1",
                  witness_conditions=witness, falsified_ref_ids=[ref["mechanism_ref_id"]] if claim else [])
    return dict(discrimination_result=result, observations=[obs], discrepancy_certs=[cert],
                mechanism_refs=[ref], parameter_intervals_by_ref={ref["mechanism_ref_id"]: parameters})


def run_demo(output_dir, formalchem_root=None, skip_certificates=False):
    families = (
        (generate_her_candidates, ("VolmerHeyrovsky", "VT"), her_objectives, ("abs_current",)),
        (generate_oer_candidates, ("OER", "OER_LowBarrier"), oer_objectives, ("oer_current",)),
        (generate_reactor_candidates, ("CatalyticReactor",), reactor_objectives,
         ("effective_rate", "thermal_safety_margin")),
    )
    summary = {"families": {}, "ensembles": {}}
    cert_dir = output_dir / "certificates"
    for generate, names, objectives, maximize in families:
        by_name = {g.name: g for g in generate()}
        graphs = [by_name[name] for name in names]
        family = graphs[0].kinetic_spec.family
        report = run_discovery(graphs, objectives_fn=objectives, maximize_keys=maximize,
                               verify_certificates=not skip_certificates, formalchem_root=formalchem_root,
                               cert_dir=None if skip_certificates else cert_dir)
        candidates = {c.graph_sha256: c for c in report.candidates}
        members = []
        screens, verifications = {}, {}
        for graph in graphs:
            digest = graph.canonical_sha256()
            candidate = candidates[digest]
            if candidate.screen_status != STATUS_SCREEN_FEASIBLE or candidate.sim_status != STATUS_SIM_PASSED:
                raise ValueError(f"{graph.name}: discovery did not pass: {candidate}")
            screens[digest] = screen_mechanism(graph)
            audit = None
            if not skip_certificates:
                directory = cert_dir / candidate_artifact_dirname(graph)
                manifest = directory / "manifest.json"
                verification = audit_certificate(graph, directory, manifest, formalchem_root)
                verifications[digest] = verification
                audit = dict(manifest=manifest.relative_to(output_dir).as_posix(),
                             axioms_by_theorem=dict(verification.axioms_by_theorem))
            box, delta = interval_inputs(graph)
            prediction = predict_interval(graph, param_intervals=box, discrepancy=delta)
            enclosed = check_interval_encloses_nominal(graph, prediction)
            if not enclosed:
                raise ValueError(f"{graph.name}: parameter box excludes nominal simulation")
            members.append(dict(name=graph.name, graph_sha256=digest, structural_sha256=structural_sha256(graph),
                                multiscale_assumptions=collect_multiscale_assumptions(graph),
                                certificate=audit, nominal_enclosed=enclosed,
                                parameter_intervals=[json.loads(p.to_canonical_json()) for p in box],
                                prediction=json.loads(prediction.to_canonical_json())))
        summary["families"][family] = dict(discovery=json.loads(report.to_canonical_json()), mechanisms=members)
        if len(graphs) == 1:
            continue
        exported = competing_pair(graphs, output_dir=output_dir / family, screens=screens,
                                  verifications=verifications)
        ensemble = exported["ensemble"]
        index = ensemble["recommended_grid_index"]
        separation = ensemble["separations"][index]["total_separation"]
        if ensemble["degenerate_separation"] or Fraction(separation) <= 0:
            raise ValueError(f"{family}: no separating condition")
        summary["ensembles"][family] = dict(recommended_witness_condition=ensemble["recommended_witness_condition"],
                                            total_separation=separation, degenerate_separation=False)
        if family == "her_surface":
            before = report.to_canonical_json().encode("utf-8")
            evidence = synthetic_feedback_inputs(graphs[0], exported)
            overlay = apply_falsification_feedback(report, **evidence)
            unchanged = before == report.to_canonical_json().encode("utf-8")
            if (not unchanged or overlay.certificates_untouched is not True
                    or overlay.falsified_hard_bound_ids != (evidence["mechanism_refs"][0]["mechanism_ref_id"],)):
                raise ValueError("Synthetic hard-bound feedback failed")
            summary["synthetic_feedback"] = dict(**evidence, overlay=json.loads(overlay.to_canonical_json()),
                                                 report_bytes_unchanged=unchanged)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formalchem-root", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/v03_lab_bridge"))
    parser.add_argument("--skip-certificates", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    summary = run_demo(args.output_dir, args.formalchem_root, args.skip_certificates)
    encoded = json.dumps(summary, sort_keys=True, indent=2, allow_nan=False) + "\n"
    (args.output_dir / "summary.json").write_text(encoded, encoding="utf-8")
    if args.json:
        print(encoded, end="")
    else:
        for family, data in summary["families"].items():
            report = data["discovery"]
            print(f"{family}: {report['cert_verified_count']} certified, {report['sim_passed_count']} simulated")
        for family, result in summary["ensembles"].items():
            print(f"{family}: {result['recommended_witness_condition']}, separation {result['total_separation']}")
        print(f"Synthetic feedback: {summary['synthetic_feedback']['discrepancy_certs'][0]['empirical_verdict']}")


if __name__ == "__main__":
    main()
