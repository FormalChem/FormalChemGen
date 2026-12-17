"""Exact model declarations. Monotonicity and inverse maps are model assumptions."""
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields
from fractions import Fraction

from .canonical import CanonicalMixin, freeze_as, frozen_items, items_view, to_fraction
from .intervals import RatInterval


class _Record(CanonicalMixin):
    def __post_init__(self):
        for f in fields(self):
            object.__setattr__(self, f.name, freeze_as(f.type, getattr(self, f.name)))


@dataclass(frozen=True)
class Species(_Record):
    name: str
    composition: tuple[tuple[str, int], ...]
    charge: int = 0
    sites: int = 0


@dataclass(frozen=True)
class Reaction(_Record):
    name: str
    reactants: tuple[tuple[str, int], ...]
    products: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class ParameterSpec(_Record):
    name: str
    prior: RatInterval
    unit: str
    provenance: str


@dataclass(frozen=True)
class OperatingVariable(_Record):
    name: str
    bounds: RatInterval
    unit: str


@dataclass(frozen=True)
class LinearConstraint(_Record):
    constraint_id: str
    terms: tuple[tuple[str, Fraction], ...]
    rhs: Fraction
    description: str = ""
    is_barrier: bool = False

    def __post_init__(self):
        super().__post_init__()
        frozen_items(self.terms)


def monotone_enclosure(evaluate_point, box, monotonic_signs):
    corners = [{}, {}]
    for key, interval in box.items():
        sign = monotonic_signs[key]
        if type(sign) is not int or sign not in (-1, 0, 1):
            raise ValueError(f"invalid sign for {key}")
        corners[0][key] = interval.upper if sign < 0 else interval.lower
        corners[1][key] = interval.upper if sign > 0 else interval.lower
    return RatInterval(*(evaluate_point(p) for p in corners))


@dataclass(frozen=True)
class ObservableSpec(CanonicalMixin):
    """Custom discrepancy_propagation in predict must be inclusion-monotone in
    model_intervals for sound outer-cover and paired enclosures.
    """

    name: str
    unit: str
    evaluate_point: Callable
    evaluate_interval: Callable | None = None
    monotonic_signs: Mapping[str, int] | None = None
    contract_box: Callable | None = None
    equation: str = ""
    discrepancy_propagation: Callable[[Mapping[str, RatInterval], Mapping[str, RatInterval],
                                       Mapping[str, Fraction]], RatInterval] | None = None

    def predict(self, model_intervals, delta, point):
        if self.discrepancy_propagation is not None:
            return self.discrepancy_propagation(model_intervals, delta, point)
        value = model_intervals[self.name]
        return value + delta[self.name] if self.name in delta else value

    def __post_init__(self):
        if self.monotonic_signs is not None:
            object.__setattr__(self, "monotonic_signs", items_view(self.monotonic_signs))

    def to_canonical_dict(self):
        return dict(name=self.name, unit=self.unit, equation=self.equation,
                    monotonic_signs=dict(self.monotonic_signs or {}))

    def enclose(self, box, u):
        signs = self.monotonic_signs or {}
        if all(signs.get(k) in (-1, 0, 1) for k in box):
            return monotone_enclosure(lambda p: self.evaluate_point(p, u), box, signs)
        if self.evaluate_interval is None:
            raise ValueError(f"missing interval extension for {self.name}")
        return self.evaluate_interval(box, u)


@dataclass(frozen=True)
class SafetySpec(_Record):
    constraint_id: str
    observable_name: str
    upper_bound: Fraction | None = None
    lower_bound: Fraction | None = None
    description: str = ""


@dataclass(frozen=True)
class MechanisticModel(_Record):
    name: str
    domain_tag: str
    material_ids: tuple[str, ...] = ()
    compartments: tuple[str, ...] = ()
    species: tuple[Species, ...] = ()
    reactions: tuple[Reaction, ...] = ()
    parameters: tuple[ParameterSpec, ...] = ()
    operating_vars: tuple[OperatingVariable, ...] = ()
    linear_constraints: tuple[LinearConstraint, ...] = ()
    safety_specs: tuple[SafetySpec, ...] = ()
    observables: tuple[ObservableSpec, ...] = ()
    literature_conditions: tuple[str, ...] = ()
    unmodeled_gaps: tuple[str, ...] = ()
    default_fallbacks: tuple[str, ...] = ()
    dropped_declarations: tuple[str, ...] = ()

    def __post_init__(self):
        super().__post_init__()
        for group in (self.species, self.reactions, self.parameters + self.operating_vars,
                      self.observables):
            frozen_items((v.name, v) for v in group)
        frozen_items((v.constraint_id, v) for v in self.linear_constraints + self.safety_specs)
        names = {s.name for s in self.species}
        for species in self.species:
            frozen_items(species.composition)
            if species.sites < 0 or any(n <= 0 for _, n in species.composition):
                raise ValueError("invalid composition")
        for r in self.reactions:
            for side in (r.reactants, r.products):
                if not side or any(k not in names or n <= 0 for k, n in frozen_items(side)):
                    raise ValueError("invalid stoichiometry")
        for c in self.safety_specs:
            self.observable(c.observable_name)

    def observable(self, name):
        return {o.name: o for o in self.observables}[name]

    def spec_sha256(self):
        return self.canonical_sha256()


def exact_point(point):
    return items_view((k, to_fraction(v)) for k, v in point.items())


@dataclass(frozen=True)
class Observation(CanonicalMixin):
    observation_id: str
    observable_name: str
    operating_point: Mapping[str, Fraction]
    measured_interval: RatInterval
    unit: str
    uncertainty_type: str
    bound_interpretation: str
    coverage_factor: Fraction | None
    dataset_doi: str
    dataset_license: str
    source: str
    batch_id: str = ""
    evidence_tier: str = "literature"
    evidence_strength: str = "single_trace"
    blank_verified: bool = False
    duration_s: Fraction | None = None
    conditions_meta: Mapping[str, str] = ()

    def __post_init__(self):
        object.__setattr__(self, "operating_point", exact_point(self.operating_point))
        if self.coverage_factor is not None:
            object.__setattr__(self, "coverage_factor", to_fraction(self.coverage_factor))
        if self.evidence_tier not in ("literature", "wet_lab_local", "simulated_benchmark"):
            raise ValueError("invalid evidence tier")
        if self.evidence_strength not in ("replicate_measured", "descriptive_spread", "single_trace"):
            raise ValueError("invalid evidence strength")
        if type(self.blank_verified) is not bool or not isinstance(self.batch_id, str):
            raise ValueError("invalid batch or blank metadata")
        if self.duration_s is not None:
            object.__setattr__(self, "duration_s", to_fraction(self.duration_s))
        object.__setattr__(self, "conditions_meta", items_view(self.conditions_meta))
        if not all(isinstance(v, str) and v.strip() for v in self.conditions_meta.values()):
            raise ValueError("use explicit unknown for missing conditions")
