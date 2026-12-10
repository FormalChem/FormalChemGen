"""Six connection-screen fixtures with exact status and first-failure expectations."""

import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from formalchemgen.her_models import build_volmer_heyrovsky_parent
from formalchemgen.mutate import compose_vht_by_addition
from formalchemgen.schema import (
    CHECK_SCREEN_PARAM_BOUNDS, CHECK_SCREEN_PORT_TYPE, CHECK_SCREEN_SIMPLEX_STRUCTURE,
    CHECK_SCREEN_STOICHIOMETRY, CHECK_SCREEN_Z3_LINEAR_FEASIBILITY, STATUS_SCREEN_FEASIBLE,
    STATUS_SCREEN_REJECTED, Dimension7D, LinearBound,
)
from formalchemgen.screen import screen_mechanism


def _change_port(graph, node_id, group, name, **changes):
    node = graph.node_map()[node_id]
    ports = tuple(replace(p, **changes) if p.name == name else p for p in getattr(node, group))
    edited = replace(node, **{group: ports})
    return replace(graph, nodes=tuple(edited if n.node_id == node_id else n for n in graph.nodes))


def run_benchmark():
    vh = build_volmer_heyrovsky_parent()
    dimension = _change_port(vh, "bv_drive", "outputs", "kV", dimension=Dimension7D(L=1, T=-1))
    concept = _change_port(vh, "heyrovsky_step", "inputs", "theta_h", quantity_kind="transfer_coefficient")
    domains = _change_port(vh, "bv_drive", "outputs", "kV", bounds=LinearBound(1, 2))
    domains = _change_port(domains, "volmer_step", "inputs", "kV", bounds=LinearBound(5, 6))
    missing = replace(vh, wires=tuple(w for w in vh.wires if w.target_port != "kV"))
    cases = (
        ("VolmerHeyrovsky", vh, STATUS_SCREEN_FEASIBLE, None),
        ("VHT", compose_vht_by_addition(vh), STATUS_SCREEN_FEASIBLE, None),
        ("dimension_mismatch", dimension, STATUS_SCREEN_REJECTED, CHECK_SCREEN_PORT_TYPE),
        ("quantity_kind_mismatch", concept, STATUS_SCREEN_REJECTED, CHECK_SCREEN_PORT_TYPE),
        ("disjoint_domains", domains, STATUS_SCREEN_REJECTED, CHECK_SCREEN_Z3_LINEAR_FEASIBILITY),
        ("missing_required_input", missing, STATUS_SCREEN_REJECTED, CHECK_SCREEN_PORT_TYPE),
    )
    order = (CHECK_SCREEN_PORT_TYPE, CHECK_SCREEN_STOICHIOMETRY, CHECK_SCREEN_SIMPLEX_STRUCTURE,
             CHECK_SCREEN_PARAM_BOUNDS, CHECK_SCREEN_Z3_LINEAR_FEASIBILITY)
    results = []
    for case, graph, status, first_failure in cases:
        report = screen_mechanism(graph)
        actual = report.status, report.failed_check_id
        if actual != (status, first_failure) or tuple(c.check_id for c in report.checks) != order:
            raise AssertionError(f"{case}: expected {(status, first_failure)} and all five checks, got {report}")
        results.append({"case": case, "status": report.status, "failed_check_id": report.failed_check_id})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print results as a JSON array")
    args = parser.parse_args()
    results = run_benchmark()
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for row in results:
            print(f"{row['case']}: {row['status']} (failed_check_id={row['failed_check_id']})")


if __name__ == "__main__":
    main()
