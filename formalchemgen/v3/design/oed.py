"""Finite, pre-screened designs. All intervals must already include model discrepancy."""

from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations

from ...canonical import to_fraction
from ...intervals import RatInterval
from ..contracts import decode_rat


def _number(value):
    return decode_rat(value) if isinstance(value, dict) else to_fraction(value)


def _interval(value):
    if isinstance(value, RatInterval):
        return value
    if isinstance(value, dict):
        value = value["lower"], value["upper"]
    lo, hi = value
    return RatInterval(_number(lo), _number(hi))


def pair_scores(point, channels=None):
    """Return max over measured channels for each unordered mechanism pair."""
    models = point["predictions"]
    channels = point["channels"] if channels is None else channels
    if len(models) < 2 or not channels:
        raise ValueError("need at least two mechanisms and one measured channel")
    pairs = dict.fromkeys(combinations(sorted(models), 2), Fraction(0))
    for q, spec in channels.items():
        scale, error = _number(spec["scale"]), _number(spec["epsilon"])
        if scale <= 0 or error < 0:
            raise ValueError("expected positive scale and nonnegative error")
        if any(q not in values for values in models.values()):
            raise ValueError("missing prediction for measured channel")
        intervals = {key: _interval(values[q]) for key, values in models.items()}
        for i, j in pairs:
            gap = intervals[i].gap(intervals[j])
            pairs[i, j] = max(pairs[i, j], (gap - 2 * error) / scale)
    return pairs


def _components(edges):
    neighbors = {}
    for a, b in edges:
        neighbors.setdefault(a, set()).add(b)
        neighbors.setdefault(b, set()).add(a)
    groups = []
    while neighbors:
        stack = [next(iter(neighbors))]
        group = set()
        while stack:
            node = stack.pop()
            group.add(node)
            stack.extend(neighbors.pop(node, set()) - group)
        groups.append(tuple(sorted(group)))
    return tuple(sorted(groups))


def oed_reference(trigger_reason="none", *, task_schema=None, task_ref_id=None, task_sha256=None):
    """A task link is optional and must identify a separately issued task."""
    linked = (task_schema, task_ref_id, task_sha256)
    if any(v is not None for v in linked) and (not all(linked) or trigger_reason == "none"):
        raise ValueError("incomplete or unsolicited OED task")
    return dict(recommended=trigger_reason != "none", trigger_reason=trigger_reason,
                task_schema=task_schema, task_ref_id=task_ref_id, task_sha256=task_sha256,
                advisory_only=True, can_auto_dispatch=False, requires_human_approval=True)


@dataclass(frozen=True)
class OEDRecommendation:
    point_id: str
    D: Fraction
    indistinguishable_groups: tuple[tuple[str, ...], ...]
    separable_pairs: tuple[tuple[str, str], ...]
    suggestions: tuple[str, ...]

    @property
    def status(self):
        return "separated" if self.D else "unresolved"

    @property
    def oed_ref(self):
        return oed_reference("competing_hypotheses_unresolved")


def recommend_oed(points, channels=None, *, greedy=False):
    """Maximize the worst pair. Greedy selects by the easiest pair for comparison.

    Supply channels globally or on each point. Ties use the lowest point ID.
    A zero score never certifies separation, even when some pairs are separable.
    """
    scores, unmeasured = {}, set()
    for point in points:
        key = point["point_id"]
        if not key or key in scores:
            raise ValueError("empty or duplicate point ID")
        active = point["channels"] if channels is None else channels
        scores[key] = pair_scores(point, active)
        for predictions in point["predictions"].values():
            unmeasured.update(predictions.keys() - active.keys())
    if not scores:
        raise ValueError("no admissible design points")
    pairs = next(iter(scores.values())).keys()
    if any(row.keys() != pairs for row in scores.values()):
        raise ValueError("mechanisms changed between designs")
    objective = max if greedy else min
    winner = min(scores, key=lambda k: (-objective(scores[k].values()), k))
    separated = tuple(pair for pair in pairs if any(row[pair] for row in scores.values()))
    groups = _components(pairs - set(separated))
    suggestions = tuple(f"Consider measuring {name} with a calibrated error bound."
                        for name in sorted(unmeasured))
    return OEDRecommendation(winner, min(scores[winner].values()), groups, separated, suggestions)
