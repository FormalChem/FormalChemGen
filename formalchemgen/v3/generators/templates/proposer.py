"""Seeded, incremental enumeration of elementary reaction networks."""

from collections import Counter
from collections.abc import Iterable, Mapping
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from random import Random
import signal
from subprocess import check_output
from threading import current_thread, main_thread
from time import process_time_ns

from ....units import DIM_ONE, DIM_RATE_FIRST_ORDER
from ...contracts import MechanismCandidate, encode_rat
from .. import FeedbackReason as Reason, OracleFixture, ProposerBudget, ValidationFeedback
from .library import (CO2RR, FAMILIES, SPECIES, Family, Step, binding, interval,
                      obligations, operating_vars, rate_parameter)


class _CpuLimit(TimeoutError):
    pass


@contextmanager
def _cpu_limit(deadline):
    """Interrupt expensive builds when the process profiling timer is available."""
    # The benchmark driver may already own SIGPROF. Never replace its timer.
    if (not hasattr(signal, "ITIMER_PROF") or current_thread() is not main_thread()
            or signal.getsignal(signal.SIGPROF) != signal.SIG_DFL
            or any(signal.getitimer(signal.ITIMER_PROF))):
        yield
        return

    def arm(signum=None, frame=None):
        # Profiling ticks can lag the process clock. Recheck halfway to the
        # deadline, leaving two 10 ms ticks for signal delivery and cleanup.
        remaining = deadline - process_time_ns()
        if remaining <= 20_000_000:
            raise _CpuLimit
        signal.setitimer(signal.ITIMER_PROF, remaining / (2 * 10**9))

    previous = signal.signal(signal.SIGPROF, arm)
    try:
        arm()
        yield
    finally:
        signal.setitimer(signal.ITIMER_PROF, 0)
        signal.signal(signal.SIGPROF, previous)


def imbalances(step: Step) -> set[Reason]:
    """Products minus reactants for one new column. Never cancel across steps."""
    atoms = Counter()
    charge = sites = 0
    for sign, side in ((-1, step.left), (1, step.right)):
        for name in side.split():
            species = SPECIES[name]
            for element, count in species.composition.items():
                atoms[element] += sign * count
            charge += sign * species.charge
            sites += sign * species.sites
    errors = set()
    if any(atoms.values()):
        errors.add(Reason.L1_ELEMENT_IMBALANCE)
    if charge:
        errors.add(Reason.L1_CHARGE_IMBALANCE)
    if sites:
        errors.add(Reason.L1_SITE_IMBALANCE)
    return errors


def networks(groups, prefix=()):
    """Reject a bad prefix before opening any of its descendant groups."""
    if not groups:
        yield prefix
        return
    for path in groups[0]:
        if not any(imbalances(step) for step in path):
            yield from networks(groups[1:], prefix + path)


def _producer_commit():
    root = Path(__file__).resolve().parents[4]
    if not (root / ".git").exists():
        raise ValueError("supply producer_commit_sha outside a source checkout")
    return check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()


def _rates(step, symmetric):
    forward = "kf_" + step.name
    reverse = forward if symmetric else "kr_" + step.name
    return (forward, reverse) if step.reversible else (forward,)


def _flux(step, rates, prefix=""):
    def term(k, side):
        return "*".join([k, *(prefix + name for name in side.split())])

    law = term(rates[0], step.left)
    if step.reversible:
        law += "-" + term(rates[1], step.right)
    return law


def _candidate(problem, family: Family, path, contractions, symmetric):
    species, parameters, activities = set(), set(), set()
    reactions, observables = [], []
    fluxes = {name: [] for name in family.outputs}
    for step in path:
        left, right = Counter(step.left.split()), Counter(step.right.split())
        species.update(left)
        species.update(right)
        rates = _rates(step, symmetric)
        parameters.update(rates)
        reactions.append(dict(name=step.name, reactants=dict(left), products=dict(right),
                              reversible=step.reversible, rate_law=_flux(step, rates)))
        # Observable formulas only allow parameters and operating variables.
        # Expose the instantaneous activities needed by product fluxes as inputs.
        for name in fluxes:
            net = right[name] - left[name]
            if net:
                activities.update(left)
                activities.update(right)
                fluxes[name].append(f"{net}*({_flux(step, rates, 'a_')})")

    for name, terms in fluxes.items():
        if not terms:
            continue
        law = "+".join(terms)
        if family is CO2RR:
            law = f"({law})*t_op/(t_op+t_regen)"
        observables.append(dict(name="net_" + name, equation=law, monotonic_signs=None,
                                unit_binding=binding("turnover_frequency", DIM_RATE_FIRST_ORDER),
                                discrepancy_delta=interval(0, 0)))

    surface = sorted(k for k in species if SPECIES[k].sites)
    activities.update(surface)
    constraints = []
    if surface:
        # The wire format expresses <= only. Include both sides of the site sum.
        for sign, label in ((1, "upper"), (-1, "lower")):
            terms = [["a_" + k, encode_rat(sign * SPECIES[k].sites)] for k in surface]
            constraints.append(dict(constraint_id="site_sum_" + label, terms=terms,
                                    rhs=encode_rat(sign), is_barrier=False,
                                    description="Occupied and vacant site fractions sum to one"))

    tag = problem["domain_tag"]
    names = [step.name for step in path]
    if set(names) == {"volmer", "heyrovsky"}:
        # At stationarity, filling * vacancy = depletion * coverage.
        rates = {step.name: _rates(step, symmetric) for step in path}
        vf, vr = rates["volmer"]
        hf, hr = rates["heyrovsky"]
        filling = f"{vf}*a_proton*a_electron+{hr}*a_H2"
        depletion = f"{vr}+{hf}*a_proton*a_electron"
        observables.append(dict(name="steady_H_coverage",
                                equation=f"({filling})/({filling}+{depletion})",
                                unit_binding=binding("coverage", DIM_ONE),
                                monotonic_signs=None, discrepancy_delta=interval(0, 0)))
    assumptions = ["Dimensionless activities and uncalibrated rates at fixed conditions",
                   "Zero discrepancy is a modeling assumption"]
    if symmetric:
        assumptions.append("Shared forward and reverse coefficients give unit equilibrium ratios")
    if contractions:
        assumptions.append("Restricted controls require a new model-card applicability check")
    return MechanismCandidate.build(
        producer_commit_sha=problem["producer_commit_sha"],
        hypothesis_id="template:" + tag + ":" + ".".join(names),
        parent_system_ref_id=problem.get("parent_system_ref_id"),
        target_model_cards=problem.get("target_model_cards", []),
        domain_tag=tag, proposer="template_enum",
        stoichiometry=dict(species=[dict(name=k, **asdict(SPECIES[k])) for k in sorted(species)],
                           reactions=reactions),
        parameters=[rate_parameter(k) for k in sorted(parameters)],
        operating_vars=operating_vars(family, activities, contractions),
        observables=observables, linear_constraints=constraints, safety_specs=[],
        proof_obligations=obligations(set(names), "vac" in species),
        unresolved_assumptions=dict(literature_conditions=[], unmodeled_gaps=[family.gap],
                                    default_fallbacks=assumptions, dropped_declarations=[]))


_IMBALANCE = {Reason.L1_ELEMENT_IMBALANCE, Reason.L1_CHARGE_IMBALANCE, Reason.L1_SITE_IMBALANCE}
_OOD = {Reason.L2_CARD_OOD_VIOLATION, Reason.L2_CARD_EXCLUSION_TRIGGERED}
_CONFLICT = {Reason.L3_ORACLE_ENVELOPE_CONFLICT, Reason.L3_HOLDOUT_MISMATCH,
             Reason.L3_SIVIA_FALSIFIED_HARD_BOUND}


class TemplateNetworkProposer:
    """One instance per task. Each call spends one round, even without feedback.

    Supply domain_tag (a FAMILIES key), optional target_model_cards and
    parent_system_ref_id, and producer_commit_sha (defaults to checkout HEAD).
    Use max_rounds=1 for a single exhaustive batch within the candidate limit.
    Start a fresh instance to replay. Oracle fixtures are opaque to this route.
    """

    def __init__(self):
        self._problem = None
        self._rounds = self._elapsed = self._contractions = 0
        self._symmetric = False
        self._seen = set()
        self._issued = {}
        self._pending = []

    def _adapt(self, feedback, deadline):
        restrict = False
        conflicts = []
        for item in feedback:
            if process_time_ns() >= deadline:
                raise _CpuLimit
            failed = self._issued.get(item.candidate_sha256)
            if failed is None:
                continue
            reasons = set(item.reasons)
            if reasons & _IMBALANCE:
                # A larger network cannot repair an unbalanced column.
                self._pending = [p for p in self._pending if not failed.issubset(p)]
            if Reason.L1_DETAILED_BALANCE_CONFLICT in reasons:
                self._symmetric = True
            if reasons & _OOD:
                restrict = True
            if reasons & _CONFLICT:
                conflicts.append(failed)
        if restrict:
            self._contractions += 1
        if conflicts:
            # Prefer the branch furthest from its closest conflicting network.
            self._pending.sort(key=lambda p: min(len(c.symmetric_difference(p)) for c in conflicts),
                               reverse=True)

    def propose(self, problem: Mapping[str, object], *, budget: ProposerBudget,
                feedback: tuple[ValidationFeedback, ...] = (),
                fixtures: tuple[OracleFixture, ...] = ()) -> Iterable[MechanismCandidate]:
        start = process_time_ns()
        deadline = start + budget.cpu_seconds * 10**9 - self._elapsed
        if self._problem is not None and (problem != self._problem or budget != self._budget):
            raise ValueError("use a new proposer for a different task or budget")
        if self._rounds >= budget.max_rounds or start >= deadline:
            return ()
        tag = problem.get("domain_tag")
        if tag not in FAMILIES:
            raise ValueError(f"expected domain_tag in {tuple(FAMILIES)}")
        try:
            with _cpu_limit(deadline):
                return self._batch(problem, FAMILIES[tag], budget, feedback, deadline)
        except _CpuLimit:
            self._rounds = budget.max_rounds
            return ()
        finally:
            self._elapsed += process_time_ns() - start

    def _batch(self, problem, family, budget, feedback, deadline):
        if self._problem is None:
            self._commit = (problem["producer_commit_sha"] if "producer_commit_sha" in problem
                            else _producer_commit())
            self._problem = deepcopy(dict(problem))
            self._budget = budget
            self._pending = list(networks(family.groups))
            Random(budget.random_seed).shuffle(self._pending)

        self._adapt(feedback, deadline)
        remaining = min(len(self._pending), budget.max_candidates - len(self._seen))
        rounds = budget.max_rounds - self._rounds
        limit = (remaining + rounds - 1) // rounds
        self._rounds += 1
        batch = []
        while self._pending and len(batch) < limit:
            if process_time_ns() >= deadline:
                raise _CpuLimit
            path = self._pending.pop(0)
            candidate = _candidate(dict(problem, producer_commit_sha=self._commit),
                                   family, path, self._contractions, self._symmetric)
            if process_time_ns() >= deadline:
                raise _CpuLimit
            if candidate.structural_sha256 in self._seen:
                continue
            self._seen.add(candidate.structural_sha256)
            self._issued[candidate.candidate_sha256] = frozenset(path)
            batch.append(candidate)
        return tuple(batch)
