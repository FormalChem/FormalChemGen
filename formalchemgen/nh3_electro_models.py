"""Aqueous CHE and Li-SEI ammonia cycles with explicit electron accounting."""

from fractions import Fraction as Q
from functools import partial

from .krawczyk_interval import Enclosure, O, bounded, exp_interval_pos, iv, log_positive, rounded
from .nh3_thermal_models import (
    _GASES, _NONNEG, _POS, _SURFACE, _UNIT, _assume, _graph, _parameter_box, _pools,
)
from .schema import (
    BV_RATIO, ELECTRIC_POTENTIAL, MOLAR_CHARGE, MOLAR_ENTROPY, SURFACE_PROJECTION, TEMPERATURE,
    TIME_DIM, Dimension7D, LinearBound, NH3ElectroKineticSpec, ReactionStep, Species, spec_parameters,
)

DISSOCIATIVE = "NH3_Aqueous_CHE_Dissociative"
ASSOCIATIVE = "NH3_Aqueous_CHE_Associative"
BULK = "NH3_LiSEI_BulkMetal"
ALLOY = "NH3_LiSEI_UnderpotentialAlloy"
LIH = "NH3_LiSEI_LiHCompeting"
ELECTRO_KINDS = (DISSOCIATIVE, ASSOCIATIVE, BULK, ALLOY)
FROZEN_ELECTRO_KINDS = ("NH3_Aqueous_CHE_HER", "NH3_LiSEI_BulkLi0", "NH3_LiSEI_CatalyticAlloy", LIH)
_ALIASES = dict(zip(FROZEN_ELECTRO_KINDS, (ASSOCIATIVE, BULK, ALLOY, LIH)))
ELECTRO_LAYOUT = {DISSOCIATIVE: "aqueous_dissociative", ASSOCIATIVE: "aqueous_che",
                  BULK: "bulk_sei", ALLOY: "alloy_sei", LIH: "bulk_sei"}
ELECTRO_LAYOUT.update({name: ELECTRO_LAYOUT[k] for name, k in _ALIASES.items()})
_PHASES = {**_SURFACE, "*SEI": {}, "LiH": {"Li": 1, "H": 1}, "Ga": {"Ga": 1}, "Ga_Li": {"Ga": 1, "Li": 1},
           "Li0_bulk": {"Li": 1}, "Li3N_surf": {"Li": 3, "N": 1}}


def _reaction(name, lhs, rhs, params=(), reversible=False):
    law = "butler_volmer" if "e_minus" in lhs else "mass_action_surface"
    return ReactionStep(name, lhs, rhs, law, params, reversible)


def _steps(kind):
    if kind in (DISSOCIATIVE, ASSOCIATIVE):
        nrr = ("k_N", "a_N2", "c_H", "alpha_N", "U", "E_N")
        if kind == DISSOCIATIVE:
            split = (_reaction("E2", {"N2*": 1, "*": 1}, {"N*": 2}, ("k_N", "a_N2")),)
        else:
            split = (
                _reaction("E2", {"N2*": 1, "H_plus": 1, "e_minus": 1}, {"NNH*": 1}, nrr),
                _reaction("E3", {"NNH*": 1, "H_plus": 2, "e_minus": 2}, {"N*": 1, "NH3": 1}),
            )
        return (
            _reaction("E1", {"N2": 1, "*": 1}, {"N2*": 1}, ("a_N2",), True),
            *split,
            _reaction("E4", {"N*": 1, "H_plus": 3, "e_minus": 3}, {"NH3": 1, "*": 1},
                      ("k_N", "c_H", "alpha_N", "U", "E_N") if kind == DISSOCIATIVE else ()),
            _reaction("H1", {"H_plus": 1, "e_minus": 1, "*": 1}, {"H*": 1},
                      ("k_H", "c_H", "alpha_H", "U", "E_H"), True),
            _reaction("H2", {"H*": 1, "H_plus": 1, "e_minus": 1}, {"H2": 1, "*": 1}),
        )

    # One occupied SEI place per Li or nitride unit. Empty places balance the
    # change in formula-unit count. Ga and Ga-Li have a separate invariant.
    if kind == ALLOY:
        deposition = _reaction("A1", {"Li_plus": 6, "e_minus": 6, "Ga": 6}, {"Ga_Li": 6},
                               ("a_Li", "U", "U_eq_bulk"), True)
        nitridation = _reaction("A2", {"Ga_Li": 6, "N2": 1, "*SEI": 2},
                                {"Li3N_surf": 2, "Ga": 6}, ("k_alloy", "n_coeff", "a_N2", "alpha_N"))
    else:
        deposition = _reaction("L1", {"Li_plus": 6, "e_minus": 6, "*SEI": 6}, {"Li0_bulk": 6},
                               ("U", "U_eq_bulk"), True)
        nitridation = _reaction("L2", {"Li0_bulk": 6, "N2": 1}, {"Li3N_surf": 2, "*SEI": 4},
                                ("n_coeff", "k_N", "a_N2", "alpha_N"))
    return (
        deposition, nitridation,
        _reaction("A3" if kind == ALLOY else "L3", {"Li3N_surf": 2, "H_plus": 6},
                  {"NH3": 2, "Li_plus": 6, "*SEI": 2}, ("c_SEI", "h_coeff", "n_coeff", "a_N2")),
        _reaction("HER", {"H_plus": 2, "e_minus": 2}, {"H2": 1},
                  ("h_coeff", "k_H", "c_SEI", "n_coeff", "a_N2", "alpha_H", "U", "U_eq_bulk")),
        _reaction("S1", {"Li_plus": 1, "H_plus": 1, "e_minus": 2, "*SEI": 1}, {"LiH": 1},
                  ("lambda_LiH", "r_LiH")),
    )


def _constraints(kind):
    if kind in (DISSOCIATIVE, ASSOCIATIVE):
        law = (_assume("H6_split_then_clear", "Serial chemical N2 cleavage and PCET clearance share k_N.")
               if kind == DISSOCIATIVE else
               _assume("H6_first_pcet", "First PCET to NNH controls the nitrogen flux."))
        return (SURFACE_PROJECTION, BV_RATIO,
                law,
                _assume("H6_aqueous_unthrottled_proton", "HER receives the aqueous proton supply."))
    common = (SURFACE_PROJECTION, BV_RATIO,
              _assume("H6_sei_proton_throttle", "NRR and HER share a competitive Langmuir factor. "
                      "n_coeff and h_coeff are K_N and K_H. Electron activity e is normalized to one. "
                      "Both BV factors use the lithium phase overpotential."),
              _assume("H7_lih_competing_branch_2e", "Each irreversibly lost LiH consumes two electrons."),
              _assume("H7_loss_ratio", "Parasitic loss is measured in ammonia-equivalent charge units."))
    if kind == ALLOY:
        return (*common,
                _assume("H7_underpotential_alloy_activity", "Lithium activity in the alloy lies in (0,1)."),
                _assume("H7_alloy_nitridation_k_pos", "Positive alloy nitridation requires k_alloy > 0."))
    return (*common, _assume("H7_bulk_li0_activity_unity", "Bulk lithium has unit activity."),
            _assume("H7_no_preexisting_li0", "No stored lithium supplies the initial nitride."))


def _bounds(spec):
    bounds = dict.fromkeys(dict(spec_parameters(spec)), _POS)
    bounds.update(dict.fromkeys(("U", "U_eq_bulk", "E_N", "E_H"), LinearBound()))
    bounds.update(dict.fromkeys(("c_SEI", "c_H", "h_coeff", "k_alloy", "r_LiH", "eta_loss",
                                "k_H", "duration"), _NONNEG))
    bounds.update(a_Li=LinearBound(0, 1, True, True), alpha_H=_UNIT, alpha_N=_UNIT,
                  lambda_LiH=LinearBound(0, 1, strict_lower=True))
    if spec.mechanism_kind == LIH:
        bounds["r_LiH"] = _POS
    if spec.site_pool_layout in ("aqueous_che", "aqueous_dissociative"):
        bounds["eta_loss"] = bounds["r_LiH"] = LinearBound(0, 0)
    return bounds


_FLUX = Dimension7D(L=-2, N=1, T=-1)
_DIMENSIONS = dict(T_temp=TEMPERATURE, F_faraday=MOLAR_CHARGE, R_gas=MOLAR_ENTROPY,
                   U=ELECTRIC_POTENTIAL, U_eq_bulk=ELECTRIC_POTENTIAL,
                   E_N=ELECTRIC_POTENTIAL, E_H=ELECTRIC_POTENTIAL,
                   k_N=_FLUX, k_H=_FLUX, k_alloy=_FLUX, r_LiH=_FLUX,
                   area=Dimension7D(L=2), duration=TIME_DIM, solution_mass=Dimension7D(M=1))


def build_nh3_electro(mechanism_kind=ASSOCIATIVE, **parameters):
    if mechanism_kind not in ELECTRO_LAYOUT:
        raise ValueError(f"unknown electrochemical mechanism {mechanism_kind}")
    kind = _ALIASES.get(mechanism_kind, mechanism_kind)
    aqueous = kind in (DISSOCIATIVE, ASSOCIATIVE)
    if aqueous:
        parameters.setdefault("eta_loss", Q(0))
    if kind == LIH:
        parameters.setdefault("r_LiH", Q(1, 10**7))
    spec = NH3ElectroKineticSpec(mechanism_kind=mechanism_kind, site_pool_layout=ELECTRO_LAYOUT[mechanism_kind],
                                 **parameters)
    species = [Species(s, "surface", _PHASES[s], 1, 0) for pool in _pools(spec) for s in pool]
    species.extend(Species(s, "gas", comp, 0, 0) for s, comp in _GASES.items())
    species.extend((Species("H_plus", "aqueous", {"H": 1}, 0, 1), Species("e_minus", "electron", (), 0, -1)))
    if not aqueous:
        species.append(Species("Li_plus", "aqueous", {"Li": 1}, 0, 1))
    return _graph(spec, tuple(species), _steps(kind), _constraints(kind), _bounds(spec), _DIMENSIONS)


NH3_Aqueous_CHE_Dissociative = partial(build_nh3_electro, DISSOCIATIVE)
NH3_Aqueous_CHE_Associative = partial(build_nh3_electro, ASSOCIATIVE)
NH3_LiSEI_BulkMetal = partial(build_nh3_electro, BULK)
NH3_LiSEI_UnderpotentialAlloy = partial(build_nh3_electro, ALLOY)
NH3_Aqueous_CHE_HER = partial(build_nh3_electro, "NH3_Aqueous_CHE_HER")
NH3_LiSEI_BulkLi0 = partial(build_nh3_electro, "NH3_LiSEI_BulkLi0")
NH3_LiSEI_CatalyticAlloy = partial(build_nh3_electro, "NH3_LiSEI_CatalyticAlloy")
NH3_LiSEI_LiHCompeting = partial(build_nh3_electro, LIH)


def generate_nh3_electro_candidates(*, frozen_names=False):
    kinds = FROZEN_ELECTRO_KINDS if frozen_names else ELECTRO_KINDS
    return tuple(build_nh3_electro(k) for k in kinds)


def mutate_lih_competition(base, r_LiH):
    from .mutate import substitution
    if base.kinetic_spec.site_pool_layout != "bulk_sei":
        raise ValueError("expected bulk Li-SEI")
    if r_LiH <= 0:
        raise ValueError("a competing LiH branch requires a positive LiH flux")
    return substitution(base, "S1", base.node_map()["S1"], kinetic_updates={
        "r_LiH": r_LiH, "mechanism_kind": LIH, "site_pool_layout": "bulk_sei",
    }, name=LIH)


def _efficiency(j, eta, competing):
    # Monotone in NRR current. Caller requires strictly positive total current.
    def point(n, loss, other):
        return 1/(1+iv(loss)+iv(other)/n) if n else O
    lo = point(j.lower, eta.upper, competing.upper)
    hi = point(j.upper, eta.lower, competing.lower)
    return lo.hull(hi)


def evaluate_electro(graph, box=None, *, budget=None):
    def solve():
        spec = graph.kinetic_spec
        kind = _ALIASES.get(spec.mechanism_kind, spec.mechanism_kind)
        b = _parameter_box(graph, box, _steps(kind), _bounds(spec))
        faraday = b["F_faraday"]
        slope = faraday/(b["R_gas"]*b["T_temp"])
        aqueous = kind in (DISSOCIATIVE, ASSOCIATIVE)
        alloy = kind == ALLOY
        shift = O
        if aqueous:
            eq, supply = b["E_N"], b["k_N"]
        elif alloy:
            shift = -log_positive(b["a_Li"])/slope
            eq, supply = b["U_eq_bulk"]+shift, b["k_alloy"]*b["a_Li"]
        else:
            eq, supply = b["U_eq_bulk"], b["k_N"]
        drive = b["U"]-eq
        inactive = not aqueous and (drive.lower >= 0 if alloy else drive.lower > 0)
        bv_n = O if inactive else exp_interval_pos(rounded(-b["alpha_N"]*slope*drive))
        if aqueous:
            pcet = b["c_H"]*bv_n
            # Add waiting times for N2 splitting and NHx clearance. At large
            # cathodic drive only the associative branch keeps growing.
            cycles = supply*b["a_N2"]*pcet
            if kind == DISSOCIATIVE:
                cycles /= b["a_N2"]+pcet
            her = 2*faraday*b["k_H"]*b["c_H"]*exp_interval_pos(
                rounded(-b["alpha_H"]*slope*(b["U"]-b["E_H"])))
        else:
            # ElectroLiSEI.ElectrochemicalParams.commonFactor, e = 1.
            ce = b["c_SEI"]
            kn_a = b["n_coeff"]*b["a_N2"]
            kh_ce = b["h_coeff"]*ce
            common = ce/(1+kh_ce+kn_a)
            supply *= kn_a
            cycles = supply*bv_n*common
            if (drive.upper >= 0 if alloy else drive.upper > 0):
                cycles = O.hull(cycles)
            bv_h = exp_interval_pos(rounded(-b["alpha_H"]*slope*drive))
            her = 2*faraday*b["k_H"]*bv_h*kh_ce*common
        j = 6*faraday*cycles
        eta = O if aqueous else b["eta_loss"]
        lih = O if aqueous else 2*faraday*b["r_LiH"]
        competing = her+b["lambda_LiH"]*lih
        rate = j/(3*faraday)
        moles = rate*b["area"]*b["duration"]
        obs = dict(j_nrr=j, j_her=her, j_lih=lih,
                   j_loss=eta*j, j_total=(1+eta)*j+competing,
                   nh3_yield_rate=rate, nh3_moles_nmol=moles*10**9,
                   nh3_conc_ppb=moles*Q("0.017031")*10**9/b["solution_mass"])
        if obs["j_total"].lower > 0:
            if not aqueous and j.lower > 0 and lih == O:
                # Cancel the common factor only for strictly positive supply.
                ratio = exp_interval_pos(rounded((b["alpha_N"]-b["alpha_H"])*slope*drive))
                obs["faradaic_efficiency"] = 1/(1+eta+b["k_H"]*kh_ce*ratio/(3*supply))
            else:
                obs["faradaic_efficiency"] = _efficiency(j, eta, competing)
        if not aqueous:
            obs.update(eta_loss=eta, f_loss=1-1/(1+eta), fe_ceiling=1/(1+eta), r_loss=eta*rate)
        if alloy:
            obs["underpotential_shift"] = shift
        if her.lower > 0:
            obs["selectivity_ratio"] = j/her
        return Enclosure("certified", observables=obs)

    return bounded(solve, budget)
