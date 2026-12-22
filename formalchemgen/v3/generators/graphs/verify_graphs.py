"""Offline checks for typed composition, conservation, lowering and replay."""

from collections import Counter
from dataclasses import replace
from unittest.mock import patch

from ....io_spec import compile_formula
from ...contracts import decode_rat, validate_contract
from .. import FeedbackReason, ProposerBudget, ValidationFeedback
from . import (COMPONENTS, Edge, Graph, TypedGraphRewriteProposer, check_connection,
               crossover, lower, parallel, replace_component, sequential)
from . import proposer

# Synthetic provenance for this offline contract fixture only.
PROBLEM = dict(producer_commit_sha="a" * 40, domain_tag="mixed",
               parent_system_ref_id="fcg:" + "b" * 64,
               target_model_cards=[dict(card_ref="example@1.0.0", card_sha256="c" * 64,
                                        role="applicability_filter")])


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def reject(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError(f"{fn.__name__} accepted an invalid graph")


def check_graphs():
    single = Graph.single
    film = single("fick")
    surface = single("two_state_adsorption")
    electrode = sequential(sequential(film, surface), single("tafel"))
    bed = sequential(sequential(single("langmuir_hinshelwood"), single("fixed_bed")),
                     single("thermal_safety"))
    donor = sequential(parallel(single("equilibrium"), single("fixed_bed")), single("equilibrium_limit"))
    limited = crossover(bed, {"fixed_bed"}, donor)
    restored = crossover(limited, {"fixed_bed", "equilibrium", "equilibrium_limit"}, single("fixed_bed"))
    require(lower(restored, **PROBLEM) == lower(bed, **PROBLEM), "crossing back changed the host")
    modified = replace_component(electrode, "tafel", "butler_volmer")
    graph = parallel(parallel(electrode, modified), parallel(bed, limited))
    permuted = parallel(parallel(limited, bed), parallel(modified, electrode))
    renamed = permuted.renamed({n: f"x{i}" for i, (n, _) in enumerate(reversed(permuted.nodes))})
    renamed = Graph(renamed.nodes[::-1], renamed.edges[::-1])
    a, b = lower(graph, **PROBLEM), lower(renamed, **PROBLEM)
    require(a.structural_sha256 == b.structural_sha256 and a == b, "node relabeling changed identity")
    copies = lower(parallel(electrode, parallel(electrode, electrode)), **PROBLEM)
    for reaction in copies.to_dict()["stoichiometry"]["reactions"]:
        node = int(reaction["name"].split("_")[0][1:])
        names = reaction["reactants"].keys() | reaction["products"].keys()
        require(all(s.startswith(f"b{node // len(electrode.nodes)}_") for s in names),
                "identical branches lost their canonical species namespaces")
    require(lower(electrode, **PROBLEM).structural_sha256 != lower(modified, **PROBLEM).structural_sha256,
            "component change lost")
    reject(lower, sequential(film, surface), **PROBLEM)
    reject(replace_component, electrode, "tafel", "thermal_safety")
    reject(crossover, bed, {"fixed_bed"}, single("equilibrium"))
    reject(sequential, film, single("thermal_safety"), [(("fick", "flux"), ("thermal_safety", "extent"))])
    reject(sequential, surface, single("thermal_safety"),
           [(("two_state_adsorption", "coverage"), ("thermal_safety", "extent"))])
    reject(Graph, electrode.nodes, (*electrode.edges, electrode.edges[0]))
    reject(Graph, electrode.nodes, (Edge("two_state_adsorption", "supply", "fick", "flux"),))
    reject(Graph, electrode.nodes, (Edge("fick", "missing", "two_state_adsorption", "supply"),))
    reject(Graph, single("equilibrium_limit").nodes,
           (Edge("equilibrium_limit", "conversion", "equilibrium_limit", "extent"),))
    source, = film.boundary().values()
    target = surface.boundary()["two_state_adsorption", "supply"]
    check_connection(source, target)
    for field in ("phase", "carrier", "name"):
        reject(check_connection, source, replace(target, quantity=replace(target.quantity, **{field: "other"})))
    reject(check_connection, source, replace(target, quantity=replace(
        target.quantity, dimension=replace(target.quantity.dimension, J=1))))
    print("Sequential, parallel, replacement, crossover and relabeling passed")
    print("Invalid dimensions, directions, quantities, phases, carriers and wiring rejected")


def check_candidate(candidate):
    record = validate_contract(candidate.to_json())
    for key in PROBLEM:
        require(record[key] == PROBLEM[key], f"lost {key}")
    require(record["proposer"] == "typed_graph_rewrite", "route")
    network = record["stoichiometry"]
    species = {s["name"]: s for s in network["species"]}
    require(species and network["reactions"], "missing chemistry")

    def totals(side):
        result = Counter()
        for name, count in side.items():
            row = species[name]
            for key, value in dict(row["composition"], charge=row["charge"], sites=row["sites"]).items():
                result[key] += value * count
        return result

    for step in network["reactions"]:
        require(totals(step["reactants"]) == totals(step["products"]), step["name"])
    params = {p["name"]: decode_rat(p["prior"]["lower"]) for p in record["parameters"]}
    inputs = {v["name"]: decode_rat(v["bounds"]["lower"]) for v in record["operating_vars"]}
    values = {}
    for obs in record["observables"]:
        formula = compile_formula(obs["equation"], params, inputs, values)
        values[obs["name"]] = formula.evaluate_point(params, inputs, values)
    require(values and record["safety_specs"], "missing observables or bounds")
    for spec in record["safety_specs"]:
        value = values[spec["observable_name"]]
        require(decode_rat(spec["lower_bound"]) <= value <= decode_rat(spec["upper_bound"]),
                "illustrative point outside bounds")
    proofs = record["proof_obligations"]
    require(all(p["premise_bindings"] for p in proofs), "missing premise bindings")
    require({p["module_path"].split(".")[0] for p in proofs} == {"Chemlib", "FormalChem"}, "proof roots")
    return {n["component_type"] for n in record["component_graph"]["nodes"]}


def check_generation():
    expected = {
        ("Chemlib.Electrochemistry.InterfaceKinetics",
         "Chemlib.Electrochemistry.InterfaceKinetics.inverseThermalVoltage"),
        ("Chemlib.Electrochemistry.ButlerVolmer", "Chemlib.Electrochemistry.bvCurrent"),
    }
    for kind in ("tafel", "butler_volmer"):
        require({(p.module, p.declaration) for p in COMPONENTS[kind].proofs} == expected,
                "unexpected interface kinetics symbol")
    engine = TypedGraphRewriteProposer()
    require(engine.kind == "typed_graph_rewrite", "kind")

    def run(feedback=(), **limits):
        return list(engine.propose(PROBLEM, budget=ProposerBudget(**limits), feedback=feedback))

    candidates = run()
    structures = {c.structural_sha256 for c in candidates}
    require(candidates and len(structures) == len(candidates), "duplicate proposal")
    coverage = set().union(*(check_candidate(c) for c in candidates))
    require(coverage == COMPONENTS.keys(), "catalogue coverage")
    print(f"{len(candidates)} unique validated candidates, {len(coverage)} components, "
          "conservation, formulas and Tafel references passed")

    seeds = run(max_rounds=1)
    require(len(seeds) < len(run(max_rounds=2)) < len(candidates), "round limit")
    require(run(max_candidates=2) == candidates[:2], "candidate limit")
    require(run(random_seed=7) == run(random_seed=7) != candidates, "seed replay")
    with patch.object(proposer, "process_time", side_effect=[0, 0, 1]):
        require(not run(cpu_seconds=1), "deadline during lowering")
    print("Candidate, round and CPU limits and deterministic seeded replay passed")

    def feedback_for(parent, *reasons):
        return (ValidationFeedback(parent.candidate_sha256, reasons),)

    electrode = next(c for c in seeds if check_candidate(c) == {"nernst_planck", "two_state_adsorption", "tafel"})
    bed = next(c for c in seeds if check_candidate(c) == {"langmuir_hinshelwood", "fixed_bed", "thermal_safety"})
    for parent, reason, expected_kind in (
            (electrode, FeedbackReason.L1_DIMENSION_MISMATCH, "fick"),
            (electrode, FeedbackReason.L2_CARD_OOD_VIOLATION, "fick"),
            (electrode, FeedbackReason.L3_ORACLE_ENVELOPE_CONFLICT, "butler_volmer"),
            (bed, FeedbackReason.L1_THERMODYNAMIC_CEILING_BREACH, "equilibrium_limit")):
        feedback = feedback_for(parent, reason)
        children = run(feedback)
        require(len(children) == 1 and expected_kind in check_candidate(children[0]), "wrong repair")
        require(run(feedback) == children and not run(feedback, max_rounds=1), "feedback replay")
    both = feedback_for(electrode, FeedbackReason.L2_CARD_OOD_VIOLATION,
                        FeedbackReason.L3_ORACLE_ENVELOPE_CONFLICT)
    children = run(both)
    require(len(children) == 2 and run(both, max_candidates=1) == children[:1], "feedback limit")
    follow = feedback_for(children[0], FeedbackReason.L3_ORACLE_ENVELOPE_CONFLICT)
    require(not run(follow, max_rounds=2) and len(run(follow, max_rounds=3)) == 1, "feedback depth")
    require(not run((ValidationFeedback("0" * 64, both[0].reasons),)), "unrelated feedback")
    print("Digest-addressed feedback, targeted rewrites and replay passed")


def main():
    check_graphs()
    check_generation()
    print("v3 graphs passed")


if __name__ == "__main__":
    main()
