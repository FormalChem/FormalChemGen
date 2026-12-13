"""Discover Pareto-optimal HER, OER and catalytic reactor mechanisms."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from formalchemgen import DiagnosticProofRepairer, run_discovery, run_proof_repair_loop
from formalchemgen.certificate import render_proof_lean, resolve_formalchem_root
from formalchemgen.discover import (
    generate_her_candidates, generate_oer_candidates, generate_reactor_candidates,
    her_objectives, oer_objectives, reactor_objectives,
)
from formalchemgen.lean_backend import DEFAULT_V04_BACKEND, detect_lean_library_backend
from formalchemgen.oer_models import build_oer_parent
from formalchemgen.schema import (
    STATUS_REPAIR_VERIFIED, candidate_artifact_dirname, certificate_module_prefix,
    required_theorems_for_mechanism,
)


def damaged_proof(graph, tactics, *, backend=DEFAULT_V04_BACKEND):
    """Replace the first theorem bodies, preserving each generated statement binding."""
    source = render_proof_lean(graph, certificate_module_prefix(graph), backend=backend)
    theorems = required_theorems_for_mechanism(graph)
    for (name, statement), tactic in zip(theorems[:len(tactics)], tactics, strict=True):
        header = f"theorem {name} : {statement} :="
        pattern = rf"^theorem {re.escape(name)} :(?: |\n[ \t]+){re.escape(statement)} := by(?:\n[ \t]+[^\n]*)*"
        source, count = re.subn(pattern, f"{header} by {tactic}", source, flags=re.MULTILINE)
        if count != 1:
            raise ValueError(f"Expected one generated proof body for {name}")
    return source


def run_demo(output_dir=None, formalchem_root=None, skip_certificates=False):
    families = (
        (generate_her_candidates, her_objectives, ("abs_current",)),
        (generate_oer_candidates, oer_objectives, ("oer_current",)),
        (generate_reactor_candidates, reactor_objectives, ("effective_rate", "thermal_safety_margin")),
    )
    reports = []
    for generate, objectives, maximize in families:
        graphs = generate()
        family = graphs[0].kinetic_spec.family
        diagrams = output_dir / "diagrams" / family if output_dir is not None else None
        report = run_discovery(
            graphs, objectives_fn=objectives, maximize_keys=maximize, primary_key=maximize[0],
            verify_certificates=not skip_certificates, formalchem_root=formalchem_root,
            diagram_dir=diagrams,
        )
        if diagrams is not None:
            graph_by_digest = {graph.canonical_sha256(): graph for graph in graphs}
            for candidate in report.candidates:
                if candidate.pareto_optimal:
                    directory = diagrams / candidate_artifact_dirname(graph_by_digest[candidate.graph_sha256])
                    for suffix in ("json", "dot", "svg"):
                        artifact = directory / f"diagram.{suffix}"
                        assert artifact.is_file() and artifact.stat().st_size, artifact
        reports.append(asdict(report))

    repair = None
    if not skip_certificates:
        graph = build_oer_parent()
        backend = detect_lean_library_backend(resolve_formalchem_root(formalchem_root))
        result = run_proof_repair_loop(
            graph, damaged_proof(graph, ("sorry",), backend=backend), DiagnosticProofRepairer(graph),
            max_attempts=3, formalchem_root=formalchem_root,
            work_dir=output_dir / "repair" if output_dir is not None else None,
        )
        assert result.status == STATUS_REPAIR_VERIFIED, result.status
        assert result.final_verification.canonical_regeneration_verified is True
        repair = {"status": result.status, "revisions": len(result.attempts) - 1,
                  "canonical_regeneration_verified": result.final_verification.canonical_regeneration_verified}
    return {"families": reports, "repair": repair}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="retain diagrams, repair files and summary.json")
    parser.add_argument("--formalchem-root", type=Path)
    parser.add_argument("--skip-certificates", action="store_true", help="skip Lean verification and repair")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    summary = run_demo(args.output_dir, args.formalchem_root, args.skip_certificates)
    encoded = json.dumps(summary, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if args.output_dir is not None:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        (args.output_dir / "summary.json").write_text(encoded, encoding="utf-8")
    if args.json:
        print(encoded, end="")
        return
    print(f"{'Family':<20} {'Unique':>6} {'Screen rejected':>16} {'Certified':>10} {'Sim passed':>11}")
    for report in summary["families"]:
        certified = "skipped" if args.skip_certificates else report["cert_verified_count"]
        print(f"{report['family']:<20} {report['total_generated']:>6} {report['pruned_by_screen']:>16} "
              f"{certified:>10} {report['sim_passed_count']:>11}")
    for report in summary["families"]:
        print(f"{report['family']} Pareto front: {', '.join(report['pareto_front']) or '(empty)'}")
    repair = summary["repair"]
    if repair is None:
        print("Proof repair: skipped")
    else:
        print(f"Proof repair: {repair['status']} after {repair['revisions']} revision(s)")


if __name__ == "__main__":
    main()
