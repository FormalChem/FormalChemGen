"""Budgeted proposal over an immutable seed with per-call lineage and feedback."""

from collections.abc import Callable, Mapping
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
import signal
from threading import current_thread, main_thread
from time import process_time

from .. import FeedbackReason, OracleFixture, ProposerBudget, ValidationFeedback
from ...contracts import MechanismCandidate
from .clients import EditPlanClient
from .edit_plan import EditPlanError, apply_edit_plan


class _Expired(Exception):
    pass


@contextmanager
def _cpu_budget(seconds):
    """Also interrupt long Python callbacks when a free POSIX profiling timer exists."""
    deadline = process_time() + seconds

    def check():
        if process_time() >= deadline:
            raise _Expired

    def expire(signum, frame):
        raise _Expired

    timer = (current_thread() is main_thread() and hasattr(signal, "ITIMER_PROF")
             and signal.getsignal(signal.SIGPROF) == signal.SIG_DFL
             and not any(signal.getitimer(signal.ITIMER_PROF)))
    if timer:
        signal.signal(signal.SIGPROF, expire)
    try:
        if timer:
            signal.setitimer(signal.ITIMER_PROF, seconds)
        yield check
    finally:
        if timer:
            signal.setitimer(signal.ITIMER_PROF, 0)
            signal.signal(signal.SIGPROF, signal.SIG_DFL)


@dataclass(frozen=True, slots=True)
class EditLineage:
    seed_sha256: str
    round_index: int
    plan_index: int
    random_seed: int
    rationale: str
    operations: tuple[str, ...]


def _feedback(item):
    return ValidationFeedback(item.candidate_sha256, tuple(sorted(set(map(FeedbackReason, item.reasons)))))


class GuidedEditProposer:
    """Problem keys: seed_candidate (object or wire dict), allowed_species (by
    name), and model_cards (validated wire dicts). The latter two are optional.

    Each plan attempted consumes one slot, including invalid and duplicate plans.
    A validator may return candidate-bound scientific feedback after wire checks.
    Local errors refer to the original round and plan index, without echoing
    unsafe payloads. Only rejected, well-formed hypotheses can seed repairs.
    """

    kind = "guided_edit_plan"

    def __init__(self, client: EditPlanClient, *,
                 validator: Callable[[MechanismCandidate], ValidationFeedback] | None = None):
        self.client = client
        self.validator = validator
        self.lineage: dict[str, EditLineage] = {}
        self.rejections: list[dict] = []
        self.timed_out = False

    def propose(self, problem: Mapping[str, object], *, budget: ProposerBudget,
                feedback: tuple[ValidationFeedback, ...] = (),
                fixtures: tuple[OracleFixture, ...] = ()) -> list[MechanismCandidate]:
        self.lineage = {}
        self.rejections = []
        self.timed_out = False
        results = []
        try:
            with _cpu_budget(budget.cpu_seconds) as check:
                self._run(problem, budget, feedback, fixtures, results, check)
        except _Expired:
            self.timed_out = True
        return results

    def _run(self, problem, budget, feedback, fixtures, results, check):
        seed = problem["seed_candidate"]
        if not isinstance(seed, MechanismCandidate):
            seed = MechanismCandidate.from_dict(seed)
        allowed = deepcopy(dict(problem.get("allowed_species", {})))
        feedback = tuple(map(_feedback, feedback))
        remaining = budget.max_candidates
        seen = set()
        previous = []
        for index in range(budget.max_rounds):
            check()
            context = dict(problem, seed_candidate=seed, round_index=index,
                           allowed_species=deepcopy(allowed), fixtures=fixtures,
                           rejections=deepcopy(tuple(previous)))
            plans = self.client.propose_plans(context, feedback, replace(budget, max_candidates=remaining))
            check()
            previous, reports = [], []
            for position, plan in enumerate(plans):
                check()
                remaining -= 1
                rejected = dict(round_index=index, plan_index=position)
                try:
                    if type(plan) is not dict:
                        raise EditPlanError("invalid_plan_object")
                    candidate = apply_edit_plan(seed, plan, allowed_species=allowed)
                    check()
                    if candidate.structural_sha256 in seen:
                        raise EditPlanError("duplicate_structure")
                    if self.validator:
                        report = _feedback(self.validator(candidate))
                        check()
                        if report.candidate_sha256 != candidate.candidate_sha256:
                            raise ValueError("unbound_validation_feedback")
                        if report.reasons:
                            reports.append(report)
                            rejected.update(candidate=candidate, plan=deepcopy(plan),
                                            reason_codes=tuple(map(str, report.reasons)))
                except EditPlanError as exc:
                    rejected["reason_codes"] = (exc.code,)
                if "reason_codes" in rejected:
                    previous.append(rejected)
                    self.rejections.append(rejected)
                else:
                    trace = EditLineage(seed.candidate_sha256, index, position, budget.random_seed,
                                        plan.get("rationale", "explore"),
                                        tuple(step["op"] for step in plan["steps"]))
                    check()
                    self.lineage[candidate.candidate_sha256] = trace
                    results.append(candidate)
                    seen.add(candidate.structural_sha256)
                if not remaining:
                    return
            feedback = tuple(reports)
