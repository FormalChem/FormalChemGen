"""Frozen Lab @2 JSON exchange and read-only cross-repository verification.

The bridge owns both adapters so the legacy import path never needs to load
this executable module. Lab's @2 anchors use escaped JSON, unlike v3 vectors.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile

from ..intervals import RatInterval
from ..lab_bridge import (acknowledge_discovery_feedback_v2, export_discrepancy_cert_v2,
                          export_model_discrepancy_cert_v2, lab_canonical_sha256)
from .contracts.codec import canonical_json, canonical_sha256, strict_loads

__all__ = ["acknowledge_discovery_feedback_v2", "cert_sha256", "export_discrepancy_cert_v2",
           "verify_cross_repo_vectors"]

# Raw file digests of the frozen Lab v2 inventory. No copy of its schemas is shipped.
_LAB_V2 = {
    "assumption_ledger.v2.schema.json": "8a56025906554985f010018b914b5f0d0f8d4a62b6d0f548e860adcccf00562d",
    "discovery_feedback.v2.schema.json": "985e087e5c18328aeb09396f7e47fd3221fee83a3980fa23300562b1c5e6b928",
    "discrepancy_cert.v2.schema.json": "6fb2a5576c0622fab6783d1921140ffb5924a09c921321f694c64b5084dc505d",
    "experiment_observation.v2.schema.json": "2ce16e7aaf114dc502fba95eaac10fc7d0aec5fc1cf328790ffb734cd60da77c",
    "fallback_event.v2.schema.json": "2f09829a4ae331b31438038fd642175982fe3c44927eca9d69187ede913fe111",
    "falsification_oed.v2.schema.json": "2228f6e5027f864ba47323ad51fced2881134f5527e5097a2d0bd3ee10f8f220",
    "guardrail_cert.v2.schema.json": "519d987159d485776e745523a494352240602b0276e81e61c604ee7f010215ad",
    "protocol_ag_contract.v2.schema.json": "30e4fad9a302a0ac679a9f893f43be5604fb085884d9287ceb80facfd704a310",
    "protocol_cert.v2.schema.json": "4a0ff3f11e22518a09a761b1767be46b80f0282d874eb8e4c96e1e67a59141c0",
    "protocol_spec.v2.schema.json": "e7abf744f5cf0224a064bea801f4ad2f4efb8ac7bb50771a170940b98b17667c",
    "runtime_monitor_cert.v2.schema.json": "321bf008148e211ea2ad342227c67400d6ada52e88d30f3ce1df364bd484fc36",
}


def cert_sha256(cert):
    """Detached Lab anchor. The closed discrepancy_cert@2 forbids a self field."""
    if cert.get("schema") != "discrepancy_cert@2" or "cert_sha256" in cert:
        raise ValueError("expected a discrepancy_cert@2 without an embedded digest")
    return lab_canonical_sha256(cert)


def verify_cross_repo_vectors(lab_vectors_path=None):
    """Check each local vector, a supplied mirror, and its sibling v2 inventory."""
    raw = (Path(__file__).resolve().parents[2] / "schemas/v3/canonical_vectors.json").read_bytes()
    vectors = strict_loads(raw)
    if not isinstance(vectors, list) or not vectors:
        raise ValueError("missing canonical vectors")
    for vector in vectors:
        obj, field = vector["input"], vector["exclude"]
        payload = {k: v for k, v in obj.items() if k != field}
        if (field not in obj or canonical_json(payload) != vector["canonical_json"]
                or canonical_sha256(obj, exclude=field) != vector["sha256"]):
            raise ValueError("canonical vector bytes or digest mismatch")
    checked = 0
    if lab_vectors_path is not None:
        path = Path(lab_vectors_path)
        if path.read_bytes() != raw:
            raise ValueError("Lab canonical vector file differs")
        directory = path.parent.parent / "v2"
        if directory.is_dir():
            actual = {p.name: sha256(p.read_bytes()).hexdigest() for p in directory.glob("*.schema.json")}
            if actual != _LAB_V2:
                changed = sorted(k for k in actual.keys() | _LAB_V2.keys() if actual.get(k) != _LAB_V2.get(k))
                raise ValueError(f"Lab v2 schema inventory or digest mismatch: {changed}")
            checked = len(actual)
    return dict(vectors=len(vectors), lab_vectors_matched=lab_vectors_path is not None,
                lab_schemas_checked=checked)


def _validate_in_lab(root, python, record, digest):
    """Use Lab's own CLI to run validate_contract and independently recompute the anchor."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "record.json"
        path.write_text(canonical_json(record), encoding="utf-8")
        output = subprocess.check_output(
            [python, "-B", "-m", "formalchemlab", "validate", path, "--json",
             "--system-id", record["system_id"]], cwd=directory,
            env=dict(os.environ, PYTHONPATH=str(root / "src")))
    if strict_loads(output) != dict(status="valid", source="FormalChemLab",
                                    schema=record["schema"], sha256=digest):
        raise ValueError("Lab validation or canonical digest mismatch")


def _check_exchange():
    from .contracts.verify_v3_contracts import reject, require

    # Structural fixtures only. No measurement or kernel proof is asserted.
    digest = lab_canonical_sha256({"fixture": "system"})
    ref = dict(schema="system_ref@2", system_ref_id="fcg:" + digest, system_sha256=digest,
               spec_sha256=lab_canonical_sha256({"fixture": "spec"}), domain_tag="example",
               name="example", module_prefix="M" + digest[:12], required_theorems=[],
               screen_status="unknown", cert_status="not_run", producer_version="fixture")
    observation = dict(schema="observable_observation@1", observation_id="sample", quantity="x",
                       operating_conditions={"T": dict(lower="300", upper="300", unit="K")},
                       value_lower="3", value_upper="4", unit="1", uncertainty_type="simulated_benchmark",
                       bound_interpretation="standard_uncertainty", coverage_factor="2", dataset_doi="fixture",
                       dataset_license="fixture", data_sha256=lab_canonical_sha256(["3", "4"]), source="fixture")
    args = dict(system_ref=ref, parameter_intervals=[], observations=[observation], cert_id="example-δ",
                operating_domain={"T": ("300", "601/2", "K")}, prediction=RatInterval(1, 2),
                discrepancy_delta=RatInterval("-1/3", "1/4"))
    legacy = export_model_discrepancy_cert_v2(**args)
    cert = export_discrepancy_cert_v2(**args, provenance_tier="simulated_benchmark")
    require(legacy["schema"] == "model_discrepancy_cert@1" and legacy["delta_bound"] == "1/3"
            and cert["input_digests"] == legacy["input_digests"]
            and cert["empirical_verdict"] == legacy["empirical_verdict"] == "inconsistent_at_coverage",
            "legacy bundle changed")
    require(cert["system_id"] == ref["system_ref_id"] and cert["lean_status"] == "not_run"
            and cert["proof_decl_ref"] is cert["lean_file_sha256"] is None, "unverified proof")
    require(cert["delta_bound"] == {"num": 1, "den": 3}
            and cert["envelope_L"] == {"num": 2, "den": 3}
            and cert["envelope_H"] == {"num": 9, "den": 4}
            and cert["domain"]["T"]["upper"] == {"num": 601, "den": 2}, "rational encoding")
    empty = dict(args, observations=[])
    require(export_discrepancy_cert_v2(**empty, provenance_tier="lab_measured")["provenance_tier"]
            == "wet_lab", "Lab provenance")
    reject(export_discrepancy_cert_v2, **args, provenance_tier="wet_lab")
    reject(export_discrepancy_cert_v2, **args, provenance_tier="simulated_benchmark",
           lean_status="verified", lean_file_sha256=digest)
    reject(export_discrepancy_cert_v2, **args, provenance_tier="simulated_benchmark",
           lean_status="verified", proof_decl_ref="example", lean_file_sha256=digest)

    # An inbound fixture, never an outbound Gen feedback message.
    pair = dict(pair_id="A::B", materials=["B", "A"], status="evidence_gap",
                conditions={}, evidence_ref=None)
    feedback = dict(schema="discovery_feedback@2", feedback_id="example", target_consumer="FormalChemGen",
                    system_id=cert["system_id"], candidate_id=ref["system_ref_id"],
                    candidate_revision=digest, provenance_tier="simulated_benchmark",
                    assumption_ledger_ref=dict(id="example", sha256=digest),
                    evidence_ref=dict(doi="fixture", manifest_sha256=digest),
                    delta_bound=dict(value=cert["delta_bound"], unit="1", delta_space="linear",
                                     delta_semantics="observable_residual"),
                    falsified_mechanisms=[], runtime_breach_events=[], incompatibility_evidence=[pair],
                    non_identifiability_witnesses=[dict(collision_regime="example", upstream_theorem="example",
                                                        recommended_oed_observable="x")])
    anchor = lab_canonical_sha256(feedback)
    ack = acknowledge_discovery_feedback_v2(canonical_json(feedback), expected_system_id=cert["system_id"],
                                            expected_feedback_sha256=anchor)
    require(ack["feedback_sha256"] == anchor and ack["certificates_untouched"]
            and not ack["accepted_falsified_mechanisms"] and not ack["incompatibility_pairs"]
            and ack["non_identifiability_count"] == 1, "evidence promoted to falsification")
    reject(acknowledge_discovery_feedback_v2, feedback, expected_feedback_sha256=digest)
    reject(acknowledge_discovery_feedback_v2, feedback, expected_system_id="other")
    reject(acknowledge_discovery_feedback_v2, dict(feedback, target_consumer="FormalChemLab"))
    reject(acknowledge_discovery_feedback_v2,
           dict(feedback, incompatibility_evidence=[dict(pair, status="verified_compatible")]))
    mechanism = dict(mechanism_class="example", upstream_theorem="example", lean_status="not_run",
                     proof_instance_ref=dict(proof_decl_ref=None, lean_file_sha256=None),
                     evidence_strength="single_trace")
    evidence = dict(pair, status="falsified_at_conditions", evidence_ref=feedback["evidence_ref"])
    feedback = dict(feedback, falsified_mechanisms=[mechanism], incompatibility_evidence=[evidence])
    ack = acknowledge_discovery_feedback_v2(feedback)
    require(ack["accepted_falsified_mechanisms"] == ("example",)
            and ack["incompatibility_pairs"] == ("A::B",), "explicit falsification lost")
    return cert, feedback


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab-root", type=Path, help="Lab checkout for schema and isolated CLI checks")
    parser.add_argument("--lab-python", type=Path, help="Lab interpreter (default: checkout .venv)")
    args = parser.parse_args()
    if args.lab_python and not args.lab_root:
        parser.error("--lab-python requires --lab-root")
    root = args.lab_root.resolve() if args.lab_root else None
    report = verify_cross_repo_vectors(root / "schemas/v3/canonical_vectors.json" if root else None)
    if root and not report["lab_schemas_checked"]:
        raise ValueError("missing Lab v2 schema directory")
    cert, feedback = _check_exchange()
    report.update(exchange="passed", cert_sha256=cert_sha256(cert), lab_validation="not_run")
    if root:
        python = args.lab_python.absolute() if args.lab_python else root / ".venv/bin/python"
        _validate_in_lab(root, python, cert, report["cert_sha256"])
        _validate_in_lab(root, python, feedback, acknowledge_discovery_feedback_v2(feedback)["feedback_sha256"])
        report["lab_validation"] = "passed"
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
