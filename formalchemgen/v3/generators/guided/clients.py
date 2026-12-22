"""Deterministic round replay and conservative, reason-directed local edits."""

from collections.abc import Mapping
from fractions import Fraction
from math import lcm
from typing import Protocol

from .. import FeedbackReason, ProposerBudget, ValidationFeedback
from ...contracts import (canonical_json, canonical_sha256, decode_rat, encode_rat,
                          strict_loads, validate_contract)


class EditPlanClient(Protocol):
    def propose_plans(self, context: Mapping[str, object],
                      feedback: tuple[ValidationFeedback, ...],
                      budget: ProposerBudget) -> list[dict]:
        """Return ordered alternatives for context['round_index'] (zero based)."""
        ...


class ReplayEditPlanClient:
    """An immutable JSON snapshot indexed by round, with no mutable read cursor."""

    def __init__(self, rounds: list[list[dict]]):
        if type(rounds) is not list or any(
                type(batch) is not list or any(type(p) is not dict for p in batch)
                for batch in rounds):
            raise ValueError("invalid_replay_table")
        self._rounds = tuple(tuple(canonical_json(plan) for plan in batch) for batch in rounds)

    def to_json(self) -> str:
        record = {"schema": "guided_replay@1", "rounds": [
            [strict_loads(plan) for plan in batch] for batch in self._rounds]}
        return canonical_json(dict(record, cache_sha256=canonical_sha256(record)))

    @classmethod
    def from_json(cls, text: str | bytes):
        data = strict_loads(text)
        if (type(data) is not dict or data.keys() != {"schema", "rounds", "cache_sha256"}
                or data["schema"] != "guided_replay@1"
                or data["cache_sha256"] != canonical_sha256(data, exclude="cache_sha256")):
            raise ValueError("invalid_replay_cache")
        return cls(data["rounds"])

    def propose_plans(self, context, feedback, budget):
        index = context["round_index"]
        if not 0 <= index < min(budget.max_rounds, len(self._rounds)):
            return []
        return [strict_loads(p) for p in self._rounds[index][:budget.max_candidates]]


def _positive_ratio(matrix, n):
    """Solve a homogeneous balance only when its positive ratio is unique."""
    pivots = []
    for col in range(n):
        i = len(pivots)
        pivot = next((j for j in range(i, len(matrix)) if matrix[j][col]), None)
        if pivot is None:
            continue
        matrix[i], matrix[pivot] = matrix[pivot], matrix[i]
        matrix[i] = [x / matrix[i][col] for x in matrix[i]]
        for j, row in enumerate(matrix):
            if i != j and row[col]:
                matrix[j] = [x - row[col] * y for x, y in zip(row, matrix[i])]
        pivots.append(col)
    if len(pivots) != n - 1:
        return None
    free, = set(range(n)) - set(pivots)
    ratio = [Fraction(1)] * n
    for col, row in zip(pivots, matrix):
        ratio[col] = -row[free]
    if min(ratio) <= 0:
        return None
    scale = lcm(*(x.denominator for x in ratio))
    return [int(scale * x) for x in ratio]


def _balance_edits(network):
    species = {s["name"]: s for s in network["species"]}
    for reaction in network["reactions"]:
        left, right = reaction["reactants"], reaction["products"]
        names = [*left, *right]
        elements = sorted({e for name in names for e in species[name]["composition"]})
        columns = []
        for i, name in enumerate(names):
            s = species[name]
            counts = [s["composition"].get(e, 0) for e in elements] + [s["charge"], s["sites"]]
            columns.append([Fraction(x if i < len(left) else -x) for x in counts])
        matrix = list(zip(*columns))
        old = [*left.values(), *right.values()]
        if not any(sum(x * y for x, y in zip(row, old)) for row in matrix):
            continue
        ratio = _positive_ratio(matrix, len(names))
        if ratio and all(x.bit_length() <= 256 for x in ratio):
            yield dict(op="update_stoichiometry", name=reaction["name"],
                       reactants=dict(zip(left, ratio)), products=dict(zip(right, ratio[len(left):])))


def _intersections(intervals, bound):
    """Preserve open endpoints until *all* card domains have been intersected."""
    for lo, hi, left_open, right_open in intervals:
        for seg in bound["segments"]:
            lower, upper = decode_rat(seg["min"]), decode_rat(seg["max"])
            a, b = max(lo, lower), min(hi, upper)
            if bound["strictly_positive"]:
                a = max(a, Fraction(0))
            open_a = ((a == lower and not seg["closed_min"]) or (bound["strictly_positive"] and a == 0)
                      or (a == lo and left_open))
            open_b = (b == upper and not seg["closed_max"]) or (b == hi and right_open)
            if a < b or (a == b and not (open_a or open_b)):
                yield a, b, open_a, open_b


def _bound_edits(data, cards):
    targets = {(r["card_ref"], r["card_sha256"]) for r in data["target_model_cards"]}
    domains = []
    for card in cards:
        validate_contract(card)
        if card["schema"] != "domain_model_card@1" or (card["card_ref"], card["card_sha256"]) not in targets:
            raise ValueError("unbound_model_card")
        domains.append(card["validity_domain"]["continuous_bounds"])
    for var in data["operating_vars"]:
        name = var["name"]
        initial = tuple(decode_rat(var["bounds"][k]) for k in ("lower", "upper"))
        options = {(*initial, False, False)}
        for domain in domains:
            if name in domain:
                bound = domain[name]
                if bound["unit_binding"] != var["unit_binding"]:
                    options.clear()
                    break
                options = set(_intersections(options, bound))
        if options:
            closed = []
            for a, b, open_a, open_b in options:
                inset = (b - a) / 4
                closed.append((a + inset * open_a, b - inset * open_b))
            lo, hi = max(closed, key=lambda pair: (pair[1] - pair[0], -pair[0]))
            if (lo, hi) != initial:
                yield dict(op="set_operating_bounds", name=name,
                           bounds=dict(lower=encode_rat(lo), upper=encode_rat(hi)))


def _observable_edits(data, reasons):
    # A direct projection has a known unit and derivative without any inference.
    inputs = {v["name"]: v["unit_binding"] for v in data["operating_vars"] + data["parameters"]}
    for row in data["observables"]:
        source = row["equation"].strip()
        if source not in inputs:
            continue
        spec = {}
        if FeedbackReason.L1_DIMENSION_MISMATCH in reasons and row["unit_binding"] != inputs[source]:
            spec["unit_from"] = source
        if FeedbackReason.L1_MONOTONICITY_CONFLICT in reasons:
            signs = {k: int(k == source) for k in (row["monotonic_signs"] or {})}
            signs[source] = 1
            if signs != row["monotonic_signs"]:
                spec["monotonic_signs"] = signs
        if spec:
            yield dict(op="set_observable_spec", name=row["name"], spec=spec)


class RuleGuidedRepairClient:
    """Repair a matching seed or extend an earlier rejected plan from the same seed.

    Bounds cover continuous segments in matching units only. Exclusion rules and
    joint feasibility still require the independent applicability validator.
    """

    def propose_plans(self, context, feedback, budget):
        seed = context["seed_candidate"]
        parents = {seed.candidate_sha256: (seed, [])}
        for rejected in context.get("rejections", ()):
            if "candidate" in rejected:
                candidate = rejected["candidate"]
                parents[candidate.candidate_sha256] = candidate, rejected["plan"]["steps"]
        plans = []
        for item in feedback:
            if item.candidate_sha256 not in parents:
                continue
            parent, prefix = parents[item.candidate_sha256]
            data = parent.to_dict()
            reasons = set(item.reasons)
            steps = []
            if reasons & {FeedbackReason.L1_ELEMENT_IMBALANCE, FeedbackReason.L1_CHARGE_IMBALANCE,
                          FeedbackReason.L1_SITE_IMBALANCE}:
                steps.extend(_balance_edits(data["stoichiometry"]))
            if FeedbackReason.L2_CARD_OOD_VIOLATION in reasons:
                steps.extend(_bound_edits(data, context.get("model_cards", ())))
            steps.extend(_observable_edits(data, reasons))
            if steps:
                plans.append(dict(rationale="repair", steps=prefix + steps))
            if len(plans) == budget.max_candidates:
                break
        return plans
