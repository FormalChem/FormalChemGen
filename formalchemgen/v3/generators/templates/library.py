"""Finite public reaction families. Bounds are search priors, not measurements."""

from dataclasses import dataclass
from fractions import Fraction as F

from ....units import (DIM_ONE, DIM_POTENTIAL, DIM_PRESSURE, DIM_RATE_FIRST_ORDER,
                       DIM_TEMPERATURE, DIM_TIME, Dimension7D)
from ...contracts import encode_rat


@dataclass(frozen=True)
class Species:
    composition: dict[str, int]
    phase: str = "gas"
    charge: int = 0
    sites: int = 0


def ads(*, sites=1, **atoms):
    return Species(atoms, "surface", sites=sites)


SPECIES = {
    "vac": ads(), "proton": Species({"H": 1}, "aqueous", 1),
    "electron": Species({}, "electrode", -1),
    "H2": Species({"H": 2}), "H_s": ads(H=1), "H_alt": ads(H=1),
    "CO2": Species({"C": 1, "O": 2}), "CO2_s": ads(C=1, O=2),
    "CO": Species({"C": 1, "O": 1}), "CO_s": ads(C=1, O=1),
    "H2O": Species({"H": 2, "O": 1}), "water": Species({"H": 2, "O": 1}, "liquid"),
    "OH_s": ads(O=1, H=1), "O_s": ads(O=1),
    "COOH_s": ads(C=1, O=2, H=1), "HCOO_s": ads(C=1, O=2, H=1),
    "HCOOH": Species({"C": 1, "H": 2, "O": 2}, "aqueous"),
    "CHO_s": ads(C=1, O=1, H=1), "H2CO": Species({"C": 1, "H": 2, "O": 1}),
    "OCCO_s": ads(C=2, O=2, sites=2), "OCCOH_s": ads(C=2, O=2, H=1, sites=2),
    "glyoxal": Species({"C": 2, "H": 2, "O": 2}, "aqueous"),
    "H2COO_s": ads(C=1, H=2, O=2), "H2CO_s": ads(C=1, H=2, O=1),
    "CH3O_s": ads(C=1, H=3, O=1), "CH2OH_s": ads(C=1, H=3, O=1),
    "CH3OH": Species({"C": 1, "H": 4, "O": 1}),
    "A": Species({"C": 2, "H": 6, "O": 1}), "B": Species({"C": 2, "H": 6, "O": 1}),
    "A_s": ads(C=2, H=6, O=1), "B_s": ads(C=2, H=6, O=1),
}


@dataclass(frozen=True)
class Step:
    """Space-separated species names, repeated for integer multiplicities."""

    name: str
    left: str
    right: str
    reversible: bool = True


Path = tuple[Step, ...]
Choices = tuple[Path, ...]


def competing(first: Path, second: Path) -> Choices:
    return first, second, first + second


@dataclass(frozen=True)
class Control:
    name: str
    lower: F
    upper: F
    dimension: Dimension7D


@dataclass(frozen=True)
class Family:
    # Choose one path per group. Paths in distinct groups share intermediates.
    groups: tuple[Choices, ...]
    controls: tuple[Control, ...]
    outputs: tuple[str, ...]
    gap: str


VOLMER = Step("volmer", "vac proton electron", "H_s")
HYDROGEN = competing((Step("heyrovsky", "H_s proton electron", "H2 vac"),),
                      (Step("tafel", "H_s H_s", "H2 vac vac"),))
CO2_ADS = Step("adsorb_co2", "CO2 vac", "CO2_s")
CO_DES = Step("release_co", "CO_s", "CO vac")
AMBIENT = Control("temperature", F(280), F(350), DIM_TEMPERATURE)
THERMAL = Control("temperature", F(450), F(600), DIM_TEMPERATURE)

HER = Family(
    (((VOLMER,),), HYDROGEN,
     ((), (Step("site_exchange", "H_s", "H_alt"),
           Step("cross_recombination", "H_s H_alt", "H2 vac vac")))),
    (AMBIENT, Control("eta", F(-1), F(1), DIM_POTENTIAL)),
    ("H2",),
    "Effective rates at fixed overpotential. Potential dependence requires calibration.",
)

CO2RR = Family(
    (((VOLMER, CO2_ADS,
       Step("carboxyl", "CO2_s proton electron", "COOH_s"),
       Step("co_formation", "COOH_s proton electron", "CO_s water"),
       CO_DES, Step("co_coupling", "CO_s CO_s", "OCCO_s"),
       Step("dimer_protonation", "OCCO_s proton electron", "OCCOH_s"),
       Step("glyoxal_release", "OCCOH_s proton electron", "glyoxal vac vac")),),
     HYDROGEN,
     competing((Step("formate", "CO2_s proton electron", "HCOO_s"),
                Step("acid_release", "HCOO_s proton electron", "HCOOH vac")),
               (Step("formyl", "CO_s proton electron", "CHO_s"),
                Step("aldehyde_release", "CHO_s proton electron", "H2CO vac")))),
    (AMBIENT, Control("V_op", F(2), F(5), DIM_POTENTIAL),
     Control("t_op", F(1), F(180), DIM_TIME), Control("t_regen", F(1), F(90), DIM_TIME)),
    ("CO", "H2", "HCOOH", "H2CO", "glyoxal"),
    "On-pulse steady rates with zero regeneration flux. Transients and transport unresolved.",
)

METHANOL = Family(
    (((CO2_ADS, Step("dissociate_h2", "H2 vac vac", "H_s H_s"),
       Step("carboxyl", "CO2_s H_s", "COOH_s vac"),
       Step("rwgs", "COOH_s vac", "CO_s OH_s"), CO_DES,
       Step("water_release", "OH_s H_s", "H2O vac vac")),),
     competing((Step("formate", "CO2_s H_s", "HCOO_s vac"),
                Step("dioxymethylene", "HCOO_s H_s", "H2COO_s vac"),
                Step("scission", "H2COO_s vac", "H2CO_s O_s"),
                Step("hydroxyl", "O_s H_s", "OH_s vac")),
               (Step("formyl", "CO_s H_s", "CHO_s vac"),
                Step("formaldehyde", "CHO_s H_s", "H2CO_s vac"))),
     competing((Step("methoxy", "H2CO_s H_s", "CH3O_s vac"),
                Step("methoxy_release", "CH3O_s H_s", "CH3OH vac vac")),
               (Step("hydroxymethyl", "H2CO_s H_s", "CH2OH_s vac"),
                Step("hydroxymethyl_release", "CH2OH_s H_s", "CH3OH vac vac")))),
    (THERMAL, Control("pressure", F(10**5), F(10**7), DIM_PRESSURE),
     Control("space_velocity", F(1), F(20), DIM_RATE_FIRST_ORDER)),
    ("CH3OH", "CO"),
    "Local Langmuir-Hinshelwood rates. Fixed-bed gradients and residence time unresolved.",
)

ISOMERIZATION = Family(
    (competing((Step("isomerize", "A", "B"),),
               (Step("bind", "A vac", "A_s"), Step("rearrange", "A_s", "B_s"),
                Step("release", "B_s", "B vac"))),),
    (AMBIENT,), ("B",), "Isomers share composition. Catalyst identity unspecified.",
)

FAMILIES = {"her": HER, "co2rr_pulsed": CO2RR, "thermal_meoh": METHANOL,
            "isomerization": ISOMERIZATION}


def binding(quantity, dimension):
    axes = ("L", "M", "T", "I", "Theta", "N", "J")
    return dict(physical_quantity=quantity, unit=dimension.format_si_unit(),
                dimension_7d={k: encode_rat(v) for k, v in zip(axes, dimension)},
                to_si_scale=encode_rat(1), to_si_offset=encode_rat(0))


def interval(lower, upper):
    return dict(lower=encode_rat(lower), upper=encode_rat(upper))


def rate_parameter(name):
    return dict(name=name, prior=interval(F(1, 100), F(100)),
                unit_binding=binding("turnover_frequency", DIM_RATE_FIRST_ORDER),
                basis="assumed", provenance="Positive site-normalized mass-action prior")


def operating_vars(family, activities, contractions):
    rows = []
    for control in family.controls:
        lo, hi = control.lower, control.upper
        for _ in range(contractions):
            trim = (hi - lo) / 4
            lo, hi = lo + trim, hi - trim
        rows.append(dict(name=control.name, bounds=interval(lo, hi),
                         unit_binding=binding(control.name, control.dimension)))
    for name in sorted(activities):
        surface = SPECIES[name].sites > 0
        lo, hi = (F(0), F(1, SPECIES[name].sites)) if surface else (F(1, 100), F(10))
        rows.append(dict(name="a_" + name, bounds=interval(lo, hi),
                         unit_binding=binding("coverage" if surface else "activity", DIM_ONE)))
    return rows


def obligations(names, surface):
    def ref(key, module, declaration, **bindings):
        return dict(obligation_id=key, module_path=module, declaration=declaration,
                    premise_bindings=bindings)

    stoich = "Chemlib.Foundations.Stoichiometry"
    balance = "Chemlib.Kinetics.DetailedBalance"
    rows = [
        ref("elements", stoich, stoich + ".ElementBalanced",
            E="stoichiometry.species.composition", S="stoichiometry.reactions"),
        ref("cycle", balance, balance + ".productCycle_iff_chemicalPotential",
            N="stoichiometry", k="parameters", gas="gas constant", temp="temperature",
            hg="gas constant > 0", ht="temperature > 0"),
    ]
    if surface:
        rows.append(ref("coverage", "Chemlib.SurfaceAndCatalysis.Simplex",
                        "Chemlib.SurfaceAndCatalysis.ReducedClosedSimplex",
                        θ="site-weighted adsorbate coverages"))
    if names == {"volmer", "heyrovsky"}:
        module = "Chemlib.Electrochemistry.TafelIdentifiability.NonUniqueness"
        for suffix in ("current_eq", "theta_strict_separation"):
            rows.append(ref(suffix, module, module + ".vhDuality_" + suffix,
                            f="inverse thermal voltage", hf="0 < f", M="duality rate ratio",
                            hM="1 < M", c="a_proton", hc="0 < a_proton", η="eta"))
    return rows
