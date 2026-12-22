"""Total reduction of layer outcomes. No solver, proof or experiment runs here."""

from .schema import schema_for

L1 = "L1_chemistry_physics"
L2 = "L2_applicability_z3"
L3 = "L3_simulation_sivia_evidence"
L4 = "L4_lean_proof"

EVIDENCE = {
    "verified_wet_lab": "lab_measured_verified",
    "provisional_calibration_needed": "local_calibration_needed",
    "inconsistent_at_coverage": "local_calibration_needed",
    "provisional_sim_or_lit_only": "simulated_or_literature_only",
    "empirical_falsified": "empirical_falsified",
    "indeterminate": "indeterminate",
    "error_blocked": "not_run_or_error",
    "not_run": "not_run_or_error",
}


def layer_properties():
    return schema_for("verification_verdict@1")["properties"]["layers"]["properties"]


def aggregate_verdict(layers):
    """Derive the four public verdict fields from the layer records alone."""
    for name, spec in layer_properties().items():
        if name not in layers or layers[name].get("status") not in spec["properties"]["status"]["enum"]:
            raise ValueError(f"invalid or missing status for {name}")
    l1, l2, l3, l4 = (layers[key]["status"] for key in (L1, L2, L3, L4))
    proved = layers[L4].get("proved_obligations", [])
    uncovered = sorted(layers[L4].get("unproved_obligations", []))
    blocked = sorted(layers[L2].get("blocked_model_cards", []))
    unresolved = layers[L3].get("unresolved_hard_assumptions", [])
    if l1 == "fail" or l2 == "fail":
        formal = "rejected_hallucination"
    elif (l1 == "not_run" or l2 in ("not_run", "insufficient_evidence")
          or l3 == "error_blocked" or l4 == "failed" or (l4 == "verified" and not proved)):
        formal = "error_blocked"
    elif l4 == "not_run":
        formal = "provisional_pending_lean"
    else:
        formal = "certified_formal"

    evidence = EVIDENCE[l3]
    scope = "partial_model_only"
    if formal == "rejected_hallucination":
        scope, recommendation = "rejected", "blocked_formal_rejected"
    elif formal == "error_blocked":
        recommendation = "blocked_error"
    elif evidence == "empirical_falsified":
        scope, recommendation = "rejected", "blocked_empirical_falsified"
    elif formal == "provisional_pending_lean":
        recommendation = "blocked_pending_lean_certification"
    # L3 explicitly records unresolved hard assumptions. L4 also lists
    # uncovered obligations outside the certified claim for the reader.
    elif unresolved:
        recommendation = "blocked_pending_local_validation"
    else:
        scope = "candidate_for_lab_protocol_review"
        recommendation = ("certified_recommendation" if evidence == "lab_measured_verified"
                          else "blocked_pending_local_validation")
    return dict(formal_status=formal, evidence_level=evidence, recommendation_status=recommendation,
                claim_scope=dict(scope_level=scope, blocked_model_cards=blocked,
                                 uncovered_obligations=uncovered))


def check_verdict(record):
    layers = record["layers"]
    l2, l3, l4 = (layers[k] for k in (L2, L3, L4))
    if l2["status"] == "ood_model_blocked" and not l2["blocked_model_cards"]:
        raise ValueError("missing blocked model card")
    if "L2_Z3_LINEAR_UNSAT" in l2["reason_codes"] and l2["status"] != "fail":
        raise ValueError("unsatisfiable linear constraints")
    if "L2_Z3_UNKNOWN_OR_TIMEOUT" in l2["reason_codes"] and l2["status"] not in ("fail", "insufficient_evidence"):
        raise ValueError("indeterminate linear feasibility")
    if l3["status"] == "verified_wet_lab" and (
            not l3["has_lab_measured_evidence"] or record["input_digests"]["observations_sha256"] is None
            or l3["reason_codes"]):
        raise ValueError("missing or blocked measured evidence")
    if set(l4["proved_obligations"]) & set(l4["unproved_obligations"]):
        raise ValueError("contradictory proof coverage")
    if l4["status"] == "not_run" and l4["proved_obligations"]:
        raise ValueError("proofs claimed without running Lean")
    for name, layer in layers.items():
        if layer["status"] in ("pass", "verified") and layer["reason_codes"]:
            if not (name == L4 and not l4["proved_obligations"]
                    and layer["reason_codes"] == ["L4_EMPTY_OBLIGATIONS_REJECTED"]):
                raise ValueError("successful layer with blocking reason")
    for reason in record["rejection_reasons"]:
        layer = next(v for k, v in layers.items() if k.startswith(reason["layer"] + "_"))
        if reason["code"] not in layer["reason_codes"]:
            raise ValueError("reason does not belong to layer")
    for field, expected in aggregate_verdict(layers).items():
        actual = record[field]
        if field == "claim_scope":
            actual = {k: sorted(v) if isinstance(v, list) else v for k, v in actual.items()}
        if actual != expected:
            raise ValueError(f"inconsistent {field}")
    oed = record["oed_ref"]
    linked = [oed[k] is not None for k in ("task_schema", "task_ref_id", "task_sha256")]
    if (any(linked) and not all(linked)) or (any(linked) and not oed["recommended"]):
        raise ValueError("incomplete or unsolicited OED reference")
    if oed["recommended"] != (oed["trigger_reason"] != "none"):
        raise ValueError("inconsistent OED trigger")
