"""Seeded, bounded graph search. Feedback is addressed by full candidate identity."""

from collections.abc import Iterable, Mapping
from random import Random
from time import process_time

from .. import FeedbackReason, OracleFixture, ProposerBudget, ValidationFeedback
from ...contracts import MechanismCandidate
from .components import KIND, Graph, lower
from .rewriter import crossover, parallel, replace_component, sequential


def _seeds(tag):
    single = Graph.single
    electrode = sequential(sequential(single("nernst_planck"), single("two_state_adsorption")),
                           single("tafel"))
    bed = sequential(sequential(single("langmuir_hinshelwood"), single("fixed_bed")),
                     single("thermal_safety"))
    if tag in {"electrochemistry", "electrocatalysis", "tafel", "hydrogen_evolution"}:
        return [electrode]
    if tag in {"fixed_bed", "thermal_catalysis", "thermochemistry", "rwgs"}:
        return [bed]
    return [electrode, bed, parallel(electrode, bed)]


# Apply each approximation change in one direction. Rewritten hypotheses
# retain the card references and still require independent validation.
_REPLACEMENTS = {
    "nernst_planck": ("fick", {FeedbackReason.L1_DIMENSION_MISMATCH,
                               FeedbackReason.L2_UNIT_CONVERSION_ERROR,
                               FeedbackReason.L2_CARD_OOD_VIOLATION,
                               FeedbackReason.L2_CARD_EXCLUSION_TRIGGERED}),
    "tafel": ("butler_volmer", {FeedbackReason.L3_ORACLE_ENVELOPE_CONFLICT,
                                FeedbackReason.L1_DETAILED_BALANCE_CONFLICT,
                                FeedbackReason.L1_THERMODYNAMIC_CEILING_BREACH,
                                FeedbackReason.L1_MONOTONICITY_CONFLICT}),
    "fixed_bed": ("mixed_reactor", {FeedbackReason.L1_DIMENSION_MISMATCH,
                                    FeedbackReason.L2_UNIT_CONVERSION_ERROR,
                                    FeedbackReason.L2_CARD_OOD_VIOLATION,
                                    FeedbackReason.L2_CARD_EXCLUSION_TRIGGERED,
                                    FeedbackReason.L3_ORACLE_ENVELOPE_CONFLICT}),
}
_LIMIT = {FeedbackReason.L1_THERMODYNAMIC_CEILING_BREACH,
          FeedbackReason.L1_DETAILED_BALANCE_CONFLICT, FeedbackReason.L3_SIVIA_FALSIFIED_HARD_BOUND}


def _rewrites(graph, reasons=None):
    kinds = dict(graph.nodes)
    limited = {e.source_node for e in graph.edges if kinds[e.target_node] == "equilibrium_limit"}
    for node, kind in graph.nodes:
        if kind in _REPLACEMENTS:
            replacement, codes = _REPLACEMENTS[kind]
            if reasons is None or codes & reasons:
                yield replace_component(graph, node, replacement)
        if kind in ("fixed_bed", "mixed_reactor") and node not in limited:
            if reasons is None or _LIMIT & reasons:
                donor = sequential(parallel(Graph.single(kind), Graph.single("equilibrium")),
                                   Graph.single("equilibrium_limit"))
                yield crossover(graph, (node,), donor)


class TypedGraphRewriteProposer:
    """One call replays a task from its seeds, including earlier feedback rounds.

    Supply producer_commit_sha and optionally domain_tag, parent_system_ref_id
    and target_model_cards in problem. The first round contains the seeds. With
    feedback only directed successors of addressed earlier candidates are returned.
    This route does not query an oracle or interpret fixtures as evidence.
    """

    kind = KIND

    def propose(self, problem: Mapping[str, object], *, budget: ProposerBudget,
                feedback: tuple[ValidationFeedback, ...] = (),
                fixtures: tuple[OracleFixture, ...] = ()) -> Iterable[MechanismCandidate]:
        deadline = process_time() + budget.cpu_seconds
        if feedback and budget.max_rounds == 1:
            return
        if "producer_commit_sha" not in problem:
            raise ValueError("problem requires producer_commit_sha")
        context = dict(producer_commit_sha=problem["producer_commit_sha"],
                       domain_tag=problem.get("domain_tag", "mixed"),
                       parent_system_ref_id=problem.get("parent_system_ref_id"),
                       target_model_cards=tuple(problem.get("target_model_cards", ())))
        requested = {}
        for item in feedback:
            if process_time() >= deadline:
                return
            requested.setdefault(item.candidate_sha256, set()).update(item.reasons)

        rng = Random(budget.random_seed)
        frontier = _seeds(context["domain_tag"])
        seen = set()
        emitted = set()
        # In replay mode the last round is reserved for the directed successors.
        search_rounds = budget.max_rounds - int(bool(feedback))
        for depth in range(search_rounds):
            rng.shuffle(frontier)
            following = []
            for graph in frontier:
                if process_time() >= deadline:
                    return
                candidate = lower(graph, **context)
                if process_time() >= deadline:
                    return
                if candidate.structural_sha256 in seen:
                    continue
                seen.add(candidate.structural_sha256)
                if not feedback:
                    yield candidate
                    if len(seen) >= budget.max_candidates:
                        return
                if candidate.candidate_sha256 in requested:
                    reasons = requested.pop(candidate.candidate_sha256)
                    for edited in _rewrites(graph, reasons):
                        if process_time() >= deadline:
                            return
                        child = lower(edited, **context)
                        if process_time() >= deadline:
                            return
                        if child.structural_sha256 in emitted or child.candidate_sha256 in requested:
                            continue
                        emitted.add(child.structural_sha256)
                        yield child
                        if len(emitted) >= budget.max_candidates:
                            return
                    if not requested:
                        return
                if depth + 1 < search_rounds:
                    following.extend(_rewrites(graph))
            # Different paths through the rewrite rules can converge. Avoid
            # compiling those graphs twice, retaining the wire digest check above.
            frontier = list(dict.fromkeys(g.canonical() for g in following))
