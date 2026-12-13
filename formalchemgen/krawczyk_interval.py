"""Rational enclosures for NH3 adsorption, gas fugacity and surface kinetics.

Only a successful return from a solver carries a usable envelope. Floating
point is used solely for the emergency deadline. No global Fraction patches.
"""

from __future__ import annotations

from collections import Counter
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from fractions import Fraction as Q
from math import isqrt
from time import monotonic

from .intervals import RatInterval, _binary_exponent
from .schema import _fraction

GRID = 10**22
GASES = ("N2", "H2", "NH3")
AXES = range(3)
ZERO, UNIQUE = "zero_roots", "unique_root_certified"
MULTIPLE, UNKNOWN = "multiple_roots_possible", "inconclusive"


@dataclass(frozen=True)
class Budget:
    max_bits: int = 4096
    max_leaves: int = 512
    max_depth: int = 24
    grid: int = GRID
    max_wall_sec: float = 60

    def __post_init__(self):
        for name in ("max_bits", "max_leaves", "max_depth", "grid"):
            n = getattr(self, name)
            if type(n) is not int or n < int(name == "grid"):
                raise ValueError(f"invalid budget for {name}")
        if not 0 <= self.max_wall_sec < float("inf"):
            raise ValueError("invalid wall clock limit")


@dataclass(frozen=True)
class Enclosure:
    status: str
    reason: str = ""
    observables: dict[str, RatInterval] = field(default_factory=dict)
    checker_backend = "python_interval"
    proof_status = "not_run"


@dataclass
class _Work:
    budget: Budget
    deadline: float
    leaves: int = 0

    def reserve(self, count=1, depth=0):
        if self.leaves + count > self.budget.max_leaves:
            raise ArithmeticError("max_leaves")
        if depth > self.budget.max_depth:
            raise ArithmeticError("max_depth")
        self.leaves += count
        self.check_time()

    def check_time(self):
        if monotonic() >= self.deadline:
            raise ArithmeticError("wall_clock")


_work = ContextVar("nh3_interval_work", default=None)


def bounded(solve, budget=None, result_type=Enclosure):
    """Share one deadline and partition budget across nested computations."""
    if _work.get() is not None:
        return solve()
    budget = budget or Budget()
    work = _Work(budget, monotonic() + budget.max_wall_sec)
    token = _work.set(work)
    try:
        work.reserve(0)
        if not budget.max_leaves:
            raise ArithmeticError("max_leaves")
        _check(Q(budget.grid))
        result = solve()
        work.check_time()
        return result
    except ArithmeticError as exc:
        status = "inconclusive_wall_clock" if str(exc) == "wall_clock" else UNKNOWN
        return result_type(status=status, reason=str(exc))
    finally:
        _work.reset(token)


def _check(x):
    work = _work.get()
    limit = work.budget.max_bits if work else 4096
    if max(x.numerator.bit_length(), x.denominator.bit_length()) > limit:
        raise ArithmeticError("bit_budget")
    return x


def _grid():
    work = _work.get()
    return work.budget.grid if work else GRID


class I(RatInterval):
    """Local interval arithmetic with checked rational endpoints."""

    __slots__ = ()

    def __post_init__(self):
        super().__post_init__()
        _check(self.lower)
        _check(self.upper)

    def __eq__(self, other):
        if not isinstance(other, RatInterval):
            return NotImplemented
        return self.lower == other.lower and self.upper == other.upper

    __hash__ = RatInterval.__hash__

    @property
    def width(self):
        return _check(self.upper-self.lower)

    def __neg__(self):
        return I(-self.upper, -self.lower)

    def __add__(self, other):
        other = iv(other)
        return I(self.lower + other.lower, self.upper + other.upper)

    __radd__ = __add__

    def __sub__(self, other):
        return self + (-iv(other))

    def __rsub__(self, other):
        return -self + other

    def __mul__(self, other):
        other = iv(other)
        products = [_check(x*y) for x in (self.lower, self.upper)
                    for y in (other.lower, other.upper)]
        return I(min(products), max(products))

    __rmul__ = __mul__

    def __truediv__(self, other):
        other = iv(other)
        if other.lower <= 0 <= other.upper:
            raise ZeroDivisionError("divisor contains zero")
        return self * I(1/other.upper, 1/other.lower)

    def __rtruediv__(self, other):
        return iv(other) / self

    def __pow__(self, n):
        if type(n) is not int or n not in (0, 1, 2, 3):
            raise ValueError("expected an integer power from zero to three")
        a, b = _check(self.lower**n), _check(self.upper**n)
        return I(0 if n == 2 and self.lower <= 0 <= self.upper else min(a, b), max(a, b))

    def hull(self, other):
        return I(min(self.lower, other.lower), max(self.upper, other.upper))

    def intersect(self, other):
        lo, hi = max(self.lower, other.lower), min(self.upper, other.upper)
        return I(lo, hi) if lo <= hi else None


def iv(value):
    if isinstance(value, I):
        _check(value.lower)
        _check(value.upper)
        return value
    if isinstance(value, RatInterval):
        return I(value.lower, value.upper)
    return I.from_point(value)


O, U = iv(0), iv(1)


def mid(x):
    return _check(_check(x.lower + x.upper) / 2)


def hull(values):
    it = iter(values)
    result = next(it)
    for x in it:
        result = result.hull(x)
    return result


def rounded(x, grid=None):
    grid = _grid() if grid is None else grid
    if type(grid) is not int or grid < 1:
        raise ValueError("expected a positive integer grid")
    _check(Q(grid))
    return I(Q(_check(x.lower*grid)//1, grid), Q(-(_check(-x.upper*grid)//1), grid))


def sqrt_interval(x, grid=None):
    x = iv(x)
    grid = _grid() if grid is None else grid
    if type(grid) is not int or grid < 1 or x.lower < 0:
        raise ValueError("sqrt needs a nonnegative argument and positive integer grid")
    _check(Q(grid))

    def floor(v):
        return isqrt(v.numerator * grid**2 // v.denominator)

    hi = floor(x.upper)
    return I(Q(floor(x.lower), grid), Q(hi + (_check(Q(hi, grid)**2) < x.upper), grid))


def exp_rat_bounds(x, *, terms=18, max_den=GRID):
    """Taylor enclosure with a geometric tail and relative rounding below one."""
    x = _check(_fraction(x))
    if type(terms) is not int or terms < 0:
        raise ValueError("invalid Taylor order")
    if type(max_den) is not int or max_den < 1:
        raise ValueError("invalid denominator grid")
    _check(Q(max_den))
    if not x:
        return U
    k = max(0, _binary_exponent(abs(x)) + 2)
    r = _check(abs(x) / (1 << k))
    term = partial = Q(1)
    for j in range(1, terms+1):
        term = _check(term * _check(r/j))
        partial = _check(partial + term)
    first_omitted = _check(_check(term*r)/(terms+1))
    tail = _check(first_omitted / _check(1-_check(r/(terms+2))))
    result = rounded(I(partial, partial+tail), max_den)
    for _ in range(k):
        result = rounded(result**2, max_den)
    if x > 0:
        return result
    reciprocal = U/result
    scale = _check(Q(2) ** -_binary_exponent(reciprocal.lower))
    return rounded(reciprocal*scale, max_den)/scale


def exp_interval_pos(x, max_den=None):
    x = iv(x)
    grid = _grid() if max_den is None else max_den
    lo = exp_rat_bounds(x.lower, max_den=grid)
    if x.lower == x.upper:
        return lo
    return I(lo.lower, exp_rat_bounds(x.upper, max_den=grid).upper)


def log_positive(x):
    """Range reduction and the odd series for 2 atanh((x-1)/(x+1))."""
    def series(y):
        t = _check(_check(y-1)/_check(y+1))
        square = _check(t*t)
        power, partial = t, Q(0)
        for j in range(19):
            partial = _check(partial + _check(_check(2*power)/(2*j+1)))
            power = _check(power*square)
        tail = _check(_check(2*power)/_check(39*_check(1-square)))
        return I(min(partial, partial+tail), max(partial, partial+tail))

    def endpoint(v):
        m = _binary_exponent(v)
        y = _check(v / _check(Q(2)**m))
        if y > Q(3, 2):
            y, m = _check(y/2), m+1
        return rounded(series(y) + m*series(Q(2)))

    x = iv(x)
    if x.lower <= 0:
        raise ArithmeticError("log domain")
    return endpoint(x.lower).hull(endpoint(x.upper))


def _hydrogen(a, s, n=Q(0), steps=48):
    """Monotone log activity for a > -4, including exactly soluble endpoints."""
    if s == 0 or n == 1:
        return O
    if a == 0:
        return iv(_check(_check(s*(1-n))/_check(1+s)))
    lo, hi = Q(0), _check(1-n)
    for _ in range(steps):
        h = _check(_check(lo+hi)/2)
        e = exp_rat_bounds(_check(a*h), max_den=_grid())
        target = _check(s*_check(_check(1-h)-n))
        if _check(h*e.upper) < target:
            lo = h
        elif _check(h*e.lower) > target:
            hi = h
        else:
            # Retain the previous sign bracket, never choose a sign by midpoint.
            break
    return I(lo, hi)


def _partition(x, count):
    if type(count) is not int or count < 1:
        raise ValueError("invalid partition size")
    if not x.width or count == 1:
        return (x,)
    edges = [_check(x.lower + _check(_check(x.width*i)/count)) for i in range(count+1)]
    return tuple(I(l, r) for l, r in zip(edges, edges[1:]))


@dataclass(frozen=True)
class FrumkinEnclosure(Enclosure):
    theta: RatInterval | None = None
    image_width: RatInterval | None = None
    wrapping_width_upper: Q | None = None
    order_direct: RatInterval | None = None
    order_partition: RatInterval | None = None
    cells: tuple = ()


def solve_frumkin(s, a_HH, a_TS=I(0, 2), *, subdivisions=128, assisted=False, budget=None):
    def solve():
        a, scale, barrier = iv(a_HH), iv(s), iv(a_TS)
        if a.lower <= -4 or scale.lower < 0:
            raise ArithmeticError("nonmonotone_or_nonphysical")
        if a.lower < 0:
            # For x = a*h, (1+x)*exp(x) has its minimum at -2, or at
            # the left endpoint if the entire range lies to its right.
            x = max(Q(-2), a.lower)
            if (exp_interval_pos(x)*(1+x) + scale).lower <= 0:
                raise ArithmeticError("frumkin_derivative_not_positive")
        count = subdivisions if a.width else 1
        work = _work.get()
        work.reserve(count, int(count > 1))
        roots = {}

        def root(t, r):
            work.check_time()
            if (t, r) not in roots:
                roots[t, r] = _hydrogen(t, r)
            return roots[t, r]

        def order(h, p):
            hv = h*(1-h)
            # Intersect the natural extension with the sharp simplex maximum.
            hv = hv.intersect(I(0, Q(1, 4)))
            slope = 1 + p*hv
            return (int(assisted)-2*h-barrier*hv)/(2*slope)

        lo, hi = root(a.upper, scale.lower), root(a.lower, scale.upper)
        theta = lo.hull(hi)
        inner = max(Q(0), _check(hi.lower-lo.upper))
        width = I(inner, theta.width) if a.width or scale.width else O
        cells = tuple((p, root(p.upper, scale.lower).hull(root(p.lower, scale.upper)))
                      for p in _partition(a, count))
        beta = hull(order(h, p) for p, h in cells)
        return FrumkinEnclosure("certified", observables={"theta_H": theta, "beta_H2": beta},
                                theta=theta, image_width=width, wrapping_width_upper=_check(theta.width-inner),
                                order_direct=order(theta, a), order_partition=beta, cells=cells)

    return bounded(solve, budget, FrumkinEnclosure)


@dataclass(frozen=True)
class PREnclosure(Enclosure):
    z: RatInterval | None = None
    Z: RatInterval | None = None
    g_Z: RatInterval | None = None
    stationary: tuple = ()
    three_positive_roots_proved: bool = False
    possible_singular_root: bool = False
    phi: tuple = ()
    dlogphi_dlogP: tuple = ()


def solve_pr_cubic(A, B, *, budget=None):
    """Certify a simple root on the entire physical half-line z = Z-B > 0."""
    def solve():
        _work.get().reserve()
        a, b = iv(A), iv(B)
        c, d = 4*b-1, a+2*b**2-4*b
        disc = 4*c**2-12*d

        def g(z):
            return ((z+c)*z+d)*z-2*b**2

        def gp(z):
            return (3*z+2*c)*z+d

        def reject(reason, **data):
            return PREnclosure("inconclusive_multiphase", reason, **data)

        if b.lower <= 0:
            return reject("nonpositive_B")
        if not (d.upper < 0 or disc.upper < 0 or (c.lower >= 0 and d.lower >= 0)):
            if disc.lower < 0:
                return reject("unresolved_stationary_points", possible_singular_root=True)
            turning = tuple((-2*c+sign*sqrt_interval(disc))/6 for sign in (-1, 1))
            records = tuple((z, g(z), gp(z)) for z in turning)
            three = turning[0].lower > 0 and records[0][1].lower > 0 > records[1][1].upper
            singular = any(z.upper > 0 and f.contains(0) and df.contains(0) for z, f, df in records)
            return reject("stationary_points", stationary=records, three_positive_roots_proved=three,
                          possible_singular_root=singular)

        # Double until the entire parameter box has a strict upper sign.
        top = Q(2)
        while g(iv(top)).lower <= 0:
            top = _check(2*top)
            _work.get().check_time()

        def edge(upper):
            l, r = Q(0), top
            for _ in range(58):
                m = _check(_check(l+r)/2)
                val = g(iv(m))
                if (val.lower > 0 if upper else val.upper >= 0):
                    r = m
                else:
                    l = m
            return r if upper else l

        z = I(edge(False), edge(True))
        gz = gp(z)
        if not (z.lower > 0 and g(iv(z.lower)).upper < 0 < g(iv(z.upper)).lower and gz.lower > 0):
            return reject("unresolved_bracket_or_slope", possible_singular_root=gz.contains(0))
        return PREnclosure(UNIQUE, z=z, Z=z+b, g_Z=gz)

    return bounded(solve, budget, PREnclosure)


TC = tuple(map(Q, ("126.19", "33.145", "405.40")))
PC = tuple(map(Q, ("33.958", "12.964", "113.33")))
OMEGA = tuple(map(Q, ("0.0372", "-0.219", "0.25601")))


def peng_robinson(partial_bar, T=673, kij=0, *, budget=None):
    """N2/H2/NH3, bar and K. kij is common or (N2-H2, N2-NH3, H2-NH3).

    Row i, column q of dlogphi_dlogP holds the other two pressures fixed.
    """
    def solve():
        p = tuple(map(iv, partial_bar))
        temp = iv(T)
        if len(p) != 3 or min(x.lower for x in p) < 0 or temp.lower <= 0:
            raise ValueError("expected three nonnegative pressures and positive T")
        total = sum(p, O)
        if total.lower <= 0:
            return PREnclosure("inconclusive_multiphase", "zero_pressure")
        y = tuple(x/total for x in p)
        ab, ac, bc = map(iv, kij if isinstance(kij, (tuple, list)) else (kij,)*3)
        interaction = ((O, ab, ac), (ab, O, bc), (ac, bc, O))
        b, u = [], []
        for tc, pc, w in zip(TC, PC, OMEGA):
            kappa = Q(".37464")+Q("1.54226")*w-Q(".26992")*w*w
            alpha = (1+kappa*(1-sqrt_interval(temp/tc)))**2
            u.append(sqrt_interval(Q(".45724")*(tc/temp)**2/pc*alpha))
            b.append(Q(".07780")*tc/(temp*pc))
        C = [[u[i]*u[j]*(1-interaction[i][j]) for j in AXES] for i in AXES]
        M = [sum((p[j]*row[j] for j in AXES), O) for row in C]
        A, B = sum((y[i]*M[i] for i in AXES), O), sum((p[i]*b[i] for i in AXES), O)
        result = solve_pr_cubic(A, B)
        if result.status != UNIQUE:
            return result
        z, Z, gz = result.z, result.Z, result.g_Z
        t = sqrt_interval(2)
        plus, minus = Z+(1+t)*B, Z+(1-t)*B
        if minus.lower <= 0:
            return PREnclosure("inconclusive_multiphase", "singular_log")
        L, logz = log_positive(rounded(plus/minus)), log_positive(z)
        phi, cross = [], []
        for i in AXES:
            r = total*b[i]/B
            f = (2*M[i]-A*r)/(2*t*B)
            phi.append(exp_interval_pos(rounded(r*(Z-1)-logz-f*L)))
            row = []
            for q in AXES:
                dA, dB = y[q]*(2*M[q]-A), p[q]*b[q]
                dz = -(z*dA+(4*z**2+(4*B-4)*z-4*B)*dB)/gz
                dZ = dz+dB
                dr = r*(y[q]-dB/B)
                df = (2*p[q]*C[i][q]-dA*r-A*dr)/(2*t*B)-f*dB/B
                dL = (dZ+(1+t)*dB)/plus-(dZ+(1-t)*dB)/minus
                row.append(rounded(dr*(Z-1)+r*dZ-dz/z-df*L-f*dL))
            cross.append(tuple(row))
        return replace(result, phi=tuple(phi), dlogphi_dlogP=tuple(cross))

    return bounded(solve, budget, PREnclosure)


@dataclass(frozen=True)
class SurfaceSystem:
    """F1 = h exp(a h) - s v, F2 = n - rate v^l h^m exp(-b h)/(h+c_g s).

    v = (1-h-n)/partition. The rate includes the gas factors and 1/k_hyd.
    Elasticities below are partials with respect to log fugacities at fixed h,n.
    """
    s: RatInterval
    rate: RatInterval
    a_HH: RatInterval
    a_TS: RatInterval = iv(4)
    c_g: RatInterval = iv(Q(1, 8))
    partition: RatInterval = U
    h_power: int = 0
    v_power: int = 2
    dlog_rate: tuple = (U, O, O)
    dlog_partition: tuple = (O, O, O)
    dlogf_dlogP: tuple = ((U, O, O), (O, U, O), (O, O, U))

    def residual(self, state, *, jacobian=False):
        h, n = state
        free = 1-h-n
        if not jacobian:
            free = free.intersect(I(0, 1))
            if free is None:
                raise ArithmeticError("outside_simplex")
        v = free/self.partition
        E = exp_interval_pos(rounded(self.a_HH*h))
        den = h+self.c_g*self.s
        m, l = self.h_power, self.v_power
        source = self.rate*exp_interval_pos(rounded(-self.a_TS*h))*v**l/den
        w = source*h**m
        F = (h*E-self.s*v, n-w)
        if not jacobian:
            return F
        # Only use logarithmic derivatives inside a strictly positive cell.
        slope = self.s/self.partition
        loss = l*w/free
        dh = m*source*h**(m-1) if m else O
        J = ((E*(1+self.a_HH*h)+slope, slope),
             (loss+w*(self.a_TS+1/den)-dh, 1+loss))
        parts = []
        for q in AXES:
            ds = iv(Q(int(q == 1), 2))
            dp = self.dlog_partition[q]
            parts.append((self.s*v*(dp-ds),
                          -w*(self.dlog_rate[q]-l*dp-self.c_g*self.s*ds/den)))
        return F, J, parts


@dataclass(frozen=True)
class StateLeaf:
    state: tuple
    a_HH: RatInterval
    rate: RatInterval
    root_count_status: str
    root: tuple = ()
    orders: tuple = ()
    rho: Q | None = None
    det_Y: Q | None = None
    separating_interval: RatInterval | None = None


@dataclass(frozen=True)
class KrawczykEnclosure(Enclosure):
    state_cover_complete: bool = False
    records: tuple[StateLeaf, ...] = ()
    theta: tuple = ()
    orders: tuple = ()

    @property
    def counts(self):
        return Counter(r.root_count_status for r in self.records)


def _mv(matrix, vec):
    return [u*vec[0]+v*vec[1] for u, v in matrix]


def _mag(x):
    return max(abs(x.lower), abs(x.upper))


def _neumann(Y, R, D, rho, partial):
    b = [-x for x in _mv(Y, partial)]
    # v = b + Rv. Bound the infinite remainder before any intersection.
    tail = _check(max(_check(_mag(x)/d) for x, d in zip(_mv(R, b), D))/_check(1-rho))
    V = [rounded(x+I(-d*tail, d*tail)) for x, d in zip(b, D)]
    for _ in range(3):
        V = [x.intersect(rounded(y+z)) for x, y, z in zip(V, b, _mv(R, V))]
        if None in V:
            raise ArithmeticError("empty_neumann_intersection")
    return V


def pressure_orders(elasticities, cross):
    if cross == ((U, O, O), (O, U, O), (O, O, U)):
        return tuple(elasticities)
    return tuple(rounded(sum((elasticities[i]*cross[i][q] for i in AXES), O)) for q in AXES)


def net_synthesis(result, approach, cross):
    """Propagate d log(1-Q/Kp) to each certified cell at fixed T.

    State equations, NIER and its order refer to the forward turnover.
    """
    if approach.lower < 0 or approach.upper >= 1:
        raise ArithmeticError("decomposition_or_equilibrium")
    scale = approach/(1-approach)
    shift = pressure_orders((scale, 3*scale, -2*scale), cross)

    def corrected(orders):
        return tuple(x+y for x, y in zip(orders, shift, strict=True))

    obs = result.observables.copy()
    names = ("alpha_N2", "beta_H2", "gamma_NH3")
    orders = corrected(obs[name] for name in names)
    obs.update(zip(names, orders))
    obs["tof_nh3"] *= 1-approach
    if isinstance(result, KrawczykEnclosure):
        records = tuple(replace(r, orders=corrected(r.orders)) if r.orders else r for r in result.records)
        return replace(result, observables=obs, orders=orders, records=records)
    if isinstance(result, FrumkinEnclosure) and result.order_partition is not None:
        # The isotherm reports a hydrogen fugacity slope. Map it to pressure
        # (including the N2 cross term) before adding the equilibrium shift.
        direct = pressure_orders((U, result.order_direct, O), cross)[1]
        return replace(result, observables=obs, order_direct=direct+shift[1], order_partition=orders[1])
    return replace(result, observables=obs)


def _certify(model, X):
    h, n = X
    free = 1-h-n
    if free.lower <= 0 or h.lower <= 0:
        return None
    center = [iv(mid(x)) for x in X]
    D = [x.width for x in X]
    _, J, partial = model.residual(X, jacobian=True)
    (u, v), (w, t) = [[mid(x) for x in row] for row in J]
    det = _check(_check(u*t)-_check(v*w))
    if not det:
        return None
    Y = [[iv(_check(q/det).limit_denominator(10**8)) for q in row] for row in ((t, -v), (-w, u))]
    det_y = (Y[0][0]*Y[1][1]-Y[1][0]*Y[0][1]).lower
    if not det_y:
        return None
    R = [[rounded(int(i == j)-Y[i][0]*J[0][j]-Y[i][1]*J[1][j]) for j in range(2)]
         for i in range(2)]
    rho = max(_check(sum(_check(_check(_mag(R[i][j])*D[j])/D[i]) for j in range(2))) for i in range(2))
    if rho >= 1:
        return None
    offset = _mv(Y, model.residual(center))
    radius = _mv(R, [x-c for x, c in zip(X, center)])
    K = tuple(rounded(c-o+r) for c, o, r in zip(center, offset, radius))
    if not all(x.lower < k.lower <= k.upper < x.upper for k, x in zip(K, X)):
        return None
    elasticities = []
    for q in AXES:
        dh, dn = _neumann(Y, R, D, rho, partial[q])
        dv = -(dh+dn)/free-model.dlog_partition[q]
        elasticity = model.dlog_rate[q]+model.v_power*dv+(model.h_power/h-model.a_TS)*dh
        elasticities.append(rounded(elasticity))
    orders = pressure_orders(elasticities, model.dlogf_dlogP)
    return StateLeaf(X, model.a_HH, model.rate, UNIQUE, K, orders, rho, det_y)


def _split(box, axis, cuts):
    parent = box[axis]
    ends = [parent.lower, *cuts, parent.upper]
    if any(l >= r for l, r in zip(ends, ends[1:])):
        raise ArithmeticError("invalid_partition")
    children = [box[:axis]+(I(l, r),)+box[axis+1:] for l, r in zip(ends, ends[1:])]
    if (children[0][axis].lower != parent.lower or children[-1][axis].upper != parent.upper
            or any(a[axis].upper != b[axis].lower for a, b in zip(children, children[1:]))
            or any(child[1-axis] != box[1-axis] for child in children)):
        raise ArithmeticError("incomplete_partition")
    return children


def _state_cover(model, depth):
    """Branch on the closed square. Split hints never establish exclusion."""
    work = _work.get()
    leaves = []
    unit = I(0, 1)
    scale = model.s/model.partition

    def separate(X):
        if _check(X[0].lower+X[1].lower) > 1:
            return StateLeaf(X, model.a_HH, model.rate, ZERO)
        for f in model.residual(X):
            if not f.contains(0):
                return StateLeaf(X, model.a_HH, model.rate, ZERO, separating_interval=f)
        return None

    def cut(X, axis, points):
        nonlocal depth
        cuts = sorted({x for x in points if X[axis].lower < x < X[axis].upper})
        if not cuts:
            return X
        children = _split(X, axis, cuts)
        excluded, candidates = [], []
        for child in children:
            leaf = separate(child)
            if leaf:
                excluded.append(leaf)
            else:
                candidates.append(child)
        if len(candidates) != 1:
            # Do not discard a second candidate, even at a shared endpoint.
            return X
        depth += 1
        work.reserve(len(cuts), depth)
        leaves.extend(excluded)
        return candidates[0]

    X = (unit, unit)
    work.reserve(1, depth)
    # Split off the large-n region, then alternate monotone H brackets with
    # interval N balance bounds. All discarded strips have a strict residual.
    bound = -model.residual((unit, O))[1].lower
    X = cut(X, 1, [max(Q(1, 1000), _check(2*bound))])
    for _ in range(4):
        start = X
        lo = _hydrogen(model.a_HH.upper, scale.lower, X[1].upper, 32).lower
        hi = _hydrogen(model.a_HH.lower, scale.upper, X[1].lower, 32).upper
        margin = max(_check(_check(hi-lo)/3), Q(1, 10**10))
        X = cut(X, 0, [_check(lo-margin), _check(hi+margin)])
        bound = -model.residual((X[0], O))[1].lower
        X = cut(X, 1, [rounded(iv(bound)*Q(6, 5)).upper])
        root = _certify(model, X)
        if root:
            return leaves+[root]
        if X == start:
            break

    # Broad systems can leave more than one candidate. Keep every child and
    # refuse a global envelope if uniqueness cannot be established.
    pending = [(X, depth)]
    while pending:
        X, level = pending.pop()
        leaf = separate(X) or _certify(model, X)
        if leaf:
            leaves.append(leaf)
        elif level >= work.budget.max_depth:
            leaves.append(StateLeaf(X, model.a_HH, model.rate, UNKNOWN))
        else:
            axis = int(X[1].width > X[0].width)
            work.reserve(1, level+1)
            pending.extend((child, level+1) for child in _split(X, axis, [mid(X[axis])]))
    active = sum(r.root_count_status != ZERO for r in leaves)
    if active > 1:
        return [replace(r, root_count_status=MULTIPLE, orders=(), root=())
                if r.root_count_status != ZERO else r for r in leaves]
    return leaves


def solve_surface(system: SurfaceSystem, *, a_subdivisions=24, rate_subdivisions=4, budget=None):
    def solve():
        m = replace(system, **{k: iv(getattr(system, k)) for k in
                               ("s", "rate", "a_HH", "a_TS", "c_g", "partition")},
                    dlog_rate=tuple(map(iv, system.dlog_rate)),
                    dlog_partition=tuple(map(iv, system.dlog_partition)),
                    dlogf_dlogP=tuple(tuple(map(iv, row)) for row in system.dlogf_dlogP))
        if (min(m.rate.lower, m.s.lower, m.c_g.lower, m.partition.lower) <= 0
                or m.a_HH.lower < 0 or m.h_power not in (0, 1, 2) or m.v_power not in (1, 2)):
            raise ArithmeticError("unsupported_surface_domain")
        na = a_subdivisions if m.a_HH.width else 1
        nk = rate_subdivisions if m.rate.width else 1
        depth = int(na > 1)+int(nk > 1)
        work = _work.get()
        if na*nk+work.leaves > work.budget.max_leaves:
            raise ArithmeticError("max_leaves")
        records, roots = [], []
        start = work.leaves
        for a in _partition(m.a_HH, na):
            for rate in _partition(m.rate, nk):
                local = _state_cover(replace(m, a_HH=a, rate=rate), depth)
                records.extend(local)
                unique = [r for r in local if r.root_count_status == UNIQUE]
                if len(unique) == 1 and all(r.root_count_status in (ZERO, UNIQUE) for r in local):
                    roots.extend(unique)
        complete = len(records) == work.leaves-start
        if not complete or len(roots) != na*nk:
            reason = MULTIPLE if any(r.root_count_status == MULTIPLE for r in records) else "max_depth"
            return KrawczykEnclosure(UNKNOWN, reason, state_cover_complete=complete,
                                     records=tuple(replace(r, orders=(), root=()) for r in records))
        theta = tuple(hull(xs) for xs in zip(*(r.root for r in roots)))
        orders = tuple(hull(xs) for xs in zip(*(r.orders for r in roots)))
        obs = dict(zip(("alpha_N2", "beta_H2", "gamma_NH3"), orders))
        # With pressure-independent recombination escape the H2 elasticity of
        # NIER equals that of the cleavage flux, even when the rates differ.
        obs.update(theta_H=theta[0], theta_N=theta[1], rho_NIER=orders[1])
        return KrawczykEnclosure("certified", observables=obs, state_cover_complete=True,
                                 records=tuple(records), theta=theta, orders=orders)

    return bounded(solve, budget, KrawczykEnclosure)
