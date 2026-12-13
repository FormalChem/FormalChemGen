"""Immutable contracts shared by mechanism construction, screening and verification."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields, is_dataclass, replace
from fractions import Fraction
from types import MappingProxyType
from typing import Literal, TypeVar, get_args


_Value = TypeVar("_Value")


def frozen_items(
    entries: Mapping[str, _Value] | Iterable[tuple[str, _Value]],
) -> tuple[tuple[str, _Value], ...]:
    """Copy a mapping or key/value pairs into unique, key-sorted entries."""
    pairs = entries.items() if isinstance(entries, Mapping) else entries
    result = {}
    for key, value in pairs:
        if not isinstance(key, str):
            raise TypeError("entry keys must be strings")
        if key in result:
            raise ValueError(f"duplicate key: {key!r}")
        result[key] = value
    return tuple(sorted(result.items()))


def items_view(entries: tuple[tuple[str, _Value], ...]) -> Mapping[str, _Value]:
    return MappingProxyType(dict(entries))


def _fraction(value: Fraction | int) -> Fraction:
    if not isinstance(value, (int, Fraction)):
        raise TypeError("an exact Fraction or integer is required")
    return Fraction(value)


def _tuples(obj, *names: str) -> None:
    for name in names:
        object.__setattr__(obj, name, tuple(getattr(obj, name)))


def _entries(obj, *names: str) -> None:
    for name in names:
        object.__setattr__(obj, name, frozen_items(getattr(obj, name)))


_ELEMENTS = frozenset("""
    H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn
    Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce
    Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At
    Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn
    Nh Fl Mc Lv Ts Og
""".split())


def _json_default(obj):
    if isinstance(obj, Fraction):
        return str(obj)
    if is_dataclass(obj):
        return {field.name: getattr(obj, field.name) for field in fields(obj)}
    raise TypeError(f"unsupported canonical value: {type(obj).__name__}")


class _Canonical:
    __slots__ = ()

    def to_canonical_json(self) -> str:
        return _canonical_json(self)

    def canonical_sha256(self) -> str:
        return hashlib.sha256(self.to_canonical_json().encode("utf-8")).hexdigest()


def _canonical_json(obj) -> str:
    return json.dumps(obj, default=_json_default, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


_BASES = ("length", "mass", "time", "current", "temperature", "amount", "luminousIntensity")


@dataclass(frozen=True, slots=True)
class Dimension7D(_Canonical):
    L: Fraction = Fraction(0)
    M: Fraction = Fraction(0)
    T: Fraction = Fraction(0)
    I: Fraction = Fraction(0)
    Theta: Fraction = Fraction(0)
    N: Fraction = Fraction(0)
    J: Fraction = Fraction(0)

    def __post_init__(self):
        for field in fields(self):
            object.__setattr__(self, field.name, _fraction(getattr(self, field.name)))

    def _exponents(self) -> tuple[Fraction, ...]:
        return (self.L, self.M, self.T, self.I, self.Theta, self.N, self.J)

    def __add__(self, other: Dimension7D) -> Dimension7D:
        if not isinstance(other, Dimension7D):
            return NotImplemented
        return Dimension7D(*(a + b for a, b in zip(self._exponents(), other._exponents())))

    def __sub__(self, other: Dimension7D) -> Dimension7D:
        if not isinstance(other, Dimension7D):
            return NotImplemented
        return Dimension7D(*(a - b for a, b in zip(self._exponents(), other._exponents())))

    def scale(self, factor: Fraction) -> Dimension7D:
        scalar = _fraction(factor)
        return Dimension7D(*(scalar * exponent for exponent in self._exponents()))

    def to_lean_expr(self) -> str:
        terms = []
        for exponent, name in zip(self._exponents(), _BASES):
            if exponent:
                base = f"base .{name}"
                terms.append(base if exponent == 1 else f"({exponent} : ℚ) • {base}")
        return "(" + " + ".join(terms) + ")" if terms else "(0 : Dimension)"


DIMENSIONLESS = Dimension7D()
ELECTRIC_POTENTIAL = Dimension7D(L=2, M=1, T=-3, I=-1)
TEMPERATURE = Dimension7D(Theta=1)
FIRST_ORDER_RATE = Dimension7D(T=-1)
CONCENTRATION = Dimension7D(L=-3, N=1)
SECOND_ORDER_RATE = FIRST_ORDER_RATE - CONCENTRATION
MOLAR_ENERGY = Dimension7D(L=2, M=1, T=-2, N=-1)
CURRENT_DENSITY = Dimension7D(L=-2, I=1)
REACTION_RATE = CONCENTRATION + FIRST_ORDER_RATE
SURFACE_COVERAGE = DIMENSIONLESS
MOLAR_ENTROPY = Dimension7D(L=2, M=1, T=-2, Theta=-1, N=-1)
MOLAR_CHARGE = Dimension7D(T=1, I=1, N=-1)
PRESSURE = Dimension7D(L=-1, M=1, T=-2)
RECIPROCAL_PRESSURE = Dimension7D(L=1, M=-1, T=2)
TIME_DIM = Dimension7D(T=1)

_SI_UNITS = {
    DIMENSIONLESS: "1", ELECTRIC_POTENTIAL: "V", TEMPERATURE: "K",
    FIRST_ORDER_RATE: "s^-1", CONCENTRATION: "mol/m^3", SECOND_ORDER_RATE: "m^3/(mol*s)",
    MOLAR_ENERGY: "J/mol", CURRENT_DENSITY: "A/m^2", REACTION_RATE: "mol/(m^3*s)",
    MOLAR_ENTROPY: "J/(mol*K)", MOLAR_CHARGE: "C/mol", PRESSURE: "Pa",
    RECIPROCAL_PRESSURE: "Pa^-1", TIME_DIM: "s",
}


def dimension_to_si_unit(dim: Dimension7D) -> str:
    if dim in _SI_UNITS:
        return _SI_UNITS[dim]
    return "*".join(unit if power == 1 else f"{unit}^{power}"
                    for unit, power in zip(("m", "kg", "s", "A", "K", "mol", "cd"), dim._exponents())
                    if power)


@dataclass(frozen=True, slots=True)
class LinearBound(_Canonical):
    lower: Fraction | None = None
    upper: Fraction | None = None
    strict_lower: bool = False
    strict_upper: bool = False

    def __post_init__(self):
        for name in ("lower", "upper"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _fraction(value))

    def contains(self, value: Fraction) -> bool:
        value = _fraction(value)
        if self.lower is not None and (value < self.lower or self.strict_lower and value == self.lower):
            return False
        if self.upper is not None and (value > self.upper or self.strict_upper and value == self.upper):
            return False
        return True


@dataclass(frozen=True, slots=True)
class Port(_Canonical):
    name: str
    direction: Literal["in", "out"]
    quantity_kind: str
    dimension: Dimension7D
    carrier: str
    bounds: LinearBound
    required: bool = True


@dataclass(frozen=True, slots=True)
class Species(_Canonical):
    name: str
    phase: Literal["surface", "aqueous", "gas", "electron"]
    composition: tuple[tuple[str, int], ...]
    sites: int
    charge: int

    def __post_init__(self):
        _entries(self, "composition")
        for element, count in self.composition:
            if element not in _ELEMENTS or type(count) is not int or count <= 0:
                raise ValueError("composition requires chemical element symbols and positive atom counts")

    def composition_map(self) -> Mapping[str, int]:
        return items_view(self.composition)


@dataclass(frozen=True, slots=True)
class ReactionStep(_Canonical):
    name: str
    reactants: tuple[tuple[str, int], ...]
    products: tuple[tuple[str, int], ...]
    rate_law: Literal["butler_volmer", "mass_action_surface"]
    param_names: tuple[str, ...]
    reversible: bool = True

    def __post_init__(self):
        _entries(self, "reactants", "products")
        _tuples(self, "param_names")

    def reactant_map(self) -> Mapping[str, int]:
        return items_view(self.reactants)

    def product_map(self) -> Mapping[str, int]:
        return items_view(self.products)


ScaleLayer = Literal["electronic_dft", "elementary_surface", "microkinetic_network", "reactor_continuum"]
_SourceKind = Literal["derived_theorem", "modeling_assumption", "conservation_law"]
_ParameterBasis = Literal["literature", "fitted", "assumed"]


def _require_text(*values: str) -> None:
    if not all(isinstance(value, str) and value.strip() for value in values):
        raise ValueError("Expected nonempty text")


@dataclass(frozen=True, slots=True)
class AssumedConstraint(_Canonical):
    constraint_id: str
    description: str
    source_kind: _SourceKind
    reference: str

    def __post_init__(self):
        _require_text(self.constraint_id, self.description, self.source_kind, self.reference)
        if self.source_kind not in get_args(_SourceKind):
            raise ValueError(f"Unknown constraint source: {self.source_kind!r}")


@dataclass(frozen=True, slots=True)
class CalibratedParameterSpec(_Canonical):
    parameter: str
    unit: str
    basis: _ParameterBasis
    provenance: str
    lower: Fraction | None = None
    upper: Fraction | None = None

    def __post_init__(self):
        _require_text(self.parameter, self.unit, self.basis, self.provenance)
        if self.basis not in get_args(_ParameterBasis):
            raise ValueError(f"Unknown calibration basis: {self.basis!r}")
        for name in ("lower", "upper"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _fraction(value))
        if self.lower is not None and self.upper is not None and self.lower > self.upper:
            raise ValueError(f"Reversed calibration interval for {self.parameter}")


def assumed_parameters(parameters: Iterable[tuple[str, Dimension7D]]) -> tuple[CalibratedParameterSpec, ...]:
    return tuple(CalibratedParameterSpec(name, dimension_to_si_unit(dim), "assumed",
                                         "Nominal input to the illustrative mechanism.")
                 for name, dim in parameters)


SURFACE_PROJECTION = AssumedConstraint(
    "H0_surface_projection_reservoir",
    "Only surface species are dynamic places; external species have fixed chemical potentials at each condition.",
    "modeling_assumption", "Surface projection of the mechanism stoichiometry",
)
MEAN_FIELD_COVERAGE = AssumedConstraint(
    "H1_mean_field_coverage", "Site fractions describe a homogeneous surface with uncorrelated occupation.",
    "modeling_assumption", "Mean-field surface rate equations",
)
BV_RATIO = AssumedConstraint(
    "H2_butler_volmer_ratio", "The ratio of paired BV rates has the exponential driving factor.",
    "derived_theorem", "ChemPaperLib.Electrochemistry.bv_ratio",
)


@dataclass(frozen=True, slots=True)
class MechanismNode(_Canonical):
    node_id: str
    label: str
    kind: Literal["drive", "elementary_step", "network"]
    inputs: tuple[Port, ...]
    outputs: tuple[Port, ...]
    reactions: tuple[ReactionStep, ...]
    metadata: tuple[tuple[str, str], ...] = ()
    scale_layer: ScaleLayer = "elementary_surface"
    derived_constraints: tuple[AssumedConstraint, ...] = ()
    calibrated_params: tuple[CalibratedParameterSpec, ...] = ()

    def __post_init__(self):
        _tuples(self, "inputs", "outputs", "reactions", "derived_constraints", "calibrated_params")
        _entries(self, "metadata")
        if self.scale_layer not in get_args(ScaleLayer):
            raise ValueError(f"Unknown scale layer: {self.scale_layer!r}")

    def metadata_map(self) -> Mapping[str, str]:
        return items_view(self.metadata)


@dataclass(frozen=True, slots=True)
class Wire(_Canonical):
    source_node: str
    source_port: str
    target_node: str
    target_port: str
    carrier: str


@dataclass(frozen=True, slots=True)
class Lineage(_Canonical):
    operator: Literal["parent", "addition", "substitution", "crossover"]
    parents: tuple[str, ...]
    summary: str

    def __post_init__(self):
        _tuples(self, "parents")


@dataclass(frozen=True, slots=True)
class KineticModelSpec(_Canonical):
    family: Literal["her_surface"]
    has_volmer: bool
    has_heyrovsky: bool
    has_tafel: bool
    kV0: Fraction
    kmV0: Fraction
    kH0: Fraction
    kmH0: Fraction
    kT: Fraction
    kmT: Fraction
    alpha_V: Fraction
    alpha_H: Fraction
    f_factor: Fraction
    eta: Fraction
    reversible: bool = True

    def __post_init__(self):
        for name in ("kV0", "kmV0", "kH0", "kmH0", "kT", "kmT", "alpha_V", "alpha_H",
                     "f_factor", "eta"):
            object.__setattr__(self, name, _fraction(getattr(self, name)))

    def effective_rates(
        self, eta_override: Fraction | None = None,
    ) -> tuple[float, float, float, float, float, float]:
        eta = self.eta if eta_override is None else _fraction(eta_override)
        drive = -self.f_factor * eta

        def bv(forward, reverse, alpha):
            k = float(forward) * math.exp(float(alpha * drive)) if forward else 0.0
            km = float(reverse) * math.exp(float((alpha - 1) * drive)) if self.reversible and reverse else 0.0
            return k, km

        kv, kmv = bv(self.kV0, self.kmV0, self.alpha_V) if self.has_volmer else (0.0, 0.0)
        kh, kmh = bv(self.kH0, self.kmH0, self.alpha_H) if self.has_heyrovsky else (0.0, 0.0)
        kt = float(self.kT) if self.has_tafel else 0.0
        kmt = float(self.kmT) if self.has_tafel and self.reversible else 0.0
        return kv, kmv, kh, kmh, kt, kmt

    def _fluxes(self, vac: float, h: float, eta: Fraction | None) -> tuple[float, float, float]:
        kv, kmv, kh, kmh, kt, kmt = self.effective_rates(eta)
        return kv * vac - kmv * h, kh * h - kmh * vac, kt * h**2 - kmt * vac**2

    def surface_rhs_2d(self, theta_vac: float, theta_h: float, *,
                       eta_override: Fraction | None = None, rhs_sign: int = 1) -> tuple[float, float]:
        jv, jh, jt = self._fluxes(theta_vac, theta_h, eta_override)
        dh = rhs_sign * (jv - jh - 2 * jt)
        return -dh, dh

    def net_current(self, theta_vac: float, theta_h: float, *,
                    eta_override: Fraction | None = None) -> float:
        jv, jh, _ = self._fluxes(theta_vac, theta_h, eta_override)
        return jv + jh

    def analytic_steady(self, eta_override: Fraction | None = None) -> tuple[float, float, float]:
        kv, kmv, kh, kmh, kt, kmt = self.effective_rates(eta_override)
        a, b = kv + kmh, kmv + kh
        c, d = a + 2 * kmt, b + 2 * kt
        if c == d == 0:
            raise ValueError("no isolated steady coverage for a surface with zero rates")
        # 2c + (b-a) = a + b + 4 kmt avoids subtracting similarly sized rates.
        denominator = a + b + 4 * kmt + math.hypot(b - a, 2 * math.sqrt(c) * math.sqrt(d))
        h = 2 * c / denominator if c else 0.0
        current = self.net_current(1 - h, h, eta_override=eta_override)
        gamma = a + b + 4 * kmt * (1 - h) + 4 * kt * h
        return h, current, gamma


@dataclass(frozen=True, slots=True)
class OERKineticSpec(_Canonical):
    family: Literal["oer_surface"] = "oer_surface"
    E0: Fraction = Fraction(123, 100)
    R_gas: Fraction = Fraction(8314, 1000)
    T_temp: Fraction = Fraction(298)
    n_electrons: int = 4
    F_faraday: Fraction = Fraction(96485)
    Q_quotient: Fraction = Fraction(1)
    E_app: Fraction = Fraction(128, 100)
    A_fwd: tuple[Fraction, ...] = (Fraction(10**6),) * 4
    Ea_fwd: tuple[Fraction, ...] = tuple(map(Fraction, (35000, 38000, 40000, 37000)))
    A_rev: tuple[Fraction, ...] = (Fraction(10**6),) * 4
    Ea_rev: tuple[Fraction, ...] = tuple(map(Fraction, (38000, 37000, 35000, 40000)))
    alpha: tuple[Fraction, ...] = (Fraction(1, 2),) * 4

    def __post_init__(self):
        if self.family != "oer_surface" or type(self.n_electrons) is not int:
            raise ValueError("Expected oer_surface with an integer electron count")
        for name in ("E0", "R_gas", "T_temp", "F_faraday", "Q_quotient", "E_app"):
            object.__setattr__(self, name, _fraction(getattr(self, name)))
        for name in ("A_fwd", "Ea_fwd", "A_rev", "Ea_rev", "alpha"):
            values = tuple(_fraction(v) for v in getattr(self, name))
            if len(values) != 4:
                raise ValueError(f"{name} requires one value for each of four steps")
            object.__setattr__(self, name, values)

    def nernst_potential(self) -> float:
        slope = self.R_gas * self.T_temp / (self.n_electrons * self.F_faraday)
        return float(self.E0) - float(slope) * math.log(self.Q_quotient)

    def overpotential(self, e_app_override=None) -> float:
        applied = self.E_app if e_app_override is None else e_app_override
        return float(applied) - self.nernst_potential()

    def effective_rates(self, e_app_override=None) -> tuple[tuple[float, ...], tuple[float, ...]]:
        rt = float(self.R_gas * self.T_temp)
        drive = float(self.F_faraday) * self.overpotential(e_app_override) / rt
        forward = tuple(float(a) * math.exp(-float(ea) / rt + float(alpha) * drive)
                        for a, ea, alpha in zip(self.A_fwd, self.Ea_fwd, self.alpha))
        reverse = tuple(float(a) * math.exp(-float(ea) / rt - float(1 - alpha) * drive)
                        for a, ea, alpha in zip(self.A_rev, self.Ea_rev, self.alpha))
        return forward, reverse

    def is_wegscheider_balanced(self) -> bool:
        return (math.prod(self.A_fwd) == math.prod(self.A_rev)
                and sum(self.Ea_fwd) == sum(self.Ea_rev))

    def _edge_fluxes(self, theta, e_app_override):
        if len(theta) != 4:
            raise ValueError("The OER cycle requires four coverages")
        u, v = self.effective_rates(e_app_override)
        return tuple(u[i] * theta[i] - v[i] * theta[(i + 1) % 4] for i in range(4))

    def surface_rhs_4d(self, theta, *, e_app_override=None,
                       rhs_sign=1) -> tuple[float, float, float, float]:
        flux = self._edge_fluxes(theta, e_app_override)
        return tuple(rhs_sign * (flux[i - 1] - flux[i]) for i in range(4))

    def net_current(self, theta, *, e_app_override=None) -> float:
        return math.fsum(self._edge_fluxes(theta, e_app_override))

    def analytic_steady(self, e_app_override=None) -> tuple[tuple[float, ...], float, float, float]:
        import numpy as np

        u, v = self.effective_rates(e_app_override)
        scale = max(*u, *v)
        u = tuple(rate / scale for rate in u)
        v = tuple(rate / scale for rate in v)
        weights = []
        jacobian = np.zeros((4, 4))
        for i in range(4):
            j, k, m = (i + 1) % 4, (i + 2) % 4, (i + 3) % 4
            weights.append(u[j] * u[k] * u[m] + v[i] * u[k] * u[m]
                           + v[i] * v[j] * u[m] + v[i] * v[j] * v[k])
            jacobian[i, i] = -u[i] - v[i - 1]
            jacobian[i, i - 1] = u[i - 1]
            jacobian[i, j] = v[i]
        total = math.fsum(weights)
        # For balanced parameters, log(prod(u)/prod(v)) = 4 F eta / RT.
        # expm1 retains the small difference between large one-way fluxes near equilibrium.
        if self.is_wegscheider_balanced():
            affinity = float(4 * self.F_faraday / (self.R_gas * self.T_temp)) * self.overpotential(e_app_override)
            if affinity >= 0:
                difference = -math.prod(u) * math.expm1(-affinity)
            else:
                difference = math.prod(v) * math.expm1(affinity)
        else:
            difference = math.prod(u) - math.prod(v)
        flux = scale * (difference / total)
        # Restrict the Jacobian to sum(theta) = const, eliminating the conserved mode.
        tangent = jacobian[:3, :3] - jacobian[:3, 3:4]
        gamma = scale * float(min(abs(np.linalg.eigvals(tangent).real)))
        return tuple(w / total for w in weights), flux, 4.0 * flux, gamma


@dataclass(frozen=True, slots=True)
class ReactorKineticSpec(_Canonical):
    family: Literal["catalytic_reactor"] = "catalytic_reactor"
    A0: Fraction = Fraction(10**6)
    Ea: Fraction = Fraction(45000)
    R_gas: Fraction = Fraction(8314, 1000)
    T_temp: Fraction = Fraction(450)
    K_A: Fraction = Fraction(2)
    K_I: Fraction = Fraction(1)
    p_A: Fraction = Fraction(1)
    p_I: Fraction = Fraction(1, 2)
    p_ref: Fraction = Fraction(1)
    conversion_X: Fraction = Fraction(4, 5)
    n_cstr_stages: int = 3
    semenov_psi: Fraction = Fraction(3, 10)

    def __post_init__(self):
        if self.family != "catalytic_reactor":
            raise ValueError("Expected catalytic_reactor family")
        if type(self.n_cstr_stages) is not int or self.n_cstr_stages < 1:
            raise ValueError("Expected a positive integer number of reactor stages")
        for field in fields(self):
            if field.name not in ("family", "n_cstr_stages"):
                object.__setattr__(self, field.name, _fraction(getattr(self, field.name)))

    def thermal_regime(self, crit_tol: float = 1e-12) -> Literal["safe", "critical", "runaway"]:
        margin = math.exp(-1.0) - float(self.semenov_psi)
        if abs(margin) <= crit_tol:
            return "critical"
        return "safe" if margin > 0 else "runaway"

    def analytic_metrics(self) -> dict[str, float | str]:
        k_surf = float(self.A0) * math.exp(-float(self.Ea / (self.R_gas * self.T_temp)))
        ads_a, ads_i = self.K_A * self.p_A, self.K_I * self.p_I
        denominator = 1 + ads_a + ads_i
        k_eff = k_surf * float(self.K_A * self.p_ref / denominator)
        if self.conversion_X <= Fraction(1, 2):
            log_ratio = -math.log1p(-float(self.conversion_X))
        else:
            log_ratio = -math.log(1 - self.conversion_X)
        stages = self.n_cstr_stages
        critical = math.exp(-1.0)
        return {
            "k_surf": k_surf, "theta_A": float(ads_a / denominator),
            "theta_I": float(ads_i / denominator), "theta_vac": float(1 / denominator),
            "k_eff": k_eff, "tau_pfr": log_ratio / k_eff,
            "tau_ncstr": stages * math.expm1(log_ratio / stages) / k_eff,
            "semenov_crit": critical, "thermal_margin": critical - float(self.semenov_psi),
            "thermal_regime": self.thermal_regime(),
        }


def _nh3_fractions(spec, family):
    if spec.family != family:
        raise ValueError(f"Expected {family} family")
    _require_text(spec.mechanism_kind, spec.site_pool_layout)
    for f in fields(spec):
        if f.type == "Fraction":
            object.__setattr__(spec, f.name, _fraction(getattr(spec, f.name)))


@dataclass(frozen=True, slots=True)
class NH3ThermalKineticSpec(_Canonical):
    """Pressures in Pa, equilibrium constants on a 1 bar activity basis."""
    family: Literal["nh3_thermal"] = "nh3_thermal"
    mechanism_kind: str = "NH3_PureDissociative"
    site_pool_layout: str = "single_metal"
    branch: str = "direct_split"
    vacancy_pinned: bool = False
    vacancy_order: int = 1
    use_pr: bool = False
    weak_nitrogen: bool = False
    R_gas: Fraction = Fraction("8.314462618")
    T_temp: Fraction = Fraction(673)
    p_N2: Fraction = Fraction(100000)
    p_H2: Fraction = Fraction(100000)
    p_NH3: Fraction = Fraction(10000)
    kij: tuple[Fraction, ...] = (Fraction(0),)*3
    K_H: Fraction = Fraction(1)
    a_HH: Fraction = Fraction(4)
    a_TS: Fraction = Fraction(4)
    A: Fraction = Fraction(15, 2000000)
    Ea: Fraction = Fraction(0)
    A_parallel: Fraction = Fraction(1, 1000000)
    Ea_parallel: Fraction = Fraction(0)
    A_hyd: Fraction = Fraction(1)
    Ea_hyd: Fraction = Fraction(0)
    c_g: Fraction = Fraction(1, 8)
    K_N2: Fraction = Fraction(1, 100)
    K_NNH: Fraction = Fraction(1, 100)
    K_NNH2: Fraction = Fraction(1, 100)
    K_N2H2: Fraction = Fraction(1, 100)
    K_V: Fraction = Fraction(1, 20)
    K_cage: Fraction = Fraction(1)
    K_N: Fraction = Fraction(1, 100)
    K_NH3: Fraction = Fraction(1)
    phi_V0: Fraction = Fraction(1, 10)
    eta_esc: Fraction = Fraction(1)
    exchange_time: Fraction = Fraction(3600)
    n15_feed: Fraction = Fraction(1)
    zpe_shift: Fraction = Fraction(0)
    K_H_over_K_D: Fraction = Fraction(1)

    def __post_init__(self):
        _nh3_fractions(self, "nh3_thermal")
        if type(self.vacancy_order) is not int or self.vacancy_order not in (1, 2):
            raise ValueError("vacancy_order must be 1 or 2")
        if any(type(x) is not bool for x in (self.use_pr, self.weak_nitrogen, self.vacancy_pinned)):
            raise TypeError("boolean mode switches required")
        if self.branch not in ("direct_split", "distal_m1"):
            raise ValueError("unknown MvK branch")
        if self.vacancy_pinned != (self.mechanism_kind == "NH3_MvK_PreReduced_Transient"):
            raise ValueError("only the pre-reduced mode has pinned vacancies")
        object.__setattr__(self, "kij", tuple(map(_fraction, self.kij)))
        if len(self.kij) != 3:
            raise ValueError("expected three symmetric binary interaction coefficients")


@dataclass(frozen=True, slots=True)
class NH3ElectroKineticSpec(_Canonical):
    """Cathodic current magnitudes, potentials in V and areal fluxes in mol/m²/s."""
    family: Literal["nh3_electro"] = "nh3_electro"
    mechanism_kind: str = "NH3_Aqueous_CHE_Associative"
    site_pool_layout: str = "aqueous_che"
    T_temp: Fraction = Fraction(298)
    R_gas: Fraction = Fraction("8.314462618")
    F_faraday: Fraction = Fraction(96485)
    U: Fraction = Fraction(0)
    U_eq_bulk: Fraction = Fraction(0)
    E_N: Fraction = Fraction(0)
    E_H: Fraction = Fraction(0)
    a_N2: Fraction = Fraction(1)
    c_H: Fraction = Fraction(1)
    c_SEI: Fraction = Fraction(1, 100)
    a_Li: Fraction = Fraction(1, 10)
    alpha_N: Fraction = Fraction(1, 2)
    alpha_H: Fraction = Fraction(1, 2)
    k_N: Fraction = Fraction(1, 1000000)
    k_H: Fraction = Fraction(1, 1000000)
    k_alloy: Fraction = Fraction(1, 1000000)
    n_coeff: Fraction = Fraction(1)
    h_coeff: Fraction = Fraction(1)
    eta_loss: Fraction = Fraction(2, 25)
    r_LiH: Fraction = Fraction(0)
    lambda_LiH: Fraction = Fraction(1)
    duration: Fraction = Fraction(3600)
    area: Fraction = Fraction(1, 10000)
    solution_mass: Fraction = Fraction(1, 100)

    def __post_init__(self):
        _nh3_fractions(self, "nh3_electro")


KineticSpec = (KineticModelSpec | OERKineticSpec | ReactorKineticSpec
               | NH3ThermalKineticSpec | NH3ElectroKineticSpec)


def spec_parameters(spec: KineticSpec) -> tuple[tuple[str, Fraction], ...]:
    params = {}
    for field in fields(spec):
        value = getattr(spec, field.name)
        if isinstance(value, Fraction) or type(value) is int:
            params[field.name] = Fraction(value)
        elif isinstance(value, tuple) and all(isinstance(v, Fraction) for v in value):
            params.update((f"{field.name}_{i}", v) for i, v in enumerate(value))
    return frozen_items(params)


def spec_with_updates(spec: KineticSpec, updates: Mapping[str, Fraction]) -> KineticSpec:
    changes = {}
    remaining = dict(updates)
    for field in fields(spec):
        name = field.name
        value = getattr(spec, name)
        if isinstance(value, tuple) and all(isinstance(v, Fraction) for v in value):
            changes[name] = tuple(_fraction(remaining.pop(f"{name}_{i}", v)) for i, v in enumerate(value))
        elif name in remaining:
            updated = remaining.pop(name)
            if isinstance(value, bool) and type(updated) is bool:
                changes[name] = updated
            elif type(value) is int:
                exact = _fraction(updated)
                if exact.denominator != 1:
                    raise ValueError(f"{name} requires an integer")
                changes[name] = int(exact)
            elif isinstance(value, Fraction):
                changes[name] = _fraction(updated)
            else:
                raise ValueError(f"Invalid update to {name}")
    if remaining:
        raise ValueError(f"Unknown kinetic parameters: {sorted(remaining)}")
    result = replace(spec, **changes)
    if isinstance(result, OERKineticSpec) and not result.is_wegscheider_balanced():
        raise ValueError("Updated rates violate Wegscheider balance")
    return result


@dataclass(frozen=True, slots=True)
class MechanismGraph(_Canonical):
    name: str
    species: tuple[Species, ...]
    nodes: tuple[MechanismNode, ...]
    wires: tuple[Wire, ...]
    surface_species: tuple[str, ...]
    parameters: tuple[tuple[str, Fraction], ...]
    parameter_bounds: tuple[tuple[str, LinearBound], ...]
    kinetic_spec: KineticSpec
    lineage: Lineage

    def __post_init__(self):
        if not isinstance(self.kinetic_spec, KineticSpec):
            raise TypeError("Expected a supported kinetic specification")
        _tuples(self, "species", "nodes", "wires", "surface_species")
        _entries(self, "parameters", "parameter_bounds")
        object.__setattr__(self, "parameters", tuple((k, _fraction(v)) for k, v in self.parameters))

    def species_map(self) -> Mapping[str, Species]:
        return MappingProxyType({s.name: s for s in self.species})

    def node_map(self) -> Mapping[str, MechanismNode]:
        return MappingProxyType({n.node_id: n for n in self.nodes})

    def param_map(self) -> Mapping[str, Fraction]:
        return items_view(self.parameters)

    def bound_map(self) -> Mapping[str, LinearBound]:
        return items_view(self.parameter_bounds)

    def all_reactions(self) -> tuple[ReactionStep, ...]:
        return tuple(reaction for node in self.nodes for reaction in node.reactions)


OPERATING_CONDITION_PARAMS = MappingProxyType({
    "nh3_thermal": ("T_temp", "p_N2", "p_H2", "p_NH3", "exchange_time", "n15_feed"),
    "nh3_electro": ("T_temp", "U", "a_N2", "c_H", "c_SEI", "duration", "area", "solution_mass"),
    "her_surface": ("eta",),
    "oer_surface": ("E_app", "T_temp", "Q_quotient"),
    "catalytic_reactor": ("T_temp", "p_A", "p_I", "conversion_X", "n_cstr_stages", "semenov_psi"),
})


def structural_sha256(graph: MechanismGraph) -> str:
    """Identify the declared topology independently of continuous kinetics and conditions."""
    spec = graph.kinetic_spec
    switches = ()
    if isinstance(spec, KineticModelSpec):
        switches = (spec.has_volmer, spec.has_heyrovsky, spec.has_tafel, spec.reversible)
    elif isinstance(spec, OERKineticSpec):
        switches = (spec.n_electrons,)
    elif isinstance(spec, NH3ThermalKineticSpec):
        switches = (spec.mechanism_kind, spec.site_pool_layout, spec.branch, spec.vacancy_pinned,
                    spec.vacancy_order, spec.use_pr, spec.weak_nitrogen)
    elif isinstance(spec, NH3ElectroKineticSpec):
        switches = (spec.mechanism_kind, spec.site_pool_layout)
    nodes = []
    for node in graph.nodes:
        item = {key: getattr(node, key) for key in (
            "node_id", "label", "kind", "inputs", "outputs", "reactions", "scale_layer", "derived_constraints",
        )}
        item["calibrated_param_schema"] = tuple((p.parameter, p.unit) for p in node.calibrated_params)
        nodes.append(item)
    payload = dict(family=spec.family, species=graph.species, nodes=nodes, wires=graph.wires,
                   surface_species=graph.surface_species, discrete_switches=switches)
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def collect_multiscale_assumptions(graph: MechanismGraph) -> dict:
    """Return JSON-ready records keyed by their originating node."""
    constraints = []
    parameters = []
    for node in sorted(graph.nodes, key=lambda n: n.node_id):
        for constraint in sorted(node.derived_constraints, key=lambda c: c.constraint_id):
            constraints.append(dict(node_id=node.node_id, **_json_default(constraint)))
        for param in sorted(node.calibrated_params, key=lambda p: p.parameter):
            record = dict(node_id=node.node_id, **_json_default(param))
            for key in ("lower", "upper"):
                if record[key] is not None:
                    record[key] = str(record[key])
            parameters.append(record)
    return dict(scale_layers=list(dict.fromkeys(n.scale_layer for n in graph.nodes)),
                derived_constraints=constraints, calibrated_params=parameters)


_THEOREM_NAMES = (
    "element_charge_balanced", "port_dimensions_consistent", "bv_rates_positive_and_ratio",
    "simplex_inward_boundary", "steady_state_in_simplex_and_root",
    "her_surface_site_conservation", "her_surface_cycle_realizable",
)


def required_theorems_for_mechanism(graph: MechanismGraph) -> tuple[tuple[str, str], ...]:
    families = {
        "nh3_thermal": (
            "nh3_thermal_element_site_balanced", "nh3_thermal_port_dimensions_consistent",
            "nh3_thermal_arrhenius_fugacity_pos", "nh3_thermal_frumkin_monotone_and_simplex",
            "nh3_thermal_surface_site_conservation", "nh3_thermal_ammonia_main_cycle_realizable",
            "nh3_thermal_mechanism_structural_law",
        ),
        "nh3_electro": (
            "nh3_electro_element_charge_balanced", "nh3_electro_port_dimensions_consistent",
            "nh3_electro_nernst_bv_pos", "nh3_electro_simplex_and_fe_range",
            "nh3_electro_surface_site_conservation", "nh3_electro_ammonia_main_cycle_realizable",
            "nh3_electro_mechanism_structural_law",
        ),
        "her_surface": _THEOREM_NAMES,
        "oer_surface": (
            "oer_element_charge_balanced", "oer_port_dimensions_consistent",
            "oer_nernst_arrhenius_bv_pos", "oer_king_altman_simplex_and_steady",
            "oer_equilibrium_zero_flux", "oer_surface_site_conservation",
            "oer_open_network_composition_and_cycle",
        ),
        "catalytic_reactor": (
            "reactor_element_site_balanced", "reactor_port_dimensions_consistent",
            "reactor_arrhenius_langmuir_bounds", "reactor_pfr_beats_ncstr",
            "reactor_semenov_runaway_boundary", "reactor_surface_site_conservation_and_cycle",
            "reactor_wiring_reachability",
        ),
    }
    if graph.kinetic_spec.family not in families:
        raise ValueError(f"unsupported mechanism family: {graph.kinetic_spec.family!r}")
    return tuple((name, f"{name}_stmt") for name in families[graph.kinetic_spec.family])


def certificate_module_prefix(graph: MechanismGraph) -> str:
    return f"M{graph.canonical_sha256()[:12]}"


def candidate_artifact_dirname(graph: MechanismGraph) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", graph.name).strip("_-")[:240] or "candidate"
    return f"{slug}_{graph.canonical_sha256()[:12]}"


STATUS_PASS = "PASS"
STATUS_SCREEN_FEASIBLE = "linear_relaxation_feasible"
STATUS_SCREEN_REJECTED = "rejected_by_screen"
STATUS_CERT_VERIFIED = "certificate_verified"
STATUS_CERT_PREFLIGHT_FAILED = "rejected_by_preflight"
STATUS_CERT_GRAPH_FINGERPRINT = "rejected_by_graph_fingerprint"
STATUS_CERT_MISSING_THEOREM = "rejected_by_missing_theorem"
STATUS_CERT_HASH_LOCK = "rejected_by_hash_lock"
STATUS_CERT_LEAN_COMPILE = "rejected_by_lean_compile"
STATUS_CERT_FORBIDDEN_STATEMENT_DECL = "rejected_by_forbidden_statement_decl"
STATUS_CERT_TYPE_BINDING = "rejected_by_type_binding"
STATUS_CERT_AXIOM_AUDIT = "rejected_by_axiom_audit"
STATUS_SIM_PASSED = "simulation_passed"
STATUS_SIM_REJECTED = "rejected_by_simulation"
STATUS_REPAIR_VERIFIED = "repaired_verified"
STATUS_REPAIR_EXHAUSTED = "repair_exhausted"
STATUS_REPAIR_TAMPER_REJECTED = "rejected_statement_tamper"

CHECK_SCREEN_PORT_TYPE = "screen:port_type"
CHECK_SCREEN_STOICHIOMETRY = "screen:stoichiometry"
CHECK_SCREEN_SIMPLEX_STRUCTURE = "screen:simplex_structure"
CHECK_SCREEN_PARAM_BOUNDS = "screen:param_bounds"
CHECK_SCREEN_Z3_LINEAR_FEASIBILITY = "screen:z3_linear_feasibility"
CHECK_STOICHIOMETRY = CHECK_SCREEN_STOICHIOMETRY
CHECK_PARAM_BOUNDS = CHECK_SCREEN_PARAM_BOUNDS
CHECK_CERT_PREFLIGHT = "certificate:preflight"
CHECK_CERT_GRAPH_FINGERPRINT = "certificate:graph_fingerprint_mismatch"
CHECK_CERT_REQUIRED_THEOREM_MISSING = "certificate:required_theorem_missing"
CHECK_CERT_STATEMENT_HASH_MISMATCH = "certificate:statement_hash_mismatch"
CHECK_CERT_COMPILE_FAILED = "certificate:compile_failed"
CHECK_CERT_FORBIDDEN_STATEMENT_DECL = "certificate:forbidden_statement_decl"
CHECK_CERT_TYPE_BINDING_MISMATCH = "certificate:type_binding_mismatch"
CHECK_CERT_AXIOM_AUDIT_FAILED = "certificate:axiom_audit_failed"
CHECK_SIM_ANALYTIC_ANCHOR = "simulate:analytic_anchor"
CHECK_SIM_SIMPLEX_INVARIANCE = "simulate:simplex_invariance"
CHECK_SIM_STEADY_STATE_MISMATCH = "simulate:steady_state_mismatch"
CHECK_SIM_MULTI_INIT_CONVERGENCE = "simulate:multi_init_convergence"


@dataclass(frozen=True, slots=True)
class CheckResult(_Canonical):
    check_id: str
    passed: bool
    message: str
    details: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        _entries(self, "details")

    def details_map(self) -> Mapping[str, str]:
        return items_view(self.details)


@dataclass(frozen=True, slots=True)
class ScreenReport(_Canonical):
    status: str
    failed_check_id: str | None
    checks: tuple[CheckResult, ...]
    counterexample: str | None = None

    def __post_init__(self):
        _tuples(self, "checks")


@dataclass(frozen=True, slots=True)
class VerificationResult(_Canonical):
    status: str
    failed_check_id: str | None
    checks: tuple[CheckResult, ...]
    statement_sha256: str
    graph_sha256: str
    canonical_regeneration_verified: bool
    verified_theorems: tuple[str, ...]
    axioms_by_theorem: tuple[tuple[str, tuple[str, ...]], ...]
    formalchem_commit: str | None
    formalchem_dirty: bool | None
    elapsed_sec: float

    def __post_init__(self):
        _tuples(self, "checks", "verified_theorems")
        entries = frozen_items(self.axioms_by_theorem)
        object.__setattr__(self, "axioms_by_theorem", tuple((k, tuple(v)) for k, v in entries))
        if self.status == STATUS_CERT_VERIFIED and not self.canonical_regeneration_verified:
            raise ValueError("certificate_verified requires canonical statement regeneration")

    def axiom_map(self) -> Mapping[str, tuple[str, ...]]:
        return items_view(self.axioms_by_theorem)


@dataclass(frozen=True, slots=True)
class SimulationTrajectoryResult(_Canonical):
    initial_theta_h: float
    final_theta_vac: float
    final_theta_h: float
    min_coverage: float
    max_simplex_sum_err: float
    steady_theta_err: float
    steady_current_err: float
    nfev: int
    njev: int
    tightened_retry: bool


@dataclass(frozen=True, slots=True)
class SimulationResult(_Canonical):
    status: str
    failed_check_id: str | None
    checks: tuple[CheckResult, ...]
    predicted_theta_h: float
    predicted_current: float
    gamma_est: float
    t_end: float
    trajectories: tuple[SimulationTrajectoryResult, ...]
    extra_metrics: tuple[tuple[str, float], ...] = ()

    def __post_init__(self):
        _tuples(self, "checks", "trajectories")
        _entries(self, "extra_metrics")


@dataclass(frozen=True, slots=True)
class DiagramArtifacts(_Canonical):
    json_text: str
    dot_text: str
    svg_text: str


@dataclass(frozen=True, slots=True)
class RepairAttemptRecord(_Canonical):
    attempt: int
    proof_sha256: str
    statement_sha256_unchanged: bool
    manifest_sha256_unchanged: bool
    verification_status: str
    failed_check_id: str | None
    diagnostic_excerpt: str


@dataclass(frozen=True, slots=True)
class RepairReport(_Canonical):
    status: str
    statement_sha256: str
    attempts: tuple[RepairAttemptRecord, ...]
    final_verification: VerificationResult

    def __post_init__(self):
        _tuples(self, "attempts")


@dataclass(frozen=True, slots=True)
class DiscoveryCandidate(_Canonical):
    name: str
    family: str
    operator: str
    parents: tuple[str, ...]
    graph_sha256: str
    screen_status: str
    cert_status: str | None
    sim_status: str | None
    objectives: tuple[tuple[str, float], ...]
    pareto_optimal: bool

    def __post_init__(self):
        _tuples(self, "parents")
        _entries(self, "objectives")


@dataclass(frozen=True, slots=True)
class DiscoveryReport(_Canonical):
    family: str
    total_generated: int
    pruned_by_screen: int
    cert_verified_count: int
    sim_passed_count: int
    primary_key: str
    objective_directions: tuple[tuple[str, Literal["maximize", "minimize"]], ...]
    candidates: tuple[DiscoveryCandidate, ...]
    pareto_front: tuple[str, ...]

    def __post_init__(self):
        _tuples(self, "candidates", "pareto_front")
        _entries(self, "objective_directions")


@dataclass(frozen=True, slots=True)
class EmpiricalCandidateStatus(_Canonical):
    mechanism_ref_id: str
    status: Literal[
        "falsified_hard_bound", "inconsistent_at_coverage", "claimed_falsified_unverified",
        "consistent", "not_evaluated",
    ]
    cert_status: str | None = None


@dataclass(frozen=True, slots=True)
class EmpiricalDiscoveryOverlay(_Canonical):
    family: str
    source_schema: str
    # Condition name -> frozen {lower, upper, unit} entries from the Lab contract.
    witness_conditions: tuple[tuple[str, tuple[tuple[str, str], ...]], ...]
    candidate_statuses: tuple[EmpiricalCandidateStatus, ...]
    falsified_hard_bound_ids: tuple[str, ...]
    inconsistent_at_coverage_ids: tuple[str, ...]
    claimed_unverified_ids: tuple[str, ...]
    surviving_ids: tuple[str, ...]
    certificates_untouched: bool = True

    def __post_init__(self):
        object.__setattr__(self, "witness_conditions", tuple(
            (key, frozen_items(interval)) for key, interval in frozen_items(self.witness_conditions)
        ))
        _tuples(self, "candidate_statuses", "falsified_hard_bound_ids", "inconsistent_at_coverage_ids",
                "claimed_unverified_ids", "surviving_ids")
