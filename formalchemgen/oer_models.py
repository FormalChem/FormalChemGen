"""Four reversible proton-coupled electron transfers in a surface oxygen cycle."""

from dataclasses import replace
from fractions import Fraction

from .mutate import substitution
from .schema import (
    BV_RATIO, DIMENSIONLESS, ELECTRIC_POTENTIAL, FIRST_ORDER_RATE, MEAN_FIELD_COVERAGE, MOLAR_CHARGE,
    MOLAR_ENERGY, MOLAR_ENTROPY, SURFACE_PROJECTION, TEMPERATURE, AssumedConstraint, LinearBound,
    Lineage, MechanismGraph, MechanismNode, OERKineticSpec, Port, ReactionStep, Species, Wire,
    assumed_parameters, spec_parameters,
)


OER_SPECIES = (
    Species("vac", "surface", (), 1, 0),
    Species("OH_ads", "surface", (("H", 1), ("O", 1)), 1, 0),
    Species("O_ads", "surface", (("O", 1),), 1, 0),
    Species("OOH_ads", "surface", (("H", 1), ("O", 2)), 1, 0),
    Species("H2O", "aqueous", (("H", 2), ("O", 1)), 0, 0),
    Species("H_plus", "aqueous", (("H", 1),), 0, 1),
    Species("e_minus", "electron", (), 0, -1),
    Species("O2", "gas", (("O", 2),), 0, 0),
)

_POSITIVE = LinearBound(0, None, strict_lower=True)
_UNIT = LinearBound(0, 1)
_POTENTIAL = LinearBound()
_DEFAULT = OERKineticSpec()
_WEGSCHEIDER = AssumedConstraint(
    "H2_wegscheider_cycle_balance",
    "Forward and reverse prefactor products and activation-energy sums agree around the cycle.",
    "modeling_assumption", "OERKineticSpec.is_wegscheider_balanced",
)


def _parameter(name, dimension, bounds):
    return Port(name, "in", "parameter", dimension, name, bounds, required=False)


def build_oer_parent(e_app=_DEFAULT.E_app, t_temp=_DEFAULT.T_temp) -> MechanismGraph:
    spec = replace(_DEFAULT, E_app=e_app, T_temp=t_temp)
    thermo_params = (
        _parameter("E0", ELECTRIC_POTENTIAL, _POTENTIAL),
        _parameter("Q_quotient", DIMENSIONLESS, _POSITIVE),
        _parameter("n_electrons", DIMENSIONLESS, LinearBound(4, 4)),
        _parameter("R_gas", MOLAR_ENTROPY, _POSITIVE),
        _parameter("T_temp", TEMPERATURE, _POSITIVE),
        _parameter("F_faraday", MOLAR_CHARGE, _POSITIVE),
    )
    eq = Port("E_eq", "out", "equilibrium_potential", ELECTRIC_POTENTIAL, "E_eq", _POTENTIAL)
    thermo = MechanismNode(
        "nernst_thermo", "Nernst equilibrium potential", "drive", thermo_params, (eq,), (),
        scale_layer="microkinetic_network", derived_constraints=(SURFACE_PROJECTION, AssumedConstraint(
            "H1_nernst_reference", "The equilibrium potential equals E0 at unit reaction quotient.",
            "derived_theorem", "ChemPaperLib.Electrochemistry.NernstEquation.nernst_at_unit_quotient",
        )),
        calibrated_params=assumed_parameters((p.name, p.dimension) for p in thermo_params
                                             if p.name != "n_electrons"),
    )

    arrhenius_params = tuple(
        _parameter(f"{key}_{i}", dimension, bound)
        for i in range(4)
        for key, dimension, bound in (
            ("A_fwd", FIRST_ORDER_RATE, _POSITIVE), ("Ea_fwd", MOLAR_ENERGY, _POSITIVE),
            ("A_rev", FIRST_ORDER_RATE, _POSITIVE), ("Ea_rev", MOLAR_ENERGY, _POSITIVE),
            ("alpha", DIMENSIONLESS, _UNIT),
        )
    )
    rates = tuple(Port(name, "out", "rate_constant", FIRST_ORDER_RATE, name, _POSITIVE)
                  for i in range(4) for name in (f"u_{i}", f"v_{i}"))
    drive_params = (_parameter("E_app", ELECTRIC_POTENTIAL, _POTENTIAL), *thermo_params[-3:], *arrhenius_params)
    drive = MechanismNode(
        "arrhenius_bv_drive", "Arrhenius and Butler–Volmer rates", "drive",
        (replace(eq, direction="in"), *drive_params), rates, (),
        scale_layer="elementary_surface", derived_constraints=(BV_RATIO, _WEGSCHEIDER),
        calibrated_params=assumed_parameters((p.name, p.dimension) for p in drive_params),
    )

    surface = tuple(s.name for s in OER_SPECIES if s.phase == "surface")
    reactions = []
    for i, adsorbate in enumerate(surface):
        reactants = {adsorbate: 1}
        if i in (0, 2):
            reactants["H2O"] = 1
        products = {surface[(i + 1) % 4]: 1, "H_plus": 1, "e_minus": 1}
        if i == 3:
            products["O2"] = 1
        parameters = tuple(f"{key}_{i}" for key in ("A_fwd", "Ea_fwd", "A_rev", "Ea_rev", "alpha"))
        reactions.append(ReactionStep(f"oer_step{i + 1}", reactants, products, "butler_volmer", parameters))
    coverages = tuple(Port(f"theta_{s}", "out", "surface_coverage", DIMENSIONLESS, s, _UNIT)
                      for s in surface)
    cycle = MechanismNode(
        "oer_cycle", "Four-step oxygen evolution cycle", "network",
        tuple(replace(p, direction="in") for p in rates), coverages, reactions,
        scale_layer="microkinetic_network", derived_constraints=(SURFACE_PROJECTION, MEAN_FIELD_COVERAGE, _WEGSCHEIDER),
        calibrated_params=assumed_parameters((p.name, p.dimension) for p in arrhenius_params),
    )
    wires = (Wire(thermo.node_id, eq.name, drive.node_id, eq.name, eq.carrier),
             *(Wire(drive.node_id, p.name, cycle.node_id, p.name, p.carrier) for p in rates))
    bounds = {p.name: p.bounds for node in (thermo, drive) for p in node.inputs if not p.required}
    return MechanismGraph("OER", OER_SPECIES, (thermo, drive, cycle), wires, surface,
                          spec_parameters(spec), bounds, spec, Lineage("parent", (), "OER"))


def build_oer_catalyst_variant(base, step_index, *, delta_ea: Fraction, alpha_i=None,
                              e_app=None, t_temp=None, name=None) -> MechanismGraph:
    spec = base.kinetic_spec
    if not isinstance(spec, OERKineticSpec) or type(step_index) is not int or not 0 <= step_index < 4:
        raise ValueError("Expected an OER parent and a step index from 0 to 3")
    updates = {f"Ea_fwd_{step_index}": spec.Ea_fwd[step_index] + delta_ea,
               f"Ea_rev_{step_index}": spec.Ea_rev[step_index] + delta_ea}
    for key, value in ((f"alpha_{step_index}", alpha_i), ("E_app", e_app), ("T_temp", t_temp)):
        if value is not None:
            updates[key] = value
    for key, value in updates.items():
        if not base.bound_map()[key].contains(value):
            raise ValueError(f"{key}={value} lies outside the parameter domain")
    node = base.node_map()["arrhenius_bv_drive"]
    return substitution(base, node.node_id, node, param_updates=updates, name=name)
