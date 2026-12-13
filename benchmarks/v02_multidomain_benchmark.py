"""Exercise OER and reactor verification, simulation faults and proof repair."""

import argparse
from dataclasses import replace
from fractions import Fraction
import json
import math
from pathlib import Path
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.multidomain_discovery.run_v02_discovery import damaged_proof
from formalchemgen import (
    DiagnosticProofRepairer, generate_certificate, run_proof_repair_loop, screen_mechanism,
    simulate_mechanism, verify_certificate,
)
from formalchemgen.certificate import render_proof_lean, resolve_formalchem_root
from formalchemgen.lean_backend import detect_lean_library_backend
from formalchemgen.oer_models import build_oer_catalyst_variant, build_oer_parent
from formalchemgen.reactor_models import build_catalytic_reactor_parent, build_reactor_variant
from formalchemgen.schema import (
    CHECK_CERT_AXIOM_AUDIT_FAILED, CHECK_CERT_STATEMENT_HASH_MISMATCH, CHECK_SCREEN_STOICHIOMETRY,
    CHECK_SIM_SIMPLEX_INVARIANCE, STATUS_CERT_VERIFIED, STATUS_PASS, STATUS_REPAIR_EXHAUSTED,
    STATUS_REPAIR_TAMPER_REJECTED, STATUS_REPAIR_VERIFIED, STATUS_SCREEN_FEASIBLE,
    STATUS_SCREEN_REJECTED, STATUS_SIM_PASSED, STATUS_SIM_REJECTED, certificate_module_prefix,
    spec_parameters, spec_with_updates,
)


def outcome(report):
    return report.status, report.failed_check_id


def full_verification(graph, directory, root):
    screen = screen_mechanism(graph)
    if outcome(screen) != (STATUS_SCREEN_FEASIBLE, None):
        return outcome(screen)
    manifest = generate_certificate(graph, directory, certificate_module_prefix(graph), formalchem_root=root)
    verification = verify_certificate(directory, manifest, graph, formalchem_root=root,
                                      verify_canonical_regeneration=True)
    if outcome(verification) != (STATUS_CERT_VERIFIED, None):
        return outcome(verification)
    sim = simulate_mechanism(graph)
    return (STATUS_PASS, None) if outcome(sim) == (STATUS_SIM_PASSED, None) else outcome(sim)


def run_benchmark(directory, formalchem_root):
    results = []

    def record(case, actual, status, check=None):
        results.append({"case": case, "status": actual[0], "failed_check_id": actual[1],
                        "expected_status": status, "expected_failed_check_id": check,
                        "matched": actual == (status, check)})

    def verify(case, graph):
        record(case, full_verification(graph, directory / case, formalchem_root), STATUS_PASS)

    oer = build_oer_parent()
    verify("oer_baseline_verified", oer)
    verify("oer_low_barrier_verified", build_oer_catalyst_variant(
        oer, 2, delta_ea=Fraction(-5000), name="OER_LowBarrier"))
    faulty_spec = replace(oer.kinetic_spec, n_electrons=3)
    faulty = replace(oer, kinetic_spec=faulty_spec, parameters=spec_parameters(faulty_spec))
    record("oer_fault_three_electrons", outcome(screen_mechanism(faulty)),
           STATUS_SCREEN_REJECTED, CHECK_SCREEN_STOICHIOMETRY)
    try:
        spec_with_updates(oer.kinetic_spec, {"A_fwd_0": Fraction(99)})
    except ValueError as exc:
        if "Wegscheider" not in str(exc):
            raise
        invariant = ("rejected_by_invariant", "invariant:wegscheider")
    else:
        invariant = (STATUS_PASS, None)
    record("oer_fault_wegscheider_violation", invariant, "rejected_by_invariant", "invariant:wegscheider")
    record("oer_fault_outward_rhs_sim", outcome(simulate_mechanism(oer, rhs_sign=-1)),
           STATUS_SIM_REJECTED, CHECK_SIM_SIMPLEX_INVARIANCE)

    reactor = build_catalytic_reactor_parent()
    verify("reactor_baseline_safe_verified", reactor)
    verify("reactor_cstr5_verified", build_reactor_variant(
        reactor, param_updates={"n_cstr_stages": Fraction(5)}, name="Rx_5"))
    for regime, psi in (("critical", Fraction(math.exp(-1.0))), ("runaway", Fraction(1, 2))):
        graph = build_reactor_variant(reactor, param_updates={"semenov_psi": psi},
                                      name=f"Rx_{regime.title()}")
        sim = simulate_mechanism(graph)
        simplex = next(check for check in sim.checks if check.check_id == CHECK_SIM_SIMPLEX_INVARIANCE)
        actual = outcome(sim)
        if dict(simplex.details).get("thermal_regime") != regime:
            actual = ("thermal_regime_mismatch", simplex.check_id)
        record(f"reactor_semenov_{regime}_verified", actual, STATUS_SIM_PASSED)

    backend = detect_lean_library_backend(resolve_formalchem_root(formalchem_root))
    broken = damaged_proof(oer, ("trivial", "sorry"), backend=backend)
    strategy = DiagnosticProofRepairer(oer)

    def repair(case, callback, budget, expected, check=None):
        report = run_proof_repair_loop(oer, broken, callback, max_attempts=budget,
                                       work_dir=directory / case, formalchem_root=formalchem_root)
        record(case, (report.status, report.final_verification.failed_check_id), expected, check)

    repair("repair_oer_two_theorems_verified", strategy, 3, STATUS_REPAIR_VERIFIED)
    repair("repair_oer_budget_exhausted", strategy, 1, STATUS_REPAIR_EXHAUSTED, CHECK_CERT_AXIOM_AUDIT_FAILED)
    case = "repair_statement_tamper_rejected"
    prefix = certificate_module_prefix(oer)

    def tamper(statement, proof, diagnostics, attempt):
        with (directory / case / f"{prefix}Statement.lean").open("a", encoding="utf-8") as stream:
            stream.write("\n-- Modified during proof repair.\n")
        return render_proof_lean(oer, prefix, backend=backend)

    repair(case, tamper, 3, STATUS_REPAIR_TAMPER_REJECTED, CHECK_CERT_STATEMENT_HASH_MISMATCH)
    assert len(results) == 12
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
            print(f"{row['case']}: {row['status']} (failed_check_id={row['failed_check_id']})")
        print(f"{matched}/12 cases matched")
    return int(matched != len(results))


if __name__ == "__main__":
    sys.exit(main())
