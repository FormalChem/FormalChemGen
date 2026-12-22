"""Standalone contract, search, budget and feedback checks for the template route."""

from dataclasses import replace
from unittest.mock import patch

from ...contracts import decode_rat, validate_contract
from .. import FeedbackReason as Reason, ProposerBudget, ValidationFeedback
from . import FAMILIES, TemplateNetworkProposer, proposer
from .library import ISOMERIZATION, Step

SMALL = {"domain_tag": "isomerization"}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def run(problem, budget, reason=None):
    engine = TemplateNetworkProposer()
    feedback = ()
    batches = []
    for index in range(budget.max_rounds):
        batch = tuple(engine.propose(problem, budget=budget, feedback=feedback))
        batches.append(batch)
        feedback = ()
        if reason and index == 0:
            feedback = (ValidationFeedback(batch[0].candidate_sha256, (reason,)),)
    require(not tuple(engine.propose(problem, budget=budget)), "extra round")
    return [candidate for batch in batches for candidate in batch]


def check_columns(network):
    # Reconstruct each conservation row from the serialized output alone.
    species = {s["name"]: s for s in network["species"]}
    elements = set().union(*(s["composition"] for s in species.values()))
    rows = [{k: s[key] for k, s in species.items()} for key in ("charge", "sites")]
    rows.extend({k: s["composition"].get(e, 0) for k, s in species.items()} for e in elements)
    for step in network["reactions"]:
        for row in rows:
            def total(side):
                return sum(row[k] * n for k, n in step[side].items())

            require(total("reactants") == total("products"), step["name"])


def check_domains():
    seen = set()
    for tag, expected in (("her", 6), ("co2rr_pulsed", 9), ("thermal_meoh", 9),
                          ("isomerization", 3)):
        problem = dict(domain_tag=tag)
        budget = ProposerBudget(random_seed=31)
        first, replay = run(problem, budget), run(problem, budget)
        require(len(first) == expected, f"incomplete enumeration for {tag}")
        require([c.to_json().encode() for c in first] == [c.to_json().encode() for c in replay],
                "non-deterministic replay")
        for candidate in first:
            record = validate_contract(candidate.to_json())
            require(record["schema"] == "hypothesis_candidate@1"
                    and record["proposer"] == "template_enum" and record["domain_tag"] == tag,
                    "wrong envelope")
            require(record["parameters"] and record["operating_vars"] and record["observables"]
                    and record["proof_obligations"], "missing model fields")
            check_columns(record["stoichiometry"])
            require(candidate.structural_sha256 not in seen, "duplicate structure")
            seen.add(candidate.structural_sha256)
            names = {r["name"] for r in record["stoichiometry"]["reactions"]}
            if names == {"volmer", "heyrovsky"}:
                refs = {r["obligation_id"] for r in record["proof_obligations"]}
                require({"current_eq", "theta_strict_separation"} <= refs, "missing duality")
        print(f"{tag}: {len(first)} valid, balanced and byte-reproducible")
    print(f"Distinct structures: {len(seen)}")


def check_pruning():
    poison = Step("unreachable", "unknown", "vac")
    for bad, reason in (
        (Step("element", "H2", "A"), Reason.L1_ELEMENT_IMBALANCE),
        (Step("charge", "proton vac", "H_s"), Reason.L1_CHARGE_IMBALANCE),
        (Step("site", "H2 vac", "H_s H_s"), Reason.L1_SITE_IMBALANCE),
    ):
        require(proposer.imbalances(bad) == {reason}, "residual mismatch")
        require(not list(proposer.networks((((bad,),), ((poison,),)))), "late pruning")

    # Reach one topology by two paths, including a rate-only feedback revision.
    direct, cycle, both = ISOMERIZATION.groups[0]
    duplicate = replace(ISOMERIZATION, groups=((direct, cycle, direct, both),))
    with patch.dict(FAMILIES, isomerization=duplicate):
        batch = run(SMALL, ProposerBudget(), Reason.L1_DETAILED_BALANCE_CONFLICT)
        require(len(batch) == len({c.structural_sha256 for c in batch}) == 3,
                "structural deduplication failed")
    print("Incremental element, charge and site pruning and duplicate suppression passed")


def check_budget():
    for rounds in (1, 2, 3):
        for limit in (1, 2, 5):
            budget = ProposerBudget(max_candidates=limit, max_rounds=rounds, cpu_seconds=1)
            require(len(run({"domain_tag": "her"}, budget)) == limit, "candidate limit")
    # Use a controlled process clock to cross the cumulative deadline during a build.
    engine = TemplateNetworkProposer()
    budget = ProposerBudget(cpu_seconds=1)
    now = 0
    build = proposer._candidate

    def metered(*args):
        nonlocal now
        result = build(*args)
        now += 600_000_000
        return result

    with patch.object(proposer, "process_time_ns", lambda: now), \
            patch.object(proposer, "_candidate", metered):
        require(len(engine.propose(SMALL, budget=budget)) == 1, "premature timeout")
        require(not engine.propose(SMALL, budget=budget), "late result")
        require(not engine.propose(SMALL, budget=budget) and now == 1_200_000_000,
                "CPU limit reset between rounds")
    print("Candidate and round limits and simulated cumulative CPU deadline passed")


def check_feedback():
    budget = ProposerBudget()
    first, second, third = run(SMALL, budget)
    repaired = run(SMALL, budget, Reason.L1_ELEMENT_IMBALANCE)
    require(repaired == [first, third], "failed subnetwork retained")
    alternate = run(SMALL, budget, Reason.L3_ORACLE_ENVELOPE_CONFLICT)
    require(alternate == [first, third, second], "competing branch not prioritized")

    paired = run(SMALL, budget, Reason.L1_DETAILED_BALANCE_CONFLICT)[1]
    require(paired.structural_sha256 == second.structural_sha256
            and len(paired.to_dict()["parameters"]) * 2 == len(second.to_dict()["parameters"]),
            "detailed balance rate pairing")
    narrowed = run(SMALL, budget, Reason.L2_CARD_OOD_VIOLATION)[1]
    require(narrowed.structural_sha256 == second.structural_sha256, "OOD rejected topology")

    def temperature(candidate):
        bounds = next(v["bounds"] for v in candidate.to_dict()["operating_vars"]
                      if v["name"] == "temperature")
        return decode_rat(bounds["lower"]), decode_rat(bounds["upper"])

    lo, hi = temperature(second)
    new_lo, new_hi = temperature(narrowed)
    require(lo < new_lo < new_hi < hi, "OOD control restriction")
    print("Feedback: imbalance, detailed balance, card OOD and oracle conflict passed")


def main():
    check_domains()
    check_pruning()
    check_budget()
    check_feedback()
    print("v3 templates passed")


if __name__ == "__main__":
    main()
