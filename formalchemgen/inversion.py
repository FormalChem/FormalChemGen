"""Set inversion by interval analysis, with optional inclusion-preserving contractors."""
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from math import prod
from time import monotonic

from .canonical import CanonicalMixin, items_view, to_fraction
from .intervals import Budget, BudgetExceeded, RatInterval, bounded


@dataclass(frozen=True)
class InversionBudget(CanonicalMixin):
    max_leaves: int = 4096
    max_depth: int = 20
    min_width_ratio: Fraction = Fraction(1, 64)
    max_sec: Fraction = Fraction(60)
    max_bits: int = 4096

    def __post_init__(self):
        object.__setattr__(self, "min_width_ratio", to_fraction(self.min_width_ratio))
        if self.min_width_ratio < 0:
            raise ValueError("negative resolution")
        Budget(self.max_bits, self.max_leaves, self.max_depth, self.max_sec)


@dataclass(frozen=True)
class FeasibleParameterSet(CanonicalMixin):
    inner: tuple
    boundary: tuple
    pruned_count: int
    max_depth_reached: int
    stop_reason: str
    inner_volume_ratio: Fraction
    outer_volume_ratio: Fraction
    discrepancy_delta: Mapping[str, RatInterval]

    @property
    def status(self):
        if self.inner:
            return "feasible"
        return "indeterminate" if self.boundary else "falsified"

    @property
    def falsified_object(self):
        return ("model_structure", "discrepancy_delta", "prior_box") if not self.outer else None

    @property
    def outer(self):
        return self.inner + self.boundary

    @property
    def outer_hull(self):
        return hull(self.outer)

    @property
    def pruned_volume_ratio(self):
        return 1 - self.outer_volume_ratio

    def to_canonical_dict(self):
        return dict(super().to_canonical_dict(), status=self.status, falsified_object=self.falsified_object,
                    outer_hull={k: v.to_canonical_dict() for k, v in self.outer_hull.items()},
                    pruned_volume_ratio=str(self.pruned_volume_ratio))


def hull(boxes):
    result = {}
    for box in boxes:
        for k, iv in box.items():
            result[k] = result[k].hull(iv) if k in result else iv
    return result


def _observations(model, observations, delta):
    for obs in observations:
        spec = model.observable(obs.observable_name)
        if spec.unit != obs.unit or obs.operating_point.keys() != {v.name for v in model.operating_vars}:
            raise ValueError(f"invalid observation {obs.observation_id}")
        yield obs, spec, obs.measured_interval - delta[spec.name]


def _classify(box, rows, prior):
    while True:
        before = box
        for obs, spec, admissible in rows:
            if spec.contract_box is None:
                continue
            updated = spec.contract_box(dict(box), obs.operating_point, admissible)
            if updated is None:
                return None, False
            if updated.keys() != box.keys() or any(not box[k].contains(v) for k, v in updated.items()):
                raise ValueError("contractor expanded or changed parameter domain")
            box = updated
        if all(before[k].width - iv.width <= prior[k].width / 10**8 for k, iv in box.items()):
            break
    inside = True
    for obs, spec, admissible in rows:
        prediction = spec.enclose(box, obs.operating_point)
        if prediction.disjoint(admissible):
            return None, False
        inside &= admissible.contains(prediction)
    return box, inside


def invert_parameters(model, observations, *, discrepancy_delta, budget=InversionBudget()):
    prior = {v.name: v.prior for v in model.parameters}
    delta = items_view(discrepancy_delta)
    rows = tuple(_observations(model, observations, delta))
    inner, boundary = [], []
    queue = deque([(prior, 0)])
    exhausted = False
    pruned = depth_max = 0
    leaves = 1
    deadline = monotonic() + float(budget.max_sec)

    def process():
        nonlocal exhausted, pruned, depth_max, leaves
        while queue:
            original, depth = queue[0]
            depth_max = max(depth_max, depth)
            if monotonic() >= deadline:
                raise BudgetExceeded("time")
            for v in original.values():
                RatInterval(v.lower, v.upper)
            box, inside = _classify(original, rows, prior)
            if box is None:
                pruned += 1
            elif inside:
                inner.append(items_view(box))
            else:
                width, key = max(((v.width / prior[k].width, k) for k, v in box.items()
                                  if prior[k].width), default=(0, None))
                if width <= budget.min_width_ratio:
                    boundary.append(items_view(box))
                elif depth >= budget.max_depth or leaves >= budget.max_leaves:
                    boundary.append(items_view(box))
                    exhausted = True
                else:
                    iv = box[key]
                    halves = RatInterval(iv.lower, iv.mid), RatInterval(iv.mid, iv.upper)
                    queue.extend((dict(box, **{key: half}), depth + 1) for half in halves)
                    leaves += 1
            queue.popleft()

    try:
        bounded(process, Budget(budget.max_bits, budget.max_leaves, budget.max_depth, budget.max_sec))
    except BudgetExceeded:
        exhausted = True
        boundary.extend(items_view(box) for box, _ in queue)

    def volume(boxes):
        return sum((prod((box[k].width / v.width for k, v in prior.items() if v.width),
                         start=Fraction(1)) for box in boxes), Fraction())

    reason = "budget_exhausted" if exhausted else "converged"
    if not (inner or boundary):
        reason = "falsified"
    vi = volume(inner)
    return FeasibleParameterSet(tuple(inner), tuple(boundary), pruned, depth_max, reason,
                                vi, vi + volume(boundary), delta)


@dataclass(frozen=True)
class HoldoutValidationRow(CanonicalMixin):
    observation_id: str
    predicted_interval: RatInterval
    measured_interval: RatInterval
    consistent: bool
    outer_envelope: RatInterval


def validate_out_of_sample(model, feasible_set, holdout_observations, *, discrepancy_delta, prediction_bounds=None):
    if not feasible_set.outer or discrepancy_delta != feasible_set.discrepancy_delta:
        raise ValueError("need nonempty outer set and unchanged discrepancy")
    results = []
    for obs, spec, adm in _observations(model, holdout_observations, discrepancy_delta):
        predictions = [spec.enclose(b, obs.operating_point) for b in feasible_set.outer]
        interval = RatInterval(min(v.lower for v in predictions), max(v.upper for v in predictions))
        outer = interval + discrepancy_delta[spec.name]
        bound = (prediction_bounds or {}).get(obs.observation_id, interval)
        # Model-specific necessary inequalities may eliminate spurious outer overlap.
        narrowed = interval.intersect(bound)
        if narrowed is None:
            raise ValueError("additional prediction bound contradicts the entire cover")
        overlap = any(not v.disjoint(adm) and not v.disjoint(bound) for v in predictions)
        results.append(HoldoutValidationRow(obs.observation_id, narrowed + discrepancy_delta[spec.name],
                                            obs.measured_interval, overlap and not narrowed.disjoint(adm), outer))
    return results
