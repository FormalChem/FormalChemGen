"""Run the offline guided proposer against public contract fixtures."""

from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from time import process_time

from .. import FeedbackReason, ProposerBudget, ValidationFeedback
from ...contracts import (MechanismCandidate, canonical_json, decode_rat, encode_rat, seal,
                          strict_loads, validate_contract)
from . import (EditPlanError, GuidedEditProposer, ReplayEditPlanClient,
               RuleGuidedRepairClient, apply_edit_plan)


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def interval(lo, hi):
    return {"lower": encode_rat(lo), "upper": encode_rat(hi)}


def plan(*steps):
    return {"steps": list(steps)}


def conversion(n):
    return dict(op="update_stoichiometry", name="convert", reactants={"A": n}, products={"B": 1})


def bounds(lo, hi):
    return dict(op="set_operating_bounds", name="x", bounds=interval(lo, hi))


def observable(**spec):
    return dict(op="set_observable_spec", name="y", spec=spec)


def unsigned(seed):
    fields = seed.to_dict()
    for key in ("schema", "candidate_sha256", "structural_sha256", "revision_sha256"):
        del fields[key]
    return fields


def check_edits(seed):
    original = seed.to_json()
    record = seed.to_dict()
    species = dict(record["stoichiometry"]["species"][0], name="C")
    allowed = {"C": species}
    reaction = dict(name="reverse", reactants={"B": 1}, products={"C": 1}, reversible=False)
    obligation = dict(record["proof_obligations"][0], obligation_id="extra")
    constraint = dict(constraint_id="limit", terms=[["x", encode_rat(1)]],
                      rhs=encode_rat(1), is_barrier=True)
    create = plan(dict(op="add_species", name="C"), dict(op="add_reaction", reaction=reaction),
                  conversion(2), dict(op="set_parameter_prior", name="k", prior=interval(1, 2)),
                  bounds(Fraction(1, 3), 1), observable(equation="x", monotonic_signs={"x": 1}),
                  dict(op="add_linear_constraint", constraint=constraint),
                  dict(op="add_proof_obligation", obligation=obligation))
    remove = plan(dict(op="remove_reaction", name="reverse"), dict(op="remove_species", name="C"))
    first = apply_edit_plan(seed, canonical_json(create), allowed_species=allowed)
    second = apply_edit_plan(first, remove, allowed_species=allowed)
    for candidate in (first, second):
        data = validate_contract(candidate.to_json())
        require(data["schema"] == "hypothesis_candidate@1" and data["proposer"] == "guided_edit_plan",
                "wire contract")
        require(data["parameters"][0]["prior"] == interval(1, 2)
                and data["operating_vars"][0]["bounds"] == interval(Fraction(1, 3), 1)
                and data["observables"][0]["equation"] == "x"
                and data["linear_constraints"][0]["terms"] == constraint["terms"]
                and obligation in data["proof_obligations"], "missing applied edit")
    require(second.structural_sha256 == apply_edit_plan(seed, plan(conversion(2))).structural_sha256
            and first.structural_sha256 != second.structural_sha256, "add/remove topology")
    print("All 10 primitives and both candidate envelopes passed")

    reaction = dict(reaction, products={"A": 1})
    invalid = [
        plan({"op": "replace", "path": "/proposer"}),
        plan(dict(op="add_species", name="unknown")),
        plan(dict(op="remove_species", name="A")),
        plan(dict(op="add_reaction", reaction=dict(reaction, rate_law="__import__('os')"))),
        plan(dict(op="add_reaction", reaction=dict(reaction, name="print(1)"))),
        plan(dict(op="add_reaction", reaction=dict(reaction, python="print(1)"))),
        plan(observable(equation="open('file')"), observable(equation="x")),
        plan(observable(equation="x.__class__")),
        plan(observable(equation="x\n#eval 1")),
        plan(dict(op="add_proof_obligation", obligation=dict(obligation, declaration="by sorry"))),
        plan(dict(op="add_proof_obligation", obligation=dict(obligation, premise_bindings={"x": "by rfl"}))),
        plan(dict(op="add_linear_constraint", constraint=dict(constraint, description="import os"))),
        dict(plan(conversion(2)), rationale="theorem bad : True := by trivial"),
        dict(plan(conversion(2)), evidence_level="verified"),
        plan(dict(conversion(2), provenance_tier="literature")),
        plan(observable(monotonic_signs={"claim_scope": 1})),
        plan(dict(conversion(2), reactants={"A": 1.5})),
        plan(dict(conversion(2), products={"B": True})),
        plan(dict(bounds(0, 1), bounds=dict(lower={"num": 2, "den": 4}, upper=encode_rat(1))),
             bounds(0, Fraction(1, 2))),
        plan(bounds(2, 1)),
        plan(dict(bounds(0, 1), bounds=dict(interval(0, 1), extra=0))),
        '{"steps":[],"steps":[{"op":"remove_reaction","name":"convert"}]}',
    ]
    for index, bad in enumerate(invalid):
        try:
            apply_edit_plan(seed, bad, allowed_species=allowed)
        except EditPlanError as exc:
            require(bool(exc.code), "missing refusal code")
        else:
            raise AssertionError(f"accepted invalid plan {index}")
    require(seed.to_json() == original, "mutated seed")
    print(f"Rejected {len(invalid)}/{len(invalid)} unsafe or malformed plans")


def check_repair(seed, card):
    bad = plan(conversion(3), bounds(-1, 2))
    calls = []

    class TwoRounds:
        def propose_plans(self, context, feedback, budget):
            calls.append(context["round_index"])
            if len(calls) == 1:
                return [plan({"op": "unknown"}), bad]
            local, scientific = context["rejections"]
            require(local["reason_codes"] == ("unknown_operation",) and local["plan_index"] == 0
                    and scientific["plan"] == bad and len(feedback) == 1
                    and scientific["reason_codes"] == tuple(map(str, feedback[0].reasons)),
                    "incorrect rejection feedback")
            return RuleGuidedRepairClient().propose_plans(context, feedback, budget)

    def validate(candidate):
        data = validate_contract(candidate.to_dict())
        reaction = data["stoichiometry"]["reactions"][0]
        box = data["operating_vars"][0]["bounds"]
        reasons = []
        if reaction["reactants"]["A"] != reaction["products"]["B"]:
            reasons.append(FeedbackReason.L1_ELEMENT_IMBALANCE)
        if decode_rat(box["lower"]) < 0 or decode_rat(box["upper"]) > 1:
            reasons.append(FeedbackReason.L2_CARD_OOD_VIOLATION)
        return ValidationFeedback(candidate.candidate_sha256, tuple(reasons))

    # Start with a narrower interval so repair to the card domain changes the revision.
    base = apply_edit_plan(seed, plan(bounds(0, Fraction(1, 2))))
    proposer = GuidedEditProposer(TwoRounds(), validator=validate)
    candidate, = proposer.propose(dict(seed_candidate=base, model_cards=[card]),
                                  budget=ProposerBudget(max_rounds=2, max_candidates=3))
    trace = proposer.lineage[candidate.candidate_sha256]
    require(calls == [0, 1] and trace.round_index == 1 and trace.rationale == "repair"
            and trace.operations == ("update_stoichiometry", "set_operating_bounds") * 2
            and candidate.revision_sha256 == seed.revision_sha256 and not validate(candidate).reasons,
            "failed round repair")

    fields = unsigned(seed)
    row = fields["observables"][0]
    row.update(equation="x", monotonic_signs={"x": -1})
    row["unit_binding"]["dimension_7d"]["T"] = encode_rat(1)
    source = MechanismCandidate.build(**fields)
    reasons = (FeedbackReason.L1_DIMENSION_MISMATCH, FeedbackReason.L1_MONOTONICITY_CONFLICT)
    repair = GuidedEditProposer(RuleGuidedRepairClient())
    fixed, = repair.propose(dict(seed_candidate=source), budget=ProposerBudget(),
                            feedback=(ValidationFeedback(source.candidate_sha256, reasons),))
    row = validate_contract(fixed.to_dict())["observables"][0]
    require(row["monotonic_signs"] == {"x": 1}
            and row["unit_binding"] == fields["operating_vars"][0]["unit_binding"], "projection")
    require(not repair.propose(dict(seed_candidate=source), budget=ProposerBudget(),
                               feedback=(ValidationFeedback(seed.candidate_sha256, reasons),)),
            "unrelated feedback")
    print("Round feedback, balance, OOD, dimension and monotonicity repairs passed")


def check_segments_and_coefficients(seed, card):
    fields = unsigned(seed)
    network = fields["stoichiometry"]
    network["species"] = [
        dict(name=name, composition=atoms, sites=0, charge=0, phase="gas")
        for name, atoms in (("H2", {"H": 2}), ("O2", {"O": 2}), ("H2O", {"H": 2, "O": 1}))]
    network["reactions"] = [dict(name="convert", reactants={"H2": 1, "O2": 1},
                                 products={"H2O": 1}, reversible=False)]
    split = deepcopy(card)
    split["validity_domain"]["continuous_bounds"]["x"]["segments"] = [
        dict(min=encode_rat(0), max=encode_rat(Fraction(1, 8)), closed_min=True, closed_max=True),
        dict(min=encode_rat(Fraction(1, 2)), max=encode_rat(1), closed_min=False, closed_max=False)]
    split = seal(split)
    fields["target_model_cards"][0]["card_sha256"] = split["card_sha256"]
    source = MechanismCandidate.build(**fields)
    reasons = (FeedbackReason.L1_ELEMENT_IMBALANCE, FeedbackReason.L2_CARD_OOD_VIOLATION)
    proposer = GuidedEditProposer(RuleGuidedRepairClient())
    result, = proposer.propose(dict(seed_candidate=source, model_cards=[split]), budget=ProposerBudget(),
                               feedback=(ValidationFeedback(source.candidate_sha256, reasons),))
    data = validate_contract(result.to_dict())
    reaction = data["stoichiometry"]["reactions"][0]
    require(reaction["reactants"] == {"H2": 2, "O2": 1} and reaction["products"] == {"H2O": 2},
            "multi-element ratio")
    box = data["operating_vars"][0]["bounds"]
    require(Fraction(1, 2) < decode_rat(box["lower"]) < decode_rat(box["upper"]) < 1,
            "open or disjoint bounds")
    print("Multi-element balance and open, disjoint card segments passed")


def check_replay(seed):
    table = [[plan(conversion(2)), plan(conversion(2), bounds(0, 0))],
             [plan(conversion(3)), plan(conversion(4))], [plan(conversion(5))]]
    client = ReplayEditPlanClient(table)
    text = client.to_json()
    table[0].clear()
    require(text == client.to_json(), "replay alias")
    corrupt = strict_loads(text)
    corrupt["rounds"].pop()
    try:
        ReplayEditPlanClient.from_json(canonical_json(corrupt))
    except ValueError:
        pass
    else:
        raise AssertionError("accepted corrupted replay")
    proposer = GuidedEditProposer(ReplayEditPlanClient.from_json(text))
    problem = dict(seed_candidate=seed.to_dict())

    def run(limit, rounds):
        result = proposer.propose(problem, budget=ProposerBudget(limit, rounds, random_seed=42))
        require(all(t.random_seed == 42 for t in proposer.lineage.values()), "seed")
        require(len(result) == len({c.structural_sha256 for c in result}), "duplicate")
        return [validate_contract(c.to_dict())["candidate_sha256"] for c in result]

    first = run(3, 3)
    require(len(first) == 2 and first == run(3, 3) and len(run(5, 1)) == 1
            and len(run(5, 3)) == 4, "attempt limit, round limit or determinism")

    class Slow:
        def propose_plans(self, context, feedback, budget):
            until = process_time() + 1.1
            while process_time() < until:
                pass
            return [plan(conversion(2))]

    slow = GuidedEditProposer(Slow())
    require(not slow.propose(problem, budget=ProposerBudget(cpu_seconds=1)) and slow.timed_out,
            "CPU deadline")
    print("Replay integrity, structural deduplication, same seed and all budget limits passed")


def main():
    path = Path(__file__).resolve().parents[2] / "contracts" / "golden_vectors.json"
    records = strict_loads(path.read_bytes())["positive"]
    seed = MechanismCandidate.from_dict(records["candidate"])
    check_edits(seed)
    check_repair(seed, records["card"])
    check_segments_and_coefficients(seed, records["card"])
    check_replay(seed)
    print("guided edits passed")


if __name__ == "__main__":
    main()
