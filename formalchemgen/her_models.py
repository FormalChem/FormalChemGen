"""HER parent mechanisms with unit reservoir activities and site-normalized rates."""

from dataclasses import replace
from fractions import Fraction
from typing import Literal

from .schema import (
    BV_RATIO, DIMENSIONLESS, ELECTRIC_POTENTIAL, FIRST_ORDER_RATE, MEAN_FIELD_COVERAGE,
    SURFACE_COVERAGE, SURFACE_PROJECTION, KineticModelSpec,
    LinearBound, Lineage, MechanismGraph, MechanismNode, Port, ReactionStep, Species,
    Wire, assumed_parameters, frozen_items,
)


HER_SPECIES = (
    Species("vac", "surface", (), 1, 0),
    Species("H_ads", "surface", (("H", 1),), 1, 0),
    Species("H_plus", "aqueous", (("H", 1),), 0, 1),
    Species("e_minus", "electron", (), 0, -1),
    Species("H2", "gas", (("H", 2),), 0, 0),
)

DEFAULT_ETA = Fraction(-1, 10)
BASELINE_SPEC = KineticModelSpec(
    family="her_surface", has_volmer=True, has_heyrovsky=True, has_tafel=True,
    kV0=Fraction(2), kmV0=Fraction(1), kH0=Fraction(1), kmH0=Fraction(2),
    kT=Fraction(1), kmT=Fraction(4), alpha_V=Fraction(1, 2), alpha_H=Fraction(1, 2),
    f_factor=Fraction(3892, 100), eta=DEFAULT_ETA,
)

_POSITIVE = LinearBound(0, None, strict_lower=True)
_NONNEGATIVE = LinearBound(0, None)
_UNIT = LinearBound(0, 1)
_UNBOUNDED = LinearBound()
_PARAMETER_BOUNDS = frozen_items({
    "kV0": _POSITIVE, "kmV0": _POSITIVE, "kH0": _POSITIVE, "kmH0": _POSITIVE,
    "kT": _NONNEGATIVE, "kmT": _NONNEGATIVE, "alpha_V": _UNIT, "alpha_H": _UNIT,
    "f_factor": _POSITIVE, "eta": _UNBOUNDED,
})

_Direction = Literal["in", "out"]

_VOLMER_PARAMS = (("kV0", FIRST_ORDER_RATE), ("kmV0", FIRST_ORDER_RATE), ("alpha_V", DIMENSIONLESS))
_HEYROVSKY_PARAMS = (("kH0", FIRST_ORDER_RATE), ("kmH0", FIRST_ORDER_RATE), ("alpha_H", DIMENSIONLESS))
_TAFEL_PARAMS = assumed_parameters((("kT", FIRST_ORDER_RATE), ("kmT", FIRST_ORDER_RATE)))


def _rate_port(name: str, direction: _Direction) -> Port:
    # Fractions of occupied sites and reservoir activities are dimensionless.
    return Port(name, direction, "rate_constant", FIRST_ORDER_RATE, name, _NONNEGATIVE)


def _coverages(direction: _Direction) -> tuple[Port, Port]:
    return (
        Port("theta_vac", direction, "surface_coverage", SURFACE_COVERAGE, "vac", _UNIT),
        Port("theta_h", direction, "surface_coverage", SURFACE_COVERAGE, "H_ads", _UNIT),
    )


def _bv_drive(alpha_v: Fraction, label: str) -> MechanismNode:
    return MechanismNode(
        "bv_drive", label, "drive",
        (Port("eta", "in", "overpotential", ELECTRIC_POTENTIAL, "eta", _UNBOUNDED, required=False),),
        tuple(_rate_port(name, "out") for name in ("kV", "kmV", "kH", "kmH")),
        (), (("alpha_V", str(alpha_v)), ("alpha_H", str(BASELINE_SPEC.alpha_H))),
        scale_layer="microkinetic_network", derived_constraints=(BV_RATIO,),
        calibrated_params=assumed_parameters((*_VOLMER_PARAMS, *_HEYROVSKY_PARAMS,
                                              ("f_factor", DIMENSIONLESS - ELECTRIC_POTENTIAL),
                                              ("eta", ELECTRIC_POTENTIAL))),
    )


def build_asymmetric_bv_drive_node(alpha_v: Fraction = Fraction(7, 20)) -> MechanismNode:
    """Drop-in drive for bv_drive; keep the graph's alpha_V in sync on substitution."""
    if not isinstance(alpha_v, (int, Fraction)):
        raise TypeError("alpha_v must be an exact Fraction or integer")
    return _bv_drive(Fraction(alpha_v), "Asymmetric Butler–Volmer drive")


def build_tafel_branch_node() -> MechanismNode:
    reaction = ReactionStep(
        "tafel", (("H_ads", 2),), (("vac", 2), ("H2", 1)),
        "mass_action_surface", ("kT", "kmT"),
    )
    return MechanismNode(
        "tafel_recombination", "Tafel recombination", "elementary_step",
        _coverages("in"), (), (reaction,),
        scale_layer="elementary_surface", derived_constraints=(SURFACE_PROJECTION, MEAN_FIELD_COVERAGE),
        calibrated_params=_TAFEL_PARAMS,
    )


def _connect(source: MechanismNode, target: MechanismNode, *names: str) -> tuple[Wire, ...]:
    outputs = {port.name: port for port in source.outputs}
    return tuple(Wire(source.node_id, name, target.node_id, name, outputs[name].carrier)
                 for name in names)


def _parent(name: str, spec: KineticModelSpec, nodes: tuple[MechanismNode, ...],
            wires: tuple[Wire, ...]) -> MechanismGraph:
    return MechanismGraph(
        name, HER_SPECIES, nodes, wires, ("vac", "H_ads"),
        tuple((key, getattr(spec, key)) for key, _ in _PARAMETER_BOUNDS),
        _PARAMETER_BOUNDS, spec, Lineage("parent", (), name),
    )


def build_volmer_heyrovsky_parent(eta: Fraction = DEFAULT_ETA) -> MechanismGraph:
    spec = replace(BASELINE_SPEC, has_tafel=False, eta=eta)
    drive = _bv_drive(spec.alpha_V, "Butler–Volmer drive")
    volmer = MechanismNode(
        "volmer_step", "Volmer adsorption", "elementary_step",
        (_rate_port("kV", "in"), _rate_port("kmV", "in")), _coverages("out"),
        (ReactionStep("volmer", (("vac", 1), ("H_plus", 1), ("e_minus", 1)),
                      (("H_ads", 1),), "butler_volmer",
                      ("kV0", "kmV0", "alpha_V", "f_factor", "eta")),),
        scale_layer="elementary_surface", derived_constraints=(SURFACE_PROJECTION, MEAN_FIELD_COVERAGE),
        calibrated_params=assumed_parameters(_VOLMER_PARAMS),
    )
    heyrovsky = MechanismNode(
        "heyrovsky_step", "Heyrovsky desorption", "elementary_step",
        (*_coverages("in"), _rate_port("kH", "in"), _rate_port("kmH", "in")), (),
        (ReactionStep("heyrovsky", (("H_ads", 1), ("H_plus", 1), ("e_minus", 1)),
                      (("vac", 1), ("H2", 1)), "butler_volmer",
                      ("kH0", "kmH0", "alpha_H", "f_factor", "eta")),),
        scale_layer="elementary_surface", derived_constraints=(SURFACE_PROJECTION, MEAN_FIELD_COVERAGE),
        calibrated_params=assumed_parameters(_HEYROVSKY_PARAMS),
    )
    wires = (*_connect(drive, volmer, "kV", "kmV"), *_connect(drive, heyrovsky, "kH", "kmH"),
             *_connect(volmer, heyrovsky, "theta_vac", "theta_h"))
    return _parent("VolmerHeyrovsky", spec, (drive, volmer, heyrovsky), wires)


def build_langmuir_tafel_parent(eta: Fraction = DEFAULT_ETA) -> MechanismGraph:
    """Dissociative Langmuir adsorption is the reverse of the Tafel step.

    The adsorption node supplies the two site populations. The reversible step
    owns both fluxes so the graph counts the thermal reaction exactly once.
    """
    spec = replace(BASELINE_SPEC, has_volmer=False, has_heyrovsky=False, eta=eta)
    drive = MechanismNode(
        "thermal_drive", "Thermal drive", "drive", (),
        (_rate_port("kT", "out"), _rate_port("kmT", "out")), (),
        scale_layer="elementary_surface", derived_constraints=(SURFACE_PROJECTION,),
        calibrated_params=_TAFEL_PARAMS,
    )
    adsorption = MechanismNode(
        "langmuir_adsorption", "Dissociative Langmuir adsorption", "network",
        (_rate_port("kT", "in"), _rate_port("kmT", "in")), _coverages("out"), (),
        scale_layer="microkinetic_network", derived_constraints=(SURFACE_PROJECTION, MEAN_FIELD_COVERAGE),
        calibrated_params=_TAFEL_PARAMS,
    )
    tafel = build_tafel_branch_node()
    wires = (*_connect(drive, adsorption, "kT", "kmT"),
             *_connect(adsorption, tafel, "theta_vac", "theta_h"))
    return _parent("LangmuirTafel", spec, (drive, adsorption, tafel), wires)
