# SPDX-License-Identifier: Apache-2.0
"""Frozen CPU-only trial protocol. Route callbacks receive no labels or split IDs."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from fractions import Fraction as F
from itertools import combinations
from random import Random
import signal
from threading import current_thread, main_thread
from time import process_time_ns

if __package__:
    from .independent_ref_checker import rational
else:
    from independent_ref_checker import rational


@dataclass(frozen=True)
class Budget:
    max_candidates: int = 64
    max_rounds: int = 3
    max_cpu_s_per_task: int = 120
    seed: int = 20261222
    reason_feedback: bool = True


BUDGET = Budget()
TIE = F(1, 20)


@contextmanager
def _cpu_timer():
    """Interrupt Python work on POSIX. Accounting at callback boundaries always applies."""
    if not hasattr(signal, "ITIMER_PROF") or current_thread() is not main_thread():
        yield
        return
    if any(signal.getitimer(signal.ITIMER_PROF)):
        raise RuntimeError("run trials in a process without another CPU timer")

    def expired(signum, frame):
        raise TimeoutError("CPU budget exceeded")

    previous = signal.signal(signal.SIGPROF, expired)
    try:
        signal.setitimer(signal.ITIMER_PROF, BUDGET.max_cpu_s_per_task)
        yield
    finally:
        signal.setitimer(signal.ITIMER_PROF, 0)
        signal.signal(signal.SIGPROF, previous)


@_cpu_timer()
def run_task(propose, validate, *, reason_feedback=BUDGET.reason_feedback):
    """Meter one in-process task. Reject excess work, including late callback results.

    propose(rng, remaining, previous_reasons) yields a batch. validate(batch)
    returns one tuple of reason codes per candidate. Empty proposal ends the run.
    """
    start = process_time_ns()
    rng = Random(BUDGET.seed)
    history, feedback = [], ()
    used = 0

    def elapsed():
        ns = process_time_ns() - start
        if ns > BUDGET.max_cpu_s_per_task * 10**9:
            raise TimeoutError("CPU budget exceeded")
        return ns

    for _ in range(BUDGET.max_rounds):
        if used == BUDGET.max_candidates:
            break
        batch = []
        for proposal in propose(rng, BUDGET.max_candidates - used, feedback):
            elapsed()
            if used == BUDGET.max_candidates:
                raise ValueError("candidate budget exceeded")
            batch.append(proposal)
            used += 1
        elapsed()
        if not batch:
            break
        output = validate(deepcopy(batch))
        reasons = []
        for row in output:
            if isinstance(row, str) or len(reasons) >= len(batch):
                raise ValueError("invalid validator feedback")
            reasons.append(tuple(row))
        reasons = tuple(reasons)
        elapsed()
        if len(reasons) != len(batch) or any(not isinstance(c, str) or not c
                                             for row in reasons for c in row):
            raise ValueError("invalid validator feedback")
        history.append((batch, reasons))
        feedback = reasons if reason_feedback else ()
    if not used:
        raise ValueError("empty task")
    return dict(history=history, rounds=len(history), candidates=used,
                cpu_ms=F(elapsed(), 10**6 * used))


def run_abc(routes, validate, *, reason_feedback=BUDGET.reason_feedback):
    if set(routes) != set("ABC") or type(reason_feedback) is not bool:
        raise ValueError("expected three routes with one feedback policy")
    return {k: run_task(routes[k], validate, reason_feedback=reason_feedback) for k in "ABC"}


def unfiltered(cases):
    """Admit the seeded sample without filtering. Unsampled cases count as unrecovered."""
    templates = [(c["id"], c["candidate"]) for c in cases]

    def propose(rng, remaining, previous):
        if remaining != BUDGET.max_candidates:
            return []
        return rng.sample(templates, min(remaining, len(templates)))

    trial = run_task(propose, lambda batch: [()] * len(batch), reason_feedback=False)
    selected = {key for key, _ in trial["history"][0][0]}
    return {key: key in selected for key, _ in templates}, trial["cpu_ms"]


def classification(cases, admitted):
    truth = {c["id"]: c["expected"]["accepted"] for c in cases}
    if len(truth) != len(cases) or admitted.keys() != truth.keys() or any(
            type(v) is not bool for v in (*truth.values(), *admitted.values())):
        raise ValueError("expected one boolean per unique case")
    legal = sum(truth.values())
    if not 0 < legal < len(cases):
        raise ValueError("both classes required")
    fa = sum(admitted[k] and not ok for k, ok in truth.items())
    fr = sum(not admitted[k] and ok for k, ok in truth.items())
    return dict(FAR=F(fa, len(cases)-legal), FRR=F(fr, legal), recall=F(legal-fr, legal))


def pair_scores(point):
    """Observed channels only. Intervals already include model discrepancy."""
    models, channels = point["predictions"], point["channels"]
    if len(models) < 2 or not channels:
        raise ValueError("need two mechanisms and a measured channel")
    scores = {}
    for i, j in combinations(sorted(models), 2):
        best = F(0)
        for q, channel in channels.items():
            scale, eps = rational(channel["scale"]), rational(channel["epsilon"])
            a, b = map(rational, models[i][q])
            c, d = map(rational, models[j][q])
            if scale <= 0 or eps < 0 or a > b or c > d:
                raise ValueError("invalid scale, error or envelope")
            best = max(best, (max(a-d, c-b) - 2*eps) / scale)
        scores[i, j] = best
    return scores


def oed(points, *, greedy=False):
    """Greedy targets the easiest pair. Both designs report the worst pair."""
    scores = {p["point_id"]: pair_scores(p) for p in points}
    if not scores or len(scores) != len(points):
        raise ValueError("empty or duplicate design points")
    pairs = next(iter(scores.values())).keys()
    if any(row.keys() != pairs for row in scores.values()):
        raise ValueError("candidate set changed across designs")
    objective = max if greedy else min
    winner = min(scores, key=lambda k: (-objective(scores[k].values()), k))
    gap = min(scores[winner].values())
    unresolved = [pair for pair in pairs if not any(s[pair] for s in scores.values())]
    groups = [{i} for i in sorted({m for pair in pairs for m in pair})]
    for a, b in unresolved:
        left = next(g for g in groups if a in g)
        right = next(g for g in groups if b in g)
        if left is not right:
            left.update(right)
            groups.remove(right)
    return dict(point_id=winner, D=gap, status="separated" if gap else "unresolved",
                indistinguishable_groups=sorted(sorted(g) for g in groups if len(g) > 1),
                separable_pairs=[pair for pair in pairs if pair not in unresolved])


@dataclass(frozen=True)
class Metrics:
    FAR: F
    FRR: F
    recall: F
    proof_coverage: F
    D: F
    steps: int
    cpu_ms: F

    def __post_init__(self):
        for key in ("FAR", "FRR", "recall", "proof_coverage", "D", "cpu_ms"):
            object.__setattr__(self, key, rational(getattr(self, key)))
        if any(not 0 <= v <= 1 for v in (self.FAR, self.FRR, self.recall, self.proof_coverage)):
            raise ValueError("rate outside [0,1]")
        if type(self.steps) is not int or self.steps < 0 or min(self.D, self.cpu_ms) < 0:
            raise ValueError("negative separation, steps or CPU time")

    def rank(self):
        return (-self.FAR, self.recall, -self.FRR, self.proof_coverage,
                self.D, -self.steps, -self.cpu_ms)


def metrics(cases, admitted, *, required, proved, D, steps, cpu_ms, recovered=None, targets=None):
    """Only predeclared nontrivial obligation IDs count. Empty proofs earn zero."""
    rates = classification(cases, admitted)
    if targets is not None or recovered is not None:
        targets = set(targets or ())
        if not targets or recovered is None:
            raise ValueError("mechanism recall needs a nonempty reference set and recovered IDs")
        rates["recall"] = F(len(targets & set(recovered)), len(targets))
    required = set(required)
    coverage = F(len(set(proved) & required), len(required)) if required else F(0)
    return Metrics(**rates, proof_coverage=coverage, D=D, steps=steps, cpu_ms=cpu_ms)


def decide(baselines, routes):
    """Compare heldout results by problem type. Keep ties, never break them by name."""
    if (not baselines or set(routes) != set("ABC") or
            any(r.keys() != baselines.keys() for r in routes.values())):
        raise ValueError("incomplete comparison")
    eligible = [r for r in "ABC" if all(m.FAR == 0 and m.recall > 0 and m.FRR < 1
                                       for m in routes[r].values())]
    winners = {}
    for task, base in sorted(baselines.items()):
        better = {r: routes[r][task].rank() for r in eligible
                  if routes[r][task].rank() > base.rank()}
        if not better:
            return dict(action="stop", task=task, reason="no_eligible_improvement")
        best = max(better.values())

        def tied(rank):
            for x, y in zip(rank, best, strict=True):
                if x != y:
                    return abs(x-y) < TIE * max(abs(x), abs(y))
            return True

        winners[task] = sorted(r for r, rank in better.items() if tied(rank))
    if all(len(w) == 1 for w in winners.values()) and len({w[0] for w in winners.values()}) == 1:
        return dict(action="select", route=next(iter(winners.values()))[0])
    return dict(action="static_routing", by_task=winners)
