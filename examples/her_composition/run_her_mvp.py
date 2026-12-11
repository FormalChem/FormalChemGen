"""Compose and validate four reversible hydrogen evolution mechanisms."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from formalchemgen import (
    generate_certificate, polarization_sweep, render_diagram, screen_mechanism,
    simulate_mechanism, verify_certificate,
)
from formalchemgen.her_models import build_langmuir_tafel_parent, build_volmer_heyrovsky_parent
from formalchemgen.mutate import (
    compose_vht_by_addition, compose_vt_by_crossover, mutate_vh_asymmetric_by_substitution,
)
from formalchemgen.schema import (
    STATUS_CERT_VERIFIED, STATUS_SCREEN_FEASIBLE, STATUS_SIM_PASSED, required_theorems_for_mechanism,
)


def _require_status(graph, report, expected):
    if (report.status, report.failed_check_id) != (expected, None):
        errors = [check.message for check in report.checks if not check.passed]
        raise ValueError(f"{graph.name}: {report.status} ({report.failed_check_id}): {'; '.join(errors)}")


def run_demo(output_dir, formalchem_root=None):
    vh = build_volmer_heyrovsky_parent()
    lt = build_langmuir_tafel_parent()
    graphs = (vh, compose_vht_by_addition(vh), mutate_vh_asymmetric_by_substitution(vh),
              compose_vt_by_crossover(vh, lt))
    mechanisms = []
    for graph in graphs:
        directory = Path(output_dir) / graph.name
        screen = screen_mechanism(graph)
        _require_status(graph, screen, STATUS_SCREEN_FEASIBLE)
        manifest = generate_certificate(graph, directory, graph.name, formalchem_root=formalchem_root)
        cert = verify_certificate(directory, manifest, graph, formalchem_root=formalchem_root)
        _require_status(graph, cert, STATUS_CERT_VERIFIED)
        required = tuple(name for name, _ in required_theorems_for_mechanism(graph))
        if (not cert.canonical_regeneration_verified or cert.verified_theorems != required
                or set(cert.axiom_map()) != set(required)):
            raise ValueError(f"{graph.name}: incomplete canonical statement or theorem audit")

        render_diagram(graph, screen_report=screen, verification_result=cert,
                       output_dir=directory, stem="diagram")
        for suffix in ("json", "dot", "svg"):
            artifact = directory / f"diagram.{suffix}"
            assert artifact.is_file(), f"Missing diagram artifact: {artifact.name}"
        sim = simulate_mechanism(graph)
        _require_status(graph, sim, STATUS_SIM_PASSED)
        mechanisms.append({
            "name": graph.name, "lineage": asdict(graph.lineage),
            "screen_status": screen.status, "certificate_status": cert.status,
            "canonical_regeneration_verified": cert.canonical_regeneration_verified,
            "graph_sha256": cert.graph_sha256, "statement_sha256": cert.statement_sha256,
            "axioms_by_theorem": dict(cert.axioms_by_theorem), "simulation_status": sim.status,
            "polarization_sweep": polarization_sweep(graph),
        })
    return {"parents": [vh.name, lt.name], "mechanisms": mechanisms}


def print_summary(summary):
    print("Parents:", " and ".join(summary["parents"]))
    print(f"{'Mechanism':<16} {'Operator':<13} {'Z3 screen':<27} {'Lean certificate':<22} "
          f"{'Theorems':>8}  Radau")
    for row in summary["mechanisms"]:
        print(f"{row['name']:<16} {row['lineage']['operator']:<13} {row['screen_status']:<27} "
              f"{row['certificate_status']:<22} {len(row['axioms_by_theorem']):>8}  {row['simulation_status']}")
    print("\nNumerical steady states (site-normalized reduction current)")
    print(f"{'Mechanism':<16} {'eta (V)':>8} {'theta_H':>12} {'current':>14}")
    for row in summary["mechanisms"]:
        for point in row["polarization_sweep"]:
            print(f"{row['name']:<16} {point['eta_V']:8.2f} {point['theta_h_num']:12.8f} "
                  f"{point['current_num']:14.8f}")
    print(f"{len(summary['mechanisms'])}/4 HER mechanisms passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="retain certificates, diagrams and summary.json")
    parser.add_argument("--formalchem-root", type=Path, help="override the FormalChem checkout location")
    parser.add_argument("--json", action="store_true", help="print the summary as JSON")
    args = parser.parse_args()
    if args.output_dir is None:
        with tempfile.TemporaryDirectory() as temporary:
            summary = run_demo(temporary, args.formalchem_root)
    else:
        summary = run_demo(args.output_dir, args.formalchem_root)
    encoded = json.dumps(summary, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if args.output_dir is not None:
        (args.output_dir / "summary.json").write_text(encoded, encoding="utf-8")
    if args.json:
        print(encoded, end="")
    else:
        print_summary(summary)


if __name__ == "__main__":
    main()
