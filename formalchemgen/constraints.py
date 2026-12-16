"""QF_LRA screening. SAT leaves all nonlinear obligations open."""
from dataclasses import dataclass

import z3

from .canonical import CanonicalMixin
from .model import exact_point


@dataclass(frozen=True)
class ConstraintCheckResult(CanonicalMixin):
    status: str
    unsat_core: tuple[str, ...]
    message: str


def _screen(model, box, point, extra):
    u = exact_point(point)
    if u.keys() != {v.name for v in model.operating_vars}:
        raise ValueError("incomplete or unknown operating coordinates")
    solver = z3.SolverFor("QF_LRA")
    solver.set(unsat_core=True)
    labels = {}
    values = {k: z3.RealVal(str(v)) for k, v in u.items()}

    def track(name, expression):
        if name in labels:
            raise ValueError(f"duplicate constraint {name}")
        label = z3.FreshBool()
        labels[name] = label
        solver.add(z3.Implies(label, expression))

    bounds = {v.name: v.bounds for v in model.operating_vars}
    if box is not None:
        priors = {p.name: p.prior for p in model.parameters}
        if box.keys() != priors.keys() or any(not priors[k].contains(v) for k, v in box.items()):
            raise ValueError("parameter box outside prior")
        values.update({k: z3.FreshReal() for k in box})
        bounds.update(box)
    for k, iv in bounds.items():
        track(f"bounds.{k}", z3.And(values[k] >= str(iv.lower), values[k] <= str(iv.upper)))
    for c in (*model.linear_constraints, *extra):
        lhs = sum((values[k] * str(w) for k, w in c.terms), z3.RealVal(0))
        track(c.constraint_id, lhs <= str(c.rhs))
    status = solver.check(*labels.values())
    if status != z3.unsat:
        return ConstraintCheckResult(str(status), (), "linear relaxation only")
    # Deletion yields a subset-minimal core (there may be several).
    core = [k for k, v in labels.items() if v in solver.unsat_core()]
    for k in tuple(core):
        if solver.check(*(labels[j] for j in core if j != k)) == z3.unsat:
            core.remove(k)
    return ConstraintCheckResult("unsat", tuple(core), "inconsistent linear constraints")


def screen_operating_point(model, operating_point, *, extra_linear_constraints=()):
    return _screen(model, None, operating_point, extra_linear_constraints)


def screen_box_linear_relaxation(model, box, operating_point, *, linear_relaxations=()):
    return _screen(model, box, operating_point, linear_relaxations)
