"""Deterministic offline replay of the public development fixtures."""

import argparse
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ...intervals import RatInterval
from ...model import Observation
from ..contracts import (MechanismCandidate, canonical_json, decode_rat, encode_rat, kleene_all,
                         seal, strict_loads, validate_contract)
from ..contracts.verdict import L1, L2, L3, L4
from ..design import recommend_oed
from ..lean.catalog import POSITIVE_BALANCING
from . import (EvidenceBatch, FileSidecarOracle, LocalFormulaOracle, MockDeterministicOracle,
               compact_applicability, evaluate_applicability, validate_domain, validate_physical,
               verify_candidate)
from . import domain

BENCH = Path(__file__).resolve().parents[3] / "benchmarks" / "v3_bench"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def rebuild(record, **changes):
    fields = deepcopy(record)
    for key in ("schema", "revision_sha256", "structural_sha256", "candidate_sha256"):
        fields.pop(key)
    return MechanismCandidate.build(**(fields | changes))


def check_dev():
    data = strict_loads((BENCH / "chemhyp_hallubench_v0_dev.json").read_bytes())
    require(data["split"] == "dev", "unexpected split")
    false_accept = false_reject = legal = 0
    for row in data["cases"]:
        candidate = row["candidate"]
        physical = validate_physical(candidate)
        app = compact_applicability(candidate["card"])
        valid = physical["status"] == "pass"
        admitted = valid and app["allow_prediction"]
        reasons = set(physical["reason_codes"]) | domain.applicability_reasons(app)
        expected = row["expected"]
        legal += expected["accepted"]
        false_accept += admitted and not expected["accepted"]
        false_reject += not admitted and expected["accepted"]
        require((valid, app["ood_status"], app["allow_prediction"], reasons) ==
                (expected["physical_valid"], expected["applicability"], expected["allow_prediction"],
                 set(expected["reasons"])), row["id"])
    bad = len(data["cases"]) - legal
    require(bad and legal and not (false_accept or false_reject), "development classification")
    print(f"dev L1+L2 FAR={false_accept/bad:.0%} ({false_accept}/{bad}) "
          f"FRR={false_reject/legal:.0%} ({false_reject}/{legal})")


def check_oed():
    data = strict_loads((BENCH / "volmer_heyrovsky_tafel.json").read_bytes())
    scores = {}
    for name, scenario in data["scenarios"].items():
        channels = scenario["channels"]
        result = recommend_oed(data["points"], channels)
        require(result.status == scenario["expected_status"], name)
        if name == "current_only":
            require(result.suggestions and "theta" in result.suggestions[0], "unmeasured channel")
        scores[name] = result.D
        points, scaled = deepcopy(data["points"]), deepcopy(channels)
        for i, (channel, spec) in enumerate(scaled.items(), 1):
            factor = Fraction(i * 1000, 7)
            for k in ("scale", "epsilon"):
                spec[k] = factor * Fraction(spec[k])
            for point in points:
                for values in point["predictions"].values():
                    values[channel] = [factor * Fraction(x) for x in values[channel]]
        require(recommend_oed(points, scaled) == result, "unit scaling changed design")
    require(scores == dict(current_only=0, low_noise=Fraction(289, 550), high_noise=0), scores)
    control = data["synthetic_three_model_control"]
    greedy = recommend_oed(control, greedy=True)
    best = recommend_oed(control)
    partial = recommend_oed(control[:1])
    require(greedy.D == 0 and best.D == Fraction(3, 2), "design objective")
    require(partial.indistinguishable_groups == (("a", "b"),)
            and partial.separable_pairs == (("a", "c"), ("b", "c")), "pair separation")
    chain = deepcopy(control[0])
    chain["predictions"]["b"]["y"] = [1, 11]
    result = recommend_oed([chain])
    require(result.indistinguishable_groups == (("a", "b", "c"),)
            and result.separable_pairs == (("a", "c"),), "connected components")
    print("VHT " + " ".join(f"{k} D={s}" for k, s in scores.items()))
    print(f"Three mechanisms greedy D={greedy.D} maximin D={best.D}, components and scaling passed")
    return best.oed_ref


def check_layers(record, card):
    network = deepcopy(record["stoichiometry"])
    network["reactions"][0]["reactants"] = {}
    opened = rebuild(record, stoichiometry=network)
    require(validate_physical(opened)["status"] == "fail"
            and validate_physical(opened, boundary_fluxes={"convert": {"A": 1}})["status"] == "pass",
            "open balance")
    network = deepcopy(record["stoichiometry"])
    step = network["reactions"][0]
    step.update(rate_law="2*A-B")
    network["reactions"].append(dict(step, name="return_step", reactants={"B": 1},
                                     products={"A": 1}, rate_law="B-A"))
    require("L1_DETAILED_BALANCE_CONFLICT" in validate_physical(
        rebuild(record, stoichiometry=network))["reason_codes"], "cycle product")
    for a, b in product((False, True, None), repeat=2):
        expected = False if False in (a, b) else None if None in (a, b) else True
        require(kleene_all([a, b]) is expected, "Kleene table")
    for x, status in ((None, "insufficient_evidence"), (-1, "hard_ood"), (0, "boundary"),
                      (Fraction(1, 2), "in_domain")):
        app = evaluate_applicability(card, {} if x is None else {"x": x})
        require(app["ood_status"] == status and app["allow_prediction"] == (
            status in ("boundary", "in_domain")), status)
    row = dict(constraint_id="limit", terms=[["x", encode_rat(1)]], rhs=encode_rat(0),
               description="Upper limit", is_barrier=False)
    for rhs, expected in ((0, "boundary_warn"), (-1, "fail")):
        candidate = rebuild(record, linear_constraints=[dict(row, rhs=encode_rat(rhs))])
        result = validate_domain(candidate, model_cards=[card])
        require(result["status"] == expected, result)
    with patch.object(domain, "screen_box_linear_relaxation", side_effect=TimeoutError):
        result = validate_domain(record, model_cards=[card])
        require(result["status"] == "insufficient_evidence"
                and "L2_Z3_UNKNOWN_OR_TIMEOUT" in result["reason_codes"], result)
    outside = deepcopy(record["operating_vars"])
    outside[0]["bounds"] = dict(lower=encode_rat(2), upper=encode_rat(3))
    verdict, _ = verify_candidate(rebuild(record, operating_vars=outside), oracle=MockDeterministicOracle(card))
    require(verdict["layers"][L2]["status"] == "ood_model_blocked"
            and verdict["claim_scope"]["blocked_model_cards"] == [card["card_ref"]]
            and verdict["formal_status"] == "provisional_pending_lean"
            and not verdict["input_digests"]["oracle_request_sha256s"], "local OOD")
    print("L1 open balance and cycle, Kleene, local OOD, Z3 sat/unsat and injected timeout passed")


def check_oracles(record, card, request):
    local = LocalFormulaOracle(card, {"y": "x"})
    response = local.evaluate(request)
    mock = MockDeterministicOracle(card, {"y": Decimal("0.1231")})
    prediction = response["results"][0]["predictions"]
    require(prediction == mock.evaluate(request)["results"][0]["predictions"]
            and decode_rat(prediction["y"]["rounding_radius"]) == Fraction(9, 10000), "rounding")
    outside = deepcopy(request)
    outside["points"][0]["inputs"]["x"]["value"] = encode_rat(-1)
    row = local.evaluate(seal(outside))["results"][0]
    require(not row["applicability"]["allow_prediction"] and not row["predictions"], "OOD prediction")
    with TemporaryDirectory() as directory:
        oracle = FileSidecarOracle(card, directory)
        path = oracle.write_request(request)
        output = Path(directory) / (request["request_sha256"] + ".response.json")
        output.write_text(canonical_json(local.evaluate(strict_loads(path.read_bytes()))))
        require(oracle.evaluate(request) == response, "sidecar round trip")
        for key, value in (("request_sha256", "0" * 64), ("target_card_sha256", "0" * 64),
                           ("provenance_tier", "literature"), ("advisory_only", False), ("ledger_write", True)):
            output.write_text(canonical_json(seal(response | {key: value})))
            try:
                oracle.evaluate(request)
            except ValueError:
                continue
            raise AssertionError(f"sidecar accepted {key}")
    zero = dict(lower=encode_rat(0), upper=encode_rat(0))
    conflict = rebuild(record, formal_envelopes={"y": zero})
    verdict, feedback = verify_candidate(conflict, oracle=local)
    require("L3_ORACLE_ENVELOPE_CONFLICT" in feedback.reasons
            and verdict["evidence_level"] == "simulated_or_literature_only"
            and verdict["oed_ref"]["trigger_reason"] == "oracle_envelope_disagreement", "conflict")
    print("LocalFormulaOracle, MockDeterministicOracle, FileSidecarOracle and advisory conflict passed")


def check_evidence(record, card):
    training = Observation("fit", "y", {"x": Fraction(1, 2)}, RatInterval.from_point(Fraction(1, 2)),
                           "1", "simulated_benchmark", "hard_bound", None, "", "", "identity",
                           batch_id="fit", evidence_tier="simulated_benchmark", conditions_meta={"regime": "a"})
    other = replace(training, observation_id="check", batch_id="check", measured_interval=RatInterval(2, 3))
    for row, expected in ((other, "L3_HOLDOUT_MISMATCH"),
                          (replace(other, conditions_meta={"regime": "b"}), "L3_UNMODELED_CONDITION_MIXING")):
        batch = EvidenceBatch((training,), (row,))
        verdict, feedback = verify_candidate(record, model_cards=[card], observations=batch)
        require(expected in feedback.reasons and "L3_SIVIA_FALSIFIED_HARD_BOUND" not in feedback.reasons
                and verdict["evidence_level"] == "simulated_or_literature_only", feedback)
    print("Simulated SIVIA mismatch and condition mixing blocked without empirical falsification")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-lean", action="store_true")
    parser.add_argument("--formalchem-root", type=Path)
    args = parser.parse_args()
    vectors = Path(__file__).resolve().parents[1] / "contracts" / "golden_vectors.json"
    data = strict_loads(vectors.read_bytes())["positive"]
    record, card = data["candidate"], data["card"]
    check_dev()
    oed = check_oed()
    check_layers(record, card)
    check_oracles(record, card, data["request"])
    check_evidence(record, card)
    balance, = record["proof_obligations"]
    positive = dict(balance, obligation_id="positive", module_path=POSITIVE_BALANCING.module_path,
                    declaration=POSITIVE_BALANCING.declaration)
    candidate = rebuild(record, proof_obligations=[balance, positive])
    verdict, feedback = verify_candidate(candidate, oracle=LocalFormulaOracle(card, {"y": "x"}),
                                         skip_lean=not args.with_lean, formalchem_root=args.formalchem_root,
                                         oed_ref=oed)
    validate_contract(verdict, candidate=candidate.to_dict(), card=card)
    require(feedback.candidate_sha256 == candidate.candidate_sha256 and verdict["layers"][L1]["status"] == "pass"
            and not verdict["layers"][L3]["has_lab_measured_evidence"], "evidence provenance")
    if args.with_lean:
        require(verdict["formal_status"] == "certified_formal"
                and set(verdict["layers"][L4]["proved_obligations"]) == {"balance", "positive"}
                and verdict["claim_scope"]["scope_level"] == "candidate_for_lab_protocol_review"
                and verdict["recommendation_status"] == "blocked_pending_local_validation", verdict["layers"])
    else:
        require(verdict["formal_status"] == "provisional_pending_lean", "skipped Lean")
    print(f"L4={verdict['layers'][L4]['status']} lab_measured=0 {verdict['formal_status']} "
          f"{verdict['claim_scope']['scope_level']} {verdict['recommendation_status']}")
    print("v3 validators passed")


if __name__ == "__main__":
    main()
