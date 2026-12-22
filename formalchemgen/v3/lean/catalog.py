"""Exact imports and constants in the Lean 4.36 chemistry libraries."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Constraint:
    module_path: str
    declaration: str


ELEMENT_BALANCED = Constraint(
    "Chemlib.Foundations.Stoichiometry",
    "Chemlib.Foundations.Stoichiometry.ElementBalanced",
)
POSITIVE_BALANCING = Constraint(
    "FormalChem.Foundations.ReactionBalancing",
    "FormalChem.Foundations.ReactionBalancing.exists_pos_balancing_iff",
)
_TAFEL = "Chemlib.Electrochemistry.TafelIdentifiability.NonUniqueness"

CATALOG = (
    ELEMENT_BALANCED,
    POSITIVE_BALANCING,
    Constraint("Chemlib.Kinetics.DetailedBalance",
               "Chemlib.Kinetics.DetailedBalance.productCycle_iff_chemicalPotential"),
    Constraint("FormalChem.Thermodynamics.DeDonderAffinity",
               "FormalChem.Thermodynamics.DeDonderAffinity.mass_action_network_nonneg"),
    Constraint("Chemlib.Electrochemistry.InterfaceKinetics",
               "Chemlib.Electrochemistry.InterfaceKinetics.inverseThermalVoltage"),
    Constraint("Chemlib.Electrochemistry.ButlerVolmer", "Chemlib.Electrochemistry.bvCurrent"),
    Constraint("Chemlib.SurfaceAndCatalysis.Simplex", "Chemlib.SurfaceAndCatalysis.ReducedClosedSimplex"),
    Constraint("FormalChem.Composition.ExperimentalFalsification",
               "FormalChem.Composition.ExperimentalFalsification.falsification_of_outside_bounds"),
    Constraint(_TAFEL, "Chemlib.Electrochemistry.TafelIdentifiability.NonUniqueness.vhDuality_current_eq"),
    Constraint(_TAFEL, "Chemlib.Electrochemistry.TafelIdentifiability.NonUniqueness.vhDuality_theta_strict_separation"),
    Constraint(_TAFEL, "Chemlib.Electrochemistry.TafelIdentifiability.NonUniqueness.exact_120_three_way_collision"),
)

# Additional import probes. An import alone never discharges an obligation.
SUPPORT_MODULES = (
    "Chemlib.Foundations.Units",
    "Chemlib.Foundations.DimensionalLaws",
    "Chemlib.Thermodynamics.StoichiometryBridge",
    "Chemlib.SurfaceAndCatalysis.CatalyticCycle",
    "Chemlib.Composition.SymmetricMonoidalNetworks",
    "FormalChem.Electrochemistry.FaradayLaws",
    "FormalChem.SurfaceAndCatalysis.LangmuirHinshelwood",
    "FormalChem.Composition.MultiPointFalsification",
    "FormalChem.Composition.RuleSchemes",
)
