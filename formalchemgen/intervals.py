"""Closed rational intervals and certified rational bounds for exp and log."""

from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction

from .schema import _Canonical, _fraction


@dataclass(frozen=True, slots=True)
class RatInterval(_Canonical):
    lower: Fraction
    upper: Fraction

    def __post_init__(self):
        object.__setattr__(self, "lower", _fraction(self.lower))
        object.__setattr__(self, "upper", _fraction(self.upper))
        if self.lower > self.upper:
            raise ValueError("interval lower bound exceeds upper bound")

    @classmethod
    def from_point(cls, x: Fraction) -> RatInterval:
        return cls(x, x)

    def __add__(self, other: RatInterval) -> RatInterval:
        return RatInterval(self.lower + other.lower, self.upper + other.upper)

    def __neg__(self) -> RatInterval:
        return RatInterval(-self.upper, -self.lower)

    def __sub__(self, other: RatInterval) -> RatInterval:
        return self + (-other)

    def __mul__(self, other: RatInterval) -> RatInterval:
        products = (self.lower * other.lower, self.lower * other.upper,
                    self.upper * other.lower, self.upper * other.upper)
        return RatInterval(min(products), max(products))

    def __truediv__(self, other: RatInterval) -> RatInterval:
        if other.contains(0):
            raise ZeroDivisionError("divisor interval contains zero")
        return self * RatInterval(1 / other.upper, 1 / other.lower)

    def pow_int(self, n: int) -> RatInterval:
        if type(n) is not int:
            raise TypeError("an integer exponent is required")
        if n < 0:
            return RatInterval.from_point(1) / self.pow_int(-n)
        a, b = self.lower ** n, self.upper ** n
        lo = 0 if n and n % 2 == 0 and self.contains(0) else min(a, b)
        return RatInterval(lo, max(a, b))

    def hull(self, other: RatInterval) -> RatInterval:
        return RatInterval(min(self.lower, other.lower), max(self.upper, other.upper))

    def intersect(self, other: RatInterval) -> RatInterval | None:
        lo, hi = max(self.lower, other.lower), min(self.upper, other.upper)
        return RatInterval(lo, hi) if lo <= hi else None

    def is_disjoint(self, other: RatInterval) -> bool:
        return self.upper < other.lower or other.upper < self.lower

    def separation(self, other: RatInterval) -> Fraction:
        return max(Fraction(0), self.lower - other.upper, other.lower - self.upper)

    @property
    def width(self) -> Fraction:
        return self.upper - self.lower

    def contains(self, x: Fraction) -> bool:
        return self.lower <= _fraction(x) <= self.upper


def outward_round(iv: RatInterval, max_den: int = 10**12) -> RatInterval:
    """Smallest enclosing interval on the uniform grid with spacing 1/max_den."""
    if type(max_den) is not int or max_den < 1:
        raise ValueError("max_den must be a positive integer")
    lo, hi = iv.lower * max_den, iv.upper * max_den
    return RatInterval(Fraction(lo // 1, max_den), Fraction(-(-hi // 1), max_den))


def _check_terms(terms: int) -> None:
    if type(terms) is not int or terms < 0:
        raise ValueError("terms must be a nonnegative Taylor order")


def _binary_exponent(x: Fraction) -> int:
    """floor(log2(x)) for positive x, including exact powers of two."""
    shift = x.numerator.bit_length() - x.denominator.bit_length()
    return shift - (x < Fraction(2) ** shift)


def exp_rat_bounds(x: Fraction, *, terms: int = 18, max_den: int = 10**12) -> RatInterval:
    x = _fraction(x)
    _check_terms(terms)
    magnitude = abs(x)
    k = max(0, _binary_exponent(magnitude) + 1) if x else 0
    r = magnitude / (1 << k)
    if r > Fraction(1, 2):
        r /= 2
        k += 1
    term = partial = Fraction(1)
    for j in range(1, terms + 1):
        term *= r / j
        partial += term
    remainder = term * r / (terms + 1) / (1 - r / (terms + 2))
    result = outward_round(RatInterval(partial, partial + remainder), max_den)
    for _ in range(k):
        # Subsequent squares only increase this lower bound. Once the reciprocal
        # fits in one grid cell its rounded enclosure is already determined.
        if x < 0 and result.lower >= max_den:
            return RatInterval(0, Fraction(1, max_den))
        result = outward_round(result.pow_int(2), max_den)
    if x < 0:
        return outward_round(RatInterval.from_point(1) / result, max_den)
    return result


def exp_interval(iv: RatInterval, *, terms: int = 18, max_den: int = 10**12) -> RatInterval:
    lo = exp_rat_bounds(iv.lower, terms=terms, max_den=max_den)
    if iv.lower == iv.upper:
        return lo
    hi = exp_rat_bounds(iv.upper, terms=terms, max_den=max_den)
    return RatInterval(lo.lower, hi.upper)


def _log_series(y: Fraction, terms: int) -> RatInterval:
    # All omitted odd powers have the same sign as t.
    t = (y - 1) / (y + 1)
    square = t * t
    power, partial = t, Fraction(0)
    for j in range(terms + 1):
        partial += 2 * power / (2 * j + 1)
        power *= square
    tail = 2 * power / ((2 * terms + 3) * (1 - square))
    return RatInterval(min(partial, partial + tail), max(partial, partial + tail))


def log_rat_bounds(x: Fraction, *, terms: int = 18, max_den: int = 10**12) -> RatInterval:
    x = _fraction(x)
    if x <= 0:
        raise ValueError("log requires a positive argument")
    _check_terms(terms)
    m = _binary_exponent(x)
    y = x / Fraction(2) ** m
    if y > Fraction(3, 2):
        y /= 2
        m += 1
    result = _log_series(y, terms)
    if m:
        # For log(2), t = 1/3 also satisfies the geometric tail bound.
        result += RatInterval.from_point(m) * _log_series(Fraction(2), terms)
    return outward_round(result, max_den)


def log_interval(iv: RatInterval, *, terms: int = 18, max_den: int = 10**12) -> RatInterval:
    lo = log_rat_bounds(iv.lower, terms=terms, max_den=max_den)
    if iv.lower == iv.upper:
        return lo
    hi = log_rat_bounds(iv.upper, terms=terms, max_den=max_den)
    return RatInterval(lo.lower, hi.upper)


def parse_rat(text: str) -> Fraction:
    if not isinstance(text, str) or not re.fullmatch(r"-?[0-9]+(/[1-9][0-9]*)?", text):
        raise ValueError("expected a signed integer or numerator/positive-denominator")
    return Fraction(text)


def format_rat(value: Fraction) -> str:
    return str(_fraction(value))
