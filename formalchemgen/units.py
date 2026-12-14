"""Rational SI exponent vectors in the order used by Chemlib."""
from dataclasses import dataclass, fields
from fractions import Fraction

from .canonical import CanonicalMixin, to_fraction

_BASES = ("length", "mass", "time", "current", "temperature", "amount", "luminousIntensity")
_UNITS = ("m", "kg", "s", "A", "K", "mol", "cd")
_NAMESPACE = "Chemlib.Foundations.Units"


@dataclass(frozen=True, slots=True)
class Dimension7D(CanonicalMixin):
    L: Fraction = Fraction(0)
    M: Fraction = Fraction(0)
    T: Fraction = Fraction(0)
    I: Fraction = Fraction(0)
    Theta: Fraction = Fraction(0)
    N: Fraction = Fraction(0)
    J: Fraction = Fraction(0)

    def __post_init__(self):
        for field in fields(self):
            object.__setattr__(self, field.name, to_fraction(getattr(self, field.name)))

    def __iter__(self):
        return iter((self.L, self.M, self.T, self.I, self.Theta, self.N, self.J))

    def __mul__(self, other):
        if not isinstance(other, Dimension7D):
            return NotImplemented
        return Dimension7D(*(a + b for a, b in zip(self, other)))

    def __truediv__(self, other):
        if not isinstance(other, Dimension7D):
            return NotImplemented
        return Dimension7D(*(a - b for a, b in zip(self, other)))

    def __pow__(self, exponent):
        exponent = to_fraction(exponent)
        return Dimension7D(*(a * exponent for a in self))

    def is_dimensionless(self):
        return not any(self)

    def to_lean_expr(self):
        terms = []
        for name, exponent in zip(_BASES, self):
            if exponent:
                base = f"{_NAMESPACE}.base .{name}"
                terms.append(base if exponent == 1 else f"({exponent} : ℚ) • {base}")
        return "(" + " + ".join(terms) + ")" if terms else f"(0 : {_NAMESPACE}.Dimension)"

    def format_si_unit(self):
        return format_si_unit(self)


DIM_ONE = Dimension7D()
DIM_LENGTH = Dimension7D(L=1)
DIM_MASS = Dimension7D(M=1)
DIM_TIME = Dimension7D(T=1)
DIM_CURRENT = Dimension7D(I=1)
DIM_TEMPERATURE = Dimension7D(Theta=1)
DIM_AMOUNT = Dimension7D(N=1)
DIM_LUMINOUS_INTENSITY = Dimension7D(J=1)
DIM_AREA = DIM_LENGTH ** 2
DIM_VOLUME = DIM_LENGTH ** 3
DIM_CONCENTRATION = DIM_AMOUNT / DIM_VOLUME
DIM_RATE_FIRST_ORDER = DIM_ONE / DIM_TIME
DIM_RATE_SECOND_ORDER = DIM_RATE_FIRST_ORDER / DIM_CONCENTRATION
DIM_REACTION_RATE = DIM_CONCENTRATION / DIM_TIME
DIM_ENERGY = DIM_MASS * DIM_AREA / DIM_TIME ** 2
DIM_CHARGE = DIM_CURRENT * DIM_TIME
DIM_POTENTIAL = DIM_ENERGY / DIM_CHARGE
DIM_ENTROPY = DIM_ENERGY / DIM_TEMPERATURE
DIM_MOLAR_ENERGY = DIM_ENERGY / DIM_AMOUNT
DIM_MOLAR_CHARGE = DIM_CHARGE / DIM_AMOUNT
DIM_MOLAR_ENTROPY = DIM_ENTROPY / DIM_AMOUNT
DIM_ACTION = DIM_ENERGY * DIM_TIME
DIM_PRESSURE = DIM_ENERGY / DIM_VOLUME
DIM_VISCOSITY = DIM_PRESSURE * DIM_TIME
DIM_DIFFUSIVITY = DIM_AREA / DIM_TIME
DIM_FLUX = DIM_AMOUNT / (DIM_AREA * DIM_TIME)
DIM_CONDUCTANCE = DIM_CURRENT / DIM_POTENTIAL
DIM_CURRENT_DENSITY = DIM_CURRENT / DIM_AREA
DIM_RECIPROCAL_AMOUNT = DIM_ONE / DIM_AMOUNT

_SYMBOLS = {DIM_ONE: "1", DIM_ENERGY: "J", DIM_POTENTIAL: "V", DIM_PRESSURE: "Pa",
            DIM_CHARGE: "C", DIM_CONDUCTANCE: "S", DIM_FLUX: "mol/(m^2*s)",
            DIM_CONCENTRATION: "mol/m^3", DIM_REACTION_RATE: "mol/(m^3*s)",
            DIM_MOLAR_ENERGY: "J/mol", DIM_MOLAR_CHARGE: "C/mol", DIM_ENTROPY: "J/K",
            DIM_MOLAR_ENTROPY: "J/(mol*K)", DIM_VISCOSITY: "Pa*s"}


def format_si_unit(dimension):
    if dimension in _SYMBOLS:
        return _SYMBOLS[dimension]
    return "*".join(unit if power == 1 else f"{unit}^{power}"
                    for unit, power in zip(_UNITS, dimension) if power)
