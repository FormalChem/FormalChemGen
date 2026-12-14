"""Krawczyk inclusion and implicit sensitivities over closed rational boxes.

Callbacks must enclose the residual and its continuous Jacobian everywhere on
the supplied box. A parameter Jacobian has one row per equation and one column
per parameter. Sensitivity matrices use state rows and parameter columns.
"""
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from .intervals import Budget, BudgetExceeded, RatInterval, _checked, _interval, _work, bounded

Box = tuple[RatInterval, ...]
Matrix = tuple[Box, ...]
Status = Literal["certified_unique", "excluded", "inconclusive", "budget_exhausted"]


@dataclass(frozen=True, slots=True)
class KrawczykBoxLeaf:
    box: Box
    enclosure: Box
    rho: Fraction | None
    status: Status
    sensitivities: Matrix | None = None


@dataclass(frozen=True, slots=True)
class KrawczykResult:
    status: Status
    leaves: tuple[KrawczykBoxLeaf, ...]
    excluded_count: int
    sensitivities: Matrix | None = None


def _inverse(matrix):
    """Gauss-Jordan elimination with exact pivots. A singular center is ordinary."""
    n = len(matrix)
    rows = [list(row) + [Fraction(i == j) for j in range(n)] for i, row in enumerate(matrix)]
    for j in range(n):
        pivot = next((i for i in range(j, n) if rows[i][j]), None)
        if pivot is None:
            return None
        rows[j], rows[pivot] = rows[pivot], rows[j]
        scale = rows[j][j]
        rows[j] = [_checked(x / scale) for x in rows[j]]
        for i, row in enumerate(rows):
            if i != j and row[j]:
                rows[i] = [_checked(a - _checked(row[j] * b)) for a, b in zip(row, rows[j])]
    return tuple(tuple(row[n:]) for row in rows)


def _matvec(matrix, vector):
    return tuple(sum((a * b for a, b in zip(row, vector, strict=True)), RatInterval.from_point(0))
                 for row in matrix)


def _matmul(left, right):
    cols = tuple(_matvec(left, col) for col in zip(*right, strict=True))
    return tuple(zip(*cols, strict=True))


def _magnitude(iv):
    return max(abs(iv.lower), abs(iv.upper))


def _matrix(data, n, columns=None):
    rows = tuple(tuple(_interval(x) for x in row) for row in data)
    if len(rows) != n or not rows[0]:
        raise ValueError("Jacobian must have one nonempty row per state")
    width = columns if columns is not None else len(rows[0])
    if any(len(row) != width for row in rows):
        raise ValueError("unexpected Jacobian column count")
    return rows


def _sensitivity(inverse, defect, rho, parameter_jacobian):
    # dx/dp = sum_{k>=0} R^k b, with R = I - YJ and b = -Y F_p.
    # Retain the first two terms and bound the tail separately for each column.
    product = _matmul(inverse, parameter_jacobian)
    columns = []
    for col in zip(*product):
        first = tuple(-x for x in col)
        second = _matvec(defect, first)
        radius = _checked(rho / (1 - rho) * max(map(_magnitude, second)))
        tail = RatInterval(-radius, radius)
        columns.append(tuple(a + b + tail for a, b in zip(first, second)))
    return tuple(zip(*columns))


def _evaluate(callback, box):
    residual, jacobian = callback(box)
    residual = tuple(_interval(x) for x in residual)
    if len(residual) != len(box):
        raise ValueError("residual dimension must match the state dimension")
    return residual, _matrix(jacobian, len(box), len(box))


def _inspect(callback, box, param_jacobian):
    residual, jacobian = _evaluate(callback, box)
    if any(not value.contains(0) for value in residual):
        return KrawczykBoxLeaf(box, (), None, "excluded")
    midpoint = tuple(RatInterval.from_point(x.mid) for x in box)
    point_values, point_jacobian = _evaluate(callback, midpoint)
    inverse = _inverse(tuple(tuple(x.mid for x in row) for row in point_jacobian))
    if inverse is None:
        return KrawczykBoxLeaf(box, box, None, "inconclusive")
    product = _matmul(inverse, jacobian)
    defect = tuple(tuple(int(i == j) - x for j, x in enumerate(row))
                   for i, row in enumerate(product))
    rho = _checked(max(sum(map(_magnitude, row)) for row in defect))
    offset = tuple(x - m for x, m in zip(box, midpoint))
    correction = _matvec(inverse, point_values)
    image = tuple(m - c + r for m, c, r in zip(midpoint, correction, _matvec(defect, offset)))
    if any(x.disjoint(k) for x, k in zip(box, image)):
        return KrawczykBoxLeaf(box, (), rho, "excluded")
    if rho < 1 and all(x.lower < k.lower and k.upper < x.upper for x, k in zip(box, image)):
        sensitivity = None
        if param_jacobian is not None:
            sensitivity = _sensitivity(inverse, defect, rho, _matrix(param_jacobian(box), len(box)))
        return KrawczykBoxLeaf(box, image, rho, "certified_unique", sensitivity)
    enclosure = tuple(x.intersect(k) for x, k in zip(box, image))
    return KrawczykBoxLeaf(box, enclosure, rho, "inconclusive")


def solve_krawczyk(residual_and_jacobian, initial_box, *, param_jacobian=None, budget=Budget()):
    """Certify a unique root only after accounting for the entire initial box.

    Leaves describe completed cells. On exhaustion they may be a partial cover.
    A strict inclusion certificate puts the root in the interior, so certified
    roots in different bisection cells are distinct.
    """
    leaves = []
    excluded = 0

    def cover():
        nonlocal excluded
        _work.get().reserve()
        box = tuple(_interval(x) for x in initial_box)
        if not box:
            raise ValueError("expected a nonempty state box")
        pending = [(box, 0)]
        while pending:
            cell, depth = pending.pop()
            leaf = _inspect(residual_and_jacobian, cell, param_jacobian)
            if leaf.status == "inconclusive":
                axis = max(range(len(cell)), key=lambda i: cell[i].width)
                if cell[axis].width:
                    _work.get().reserve(1, depth + 1)
                    x = cell[axis]
                    for half in (RatInterval(x.mid, x.upper), RatInterval(x.lower, x.mid)):
                        pending.append((cell[:axis] + (half,) + cell[axis + 1:], depth + 1))
                    continue
            leaves.append(leaf)
            excluded += leaf.status == "excluded"
        remaining = [leaf for leaf in leaves if leaf.status != "excluded"]
        if not remaining:
            return KrawczykResult("excluded", tuple(leaves), excluded)
        if len(remaining) == 1 and remaining[0].status == "certified_unique":
            return KrawczykResult("certified_unique", tuple(leaves), excluded, remaining[0].sensitivities)
        return KrawczykResult("inconclusive", tuple(leaves), excluded)

    try:
        return bounded(cover, budget)
    except BudgetExceeded:
        return KrawczykResult("budget_exhausted", tuple(leaves), excluded)
