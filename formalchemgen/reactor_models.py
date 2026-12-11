"""Competitive adsorption, first-order reactor sizing and Semenov thermal safety."""

from dataclasses import replace
from fractions import Fraction

from .mutate import substitution
from .schema import (
    DIMENSIONLESS, FIRST_ORDER_RATE, MOLAR_ENERGY, MOLAR_ENTROPY, PRESSURE,
    RECIPROCAL_PRESSURE, TEMPERATURE, TIME_DIM, LinearBound, Lineage, MechanismGraph,
    MechanismNode, Port, ReactionStep, ReactorKineticSpec, Species, Wire, spec_parameters,
)


REACTOR_SPECIES = (
    Species("vac", "surface", (), 1, 0),
    Species("A_ads", "surface", (("C", 1), ("H", 4)), 1, 0),
    Species("I_ads", "surface", (("N", 2),), 1, 0),
    Species("A_gas", "gas", (("C", 1), ("H", 4)), 0, 0),
    Species("B_gas", "gas", (("C", 1), ("H", 4)), 0, 0),
    Species("I_gas", "gas", (("N", 2),), 0, 0),
)

_POSITIVE = LinearBound(0, None, strict_lower=True)
_NONNEGATIVE = LinearBound(0, None)
_DEFAULT = ReactorKineticSpec()


def _parameter(name, dimension, bounds):
    return Port(name, "in", "parameter", dimension, name, bounds, required=False)


def build_catalytic_reactor_parent(
    *, t_temp=_DEFAULT.T_temp, n_cstr_stages=3, semenov_psi=Fraction(3, 10),
    a0=_DEFAULT.A0, ea=_DEFAULT.Ea, r_gas=_DEFAULT.R_gas, k_a=_DEFAULT.K_A,
    k_i=_DEFAULT.K_I, p_a=_DEFAULT.p_A, p_i=_DEFAULT.p_I, p_ref=Fraction(1),
    conversion_x=_DEFAULT.conversion_X,
) -> MechanismGraph:
    spec = ReactorKineticSpec(A0=a0, Ea=ea, R_gas=r_gas, T_temp=t_temp, K_A=k_a, K_I=k_i,
                              p_A=p_a, p_I=p_i, p_ref=p_ref, conversion_X=conversion_x,
                              n_cstr_stages=n_cstr_stages, semenov_psi=semenov_psi)
    k_surf = Port("k_surf", "out", "rate_constant", FIRST_ORDER_RATE, "k_surf", _POSITIVE)
    arrhenius = MechanismNode(
        "arrhenius_kinetics", "Arrhenius surface kinetics", "drive",
        (_parameter("A0", FIRST_ORDER_RATE, _POSITIVE), _parameter("Ea", MOLAR_ENERGY, _POSITIVE),
         _parameter("R_gas", MOLAR_ENTROPY, _POSITIVE), _parameter("T_temp", TEMPERATURE, _POSITIVE)),
        (k_surf,), (),
    )
    k_eff = replace(k_surf, name="k_eff", carrier="k_eff")
    surface = tuple(s.name for s in REACTOR_SPECIES if s.phase == "surface")
    coverages = tuple(Port(f"theta_{s}", "out", "surface_coverage", DIMENSIONLESS, s, LinearBound(0, 1))
                      for s in surface)
    adsorption = MechanismNode(
        "langmuir_competitive_adsorption", "Competitive Langmuir adsorption", "network",
        (replace(k_surf, direction="in"), _parameter("K_A", RECIPROCAL_PRESSURE, _POSITIVE),
         _parameter("K_I", RECIPROCAL_PRESSURE, _POSITIVE), _parameter("p_A", PRESSURE, _NONNEGATIVE),
         _parameter("p_I", PRESSURE, _NONNEGATIVE), _parameter("p_ref", PRESSURE, _POSITIVE)),
        (k_eff, *coverages),
        (ReactionStep("adsorb_A", {"A_gas": 1, "vac": 1}, {"A_ads": 1}, "mass_action_surface", ("K_A", "p_A")),
         ReactionStep("adsorb_I", {"I_gas": 1, "vac": 1}, {"I_ads": 1}, "mass_action_surface", ("K_I", "p_I")),
         ReactionStep("surface_isom", {"A_ads": 1}, {"B_gas": 1, "vac": 1},
                      "mass_action_surface", ("A0", "Ea", "R_gas", "T_temp"))),
    )
    residence = tuple(Port(name, "out", "space_time", TIME_DIM, name, _POSITIVE)
                      for name in ("tau_pfr", "tau_ncstr"))
    sizing = MechanismNode(
        "reactor_sizing", "Plug flow and stirred tanks in series", "network",
        (replace(k_eff, direction="in"), _parameter("conversion_X", DIMENSIONLESS, LinearBound(0, 1, True, True)),
         _parameter("n_cstr_stages", DIMENSIONLESS, LinearBound(1, None))),
        residence, (),
    )
    safety = MechanismNode(
        "semenov_thermal_safety", "Thermal safety of sized reactors", "network",
        (*(replace(p, direction="in") for p in residence), _parameter("semenov_psi", DIMENSIONLESS, _POSITIVE)),
        (Port("thermal_margin", "out", "thermal_margin", DIMENSIONLESS, "thermal_margin", LinearBound()),), (),
    )
    nodes = (arrhenius, adsorption, sizing, safety)
    wires = tuple(Wire(source.node_id, p.name, target.node_id, p.name, p.carrier)
                  for source, target, ports in ((arrhenius, adsorption, (k_surf,)),
                                                (adsorption, sizing, (k_eff,)), (sizing, safety, residence))
                  for p in ports)
    bounds = {p.name: p.bounds for node in nodes for p in node.inputs if not p.required}
    return MechanismGraph("CatalyticReactor", REACTOR_SPECIES, nodes, wires, surface,
                          spec_parameters(spec), bounds, spec, Lineage("parent", (), "CatalyticReactor"))


def build_reactor_variant(base, *, param_updates, name=None) -> MechanismGraph:
    if not isinstance(base.kinetic_spec, ReactorKineticSpec):
        raise ValueError("Expected a catalytic reactor parent")
    bounds = base.bound_map()
    parameters = dict(spec_parameters(base.kinetic_spec))
    for key, value in param_updates.items():
        if key not in parameters or not bounds[key].contains(value):
            raise ValueError(f"Unknown or inadmissible reactor parameter {key}={value}")
    # Attribute the substitution to the first component whose physical input changes.
    for node in base.nodes:
        if any(p.name in param_updates and param_updates[p.name] != parameters[p.name]
               for p in node.inputs if p.name in parameters):
            return substitution(base, node.node_id, node, param_updates=param_updates, name=name)
    raise ValueError("A reactor variant must change at least one parameter")
