"""Closed rational intervals with certified transcendental enclosures."""
from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from fractions import Fraction
from math import isqrt
import re
from time import monotonic

from .canonical import CanonicalMixin, to_fraction


class BudgetExceeded(ArithmeticError):
    """The enclosing computation exceeded a resource bound."""


@dataclass(frozen=True, slots=True)
class Budget(CanonicalMixin):
    max_bits: int = 4096
    max_leaves: int = 512
    max_depth: int = 24
    max_sec: Fraction = Fraction(60)

    def __post_init__(self):
        seconds = str(self.max_sec) if type(self.max_sec) is float else self.max_sec
        object.__setattr__(self, "max_sec", to_fraction(seconds))
        if self.max_sec < 0 or any(type(x) is not int or x < 0 for x in
                                   (self.max_bits, self.max_leaves, self.max_depth)):
            raise ValueError("budget limits must be nonnegative")


@dataclass(slots=True)
class IntervalWork:
    budget: Budget
    leaves: int = 0
    started: float = field(default_factory=monotonic, init=False)

    def check_time(self):
        if monotonic() - self.started >= self.budget.max_sec:
            raise BudgetExceeded("max_sec")

    def reserve(self, count=1, depth=0):
        self.check_time()
        if type(count) is not int or type(depth) is not int or min(count, depth) < 0:
            raise ValueError("invalid partition size or depth")
        if self.leaves + count > self.budget.max_leaves:
            raise BudgetExceeded("max_leaves")
        if depth > self.budget.max_depth:
            raise BudgetExceeded("max_depth")
        self.leaves += count


_work = ContextVar("interval_work", default=None)


def bounded(solve, budget=Budget()):
    """Run a zero-argument computation. Nested calls share the outer budget."""
    if _work.get() is not None:
        return solve()
    work = IntervalWork(budget)
    token = _work.set(work)
    try:
        work.reserve(0)
        if not budget.max_leaves:
            raise BudgetExceeded("max_leaves")
        value = solve()
        work.check_time()
        return value
    finally:
        _work.reset(token)


def _checked(value):
    work = _work.get()
    if work is not None:
        work.check_time()
        if max(value.numerator.bit_length(), value.denominator.bit_length()) > work.budget.max_bits:
            raise BudgetExceeded("max_bits")
    return value


def _power(value, n):
    work = _work.get()
    if work:
        bits = max(value.numerator.bit_length(), value.denominator.bit_length())
        if (bits - 1) * n + 1 > work.budget.max_bits:
            raise BudgetExceeded("max_bits")
    return _checked(value ** n)


@dataclass(frozen=True, slots=True)
class RatInterval(CanonicalMixin):
    lower: Fraction
    upper: Fraction

    def __post_init__(self):
        for name in ("lower", "upper"):
            object.__setattr__(self, name, _checked(to_fraction(getattr(self, name))))
        if self.lower > self.upper:
            raise ValueError("interval lower bound exceeds upper bound")

    @classmethod
    def from_point(cls, value):
        return cls(value, value)

    def __add__(self, other):
        other = _interval(other)
        return RatInterval(self.lower + other.lower, self.upper + other.upper)

    __radd__ = __add__

    def __neg__(self):
        return RatInterval(-self.upper, -self.lower)

    def __sub__(self, other):
        return self + (-_interval(other))

    def __rsub__(self, other):
        return -self + other

    def __mul__(self, other):
        other = _interval(other)
        products = [_checked(a * b) for a in (self.lower, self.upper)
                    for b in (other.lower, other.upper)]
        return RatInterval(min(products), max(products))

    __rmul__ = __mul__

    def __truediv__(self, other):
        other = _interval(other)
        if other.contains(0):
            raise ZeroDivisionError("divisor interval contains zero")
        return self * RatInterval(1 / other.upper, 1 / other.lower)

    def __rtruediv__(self, other):
        return _interval(other) / self

    def __pow__(self, n):
        if type(n) is not int:
            raise TypeError("an integer exponent is required")
        if n < 0:
            return 1 / (self ** -n)
        a, b = _power(self.lower, n), _power(self.upper, n)
        lo = 0 if n and n % 2 == 0 and self.contains(0) else min(a, b)
        return RatInterval(lo, max(a, b))

    pow_int = __pow__

    def intersect(self, other):
        lo, hi = max(self.lower, other.lower), min(self.upper, other.upper)
        return RatInterval(lo, hi) if lo <= hi else None

    def hull(self, other):
        return RatInterval(min(self.lower, other.lower), max(self.upper, other.upper))

    def disjoint(self, other):
        return self.upper < other.lower or other.upper < self.lower

    is_disjoint = disjoint

    def gap(self, other):
        return _checked(max(Fraction(0), self.lower - other.upper, other.lower - self.upper))

    separation = gap

    @property
    def mid(self):
        return _checked((self.lower + self.upper) / 2)

    @property
    def width(self):
        return _checked(self.upper - self.lower)

    def contains(self, value):
        if isinstance(value, RatInterval):
            return self.lower <= value.lower and value.upper <= self.upper
        return self.lower <= to_fraction(value) <= self.upper

    def outward_round(self, max_den=10**12):
        return outward_round(self, max_den)


def _interval(value):
    if isinstance(value, RatInterval):
        _checked(value.lower)
        _checked(value.upper)
        return value
    return RatInterval.from_point(value)


def _check_grid(grid):
    if type(grid) is not int or grid < 1:
        raise ValueError("expected a positive grid denominator")
    _checked(grid)


def outward_round(iv, max_den=10**12):
    _check_grid(max_den)
    lo, hi = _checked(iv.lower * max_den), _checked(iv.upper * max_den)
    return RatInterval(Fraction(lo // 1, max_den), Fraction(-(-hi // 1), max_den))


def sqrt_interval(iv, max_den=10**12):
    iv = _interval(iv)
    _check_grid(max_den)
    if iv.lower < 0:
        raise ValueError("sqrt requires a nonnegative interval")

    def floor_root(x):
        return isqrt(_checked(x.numerator * max_den ** 2) // x.denominator)

    hi = floor_root(iv.upper)
    ceiling = hi + (Fraction(hi, max_den) ** 2 < iv.upper)
    return RatInterval(Fraction(floor_root(iv.lower), max_den), Fraction(ceiling, max_den))


def _check_terms(terms):
    if type(terms) is not int or terms < 0:
        raise ValueError("expected a nonnegative series order")


def _binary_exponent(x):
    shift = x.numerator.bit_length() - x.denominator.bit_length()
    return shift - (x < Fraction(2) ** shift)


def exp_rat_bounds(x, *, terms=18, max_den=10**12):
    x = _checked(to_fraction(x))
    _check_terms(terms)
    _check_grid(max_den)
    if not x:
        return RatInterval.from_point(1)
    k = max(0, _binary_exponent(abs(x)) + 2)
    r = _checked(abs(x) / (1 << k))
    term = partial = Fraction(1)
    for j in range(1, terms + 1):
        term = _checked(term * r / j)
        partial = _checked(partial + term)
    tail = _checked(term * r / (terms + 1) / (1 - r / (terms + 2)))
    result = outward_round(RatInterval(partial, partial + tail), max_den)
    for _ in range(k):
        result = outward_round(result ** 2, max_den)
    if x > 0:
        return result
    reciprocal = 1 / result
    scale = _checked(Fraction(2) ** -_binary_exponent(reciprocal.lower))
    return outward_round(reciprocal * scale, max_den) / scale


def _log_series(y, terms):
    t = _checked((y - 1) / (y + 1))
    square = _checked(t * t)
    power, partial = t, Fraction(0)
    for j in range(terms + 1):
        partial = _checked(partial + 2 * power / (2 * j + 1))
        power = _checked(power * square)
    tail = _checked(2 * power / ((2 * terms + 3) * (1 - square)))
    return RatInterval(min(partial, partial + tail), max(partial, partial + tail))


def log_rat_bounds(x, *, terms=18, max_den=10**12):
    x = _checked(to_fraction(x))
    _check_terms(terms)
    if x <= 0:
        raise ValueError("log requires a positive argument")
    m = _binary_exponent(x)
    y = x / Fraction(2) ** m
    if y > Fraction(3, 2):
        y /= 2
        m += 1
    result = _log_series(y, terms)
    if m:
        result += m * _log_series(Fraction(2), terms)
    return outward_round(result, max_den)


def _monotone_image(iv, endpoint, kwargs):
    iv = _interval(iv)
    lo = endpoint(iv.lower, **kwargs)
    return lo if not iv.width else RatInterval(lo.lower, endpoint(iv.upper, **kwargs).upper)


def exp_interval(iv, *, terms=18, max_den=10**12):
    return _monotone_image(iv, exp_rat_bounds, dict(terms=terms, max_den=max_den))


def log_interval(iv, *, terms=18, max_den=10**12):
    return _monotone_image(iv, log_rat_bounds, dict(terms=terms, max_den=max_den))


def parse_rat(text):
    if type(text) is not str or not re.fullmatch(r"-?[0-9]+(/[1-9][0-9]*)?", text):
        raise ValueError("expected an integer or numerator/positive-denominator")
    return Fraction(text)


def format_rat(value):
    return str(to_fraction(value))
