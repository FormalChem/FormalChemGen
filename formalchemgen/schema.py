"""Immutable contracts shared by mechanism construction, screening and verification."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields, is_dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Literal, TypeVar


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
        return json.dumps(self, default=_json_default, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False)

    def canonical_sha256(self) -> str:
        return hashlib.sha256(self.to_canonical_json().encode("utf-8")).hexdigest()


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


@dataclass(frozen=True, slots=True)
class MechanismNode(_Canonical):
    node_id: str
    label: str
    kind: Literal["drive", "elementary_step", "network"]
    inputs: tuple[Port, ...]
    outputs: tuple[Port, ...]
    reactions: tuple[ReactionStep, ...]
    metadata: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        _tuples(self, "inputs", "outputs", "reactions")
        _entries(self, "metadata")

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
class MechanismGraph(_Canonical):
    name: str
    species: tuple[Species, ...]
    nodes: tuple[MechanismNode, ...]
    wires: tuple[Wire, ...]
    surface_species: tuple[str, ...]
    parameters: tuple[tuple[str, Fraction], ...]
    parameter_bounds: tuple[tuple[str, LinearBound], ...]
    kinetic_spec: KineticModelSpec
    lineage: Lineage

    def __post_init__(self):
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


_THEOREM_NAMES = (
    "element_charge_balanced", "port_dimensions_consistent", "bv_rates_positive_and_ratio",
    "simplex_inward_boundary", "steady_state_in_simplex_and_root",
)


def required_theorems_for_mechanism(graph: MechanismGraph) -> tuple[tuple[str, str], ...]:
    if graph.kinetic_spec.family != "her_surface":
        raise ValueError(f"unsupported mechanism family: {graph.kinetic_spec.family!r}")
    return tuple((name, f"{name}_stmt") for name in _THEOREM_NAMES)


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

CHECK_SCREEN_PORT_TYPE = "screen:port_type"
CHECK_SCREEN_STOICHIOMETRY = "screen:stoichiometry"
CHECK_SCREEN_SIMPLEX_STRUCTURE = "screen:simplex_structure"
CHECK_SCREEN_PARAM_BOUNDS = "screen:param_bounds"
CHECK_SCREEN_Z3_LINEAR_FEASIBILITY = "screen:z3_linear_feasibility"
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

    def __post_init__(self):
        _tuples(self, "checks", "trajectories")


@dataclass(frozen=True, slots=True)
class DiagramArtifacts(_Canonical):
    json_text: str
    dot_text: str
    svg_text: str
