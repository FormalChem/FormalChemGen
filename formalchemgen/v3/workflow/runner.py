"""Deterministic, read-only composition of the public v3 engines."""

from collections import Counter
from dataclasses import asdict, replace
from itertools import chain
from time import process_time

from ...canonical import _canonical
from ..contracts import MechanismCandidate, encode_rat, validate_contract
from ..contracts.schema import check_schema
from ..contracts.verdict import L3
from ..design.oed import recommend_oed as select_discriminative_design
from ..generators import FeedbackReason, ProposerBudget, ValidationFeedback
from ..generators.graphs import TypedGraphRewriteProposer
from ..generators.guided import GuidedEditProposer, RuleGuidedRepairClient, apply_edit_plan
from ..generators.templates import FAMILIES, TemplateNetworkProposer
from ..lean.catalog import ELEMENT_BALANCED
from ..validators import (FileSidecarOracle, LocalFormulaOracle, MockDeterministicOracle,
                          validate_card, validate_physical, verify_candidate as validate_candidate)
from ..validators.domain import convert
from ..validators.oracle import producer_commit
from ..validators.physical import compile_outputs, interval

ORACLE_MODES = ("local_formula", "mock_deterministic", "file_sidecar")
ROUTES = ("A", "B", "C")


class _ReadOnlySidecar(FileSidecarOracle):
    """The pipeline binds either response to its live request and card."""

    def __init__(self, card, response, directory):
        super().__init__(card, directory if directory is not None else ".")
        self.response = response

    def evaluate(self, request):
        if self.response is not None:
            return self.response
        return self.read_response(request)


def _local_formulas(record, card):
    # A card may omit fixed coefficients. Never invent a point for an
    # unbound varying parameter or silently mix card and candidate units.
    fixed = {}
    for row in record["parameters"]:
        prior = interval(row["prior"])
        if prior.lower == prior.upper:
            fixed[row["name"]] = prior.lower
    units = {r["name"]: r["unit_binding"] for r in record["parameters"] + record["operating_vars"]}
    inputs = {p["name"]: p["unit_binding"] for p in card["ports"]["inputs"]}
    outputs = {p["name"]: p["unit_binding"] for p in card["ports"]["outputs"]}

    def formula(spec, binding):
        def solve(values):
            point = fixed | {k: convert(v, inputs[k], units[k]) for k, v in values.items() if k in units}
            return convert(spec.evaluate_point(point, point), binding, outputs[spec.name])
        return solve

    return {spec.name: formula(spec, row["unit_binding"])
            for spec, row in zip(compile_outputs(record), record["observables"]) if spec.name in outputs}


def _oracle(record, cards, mode, response, directory):
    if mode not in ORACLE_MODES:
        raise ValueError(f"unknown oracle mode: {mode}")
    if mode == "file_sidecar":
        if (response is None) == (directory is None):
            raise ValueError("file_sidecar requires exactly one response or sidecar directory")
        if response is not None:
            check_schema(response)
            if response["schema"] != "simulation_oracle_response@1":
                raise ValueError("expected simulation_oracle_response@1")
    elif response is not None or directory is not None:
        raise ValueError("oracle response and sidecar directory require file_sidecar mode")

    targets = {(t["card_ref"], t["card_sha256"]) for t in record["target_model_cards"]
               if t["role"] == "forward_oracle"}
    if response is not None:
        targets &= {(response["target_card_ref"], response["target_card_sha256"])}
    bound = {c["card_ref"]: c for c in cards if (c["card_ref"], c["card_sha256"]) in targets}
    if not bound and mode == "local_formula":
        return None  # No simulation. L2 still reports missing or mismatched cards.
    if len(bound) != 1:
        raise ValueError("expected one matching forward_oracle model card")
    card = next(iter(bound.values()))
    if mode == "file_sidecar":
        return _ReadOnlySidecar(card, response, directory)
    if mode == "mock_deterministic":
        return MockDeterministicOracle(card)
    return LocalFormulaOracle(card, _local_formulas(record, card))


def _verify(candidate, *, model_cards, with_lean, formalchem_root, random_seed,
            oracle=None, evidence_batch=None):
    verdict, feedback = validate_candidate(
        candidate, model_cards=model_cards, oracle=oracle,
        observations=() if evidence_batch is None else evidence_batch,
        skip_lean=not with_lean, formalchem_root=formalchem_root, random_seed=random_seed)
    validate_contract(verdict, candidate=candidate.to_dict())
    evidence = verdict["layers"][L3]
    if evidence_batch is None and evidence["has_lab_measured_evidence"]:
        raise ValueError("unexpected measured evidence in an offline verdict")
    if not evidence["has_lab_measured_evidence"] and (
            evidence["status"] == "verified_wet_lab" or verdict["recommendation_status"] == "certified_recommendation"):
        raise ValueError("measured evidence required for laboratory certification")
    return verdict, feedback


def verify_candidate_workflow(candidate, *, model_cards=(), oracle_mode="local_formula",
                              oracle_response=None, sidecar_dir=None, evidence_batch=None,
                              with_lean=False, formalchem_root=None, random_seed=0):
    """Return a sealed verdict. Sidecar responses are decoded wire dictionaries."""
    if not isinstance(candidate, MechanismCandidate):
        candidate = MechanismCandidate.from_dict(candidate)
    cards = tuple(map(validate_card, model_cards))
    oracle = _oracle(candidate.to_dict(), cards, oracle_mode, oracle_response, sidecar_dir)
    return _verify(candidate, model_cards=cards, oracle=oracle, evidence_batch=evidence_batch,
                   with_lean=with_lean, formalchem_root=formalchem_root, random_seed=random_seed)[0]


def _repair_problem(problem, cards, budget):
    """Replay one explicit coefficient perturbation of a public template."""
    seeds = TemplateNetworkProposer().propose(problem, budget=replace(budget, max_candidates=1, max_rounds=1))
    if not seeds:
        raise ValueError("no public template available for guided repair")
    base, = seeds
    reactions = base.to_dict()["stoichiometry"]["reactions"]
    step = min(reactions, key=lambda r: len(r["products"]) + len(r["reactants"]))
    reactants = step["reactants"]
    reactants[min(reactants)] += 1
    seed = apply_edit_plan(base, dict(steps=[dict(op="update_stoichiometry", name=step["name"],
                                                 reactants=reactants, products=step["products"])]))
    reasons = validate_physical(seed)["reason_codes"]
    feedback = ValidationFeedback(seed.candidate_sha256, tuple(map(FeedbackReason, reasons)))
    return dict(seed_candidate=seed, model_cards=cards), (feedback,)


def _bind_network(proposal):
    """Translate only the proposers' known whole-network element bindings.

    Lean builds E and S directly from the entire candidate for an empty binding.
    Reseal before verification, even in offline mode, so enabling Lean later
    verifies the same candidate. Never reinterpret an external verification input.
    """
    record = proposal.to_dict()
    changed = False
    for obligation in record["proof_obligations"]:
        bindings = obligation["premise_bindings"]
        if (obligation["module_path"] == ELEMENT_BALANCED.module_path
                and obligation["declaration"] == ELEMENT_BALANCED.declaration
                and bindings.keys() == {"E", "S"}
                and bindings["E"] in ("stoichiometry.species", "stoichiometry.species.composition")
                and bindings["S"] == "stoichiometry.reactions"):
            obligation["premise_bindings"] = {}
            changed = True
    if not changed:
        return proposal
    for key in ("schema", "structural_sha256", "revision_sha256", "candidate_sha256"):
        del record[key]
    return MechanismCandidate.build(**record)


# The graph engine accepts broader families. It has no isomerization-specific graph.
_GRAPH_DOMAINS = {"her": "hydrogen_evolution", "co2rr_pulsed": "electrocatalysis",
                  "thermal_meoh": "fixed_bed", "isomerization": "mixed"}


def _discover_route(route, problem, cards, budget, with_lean, formalchem_root):
    deadline = process_time() + budget.cpu_seconds

    def check_budget():
        if process_time() >= deadline:
            raise TimeoutError(f"route {route} exceeded its CPU budget")

    feedback = ()
    details = {}
    if route == "A":
        proposer = TemplateNetworkProposer()
    elif route == "B":
        proposer = TypedGraphRewriteProposer()
        details["graph_domain"] = _GRAPH_DOMAINS[problem["domain_tag"]]
        problem = dict(problem, domain_tag=details["graph_domain"])
    else:
        proposer = GuidedEditProposer(RuleGuidedRepairClient())
        problem, feedback = _repair_problem(problem, cards, budget)
        details.update(seed_source="perturbed_public_template", seed_reasons=list(map(str, feedback[0].reasons)))

    candidates, verdicts, sources, seen = [], [], [], set()
    for depth in range(1, budget.max_rounds + 1):
        check_budget()
        # A retains its frontier. B replays from the root, so grow its depth
        # one round at a time and prioritize feedback-directed successors.
        current = replace(budget, max_rounds=depth) if route == "B" else budget
        batch = proposer.propose(problem, budget=current, feedback=feedback)
        if route == "B" and feedback:
            batch = chain(batch, proposer.propose(problem, budget=current))
        reports = []
        for proposal in batch:
            check_budget()
            candidate = _bind_network(proposal)
            if candidate.candidate_sha256 in seen:
                continue
            seen.add(candidate.candidate_sha256)
            verdict, report = _verify(candidate, model_cards=cards, random_seed=budget.random_seed,
                                      with_lean=with_lean, formalchem_root=formalchem_root)
            candidates.append(candidate.to_dict())
            verdicts.append(verdict)
            # The proposer's frontier is keyed by the pre-binding identity.
            sources.append(proposal.candidate_sha256)
            reports.append(replace(report, candidate_sha256=proposal.candidate_sha256))
            if len(candidates) == budget.max_candidates:
                break
        check_budget()
        if not reports or route == "C" or len(candidates) == budget.max_candidates:
            break
        feedback = tuple(reports)
    details.update(candidate_count=len(candidates), validation_rounds=depth)
    return candidates, verdicts, sources, details


def discover_mechanisms_workflow(*, route="A", domain="her", model_cards=(), budget=None,
                                 with_lean=False, formalchem_root=None):
    """Apply the same per-route budget and return aligned candidate/verdict lists.

    Route B reports its graph family separately. For isomerization the graph
    engine only offers mixed examples, with no domain-specific seed.
    """
    if route not in (*ROUTES, "all") or domain not in FAMILIES:
        raise ValueError("unknown discovery route or domain")
    if budget is None:
        budget = ProposerBudget()
    if not isinstance(budget, ProposerBudget):
        raise ValueError("expected a ProposerBudget")
    cards = tuple(map(validate_card, model_cards))
    targets = [dict(card_ref=c["card_ref"], card_sha256=c["card_sha256"], role="applicability_filter")
               for c in cards]
    problem = dict(domain_tag=domain, target_model_cards=targets, producer_commit_sha=producer_commit())
    candidates, verdicts, sources, routes = [], [], [], {}
    for name in ROUTES if route == "all" else (route,):
        rows, results, origins, routes[name] = _discover_route(
            name, problem, cards, budget, with_lean, formalchem_root)
        candidates.extend(rows)
        verdicts.extend(results)
        sources.extend(origins)
    summary = dict(candidate_count=len(candidates), routes=routes,
                   formal_status=dict(Counter(v["formal_status"] for v in verdicts)),
                   recommendation_status=dict(Counter(v["recommendation_status"] for v in verdicts)))
    return dict(provenance_scope="public_offline_workflow", lab_measured=0, route=route, domain=domain,
                budget=asdict(budget), proposal_sha256s=sources, candidates=candidates,
                verdicts=verdicts, summary=summary)


def oed_design_workflow(points, *, greedy=False):
    """Select a pre-screened point using per-point or shared channel definitions."""
    channels = None
    if isinstance(points, dict):
        channels = points.get("channels")
        points = points.get("points")
    if not points:
        raise ValueError("expected nonempty OED points")
    try:
        result = select_discriminative_design(points, channels, greedy=greedy)
    except (KeyError, TypeError, AttributeError, ArithmeticError) as exc:
        raise ValueError(f"invalid OED points: {exc}") from exc
    policy = dict(advisory_only=True, can_auto_dispatch=False, requires_human_approval=True)
    return dict(_canonical(result), D=encode_rat(result.D), status=result.status,
                oed_ref=result.oed_ref | policy, **policy)
