"""NH3 surface graphs and rational thermal kinetics on a 1 bar standard state."""

from dataclasses import replace
from fractions import Fraction as Q
from functools import partial

from .krawczyk_interval import (
    AXES, O, U, UNIQUE, Enclosure, I, SurfaceSystem, bounded, exp_interval_pos,
    hull, iv, log_positive, net_synthesis, peng_robinson, pressure_orders, rounded, solve_frumkin,
    solve_surface, sqrt_interval,
)
from .schema import (
    DIMENSIONLESS, FIRST_ORDER_RATE, MOLAR_ENERGY, MOLAR_ENTROPY, PRESSURE, SURFACE_PROJECTION,
    TEMPERATURE, TIME_DIM, AssumedConstraint, LinearBound, Lineage, MechanismGraph, MechanismNode,
    NH3ThermalKineticSpec, Port, ReactionStep, Species, Wire, assumed_parameters, spec_parameters,
)

PURE = "NH3_PureDissociative"
ASSISTED = "NH3_HAssisted_NNH"
DISTAL = "NH3_AssociativeDistal"
ALTERNATING = "NH3_AssociativeAlternating"
DIRECT = "NH3_MvK_DirectSplit"
VACANCY = "NH3_MvK_DistalVacancy"
ELECTRIDE = "NH3_Electride_HStorage"
TRANSIENT = "NH3_MvK_PreReduced_Transient"
PARALLEL = "NH3_ParallelCleavage"
THERMAL_KINDS = (PURE, ASSISTED, DISTAL, ALTERNATING, DIRECT, VACANCY, ELECTRIDE, TRANSIENT)
_LAYOUT = {
    PURE: "single_metal", ASSISTED: "single_metal", PARALLEL: "single_metal",
    DISTAL: "single_metal", ALTERNATING: "single_metal",
    DIRECT: "metal_lattice_mvk", VACANCY: "metal_lattice_mvk", TRANSIENT: "metal_lattice_mvk",
    ELECTRIDE: "metal_cage_electride",
}
_POS = LinearBound(0, strict_lower=True)
_NONNEG = LinearBound(0)
_UNIT = LinearBound(0, 1)
_GASES = {"N2": {"N": 2}, "H2": {"H": 2}, "NH3": {"N": 1, "H": 3}}
_SURFACE = {
    "*": {}, "H*": {"H": 1}, "N*": {"N": 1}, "NH*": {"N": 1, "H": 1},
    "NH2*": {"N": 1, "H": 2}, "NH3*": {"N": 1, "H": 3}, "N2*": {"N": 2},
    "NNH*": {"N": 2, "H": 1}, "NNH2*": {"N": 2, "H": 2}, "N2H2*": {"N": 2, "H": 2},
    "NHx*": {"N": 1, "H": 1}, "N_lat": {"N": 1}, "NH_lat": {"N": 1, "H": 1},
    "V_N": {}, "e_cage": {}, "H_cage": {"H": 1},
}

_POOLS = {
    PURE: (("*", "H*", "N*"),),
    ASSISTED: (("*", "H*", "N*", "NH*"),),
    DISTAL: (("*", "N2*", "H*", "NNH*", "NNH2*", "N*", "NH*", "NH2*", "NH3*"),),
    ALTERNATING: (("*", "H*", "N2H2*", "NH2*"),),
    DIRECT: (("*", "H*", "NHx*"), ("V_N", "N_lat")),
    VACANCY: (("*", "H*", "NHx*"), ("V_N", "N_lat", "NH_lat")),
    ELECTRIDE: (("*", "H*", "N*", "NH3*"), ("e_cage", "H_cage")),
    "aqueous_che": (("*", "N2*", "NNH*", "N*", "H*"),),
    "aqueous_dissociative": (("*", "N2*", "N*", "H*"),),
    "bulk_sei": (("*SEI", "Li0_bulk", "Li3N_surf", "LiH"),),
    "alloy_sei": (("*SEI", "Li3N_surf", "LiH"), ("Ga", "Ga_Li")),
}


def parent_kind(spec):
    if spec.mechanism_kind == TRANSIENT:
        return VACANCY if spec.branch == "distal_m1" else DIRECT
    if spec.mechanism_kind == "NH3_HAssisted":
        return ASSISTED
    return spec.mechanism_kind


def _pools(spec):
    kind = parent_kind(spec)
    if spec.family == "nh3_electro":
        from .nh3_electro_models import ELECTRO_LAYOUT
        layout = ELECTRO_LAYOUT.get(kind)
        key = layout
    else:
        layout = _LAYOUT.get(kind)
        key = PURE if kind == PARALLEL else kind
        if (kind in (DIRECT, VACANCY) and (spec.branch == "distal_m1") != (kind == VACANCY)
                or spec.weak_nitrogen and kind not in (PURE, ASSISTED, PARALLEL)):
            raise ValueError("incompatible thermal branch or reduction")
    if spec.site_pool_layout != layout:
        raise ValueError("mechanism_kind disagrees with site_pool_layout")
    return _POOLS[key]


def site_pools(graph):
    """The unique pool partition used by mutation, screening and certificates."""
    if graph.kinetic_spec.family in ("nh3_thermal", "nh3_electro"):
        pools = _pools(graph.kinetic_spec)
    else:
        pools = (graph.surface_species,)
    flat = tuple(s for pool in pools for s in pool)
    if (not pools or not all(pools) or len(flat) != len(set(flat))
            or len(flat) != len(graph.surface_species) or set(flat) != set(graph.surface_species)
            or set(flat) != {s.name for s in graph.species if s.phase == "surface"}):
        raise ValueError("site pools must be nonempty, disjoint and cover the entire surface")
    return pools


def _step(name, lhs, rhs, params=(), reversible=False):
    return ReactionStep(name, lhs, rhs, "mass_action_surface", params, reversible)


def _steps(kind):
    hydrogen = _step("R1", {"H2": 1, "*": 2}, {"H*": 2}, ("K_H", "a_HH"), True)
    cleavage = ("A", "Ea", "a_TS")
    hyd = ("A_hyd", "Ea_hyd", "c_g")
    if kind in (PURE, PARALLEL):
        split = _step("R2", {"N2": 1, "*": 2}, {"N*": 2}, cleavage)
        steps = (split, _step("R3", {"N*": 1, "H*": 3}, {"NH3": 1, "*": 4}, hyd))
        if kind == PARALLEL:
            steps += (replace(split, name="R2_parallel", param_names=("A_parallel", "Ea_parallel", "a_TS")),)
    elif kind == ASSISTED:
        steps = (
            _step("R2", {"N2": 1, "H*": 1, "*": 1}, {"N*": 1, "NH*": 1}, cleavage),
            _step("R3", {"N*": 1, "NH*": 1, "H*": 5}, {"NH3": 2, "*": 7}, hyd),
        )
    elif kind == DISTAL:
        steps = (
            _step("R2", {"N2": 1, "*": 1}, {"N2*": 1}, ("K_N2",), True),
            _step("R3", {"N2*": 1, "H*": 1}, {"NNH*": 1, "*": 1}, ("K_NNH",), True),
            _step("R4", {"NNH*": 1, "H*": 1}, {"NNH2*": 1, "*": 1}, ("K_NNH2",), True),
            _step("R5", {"NNH2*": 1, "H*": 1}, {"N*": 1, "NH3*": 1}, cleavage),
            _step("R6", {"NH3*": 1}, {"NH3": 1, "*": 1}, ("K_NH3",), True),
            *(_step(f"R{i}", {lhs: 1, "H*": 1}, {rhs: 1, "*": 1}, hyd, True)
              for i, (lhs, rhs) in enumerate(zip(("N*", "NH*", "NH2*"), ("NH*", "NH2*", "NH3*")), 7)),
        )
    elif kind == ALTERNATING:
        steps = (
            _step("R2", {"N2": 1, "H*": 2}, {"N2H2*": 1, "*": 1}, ("K_N2H2",), True),
            _step("R3", {"N2H2*": 1, "H*": 2}, {"NH2*": 2, "*": 1}, cleavage),
            _step("R4", {"NH2*": 2, "H*": 2}, {"NH3": 2, "*": 4}, hyd),
        )
    elif kind in (DIRECT, VACANCY):
        release = _step("R2", {"N_lat": 1, "H*": 3}, {"NH3": 1, "V_N": 1, "*": 3}, ("K_V",), True)
        refill = ("A", "Ea", "vacancy_order")
        if kind == DIRECT:
            steps = (release, _step("R3", {"N2": 1, "V_N": 2}, {"N_lat": 2}, refill))
        else:
            steps = (release,
                     _step("R3", {"N2": 1, "H*": 1, "V_N": 2}, {"N_lat": 1, "NH_lat": 1, "*": 1}, refill),
                     _step("R4", {"NH_lat": 1, "H*": 2}, {"NH3": 1, "V_N": 1, "*": 2}, hyd))
    elif kind == ELECTRIDE:
        steps = (
            _step("R2", {"H*": 1, "e_cage": 1}, {"H_cage": 1, "*": 1}, ("K_cage",), True),
            _step("R3", {"N2": 1, "*": 2}, {"N*": 2}, ("K_N",), True),
            _step("R4", {"N*": 1, "H_cage": 1, "H*": 2}, {"NH3*": 1, "e_cage": 1, "*": 2}, ("A", "Ea")),
            _step("R5", {"NH3*": 1}, {"NH3": 1, "*": 1}, ("K_NH3",), True),
        )
    else:
        raise ValueError(f"unknown thermal mechanism {kind}")
    return (hydrogen, *steps)


def _assume(key, description):
    return AssumedConstraint(key, description, "modeling_assumption", "NH3 reduced kinetic model")


def _constraints(spec):
    kind = parent_kind(spec)
    assumptions = [SURFACE_PROJECTION, _assume("H1_frumkin_mean_field", "Hydrogen obeys a Frumkin isotherm."),
                   _assume("H3_zpe_harmonic_prior", "Isotope shifts affect hydrogen adsorption and activation.")]
    if spec.use_pr:
        assumptions.append(_assume("H2_peng_robinson_fugacity", "One physical PR phase at fixed partial pressures."))
    if not spec.vacancy_pinned:
        assumptions.append(_assume("H2_net_synthesis",
            "Forward coverages and exchange, common 1-Q/Kp factor on steady NH3 output only. "
            "Isotope comparison assumes the same equilibrium factor."))
    if spec.weak_nitrogen:
        assumptions.append(_assume("H4_weak_nitrogen", "Neglect post-cleavage nitrogen in the site balance. "
                                   "At zero hydrogen only the initial exchange flux is defined."))
    if kind in (DIRECT, VACANCY, ELECTRIDE):
        assumptions.append(_assume("H4_dual_site_conservation", "Both site pools are independently conserved."))
    if kind in (DIRECT, VACANCY):
        assumptions.extend((
            _assume("H5_mvk_vacancy_equilibrium", "Fast lattice hydrogenation and product release set the vacancy fraction."),
            _assume("H5_mvk_first_order_vacancy_approx" if spec.vacancy_order == 1 else "H5_mvk_dual_vacancy_refill",
                    f"Refilling flux has vacancy order {spec.vacancy_order}."),
            _assume("H5_mvk_inhibition", "Metal inhibition is (1-h)/(1+K_NH3 f_NH3)."),
            _assume("H5_lattice_exchange", "Initially unlabelled lattice, first-order replacement at the exchange flux."),
        ))
        if kind == VACANCY:
            assumptions.append(_assume("H5_mvk_distal_m1_h_assisted", "Refill requires one hydrogen."))
        if spec.vacancy_pinned:
            assumptions.extend((
                _assume("H5_prereduced_pinned_vacancy", "The pre-reduced vacancy fraction stays fixed."),
                _assume("H5_nier_recombination_escape_factor", "A fixed fraction escapes as exchange product."),
                _assume("H5_attached_to_parent_mvk_graph", "The full parent supplies the ammonia cycle."),
            ))
    if kind == ELECTRIDE:
        assumptions.extend((
            _assume("H5_electride_hydride_buffer", "Cage hydride is in fast equilibrium."),
            _assume("H5_n2_quasiequilibrium_hyd_rds", "Nitrogen equilibrates before slow hydrogenation."),
        ))
    if kind in (ASSISTED, DISTAL, ALTERNATING):
        assumptions.append(_assume("H4_n2h_preequilibrium", "Fast hydrogen adsorption supplies cleavage intermediates."))
    if kind in (DISTAL, ALTERNATING):
        key = "H4_distal_n2hx_lumped" if kind == DISTAL else "H4_alternating_n2hx_lumped"
        assumptions.append(_assume(key, "Fast pre-equilibria eliminate the molecular nitrogen intermediates."))
    return tuple(assumptions)


def _bounds(spec):
    bounds = dict.fromkeys(dict(spec_parameters(spec)), _POS)
    bounds.update(dict.fromkeys(("p_H2", "p_NH3", "exchange_time", "a_HH", "Ea_hyd"), _NONNEG))
    bounds.update(dict.fromkeys(("a_TS", "Ea", "Ea_parallel", "zpe_shift"), LinearBound()))
    bounds.update({f"kij_{i}": LinearBound(-1, 1) for i in range(3)})
    bounds.update(vacancy_order=LinearBound(1, 2), eta_esc=LinearBound(0, 1, strict_lower=True),
                  phi_V0=LinearBound(0, 1, True, True), n15_feed=_UNIT)
    return bounds


def _reaction_node(step, dimensions, bounds):
    inputs = tuple(Port(k, "in", "parameter", dimensions.get(k, DIMENSIONLESS), k, bounds[k])
                   for k in step.param_names)
    return MechanismNode(step.name, step.name, "elementary_step", inputs, (), (step,))


def _wires(node):
    return tuple(Wire("conditions", p.name, node.node_id, p.name, p.carrier) for p in node.inputs)


def _graph(spec, species, steps, constraints, bounds, dimensions):
    surface = tuple(s.name for s in species if s.phase == "surface")
    params = spec_parameters(spec)
    outputs = tuple(Port(k, "out", "parameter", dimensions.get(k, DIMENSIONLESS), k, bounds[k])
                    for k, _ in params)
    drive = MechanismNode("conditions", "Conditions and kinetic parameters", "drive", (), outputs, (),
                          derived_constraints=constraints,
                          calibrated_params=assumed_parameters((p.name, p.dimension) for p in outputs))
    coverage = MechanismNode("coverage", "Surface coverages", "network", (), tuple(
        Port(f"theta_{s}", "out", "surface_coverage", DIMENSIONLESS, s, _UNIT) for s in surface
    ), (), scale_layer="microkinetic_network")
    nodes = tuple(_reaction_node(r, dimensions, bounds) for r in steps)
    graph = MechanismGraph(spec.mechanism_kind, species, (drive, coverage, *nodes),
                           tuple(w for node in nodes for w in _wires(node)), surface, params, bounds,
                           spec, Lineage("parent", (), parent_kind(spec)))
    site_pools(graph)
    return graph


_DIMENSIONS = dict(T_temp=TEMPERATURE, R_gas=MOLAR_ENTROPY, p_N2=PRESSURE, p_H2=PRESSURE,
                   p_NH3=PRESSURE, A=FIRST_ORDER_RATE, A_hyd=FIRST_ORDER_RATE, A_parallel=FIRST_ORDER_RATE,
                   Ea=MOLAR_ENERGY, Ea_hyd=MOLAR_ENERGY, Ea_parallel=MOLAR_ENERGY,
                   exchange_time=TIME_DIM, zpe_shift=MOLAR_ENERGY)


def build_nh3_thermal(mechanism_kind=PURE, **parameters):
    kind = ASSISTED if mechanism_kind == "NH3_HAssisted" else mechanism_kind
    if kind not in _LAYOUT:
        raise ValueError(f"unknown thermal mechanism {kind}")
    parameters.setdefault("branch", "distal_m1" if kind == VACANCY else "direct_split")
    parameters.setdefault("vacancy_pinned", kind == TRANSIENT)
    # The frozen spec's 0.1 bar product is above equilibrium at 673 K and
    # 1 bar each of H2 and N2. Never adjust explicitly supplied pressures.
    parameters.setdefault("p_NH3", 0 if kind == TRANSIENT else 100)
    spec = NH3ThermalKineticSpec(mechanism_kind=mechanism_kind, site_pool_layout=_LAYOUT[kind], **parameters)
    surface = tuple(Species(s, "surface", _SURFACE[s], 1, -int(s in ("e_cage", "H_cage")))
                    for pool in _pools(spec) for s in pool)
    gases = tuple(Species(s, "gas", comp, 0, 0) for s, comp in _GASES.items())
    return _graph(spec, surface+gases, _steps(parent_kind(spec)), _constraints(spec), _bounds(spec), _DIMENSIONS)


NH3_PureDissociative = partial(build_nh3_thermal, PURE)
NH3_HAssisted_NNH = partial(build_nh3_thermal, ASSISTED)
NH3_HAssisted = partial(build_nh3_thermal, "NH3_HAssisted")
NH3_AssociativeDistal = partial(build_nh3_thermal, DISTAL)
NH3_AssociativeAlternating = partial(build_nh3_thermal, ALTERNATING)
NH3_MvK_DirectSplit = partial(build_nh3_thermal, DIRECT)
NH3_MvK_DistalVacancy = partial(build_nh3_thermal, VACANCY)
NH3_Electride_HStorage = partial(build_nh3_thermal, ELECTRIDE)
NH3_MvK_PreReduced_Transient = partial(build_nh3_thermal, TRANSIENT)


def generate_nh3_thermal_candidates():
    return tuple(build_nh3_thermal(kind) for kind in THERMAL_KINDS)


def compose_parallel_cleavage_by_addition(base):
    from .mutate import addition
    if parent_kind(base.kinetic_spec) != PURE:
        raise ValueError("expected a pure dissociative parent")
    node = _reaction_node(_steps(PARALLEL)[-1], _DIMENSIONS, base.bound_map())
    return addition(base, node, _wires(node), name=PARALLEL,
                    kinetic_updates={"mechanism_kind": PARALLEL, "site_pool_layout": "single_metal"})


def mutate_frumkin_interaction_by_substitution(base, a_HH):
    from .mutate import substitution
    spec = base.kinetic_spec
    return substitution(base, "R1", base.node_map()["R1"], param_updates={"a_HH": a_HH},
                        kinetic_updates={"mechanism_kind": spec.mechanism_kind,
                                         "site_pool_layout": spec.site_pool_layout})


def compose_mvk_branch_by_crossover(direct, distal):
    from .mutate import addition, crossover
    if (direct.kinetic_spec.mechanism_kind, distal.kinetic_spec.mechanism_kind) != (DIRECT, VACANCY):
        raise ValueError("expected a direct recipient and a distal donor")
    donor = distal.node_map()
    child = crossover(direct, distal, "R3", "R3", _wires(donor["R3"]), name=VACANCY,
                      kinetic_updates={"mechanism_kind": VACANCY, "branch": "distal_m1",
                                       "site_pool_layout": "metal_lattice_mvk"})
    full = addition(child, donor["R4"], _wires(donor["R4"]), name=VACANCY)
    nodes = tuple(donor["coverage"] if n.node_id == "coverage" else n for n in full.nodes)
    return replace(full, nodes=nodes, lineage=child.lineage)


def _parameter_box(graph, updates, steps, bounds):
    """Reject stale topology or out-of-domain overrides before evaluating kinetics."""
    site_pools(graph)
    spec = graph.kinetic_spec
    if (set(graph.all_reactions()) != set(steps) or len(graph.all_reactions()) != len(steps)
            or graph.parameters != spec_parameters(spec)):
        raise ValueError("reaction graph does not match the kinetic specification")
    box = dict(graph.parameters)
    if updates:
        if updates.keys()-box.keys():
            raise ValueError("unknown kinetic parameter")
        box.update(updates)
    for name, value in box.items():
        x = box[name] = iv(value)
        if not (bounds[name].contains(x.lower) and bounds[name].contains(x.upper)):
            raise ValueError(f"outside physical domain: {name}")
    return box


def _gas(b, use_pr):
    p = tuple(b[name]/100000 for name in ("p_N2", "p_H2", "p_NH3"))
    cross = tuple(tuple(iv(int(i == j)) for j in AXES) for i in AXES)
    if not use_pr:
        return p, cross, U
    gas = peng_robinson(p, b["T_temp"], tuple(b[f"kij_{i}"] for i in AXES))
    if gas.status != UNIQUE:
        return gas
    f = tuple(p[i]*gas.phi[i] for i in AXES)
    cross = tuple(tuple(cross[i][j]+gas.dlogphi_dlogP[i][j] for j in AXES) for i in AXES)
    return f, cross, gas.phi[0]


# NIST Chemistry WebBook SRD 69, Chase (1998), gas Shomate A..G.
# https://webbook.nist.gov/cgi/cbook.cgi?Mask=1&ID=C7727379 (N2)
# https://webbook.nist.gov/cgi/cbook.cgi?Mask=1&ID=C1333740 (H2)
# https://webbook.nist.gov/cgi/cbook.cgi?Mask=1&ID=C7664417 (NH3)
# Adding the 298.15 K formation enthalpy cancels the -H in the heat increment.
_SHOMATE = (
    (-1, ((100, 500, "28.98641 1.853978 -9.647459 16.63537 0.000117 -8.671914 226.4168"),
          (500, 2000, "19.50583 19.88705 -8.598535 1.369784 0.527601 -4.935202 212.3900"),
          (2000, 6000, "35.51872 1.128728 -0.196103 0.014662 -4.553760 -18.97091 224.9810"))),
    (-3, ((298, 1000, "33.066178 -11.363417 11.432816 -2.772874 -0.158558 -9.980797 172.707974"),
          (1000, 2500, "18.563083 12.257357 -2.859786 0.268238 1.977990 -1.147438 156.288133"),
          (2500, 6000, "43.413560 -4.293079 1.272428 -0.096876 -20.533862 -38.515158 162.081354"))),
    (2, ((298, 1400, "19.99563 49.77119 -15.37599 1.921168 0.189174 -53.30667 203.8591"),
         (1400, 6000, "52.02427 18.48801 -3.765128 0.248541 -12.45799 -85.53895 223.8022"))),
)


def _reaction_coefficients(temperature):
    rows = []
    for nu, table in _SHOMATE:
        values = next(coeff for lo, hi, coeff in table if lo <= temperature <= hi)
        rows.append([nu*Q(x) for x in values.split()])
    return tuple(map(sum, zip(*rows)))


def equilibrium_kp(T):
    """Enclose f_NH3²/(f_N2 f_H2³) at equilibrium, in bar^-2 (1 bar standard).

    Encloses evaluation of the tabulated fits, not experimental uncertainty.
    Split at every change of coefficients, including both fits at a joint.
    """
    temperature = iv(T)
    if temperature.lower < 298 or temperature.upper > 6000:
        raise ArithmeticError("outside_NIST_Shomate_range")
    values = []
    edges = (298, 500, 1000, 1400, 2000, 2500, 6000)
    for left, right in zip(edges, edges[1:]):
        segment = temperature.intersect(I(left, right))
        if segment is None:
            continue
        a, b, c, d, e, f, g = _reaction_coefficients((left+right)//2)
        t = segment/1000
        # van 't Hoff: d ln K / dT = ΔH/(R T²). Use endpoints only when
        # the sign is certified over this entire piece of the temperature box.
        enthalpy = t*(a+t*(b/2+t*(c/3+t*d/4)))-e/t+f
        points = (iv(t.lower), iv(t.upper)) if t.width and not enthalpy.contains(0) else (t,)
        for u in points:
            minus_g_over_T = a*(log_positive(u)-1)+u*(b/2+u*(c/6+u*d/12))+e/(2*u**2)-f/u+g
            values.append(exp_interval_pos(rounded(minus_g_over_T/Q("8.314462618"))))
    kp = hull(values)
    # Outward six-significant-digit reporting grid, including the rounded
    # literature anchors. Keep at least six digits also for very small K.
    grid = 10**5
    while kp.lower*grid < 10**5:
        grid *= 10
    return rounded(kp, grid)


class _NonSynthesis(Enclosure):
    thermodynamic_regime = "decomposition_or_equilibrium"


def _arrhenius(b, suffix=""):
    return b["A"+suffix]*exp_interval_pos(rounded(-b["Ea"+suffix]/(b["R_gas"]*b["T_temp"])))


def _orders(values, cross):
    alpha, beta, gamma = pressure_orders(values, cross)
    return dict(alpha_N2=alpha, beta_H2=beta, gamma_NH3=gamma)


def _surface_model(kind, b, f, cross, k):
    fn, fh, _ = f
    s = sqrt_interval(b["K_H"]*fh)
    factor, partition = fn, U
    dp = (O, O, O)
    molecular = kind in (DISTAL, ALTERNATING)
    if molecular:
        terminal = b["K_NNH2" if kind == DISTAL else "K_N2H2"]*fn*fh
        early = b["K_N2"]*fn if kind == DISTAL else O
        middle = b["K_NNH"]*fn*sqrt_interval(fh) if kind == DISTAL else O
        partition = 1+early+middle+terminal
        dp = ((partition-1)/partition, (middle/2+terminal)/partition, O)
        factor = terminal
    rate = 2*k*factor/_arrhenius(b, "_hyd")
    powers = {PURE: (0, 2), PARALLEL: (0, 2), ASSISTED: (1, 1), DISTAL: (1, 1), ALTERNATING: (2, 1)}
    return SurfaceSystem(s, rate, b["a_HH"], b["a_TS"], b["c_g"], partition, *powers[kind],
                         (U, iv(int(molecular)), O), dp, cross)


def _surface(spec, b, f, cross, k):
    kind = parent_kind(spec)
    model = _surface_model(kind, b, f, cross, k)
    if spec.weak_nitrogen:
        result = solve_frumkin(model.s, model.a_HH, model.a_TS, assisted=kind == ASSISTED)
        if result.status != "certified":
            return result
        h, n = result.theta, O
        obs = _orders((U, result.order_partition, O), cross)
        obs.update(theta_H=h, theta_N=n, rho_NIER=obs["beta_H2"])
    else:
        result = solve_surface(model)
        if result.status != "certified":
            return result
        h, n = result.theta
        obs = dict(result.observables)
    # Reconstruct per certified cell to retain the h,n correlation.
    states = ((h, n),) if spec.weak_nitrogen else (r.root for r in result.records if r.root)
    rates, totals = [], []
    hyd = _arrhenius(b, "_hyd")
    for h, n in states:
        v = (1-h-n)/model.partition
        rates.append(model.rate*hyd*v**model.v_power*h**model.h_power
                     *exp_interval_pos(rounded(-model.a_TS*h)))
        totals.append(n+(model.partition-1)*v)
    obs.update(tof_nh3=hull(rates), theta_N_total=hull(totals).intersect(_UNIT_IV),
               theta_NHx=n if kind in (DISTAL, ALTERNATING) else (n/2 if kind == ASSISTED else O))
    if kind in (PURE, PARALLEL, ASSISTED):
        obs["nier_zero_h2_rate"] = b["eta_esc"]*obs["tof_nh3"]/2
    return replace(result, observables=obs)


_UNIT_IV = I(0, 1)


def _fraction_occupied(u):
    return 1-1/(1+u)


def _electride(b, f, cross, k):
    fn, fh, fa = f
    s = sqrt_interval(b["K_H"]*fh)
    un, ua = sqrt_interval(b["K_N"]*fn), b["K_NH3"]*fa
    partition = 1+un+ua
    cage = _fraction_occupied(b["K_cage"]*s)
    result = solve_frumkin(s/partition, b["a_HH"])
    if result.status != "certified":
        return result
    h = result.theta
    v = (1-h)/partition
    n = un*v
    # n/(1-h) = un/partition avoids division by a vanishing enclosure.
    slopes = [(2-3*x)/(1+a*x*(1-x)) for a, x in result.cells]
    slope = hull(slopes)
    elasticities = ((1-un/partition*(1+slope))/2, (1-cage+slope)/2, -ua/partition*(1+slope))
    obs = _orders(elasticities, cross)
    obs.update(theta_H=h, theta_N=n, theta_NHx=ua*v, theta_N_total=(un+ua)*v,
               theta_vac=v, phi_H_minus=cage, tof_nh3=k*n*cage*h**2)
    return replace(result, observables=obs, order_direct=None, order_partition=None)


def _mvk(spec, b, f, cross, k):
    fn, fh, fa = f
    distal = spec.branch == "distal_m1"
    nu = b["vacancy_order"]
    if nu != iv(spec.vacancy_order):
        raise ValueError("vacancy_order changes require a matching kinetic specification")
    order = int(nu.lower)
    supply = k*fn*(sqrt_interval(fh) if distal else U)
    if spec.vacancy_pinned:
        vacancy = b["phi_V0"]
        cleavage = supply*vacancy**order
        result = Enclosure("certified")
        obs = {}
        if fh.lower > 0:
            obs["rho_NIER"] = _orders((U, iv(Q(int(distal), 2)), O), cross)["beta_H2"]
    else:
        if fh.lower <= 0 or fa.lower <= 0:
            return Enclosure("inconclusive", "steady_vacancy_requires_positive_H2_and_NH3")
        result = solve_frumkin(sqrt_interval(b["K_H"]*fh), b["a_HH"])
        if result.status != "certified":
            return result
        h = result.theta
        vacancy = _fraction_occupied(b["K_V"]*fh*sqrt_interval(fh)/fa)
        ua = b["K_NH3"]*fa
        psi = (1-h)/(1+ua)
        cleavage = supply*vacancy**order*psi
        b_psi = hull(-x/(2*(1+a*x*(1-x))) for a, x in result.cells)
        g_psi = -_fraction_occupied(ua)
        beta = Q(int(distal), 2)+Q(3*order, 2)*(1-vacancy)+b_psi
        gamma = -order*(1-vacancy)+g_psi
        obs = _orders((U, beta, gamma), cross)
        result = replace(result, order_direct=None, order_partition=None)
        obs.update(theta_H=h, theta_NHx=ua*psi, theta_N_total=ua*psi,
                   tof_nh3=2*cleavage, rho_NIER=obs["beta_H2"])
    exchange = b["eta_esc"]*cleavage
    labelled = b["n15_feed"]*(1-exp_interval_pos(rounded(-exchange*b["exchange_time"])))
    obs.update(phi_V=vacancy, nier_zero_h2_rate=exchange,
               lattice_n15_fraction=labelled.intersect(_UNIT_IV))
    return replace(result, observables=obs)


def evaluate_thermal(graph, box=None, *, budget=None):
    """Return a Tier A enclosure. No observable is emitted for an unresolved system."""
    def solve():
        spec = graph.kinetic_spec
        kind = parent_kind(spec)
        b = _parameter_box(graph, box, _steps(kind), _bounds(spec))
        gas = _gas(b, spec.use_pr)
        if isinstance(gas, Enclosure):
            return gas
        f, cross, phi = gas
        k = _arrhenius(b)
        if kind == PARALLEL:
            k += _arrhenius(b, "_parallel")
        if spec.weak_nitrogen and f[1] == O:
            # h=n=0 in the weak-N projection. Do not extrapolate production
            # stoichiometry to a feed without hydrogen.
            exchange = O if kind == ASSISTED else b["eta_esc"]*k*f[0]
            return Enclosure("certified", observables={"nier_zero_h2_rate": exchange,
                                                       "fugacity_coeff_N2": phi})
        if not spec.vacancy_pinned and f[1].lower <= 0:
            return Enclosure("inconclusive", "zero_hydrogen_steady_state")
        if not spec.vacancy_pinned:
            kp = equilibrium_kp(b["T_temp"])
            quotient = f[2]**2/(f[0]*f[1]**3)
            approach = quotient/kp
            if approach.upper >= 1:
                return _NonSynthesis("inconclusive", _NonSynthesis.thermodynamic_regime)
        if kind in (DIRECT, VACANCY):
            result = _mvk(spec, b, f, cross, k)
        elif kind == ELECTRIDE:
            result = _electride(b, f, cross, k)
        else:
            result = _surface(spec, b, f, cross, k)
        if result.status != "certified":
            return result
        obs = dict(result.observables, fugacity_coeff_N2=phi)
        if kind in (PURE, PARALLEL, ASSISTED, DISTAL, ALTERNATING) and obs["tof_nh3"].lower > 0:
            factor = exp_interval_pos(rounded(b["zpe_shift"]/(b["R_gas"]*b["T_temp"])))
            if b["K_H_over_K_D"] != U or factor != U:
                deuterated = dict(b, K_H=b["K_H"]/b["K_H_over_K_D"])
                other = _surface(spec, deuterated, f, cross, k/factor)
                if other.status != "certified":
                    return other
                obs["kie_H2_D2"] = obs["tof_nh3"]/other.observables["tof_nh3"]
            else:
                obs["kie_H2_D2"] = U
        if spec.vacancy_pinned:
            return replace(result, observables=obs)
        obs.update(K_p=kp, reaction_quotient=quotient, beta_eq=approach)
        return net_synthesis(replace(result, observables=obs), approach, cross)

    return bounded(solve, budget)
