"""Discover typed extensions to a Nernst equilibrium potential."""
import argparse
from pathlib import Path

from formalchemgen import (DiscoveryBudget, RuleBasedProposer, export_discovery_artifacts,
                           load_default_catalog, run_discovery, seed_system)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--formalchem-root", type=Path)
    parser.add_argument("--skip-certificates", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    catalog = load_default_catalog()
    # This small seed has a narrow interface, allowing two generations in a short demonstration.
    seed = seed_system("potential", "electrochemistry", {"cell": catalog.get("nernst")})
    archive = {seed.canonical_sha256(): seed}

    class RecordingProposer(RuleBasedProposer):
        def propose(self, *args):
            batch = super().propose(*args)
            archive.update((s.canonical_sha256(), s) for s in batch)
            return batch

    run = run_discovery((seed,), catalog, proposer=RecordingProposer(),
                        budget=DiscoveryBudget(max_rounds=2, max_candidates=6, max_wall_sec=300),
                        formalchem_root=args.formalchem_root, verify_certificates=not args.skip_certificates)
    path = export_discovery_artifacts(run, archive, args.output_dir)
    print(run.canonical_json() if args.json else f"{run.evaluated_count} evaluated, {len(run.pareto_front)} Pareto: {path}")
    return int(not run.pareto_front or (not args.skip_certificates and run.cert_verified_count != len(run.candidates)))


if __name__ == "__main__":
    raise SystemExit(main())
