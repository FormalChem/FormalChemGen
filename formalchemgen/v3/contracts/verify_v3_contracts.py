"""Replay the portable vectors and the complete layer status product."""

from copy import deepcopy
from itertools import product
from pathlib import Path

from ...intervals import Budget
from . import (MechanismCandidate, aggregate_verdict, applicability_status, canonical_json,
               canonical_sha256, decode_rat, encode_rat, kleene_all, round_solver_value,
               seal, strict_loads, validate_contract)
from .codec import DIGEST_FIELDS
from .verdict import L1, L2, L3, L4, layer_properties


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def reject(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError(f"{fn.__name__} accepted invalid data")


def check_values(vectors):
    path = Path(__file__).resolve().parents[3] / "schemas/v3/canonical_vectors.json"
    canonical = strict_loads(path.read_bytes())
    for vector in canonical:
        obj = vector["input"]
        field = vector["exclude"]
        require(canonical_sha256(obj, exclude=field) == vector["sha256"], "canonical SHA-256")
        require(canonical_json({k: v for k, v in obj.items() if k != field}) == vector["canonical_json"],
                "canonical UTF-8")
    for text in vectors["invalid_json"]:
        reject(strict_loads, text)
    for value, grid, *expected in vectors["rounding"]:
        exact, interval, radius = round_solver_value(value, grid)
        actual = [encode_rat(v) for v in (exact, interval.lower, interval.upper, radius)]
        require(actual == expected, "rounding mismatch")
    for grid in (999, 10**12 + 1, True):
        reject(round_solver_value, "0.5", grid)
    for value in ("-Infinity", "NaN", "1e999999"):
        reject(round_solver_value, value)
    reject(decode_rat, {"num": 1, "den": 2}, budget=Budget(max_bits=257))
    reject(decode_rat, {"num": True, "den": 1})
    reject(decode_rat, {"num": 2**256, "den": 1})
    print(f"Canonical UTF-8 and SHA-256: {len(canonical)} passed")
    print("Strict JSON, rational limits and outward rounding passed")


def check_envelopes(vectors):
    records = vectors["positive"]
    require({row["schema"] for row in records.values()} == DIGEST_FIELDS.keys(), "schema coverage")

    def validate(key, row):
        context = {}
        if key in ("response", "request", "verdict"):
            context.update(card=records["card"], candidate=records["candidate"])
        if key in ("response", "verdict"):
            context["request"] = records["request"]
        if key == "verdict":
            context["response"] = records["response"]
        validate_contract(row, **context)

    for key, row in records.items():
        validate(key, canonical_json(row))
        reject(validate, key, {**row, DIGEST_FIELDS[row["schema"]]: "0" * 64})
    for key, path, value in vectors["negative_resealed"]:
        row = deepcopy(records[key])
        *parents, field = path.split(".")
        target = row
        for part in parents:
            target = target[int(part) if isinstance(target, list) else part]
        target[field] = value
        reject(validate, key, seal(row))

    candidate = MechanismCandidate.from_dict(records["candidate"])
    require(candidate == MechanismCandidate.from_json(candidate.to_json()), "candidate round trip")
    fields = candidate.to_dict()
    for name in ("schema", "structural_sha256", "revision_sha256", "candidate_sha256"):
        fields.pop(name)
    fields["stoichiometry"]["reactions"][0]["rate_law"] = "2*k*A"
    revision = MechanismCandidate.build(**fields)
    require(revision.structural_sha256 == candidate.structural_sha256
            and revision.revision_sha256 != candidate.revision_sha256
            and revision.candidate_sha256 != candidate.candidate_sha256, "revision identity")
    fields["stoichiometry"]["reactions"][0]["reversible"] = False
    require(MechanismCandidate.build(**fields).structural_sha256 != revision.structural_sha256,
            "structure identity")

    response = deepcopy(records["response"])
    result = response["results"][0]
    result["applicability"].update(ood_status="hard_ood", allow_prediction=False)
    result.update(status_code="ood_rejected", reason_code="ood_screened_out")
    response["overall_status"] = "all_ood_rejected"
    reject(validate, "response", seal(response))
    result.update(predictions={}, envelope_consistency={})
    validate("response", seal(response))
    verdict = deepcopy(records["verdict"])
    verdict["layers"][L4].update(status="verified", reason_codes=["L4_EMPTY_OBLIGATIONS_REJECTED"],
                                 unproved_obligations=[])
    verdict.update(aggregate_verdict(verdict["layers"]))
    require(verdict["formal_status"] == "error_blocked", "empty proof must block certification")
    validate("verdict", seal(verdict))
    print(f"Envelopes: {len(records)} valid, {len(records)} digest mutations and "
          f"{len(vectors['negative_resealed'])} resealed invalid cases rejected")
    print("Candidate identities, request binding and OOD refusal passed")


def check_layers():
    for a, b in product((True, None, False), repeat=2):
        expected = False if False in (a, b) else None if None in (a, b) else True
        require(kleene_all([a, b]) is expected, "Kleene conjunction")
    rules = [("boundary_warning", [True]), ("hard_ood", [None]), ("hard_ood", [True])]
    for n, status in enumerate(("in_domain", "boundary", "insufficient_evidence", "hard_ood")):
        require(applicability_status(rules[:n]) == status, "applicability priority")

    states = [layer_properties()[k]["properties"]["status"]["enum"] for k in (L1, L2, L3, L4)]
    evidence = {
        "lab_measured_verified": {"verified_wet_lab"},
        "local_calibration_needed": {"provisional_calibration_needed", "inconsistent_at_coverage"},
        "simulated_or_literature_only": {"provisional_sim_or_lit_only"},
        "empirical_falsified": {"empirical_falsified"},
        "indeterminate": {"indeterminate"},
        "not_run_or_error": {"error_blocked", "not_run"},
    }
    count = 0
    for a, b, c, d in product(*states):
        for proved, hard in product(([], ["balance"]) if d == "verified" else ([],), ([], ["gap"])):
            layers = {L1: dict(status=a), L2: dict(status=b), L3: dict(status=c, unresolved_hard_assumptions=hard),
                      L4: dict(status=d, proved_obligations=proved)}
            decision = aggregate_verdict(layers)
            require(c in evidence[decision["evidence_level"]], "evidence level")
            formal = decision["formal_status"]
            scope = decision["claim_scope"]["scope_level"]
            recommendation = decision["recommendation_status"]
            if "fail" in (a, b):
                require((formal, scope, recommendation) ==
                        ("rejected_hallucination", "rejected", "blocked_formal_rejected"), "precedence")
            elif (a != "pass" or b not in ("pass", "boundary_warn", "ood_model_blocked")
                  or d == "failed" or (d == "verified" and not proved) or c == "error_blocked"):
                require((formal, scope, recommendation) ==
                        ("error_blocked", "partial_model_only", "blocked_error"), "error precedence")
            else:
                require(formal == ("certified_formal" if proved else "provisional_pending_lean"), "Lean status")
                if c == "empirical_falsified":
                    expected = ("rejected", "blocked_empirical_falsified")
                elif not proved:
                    expected = ("partial_model_only", "blocked_pending_lean_certification")
                elif hard:
                    expected = ("partial_model_only", "blocked_pending_local_validation")
                else:
                    expected = ("candidate_for_lab_protocol_review", "certified_recommendation"
                                if c == "verified_wet_lab" else "blocked_pending_local_validation")
                require((scope, recommendation) == expected, "review vs recommendation")
            count += 1
    require(count == 1152, "incomplete status product")
    print(f"Kleene logic and {count} verdict combinations passed (including zero measured evidence)")


def main():
    vectors = strict_loads(Path(__file__).with_name("golden_vectors.json").read_bytes())
    check_values(vectors)
    check_envelopes(vectors)
    check_layers()
    print("v3 contracts passed")


if __name__ == "__main__":
    main()
