"""Compose the four independent layers into a sealed verdict and generator feedback."""

from copy import deepcopy

import z3

from ..contracts import (MechanismCandidate, aggregate_verdict, canonical_sha256, seal,
                         validate_contract)
from ..contracts.verdict import L1, L2, L3, L4
from ..design import oed_reference
from ..generators import FeedbackReason, ValidationFeedback
from ..lean.obligations import verify_obligations
from .domain import screen_domain, validate_card
from .evidence import EvidenceBatch, evaluate_evidence
from .oracle import build_request, producer_commit, validate_response
from .physical import validate_physical


def _lean(candidate, skip, root, seed):
    if not skip:
        output = verify_obligations(candidate, formalchem_root=root, random_seed=seed)
        return output[L4], output["tool_versions"]
    ids = [o["obligation_id"] for o in candidate.to_dict()["proof_obligations"]]
    return (dict(status="not_run", reason_codes=["L4_LEAN_NOT_RUN"],
                 proved_obligations=[], unproved_obligations=ids),
            dict(lean_toolchain=None, formalchem_commit=None, chemlib_commit=None, random_seed=seed))


def _reasons(layers):
    for name, layer in layers.items():
        for code in layer["reason_codes"]:
            if (name == L1 and layer["status"] == "fail") or code == "L2_Z3_LINEAR_UNSAT":
                severity = "hard_reject"
            elif layer["status"] in ("ood_model_blocked", "boundary_warn"):
                severity = "warning"
            else:
                severity = "evidence_block"
            yield dict(layer=name[:2], code=code, severity=severity,
                       message=code[3:].replace("_", " ").capitalize())


def _oed(layer, supplied):
    if "L3_ORACLE_ENVELOPE_CONFLICT" in layer["reason_codes"]:
        return {**(supplied or oed_reference()), "recommended": True,
                "trigger_reason": "oracle_envelope_disagreement"}
    if supplied is not None:
        return supplied
    trigger = {"indeterminate": "indeterminate_parameter_box",
               "provisional_calibration_needed": "needs_local_calibration",
               "inconsistent_at_coverage": "needs_local_calibration"}
    return oed_reference(trigger.get(layer["status"], "none"))


def verify_candidate(candidate, *, model_cards=(), oracle=None, observations=(), formalchem_root=None,
                     skip_lean=True, oed_ref=None, random_seed=0):
    """Return (verification_verdict@1, ValidationFeedback).

    Model inputs are matched by name and converted to port units at the
    box midpoint or a feasible linear witness. The oracle may supply its own targeted card.
    Observations are an iterable or an EvidenceBatch with an external verifier.
    """
    if type(random_seed) is not int or random_seed < 0 or random_seed.bit_length() > 256:
        raise ValueError("invalid random seed")
    if not isinstance(candidate, MechanismCandidate):
        candidate = MechanismCandidate.from_dict(candidate)
    record = candidate.to_dict()
    commit = producer_commit()
    layers = {L1: validate_physical(candidate)}
    cards = list(model_cards)
    target = error = None
    if oracle is not None:
        try:
            target = validate_card(oracle.load_card())
            if not any(t["card_ref"] == target["card_ref"] and t["card_sha256"] == target["card_sha256"]
                       for t in record["target_model_cards"]):
                raise ValueError("oracle card is not bound to this candidate")
            if target not in cards:
                cards.append(target)
        except (ValueError, KeyError, TypeError, OSError):
            error = "L3_ORACLE_ERROR_OR_BUDGET"
    layers[L2], ready = screen_domain(record, cards)
    requests, exchanges = [], []
    if (target and not error and layers[L1]["status"] == "pass"
            and layers[L2]["status"] in ("pass", "boundary_warn", "ood_model_blocked")):
        for card, inputs in ready:
            if card != target:
                continue
            raw = None
            try:
                request = build_request(record, card, inputs, commit)
                requests.append(request["request_sha256"])
                raw = oracle.evaluate(deepcopy(request))
                response = validate_response(raw, request, card, record)
                exchanges.append((request, response))
                if response["overall_status"] != "ok":
                    error = "L3_ORACLE_ERROR_OR_BUDGET"
            except (ValueError, TypeError, KeyError, ArithmeticError, OSError, RuntimeError):
                error = "L3_ORACLE_ERROR_OR_BUDGET"
                if isinstance(raw, dict) and raw.get("provenance_tier") != "simulated_benchmark":
                    error = "L3_PROVENANCE_SPOOFING_REJECTED"
    batch = observations if isinstance(observations, EvidenceBatch) else EvidenceBatch(tuple(observations))
    layers[L3] = evaluate_evidence(record, batch, exchanges=exchanges, oracle_error=error)
    layers[L4], versions = _lean(candidate, skip_lean, formalchem_root, random_seed)
    versions["z3_version"] = z3.get_version_string()
    digests = dict(candidate_sha256=candidate.candidate_sha256,
                   model_card_sha256s=sorted({canonical_sha256(c, exclude="card_sha256")
                                              for c in cards if isinstance(c, dict)}),
                   oracle_request_sha256s=requests,
                   oracle_response_sha256s=[r["response_sha256"] for _, r in exchanges],
                   observations_sha256=batch.digest())
    fields = dict(schema="verification_verdict@1", producer_commit_sha=commit,
                  hypothesis_id=candidate.hypothesis_id,
                  system_ref_id=record["parent_system_ref_id"] or "fcg:" + candidate.revision_sha256,
                  input_digests=digests, tool_versions=versions, layers=layers,
                  rejection_reasons=list(_reasons(layers)), oed_ref=_oed(layers[L3], oed_ref),
                  **aggregate_verdict(layers))
    verdict = seal(dict(fields, verdict_id="verdict:" + canonical_sha256(fields)))
    validate_contract(verdict, candidate=record)
    for request, response in exchanges:
        validate_contract(verdict, request=request, response=response, card=target, candidate=record)
    codes = sorted({FeedbackReason(r["code"]) for r in verdict["rejection_reasons"]})
    return verdict, ValidationFeedback(candidate.candidate_sha256, tuple(codes))
