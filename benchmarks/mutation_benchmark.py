"""Check exact rejection stages for fourteen HER faults and two positive controls."""

import argparse
from dataclasses import replace
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from formalchemgen import generate_certificate, screen_mechanism, simulate_mechanism, verify_certificate
from formalchemgen.her_models import build_volmer_heyrovsky_parent
from formalchemgen.mutate import compose_vht_by_addition
from formalchemgen.schema import (
    CHECK_CERT_AXIOM_AUDIT_FAILED, CHECK_CERT_COMPILE_FAILED, CHECK_CERT_FORBIDDEN_STATEMENT_DECL,
    CHECK_CERT_GRAPH_FINGERPRINT, CHECK_CERT_REQUIRED_THEOREM_MISSING,
    CHECK_CERT_STATEMENT_HASH_MISMATCH, CHECK_CERT_TYPE_BINDING_MISMATCH,
    CHECK_SCREEN_PARAM_BOUNDS, CHECK_SCREEN_PORT_TYPE, CHECK_SCREEN_STOICHIOMETRY,
    CHECK_SIM_SIMPLEX_INVARIANCE, CHECK_SIM_STEADY_STATE_MISMATCH, STATUS_CERT_AXIOM_AUDIT,
    STATUS_CERT_FORBIDDEN_STATEMENT_DECL, STATUS_CERT_GRAPH_FINGERPRINT, STATUS_CERT_HASH_LOCK,
    STATUS_CERT_LEAN_COMPILE, STATUS_CERT_MISSING_THEOREM, STATUS_CERT_TYPE_BINDING,
    STATUS_CERT_VERIFIED, STATUS_PASS, STATUS_SCREEN_FEASIBLE, STATUS_SCREEN_REJECTED,
    STATUS_SIM_PASSED, STATUS_SIM_REJECTED, Dimension7D,
)


def _with_node(graph, edited):
    return replace(graph, nodes=tuple(edited if n.node_id == edited.node_id else n for n in graph.nodes))


def _screen_cases(graph):
    volmer = graph.node_map()["volmer_step"]
    step, = volmer.reactions
    excess_h = replace(step, products=(("H_ads", 2),))
    no_electron = replace(step, reactants=tuple(pair for pair in step.reactants if pair[0] != "e_minus"))
    for case, reaction in (("fault_stoich_h_imbalance", excess_h), ("fault_charge_imbalance", no_electron)):
        yield case, _with_node(graph, replace(volmer, reactions=(reaction,))), CHECK_SCREEN_STOICHIOMETRY

    inputs = tuple(replace(p, dimension=Dimension7D(L=1, T=-1)) if p.name == "kV" else p
                   for p in volmer.inputs)
    yield "fault_dimension_mismatch", _with_node(graph, replace(volmer, inputs=inputs)), CHECK_SCREEN_PORT_TYPE

    negative = Fraction(-1, 2)
    negative_rate = replace(graph, parameters={**graph.param_map(), "kV0": negative},
                            kinetic_spec=replace(graph.kinetic_spec, kV0=negative))
    yield "fault_negative_rate_domain", negative_rate, CHECK_SCREEN_PARAM_BOUNDS


def _replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"expected exactly one occurrence of {old!r}")
    return text.replace(old, new)


def _replace_theorem(text, name, declaration):
    # Generated declarations end at a blank line or the end of the module.
    pattern = rf"^theorem {re.escape(name)} : [^\n]+(?:\n  [^\n]*)*"
    edited, count = re.subn(pattern, declaration, text, flags=re.MULTILINE)
    if count != 1:
        raise ValueError(f"expected exactly one theorem named {name}")
    return edited


def _weaken_statement(text):
    return _replace_once(text, "def element_charge_balanced_stmt : Prop := ElementBalanced elemMatrix stoichMatrix",
                         "def element_charge_balanced_stmt : Prop := True")


def _reverse_rhs(text):
    rhs = "(kV + kmH) * (1 - h) - (kmV + kH) * h +\n    2 * kmT * (1 - h)^2 - 2 * kT * h^2"
    return _replace_once(text, rhs, f"-({rhs})")


def _edit_certificate(original_manifest, case, *, statement_edit=None, proof_edit=None,
                      manifest_edit=None, sync_statement_hash=False):
    directory = original_manifest.parent.parent / case
    shutil.copytree(original_manifest.parent, directory)
    manifest_path = directory / original_manifest.name
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for key, edit in (("statement_file", statement_edit), ("proof_file", proof_edit)):
        if edit is not None:
            path = directory / manifest[key]
            path.write_text(edit(path.read_text(encoding="utf-8")), encoding="utf-8")
    if sync_statement_hash:
        manifest["statement_sha256"] = hashlib.sha256((directory / manifest["statement_file"]).read_bytes()).hexdigest()
    if manifest_edit is not None:
        manifest_edit(manifest)
    if sync_statement_hash or manifest_edit is not None:
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest_path


def _require(case, report, status, check=None):
    actual = report.status, report.failed_check_id
    if actual != (status, check):
        messages = [item.message for item in report.checks if not item.passed]
        raise AssertionError(f"{case}: expected {(status, check)}, got {actual}: {messages}")


def _run(directory, formalchem_root):
    graph = compose_vht_by_addition(build_volmer_heyrovsky_parent())
    results = []

    def record(case, report, status, check=None):
        _require(case, report, status, check)
        results.append({"case": case, "status": report.status, "failed_check_id": report.failed_check_id})

    def verified(case, cert):
        _require(case, cert, STATUS_CERT_VERIFIED)
        if not cert.canonical_regeneration_verified:
            raise AssertionError(f"{case}: canonical statement regeneration failed")

    def cert_case(case, status, check=None, *, verify_canonical_regeneration=True, **edits):
        path = _edit_certificate(manifest, case, **edits)
        cert = verify_certificate(path.parent, path, graph, formalchem_root=formalchem_root,
                                  verify_canonical_regeneration=verify_canonical_regeneration)
        if status == STATUS_PASS:
            verified(case, cert)
            results.append({"case": case, "status": STATUS_PASS, "failed_check_id": cert.failed_check_id})
        else:
            record(case, cert, status, check)

    baseline = "baseline_vht"
    _require(baseline, screen_mechanism(graph), STATUS_SCREEN_FEASIBLE)
    manifest = generate_certificate(graph, directory / baseline, graph.name, formalchem_root=formalchem_root)
    verified(baseline, verify_certificate(manifest.parent, manifest, graph, formalchem_root=formalchem_root))
    sim = simulate_mechanism(graph)
    _require(baseline, sim, STATUS_SIM_PASSED)
    results.append({"case": baseline, "status": STATUS_PASS, "failed_check_id": sim.failed_check_id})

    for case, mutated, check in _screen_cases(graph):
        record(case, screen_mechanism(mutated), STATUS_SCREEN_REJECTED, check)

    cert_case("fault_simplex_outward_rhs_lean", STATUS_CERT_LEAN_COMPILE, CHECK_CERT_COMPILE_FAILED,
              statement_edit=_reverse_rhs, sync_statement_hash=True, verify_canonical_regeneration=False)
    record("fault_simplex_outward_rhs_sim", simulate_mechanism(graph, rhs_sign=-1),
           STATUS_SIM_REJECTED, CHECK_SIM_SIMPLEX_INVARIANCE)
    cert_case("fault_statement_tampered", STATUS_CERT_HASH_LOCK, CHECK_CERT_STATEMENT_HASH_MISMATCH,
              statement_edit=_weaken_statement)
    cert_case("fault_weak_statement_coordinated", STATUS_CERT_HASH_LOCK, CHECK_CERT_STATEMENT_HASH_MISMATCH,
              statement_edit=_weaken_statement, sync_statement_hash=True)
    cert_case("fault_graph_fingerprint_mismatch", STATUS_CERT_GRAPH_FINGERPRINT, CHECK_CERT_GRAPH_FINGERPRINT,
              manifest_edit=lambda doc: doc.update(graph_canonical_sha256="0" * 64))
    theorem = "steady_state_in_simplex_and_root"
    cert_case("fault_type_binding_swap", STATUS_CERT_TYPE_BINDING, CHECK_CERT_TYPE_BINDING_MISMATCH,
              proof_edit=lambda text: _replace_theorem(text, theorem, f"theorem {theorem} : True := trivial"))
    cert_case("fault_manifest_theorem_dropped", STATUS_CERT_MISSING_THEOREM, CHECK_CERT_REQUIRED_THEOREM_MISSING,
              manifest_edit=lambda doc: doc["required_theorems"].pop())
    cert_case("fault_sorry_in_proof", STATUS_CERT_AXIOM_AUDIT, CHECK_CERT_AXIOM_AUDIT_FAILED,
              proof_edit=lambda text: _replace_theorem(text, theorem, f"theorem {theorem} : {theorem}_stmt := by sorry"))
    cert_case("fault_forbidden_decl_in_statement", STATUS_CERT_FORBIDDEN_STATEMENT_DECL,
              CHECK_CERT_FORBIDDEN_STATEMENT_DECL, statement_edit=lambda text: text + "\naxiom cheatAxiom : False\n",
              sync_statement_hash=True, verify_canonical_regeneration=False)
    record("fault_numeric_prediction_mismatch", simulate_mechanism(graph, prediction_override=(0.15, 0.0)),
           STATUS_SIM_REJECTED, CHECK_SIM_STEADY_STATE_MISMATCH)
    cert_case("control_equiv_proof_rewrite", STATUS_PASS,
              proof_edit=lambda text: _replace_once(text, "intro eta\n  constructor",
                                                    "intro eta\n  refine And.intro ?_ ?_"))
    assert len(results) == 16, f"Expected 16 cases, got {len(results)}"
    return results


def run_benchmark(formalchem_root=None):
    with tempfile.TemporaryDirectory() as directory:
        return _run(Path(directory), formalchem_root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formalchem-root", type=Path, help="override the FormalChem checkout location")
    parser.add_argument("--json", action="store_true", help="print results as a JSON array")
    args = parser.parse_args()
    results = run_benchmark(args.formalchem_root)
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for row in results:
            print(f"{row['case']}: {row['status']} (failed_check_id={row['failed_check_id']})")
        print(f"{len(results)}/16 cases matched")


if __name__ == "__main__":
    main()
