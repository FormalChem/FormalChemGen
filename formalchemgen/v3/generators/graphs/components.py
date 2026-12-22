"""Typed open networks, their physical catalogue and hypothesis_candidate@1 lowering."""

from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Literal

from ....units import (DIM_CONCENTRATION, DIM_CURRENT_DENSITY, DIM_DIFFUSIVITY, DIM_FLUX,
                       DIM_LENGTH, DIM_MOLAR_CHARGE, DIM_MOLAR_ENERGY, DIM_MOLAR_ENTROPY,
                       DIM_ONE, DIM_POTENTIAL, DIM_PRESSURE, DIM_RATE_FIRST_ORDER,
                       DIM_TEMPERATURE, DIM_TIME, Dimension7D)
from ...contracts import MechanismCandidate, encode_rat, validate_contract

KIND = "typed_graph_rewrite"


def _unit(name, dimension):
    return dict(physical_quantity=name, unit=dimension.format_si_unit(),
                dimension_7d={key: encode_rat(v) for key, v in
                              zip(("L", "M", "T", "I", "Theta", "N", "J"), dimension)},
                to_si_scale=encode_rat(1), to_si_offset=encode_rat(0))


@dataclass(frozen=True)
class Quantity:
    name: str
    dimension: Dimension7D
    phase: str
    carrier: str

    def __post_init__(self):
        if not isinstance(self.dimension, Dimension7D) or not all((self.name, self.phase, self.carrier)):
            raise ValueError("expected a physical quantity with dimension, phase and carrier")


@dataclass(frozen=True)
class Port:
    name: str
    direction: Literal["in", "out"]
    quantity: Quantity

    def __post_init__(self):
        if not self.name or self.direction not in ("in", "out") or not isinstance(self.quantity, Quantity):
            raise ValueError("invalid port")


@dataclass(frozen=True)
class Reaction:
    name: str
    reactants: tuple[str, ...]
    products: tuple[str, ...]
    reversible: bool = True


@dataclass(frozen=True)
class Field:
    name: str
    dimension: Dimension7D
    lower: int | Fraction
    upper: int | Fraction
    operating: bool = False


@dataclass(frozen=True)
class Obligation:
    module: str
    declaration: str
    bindings: tuple[tuple[str, str], ...]


def _proof(module, symbol, **bindings):
    name = symbol if "." in symbol else f"{module}.{symbol}"
    return Obligation(module, name, tuple(bindings.items()))


@dataclass(frozen=True)
class Component:
    kind: str
    inputs: tuple[Port, ...]
    result: Quantity
    equation: str
    fields: tuple[Field, ...]
    proofs: tuple[Obligation, ...]
    reactions: tuple[Reaction, ...] = ()
    terminal: bool = False
    assumption: str = ""
    intermediates: tuple[tuple[Quantity, str], ...] = ()

    @property
    def ports(self):
        if self.terminal:
            return self.inputs
        return (*self.inputs, Port(self.result.name, "out", self.result))


FLUX = Quantity("flux", DIM_FLUX, "aqueous", "proton")
COVERAGE = Quantity("coverage", DIM_ONE, "surface", "adsorbed_hydrogen")
CURRENT = Quantity("current_density", DIM_CURRENT_DENSITY, "electrode", "electron")
RATE = Quantity("normalized_rate", DIM_RATE_FIRST_ORDER, "surface", "carbon_dioxide")
CONVERSION = Quantity("conversion", DIM_ONE, "gas", "carbon_dioxide")
CEILING = Quantity("equilibrium_conversion", DIM_ONE, "gas", "carbon_dioxide")
TEMPERATURE = Quantity("temperature", DIM_TEMPERATURE, "gas", "reactor")

# The electrode and packed bed have distinct site pools.
_SPECIES = {
    "proton": ({"H": 1}, 1, 0, "aqueous"),
    "electron": ({}, -1, 0, "electrode"),
    "vacancy": ({}, 0, 1, "surface"),
    "H_ads": ({"H": 1}, 0, 1, "surface"),
    "H2": ({"H": 2}, 0, 0, "gas"),
    "site": ({}, 0, 1, "surface"),
    "CO2": ({"C": 1, "O": 2}, 0, 0, "gas"),
    "CO": ({"C": 1, "O": 1}, 0, 0, "gas"),
    "H2O": ({"H": 2, "O": 1}, 0, 0, "gas"),
    "CO2_site": ({"C": 1, "O": 2}, 0, 1, "surface"),
    "H2_site": ({"H": 2}, 0, 1, "surface"),
    "COOH_site": ({"C": 1, "O": 2, "H": 1}, 0, 1, "surface"),
    "H_site": ({"H": 1}, 0, 1, "surface"),
    "OH_site": ({"O": 1, "H": 1}, 0, 1, "surface"),
    "CO_site": ({"C": 1, "O": 1}, 0, 1, "surface"),
}
_VOLMER = Reaction("volmer", ("proton", "electron", "vacancy"), ("H_ads",))
_HEYROVSKY = Reaction("heyrovsky", ("H_ads", "proton", "electron"), ("H2", "vacancy"))
_RWGS = (
    Reaction("co2_adsorption", ("CO2", "site"), ("CO2_site",)),
    Reaction("hydrogen_adsorption", ("H2", "site"), ("H2_site",)),
    Reaction("carboxyl_formation", ("CO2_site", "H2_site"), ("COOH_site", "H_site")),
    Reaction("carboxyl_split", ("COOH_site", "site"), ("CO_site", "OH_site")),
    Reaction("water_release", ("OH_site", "H_site"), ("H2O", "site", "site")),
    Reaction("co_release", ("CO_site",), ("CO", "site")),
)

_FILM = (Field("D", DIM_DIFFUSIVITY, Fraction(1, 10**10), Fraction(1, 10**8)),
         Field("L", DIM_LENGTH, Fraction(1, 10**6), Fraction(1, 10**4)),
         Field("drop", DIM_CONCENTRATION, 1, 10, True))
_INTERFACE = "Chemlib.Electrochemistry.InterfaceKinetics"
_BV = "Chemlib.Electrochemistry.ButlerVolmer"
# exp is outside the wire formula language. Drive is exp(f*eta/2), with alpha=1/2.
_KINETICS = (
    _proof(_INTERFACE, "inverseThermalVoltage", n="1", F="{F}", R="{R}", T="{T}"),
    _proof(_BV, "Chemlib.Electrochemistry.bvCurrent", i0="{exchange}*{theta}",
           alpha="1/2", f="{inverse_voltage}", eta="2*log({drive})/{inverse_voltage}"),
)
_THERMAL = (Field("F", DIM_MOLAR_CHARGE, 96485, 96486),
            Field("R", DIM_MOLAR_ENTROPY, Fraction(8314, 1000), Fraction(8315, 1000)),
            Field("T", DIM_TEMPERATURE, 280, 340, True))
_ELECTRODE = (*_THERMAL, Field("exchange", DIM_CURRENT_DENSITY, 1, 10))
_INVERSE_VOLTAGE = (Quantity("inverse_voltage", DIM_ONE / DIM_POTENTIAL, "electrode", "electron"),
                    "{F}/({R}*{T})")
_UNBLOCKED = Quantity("unblocked_current", DIM_CURRENT_DENSITY, "electrode", "electron")
_ADIABATIC = "FormalChem.ChemicalEngineering.AdiabaticReactor"
_CATALOGUE = (
    Component("fick", (), FLUX, "{D}*{drop}/{L}", _FILM,
              (_proof("Chemlib.ChemicalEngineering.FickDiffusion", "slabFlux",
                      D="{D}", L="{L}", d="{drop}"),)),
    Component("nernst_planck", (), FLUX,
              "{D}*({drop}+{F}*{c}*{voltage_drop}/({R}*{T}))/{L}",
              (*_FILM, *_THERMAL, Field("c", DIM_CONCENTRATION, 10, 100, True),
               Field("voltage_drop", DIM_POTENTIAL, 0, Fraction(1, 10), True)),
              (_proof("Chemlib.Electrochemistry.NernstPlanck", "flux", D="{D}",
                      k="{F}/({R}*{T})", c="{c}", g="-{drop}/{L}",
                      p="-{voltage_drop}/{L}", v="0"),)),
    Component("two_state_adsorption", (Port("supply", "in", FLUX),), COVERAGE,
              "{supply}*{inverse_loss}/(1+{supply}*{inverse_loss})",
              (Field("loss", DIM_FLUX, Fraction(1, 10000), 1),),
              (_proof("Chemlib.SurfaceAndCatalysis.Simplex",
                      "Chemlib.SurfaceAndCatalysis.ReducedClosedSimplex", θ="[{result}]"),),
              (_VOLMER,), assumption="Steady two-state occupancy with vacancy 1 - coverage.",
              intermediates=((Quantity("inverse_loss", DIM_ONE / DIM_FLUX, "surface", "hydrogen"),
                              "1/{loss}"),)),
    Component("butler_volmer", (Port("theta", "in", COVERAGE),), CURRENT,
              "{theta}*{unblocked_current}",
              (*_ELECTRODE, Field("drive", DIM_ONE, Fraction(1, 10), 10, True)),
              _KINETICS, (_HEYROVSKY,), True, "Symmetric transfer, drive = exp(F eta / (2 R T)).",
              (_INVERSE_VOLTAGE, (_UNBLOCKED, "{exchange}*({drive}-1/{drive})"))),
    Component("tafel", (Port("theta", "in", COVERAGE),), CURRENT, "{theta}*{unblocked_current}",
              (*_ELECTRODE, Field("drive", DIM_ONE, 10, 100, True)), _KINETICS, (_HEYROVSKY,),
              True, "Anodic Tafel approximation, drive = exp(F eta / (2 R T)), reverse term omitted.",
              (_INVERSE_VOLTAGE, (_UNBLOCKED, "{exchange}*{drive}"))),
    Component("langmuir_hinshelwood", (), RATE,
              "{k}*{KA}*{KB}*{p}**2/(1+{KA}*{p}+{KB}*{p})**2",
              (Field("k", DIM_RATE_FIRST_ORDER, Fraction(1, 100), 1),
               Field("KA", DIM_ONE / DIM_PRESSURE, Fraction(1, 10**6), Fraction(1, 10**4)),
               Field("KB", DIM_ONE / DIM_PRESSURE, Fraction(1, 10**6), Fraction(1, 10**4)),
               Field("p", DIM_PRESSURE, 10000, 100000, True)),
              (_proof("FormalChem.SurfaceAndCatalysis.LangmuirHinshelwood", "rate_eq",
                      k="{k}", KA="{KA}", KB="{KB}", pA="{p}", pB="{p}"),), _RWGS,
              assumption="Equimolar CO2 and H2 feed, competitive adsorption, slow carboxyl formation."),
    Component("fixed_bed", (Port("rate", "in", RATE),), CONVERSION, "{rate}*{residence}",
              (Field("residence", DIM_TIME, Fraction(1, 100), 1, True),),
              (_proof("Chemlib.ChemicalEngineering.Reactors", "tauPFR",
                      r="fun _ => {rate}", Cin="1", Cout="1-{result}"),),
              assumption="Differential fixed bed with constant inlet-normalized rate."),
    Component("mixed_reactor", (Port("rate", "in", RATE),), CONVERSION,
              "{rate}*{residence}/(1+{rate}*{residence})",
              (Field("residence", DIM_TIME, Fraction(1, 100), 1, True),),
              (_proof(_ADIABATIC, "massConversion", τ="{residence}", k="{rate}"),),
              assumption="Well-mixed alternative with an effective first-order coefficient."),
    Component("equilibrium", (), CEILING, "{sqrt_K}/(1+{sqrt_K})",
              (Field("sqrt_K", DIM_ONE, Fraction(1, 10), 10),),
              (_proof("Chemlib.Thermodynamics.ChemicalPotential", "reactionQuotientNatRatio_eq_real",
                      a="[(1-{result})/2, (1-{result})/2, {result}/2, {result}/2]",
                      react="[1, 1, 0, 0]", prod="[0, 0, 1, 1]", ha="0 < {result} < 1"),
               _proof("FormalChem.ChemicalEngineering.EquilibriumConversion", "equilibriumConversion_eq",
                      K="{sqrt_K}", hK="0 < {sqrt_K}")),
              assumption="Ideal equimolar reverse water gas shift, K = (Xeq / (1 - Xeq))^2."),
    Component("equilibrium_limit", (Port("extent", "in", CONVERSION), Port("limit", "in", CEILING)),
              CONVERSION, "min({extent}, {limit})", (),
              (_proof("FormalChem.ChemicalEngineering.EquilibriumConversion",
                      "equilibriumConversion_mem_Ioo", K="{limit}/(1-{limit})", hK="0 < {limit} < 1"),),
              assumption="Equilibrium truncation is an upper bound on forward conversion."),
    Component("thermal_safety", (Port("extent", "in", CONVERSION),), TEMPERATURE,
              "{inlet}+{rise}*{extent}",
              (Field("inlet", DIM_TEMPERATURE, 500, 800, True),
               Field("enthalpy", DIM_MOLAR_ENERGY, 35000, 45000),
               Field("capacity", DIM_MOLAR_ENTROPY, 60, 100)),
              (_proof(_ADIABATIC, "adiabaticRise", ΔH="{enthalpy}", C="{capacity}"),),
              terminal=True, assumption="Adiabatic energy balance with constant feed heat capacity.",
              intermediates=((Quantity("rise", DIM_TEMPERATURE, "gas", "reactor"),
                              "-{enthalpy}/{capacity}"),)),
)
COMPONENTS = MappingProxyType({c.kind: c for c in _CATALOGUE})


@dataclass(frozen=True, order=True)
class Edge:
    source_node: str
    source_port: str
    target_node: str
    target_port: str

    @property
    def source(self):
        return self.source_node, self.source_port

    @property
    def target(self):
        return self.target_node, self.target_port


def check_connection(source: Port, target: Port):
    if (source.direction, target.direction) != ("out", "in"):
        raise ValueError("expected output to input")
    if source.quantity.dimension != target.quantity.dimension:
        raise ValueError("SI dimension mismatch")
    if source.quantity != target.quantity:
        raise ValueError("quantity, phase or carrier mismatch")


@dataclass(frozen=True)
class Graph:
    """Open graph. Each port is linear and each component has at most one output."""

    nodes: tuple[tuple[str, str], ...]
    edges: tuple[Edge, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "nodes", tuple((n, k) for n, k in self.nodes))
        object.__setattr__(self, "edges", tuple(self.edges))
        if not self.nodes or len(dict(self.nodes)) != len(self.nodes):
            raise ValueError("empty graph or repeated node")
        if any(not isinstance(name, str) or not name or kind not in COMPONENTS for name, kind in self.nodes):
            raise ValueError("invalid node or component")
        free = self.ports()
        for edge in self.edges:
            if edge.source not in free or edge.target not in free or edge.source == edge.target:
                raise ValueError("unknown or already bound port")
            check_connection(free.pop(edge.source), free.pop(edge.target))
        self._trees()

    @classmethod
    def single(cls, kind, name=None):
        return cls(((name or kind, kind),))

    def ports(self):
        return {(name, p.name): p for name, kind in self.nodes for p in COMPONENTS[kind].ports}

    def boundary(self):
        ports = self.ports()
        for edge in self.edges:
            del ports[edge.source], ports[edge.target]
        return ports

    def _trees(self):
        # Linear ports make these directed trees rooted at sinks. Input labels
        # distinguish branches, so no permutation search or node-ID tie-break is needed.
        incoming = {name: [] for name, _ in self.nodes}
        roots = set(incoming)
        for edge in self.edges:
            incoming[edge.target_node].append(edge)
            roots.remove(edge.source_node)
        kinds = dict(self.nodes)
        visited = set()

        def visit(node):
            visited.add(node)
            children = []
            order = []
            for edge in sorted(incoming[node], key=lambda e: e.target_port):
                key, subtree = visit(edge.source_node)
                children.append((edge.target_port, edge.source_port, key))
                order.extend(subtree)
            order.append(node)
            return (kinds[node], tuple(children)), order

        # Equal trees retain tuple order. After canonical relabeling this assigns
        # the same species namespace to each copy across Python hash seeds.
        trees = sorted((visit(n) for n in incoming if n in roots), key=lambda item: item[0])
        if len(visited) != len(kinds):
            raise ValueError("cyclic wiring")
        return trees

    def renamed(self, names):
        def rename(key):
            return names.get(key, key)

        return Graph(tuple((rename(n), k) for n, k in self.nodes),
                     tuple(Edge(rename(e.source_node), e.source_port, rename(e.target_node),
                                e.target_port) for e in self.edges))

    def canonical(self):
        if self.boundary():
            raise ValueError("unbound port in candidate graph")
        kinds = dict(self.nodes)
        order = [n for _, tree in self._trees() for n in tree]
        graph = self.renamed({n: f"n{i}" for i, n in enumerate(order)})
        return Graph(tuple((f"n{i}", kinds[n]) for i, n in enumerate(order)),
                     tuple(sorted(graph.edges)))


def _interval(lo, hi):
    return dict(lower=encode_rat(lo), upper=encode_rat(hi))


def _network(graph):
    """Keep repeated parallel branches disjoint, but share intermediates within a branch."""
    species, reactions = [], []
    kinds = dict(graph.nodes)
    for index, (_, tree) in enumerate(graph._trees()):
        prefix = f"b{index}_"
        used = set()
        for node in tree:
            for step in COMPONENTS[kinds[node]].reactions:
                used.update(step.reactants + step.products)
                reactions.append(dict(name=f"{node}_{step.name}", reversible=step.reversible,
                                      reactants=dict(Counter(prefix + s for s in step.reactants)),
                                      products=dict(Counter(prefix + s for s in step.products))))
        if not used:
            raise ValueError("a mechanism requires explicit reactions")
        for name in sorted(used):
            composition, charge, sites, phase = _SPECIES[name]
            species.append(dict(name=prefix + name, composition=composition, charge=charge,
                                sites=sites, phase=phase))
    return dict(species=species, reactions=reactions)


def lower(graph: Graph, *, producer_commit_sha: str, domain_tag="mixed",
          parent_system_ref_id=None, target_model_cards=()) -> MechanismCandidate:
    """Compile only closed networks. The shared contract owns all three identities."""
    graph = graph.canonical()
    nodes, params, variables, observables, safety = [], [], [], [], []
    obligations = [
        dict(obligation_id="elements", module_path="Chemlib.Foundations.Stoichiometry",
             declaration="Chemlib.Foundations.Stoichiometry.ElementBalanced",
             premise_bindings={"E": "stoichiometry.species", "S": "stoichiometry.reactions"}),
        dict(obligation_id="balancing", module_path="FormalChem.Foundations.ReactionBalancing",
             declaration="FormalChem.Foundations.ReactionBalancing.exists_pos_balancing_iff",
             premise_bindings={"ER": "stoichiometry.reactions.reactants",
                               "EP": "stoichiometry.reactions.products"}),
    ]
    gaps = set()
    sources = {edge.target: f"{edge.source_node}_{edge.source_port}" for edge in graph.edges}
    for node, kind in graph.nodes:
        component = COMPONENTS[kind]
        nodes.append(dict(node_id=node, component_type=kind, ports=[p.name for p in component.ports]))
        result = f"{node}_{component.result.name}"
        names = {p.name: sources[node, p.name] for p in component.inputs}
        names["result"] = result
        for field in component.fields:
            name = names[field.name] = f"{node}_{field.name}"
            bounds = _interval(field.lower, field.upper)
            unit = _unit(field.name, field.dimension)
            if field.operating:
                variables.append(dict(name=name, bounds=bounds, unit_binding=unit))
            else:
                params.append(dict(name=name, prior=bounds, unit_binding=unit, basis="assumed",
                                   provenance=f"{kind} illustrative prior"))
        # The formula language separates parameter-only expressions from derived values.
        for quantity, expression in (*component.intermediates, (component.result, component.equation)):
            name = f"{node}_{quantity.name}"
            observables.append(dict(name=name, unit_binding=_unit(quantity.name, quantity.dimension),
                                    equation=expression.format(**names), monotonic_signs=None,
                                    discrepancy_delta=_interval(0, 0)))
            names[quantity.name] = name
        for i, proof in enumerate(component.proofs):
            bindings = {k: v.format(**names) for k, v in proof.bindings}
            obligations.append(dict(obligation_id=f"{node}_proof_{i}", module_path=proof.module,
                                    declaration=proof.declaration, premise_bindings=bindings))
        if component.assumption:
            gaps.add(component.assumption)
        if component.result in (COVERAGE, CONVERSION, CEILING, TEMPERATURE):
            is_temperature = component.result == TEMPERATURE
            safety.append(dict(constraint_id=f"{node}_bounds", observable_name=result,
                               lower_bound=encode_rat(0), upper_bound=encode_rat(800 if is_temperature else 1),
                               description="Illustrative reactor temperature bound" if is_temperature
                               else "Physical fraction bounds"))
    candidate = MechanismCandidate.build(
        hypothesis_id="graph:" + "+".join(kind for _, kind in graph.nodes),
        producer_commit_sha=producer_commit_sha, parent_system_ref_id=parent_system_ref_id,
        proposer=KIND, domain_tag=domain_tag, target_model_cards=list(target_model_cards),
        stoichiometry=_network(graph), component_graph=dict(nodes=nodes, edges=[vars(e) for e in graph.edges]),
        parameters=params, operating_vars=variables, observables=observables,
        proof_obligations=obligations, linear_constraints=[], safety_specs=safety,
        unresolved_assumptions=dict(literature_conditions=[], unmodeled_gaps=sorted(gaps),
                                    default_fallbacks=["Illustrative bounds and zero discrepancy are uncalibrated."],
                                    dropped_declarations=[]))
    validate_contract(candidate.to_dict())
    return candidate
