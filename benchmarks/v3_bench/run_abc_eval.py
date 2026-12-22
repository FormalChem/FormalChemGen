# SPDX-License-Identifier: Apache-2.0
"""Frozen, offline v3 evaluation. Run with python -B from the source checkout.

Every route submits the same unlabeled challenges in round one, charged to
the same budget as its own proposals. Only newly generated, admitted networks
can earn recovery credit. Labels and pairings never enter the callbacks.
"""
import argparse
from collections import Counter
from dataclasses import asdict, dataclass
from fractions import Fraction as F
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import platform
from subprocess import check_output
from types import MappingProxyType

import z3

from formalchemgen.v3.contracts import MechanismCandidate
from formalchemgen.v3.contracts.verdict import L1, L2, L4
from formalchemgen.v3.design.oed import recommend_oed
from formalchemgen.v3.generators import FeedbackReason, ProposerBudget, ValidationFeedback
from formalchemgen.v3.generators.graphs import TypedGraphRewriteProposer
from formalchemgen.v3.generators.guided import GuidedEditProposer, RuleGuidedRepairClient
from formalchemgen.v3.generators.templates import TemplateNetworkProposer
from formalchemgen.v3.lean import verify_obligations
from formalchemgen.v3.lean.catalog import ELEMENT_BALANCED, POSITIVE_BALANCING
from formalchemgen.v3.validators import compact_applicability, validate_physical, verify_candidate
from formalchemgen.v3.validators.domain import applicability_reasons
from formalchemgen.v3.validators.physical import _compact_network

if __package__:
    from . import eval_protocol as protocol, independent_ref_checker as reference, verify_bench as bench
else:
    import eval_protocol as protocol
    import independent_ref_checker as reference
    import verify_bench as bench


BUDGET = protocol.BUDGET
GREEDY_FLAGS = MappingProxyType(dict(advisory_only=True, can_auto_dispatch=False,
                                     requires_human_approval=True))
REPAIR = "hallubench_repair"
DESIGNS = {"her": "low_noise", "co2rr_pulsed": "co2rr_pulsed", "thermal_meoh": "thermal_meoh"}
GRAPH_TAG = {"her": "hydrogen_evolution", "co2rr_pulsed": "electrocatalysis",
             "thermal_meoh": "fixed_bed", REPAIR: "electrocatalysis"}
# Public synthetic probes, independent of the generated networks. Repetitions
# denote integer multiplicities. Only composition, charge and sites are scored.
SPECIES = {
    "v": ({}, 0, 1), "p": ({"H": 1}, 1, 0), "e": ({}, -1, 0),
    "H*": ({"H": 1}, 0, 1), "H2": ({"H": 2}, 0, 0),
    "CO2": ({"C": 1, "O": 2}, 0, 0), "CO2*": ({"C": 1, "O": 2}, 0, 1),
    "CO": ({"C": 1, "O": 1}, 0, 0), "CO*": ({"C": 1, "O": 1}, 0, 1),
    "C2O2**": ({"C": 2, "O": 2}, 0, 2), "CH3O*": ({"C": 1, "H": 3, "O": 1}, 0, 1),
    "MeOH": ({"C": 1, "H": 4, "O": 1}, 0, 0),
}
MOTIFS = {
    "volmer": ("v p e", "H*"), "heyrovsky": ("H* p e", "H2 v"),
    "tafel": ("H* H*", "H2 v v"), "co2_adsorption": ("CO2 v", "CO2*"),
    "co_release": ("CO*", "CO v"), "co_coupling": ("CO* CO*", "C2O2**"),
    "h2_dissociation": ("H2 v v", "H* H*"), "methanol_release": ("CH3O* H*", "MeOH v v"),
}
PANELS = {
    "her": ("volmer", "heyrovsky", "tafel"),
    "co2rr_pulsed": ("co2_adsorption", "co_release", "co_coupling", "volmer"),
    "thermal_meoh": ("co2_adsorption", "co_release", "h2_dissociation", "methanol_release"),
}
REQUIRED = ("network_balance", "first_reaction_positive_balance")


def audit_goals(network):
    """Bind the same two Lean goals to the exact integer stoichiometry of each sample."""
    first = network["reactions"][0]["name"]
    return [dict(obligation_id=REQUIRED[0], **asdict(ELEMENT_BALANCED), premise_bindings={}),
            dict(obligation_id=REQUIRED[1], **asdict(POSITIVE_BALANCING),
                 premise_bindings={"reaction": first})]


def network_candidate(network, tag, commit, name):
    return MechanismCandidate.build(
        producer_commit_sha=commit, hypothesis_id=name, parent_system_ref_id=None,
        domain_tag=tag, proposer="human_authored", target_model_cards=[], stoichiometry=network,
        parameters=[], operating_vars=[], observables=[], linear_constraints=[], safety_specs=[],
        proof_obligations=audit_goals(network), unresolved_assumptions=dict(
            literature_conditions=[], unmodeled_gaps=["Stoichiometry only"],
            default_fallbacks=[], dropped_declarations=[]))


def compact_projection(raw, commit, index):
    network = _compact_network(raw)  # The L1 implementation clears denominators per reaction.
    for species in network["species"]:
        species["phase"] = "unspecified"
    for reaction in network["reactions"]:
        reaction.update(name="r" + reaction["name"], reversible=False)
    return network_candidate(network, REPAIR, commit, f"probe:{index}")


def family_cases(task, commit):
    rows = []
    for target in PANELS[task]:
        left, right = (side.split() for side in MOTIFS[target])
        species = []
        for key in sorted(set(left + right)):
            composition, charge, sites = SPECIES[key]
            species.append(dict(name=key, composition=composition, charge=charge, sites=sites,
                                phase="unspecified"))
        for extra in (0, 1):
            reaction = dict(name="step", reactants=dict(Counter(left)), reversible=False,
                            products=dict(Counter(right + right[:extra])))
            candidate = network_candidate(dict(species=species, reactions=[reaction]), task, commit,
                                          f"probe:{len(rows)}")
            rows.append(dict(id=str(len(rows)), target=target, candidate=candidate,
                             expected=dict(accepted=not extra)))
    return rows


def compact_check(raw):
    physical = validate_physical(raw)
    card = compact_applicability(raw["card"])
    valid = physical["status"] == "pass"
    return dict(accepted=valid and card["allow_prediction"], physical_valid=valid,
                applicability=card["ood_status"], allow_prediction=card["allow_prediction"],
                reasons=sorted(set(physical["reason_codes"]) | applicability_reasons(card)))


def signature(candidate):
    """Oriented columns modulo species renaming, preserving stoichiometric multiplicities."""
    net = candidate.to_dict()["stoichiometry"]
    keys = {s["name"]: (tuple(sorted(s["composition"].items())), s["charge"], s["sites"])
            for s in net["species"]}

    def side(row):
        return tuple(sorted((keys[name], n) for name, n in row.items()))

    return tuple(sorted((side(r["reactants"]), side(r["products"])) for r in net["reactions"]))


def independent_balance(candidate):
    net = candidate.to_dict()["stoichiometry"]
    species = {s["name"]: dict(elements=s["composition"], charge=s["charge"], site=s["sites"])
               for s in net["species"]}
    columns = []
    for reaction in net["reactions"]:
        column = Counter(reaction["products"])
        column.subtract(reaction["reactants"])
        columns.append(dict(column))
    return sorted(reference.conservation(species, columns))


@dataclass(frozen=True)
class Proposal:
    candidate: MechanismCandidate
    compact: dict | None = None
    seed_index: int | None = None


def edited_proposal(item, edit):
    # Preserve every non-stoichiometric constraint from the compact seed.
    if item.compact is None:
        return Proposal(edit)
    columns = []
    for reaction in edit.to_dict()["stoichiometry"]["reactions"]:
        column = Counter(reaction["products"])
        column.subtract(reaction["reactants"])
        columns.append(dict(column))
    return Proposal(edit, dict(item.compact, reactions=columns), item.seed_index)


def validate(batch):
    for item in batch:
        if item.compact is not None:
            yield compact_check(item.compact)["reasons"]
        else:
            verdict, _ = verify_candidate(item.candidate, skip_lean=True, random_seed=BUDGET.seed)
            l1, l2 = (verdict["layers"][key] for key in (L1, L2))
            reasons = sorted(set(l1["reason_codes"] + l2["reason_codes"]))
            if not reasons and (l1["status"] != "pass" or l2["status"] not in ("pass", "boundary_warn")):
                raise ValueError("unclassified validator status")
            yield reasons


def repair_tag(first):
    species = first["species"]
    names = species.keys() if isinstance(species, dict) else (s["name"] for s in species)
    return "co2rr_pulsed" if "CO2" in set(names) else "her"


def route_callback(route, task, probes, commit, *, allow_seed=False):
    """Adapt incremental A, replay-based B and single-seed C to the same outer trial."""
    generator = {"A": TemplateNetworkProposer, "B": TypedGraphRewriteProposer,
                 "C": lambda: GuidedEditProposer(RuleGuidedRepairClient())}[route]()
    budget = ProposerBudget(BUDGET.max_candidates - len(probes), BUDGET.max_rounds,
                            BUDGET.max_cpu_s_per_task, BUDGET.seed)
    tag = task
    if task == REPAIR:
        tag = repair_tag(probes[0].compact)
    problem = dict(producer_commit_sha=commit, domain_tag=GRAPH_TAG[task] if route == "B" else tag)
    previous = []
    attempts = 0

    def propose(rng, remaining, feedback):
        nonlocal previous, attempts
        reports = tuple(ValidationFeedback(item.candidate.candidate_sha256, tuple(map(FeedbackReason, codes)))
                        for item, codes in zip(previous, feedback, strict=True))
        batch = [] if previous else list(probes)
        if route == "C" and allow_seed:
            # The rule client requires candidate-bound feedback. No calls to a
            # second validator, and no hidden refinement rounds or free retries.
            for item, report in zip(previous, reports, strict=True):
                if attempts >= budget.max_candidates:
                    break
                if not report.reasons:
                    continue
                one = ProposerBudget(1, 1, budget.cpu_seconds, budget.random_seed)
                edits = generator.propose(dict(problem, seed_candidate=item.candidate),
                                          budget=one, feedback=(report,))
                attempts += len(edits) + len(generator.rejections)
                batch.extend(edited_proposal(item, c) for c in edits)
        elif route != "C":
            for candidate in generator.propose(problem, budget=budget, feedback=reports):
                batch.append(Proposal(candidate))
                if len(batch) == remaining:
                    break
        previous = batch
        return batch

    return propose


def lean_sample(candidate, root, enabled):
    # Report coverage only for the common evaluation panel. Native generator
    # obligations often have different bindings and are never marked as proved.
    record = candidate.to_dict()
    for key in ("schema", "structural_sha256", "revision_sha256", "candidate_sha256"):
        del record[key]
    record["proof_obligations"] = audit_goals(record["stoichiometry"])
    panel = MechanismCandidate.build(**record)
    row = dict(structural_sha256=candidate.structural_sha256, required_obligations=REQUIRED,
               lean_status="not_run", proved_obligations=[], axioms_by_theorem={}, reason_codes=[])
    if enabled:
        result = verify_obligations(panel, formalchem_root=root, random_seed=BUDGET.seed)
        layer = result[L4]
        row.update(lean_status=layer["status"], proved_obligations=layer["proved_obligations"],
                   reason_codes=layer["reason_codes"], axioms_by_theorem=result["axioms_by_theorem"],
                   tool_versions=result["tool_versions"])
    row["axioms"] = sorted({a for names in row["axioms_by_theorem"].values() for a in names})
    row["proof_coverage"] = F(len(set(REQUIRED) & set(row["proved_obligations"])), len(REQUIRED))
    return row


def designs(data):
    vh = data[bench.VH]
    grids = {key: [dict(p, channels=row["channels"]) for p in vh["points"]]
             for key, row in vh["scenarios"].items()}
    grids["three_mechanisms"] = vh["synthetic_three_model_control"]
    blocked = {}
    for task, filename in (("co2rr_pulsed", bench.XU), ("thermal_meoh", bench.CMA)):
        projection = data[filename]["offline_projection"]
        grids[task] = []
        for point in projection["points"]:
            if task == "thermal_meoh":
                if F(point["inputs"]["P_bar"]) > projection["target_card"]["pressure_max_bar"]:
                    blocked[point["point_id"]] = "L2_CARD_OOD_VIOLATION"
                    continue
                value, limit = map(F, point["mock_conversion_and_ceiling"])
                if value > limit:
                    blocked[point["point_id"]] = "L1_THERMODYNAMIC_CEILING_BREACH"
                    continue
            if not point["allow_prediction"]:
                raise ValueError("prediction blocked on an eligible design")
            grids[task].append(point)
    results = {}
    for key, points in grids.items():
        best = recommend_oed(points)
        ref = best.oed_ref
        if ref["advisory_only"] is not True:
            raise ValueError("OED recommendation must enforce advisory_only=True")
        if ref["can_auto_dispatch"] is not False:
            raise ValueError("OED recommendation must enforce can_auto_dispatch=False")
        if ref["requires_human_approval"] is not True:
            raise ValueError("OED recommendation must enforce requires_human_approval=True")
        flags = {k: ref[k] for k in GREEDY_FLAGS}
        robust = dict(point_id=best.point_id, D=best.D, status=best.status,
                      indistinguishable_groups=list(map(list, best.indistinguishable_groups)),
                      separable_pairs=list(best.separable_pairs))
        greedy = dict(protocol.oed(points, greedy=True), **GREEDY_FLAGS,
                      source="protocol.oed(points, greedy=True)", read_only=True)
        results[key] = dict(greedy=greedy, maximin=robust | flags,
                            matches_reference=robust == protocol.oed(points))
    return results, blocked


def heldout_audit(cases, probes, root, enabled):
    actual, disagreements = {}, []
    for case in cases:
        key, raw = case["id"], case["candidate"]
        observed = actual[key] = compact_check(raw)
        ref = reference.check(raw)
        if not observed == ref == case["expected"]:
            disagreements.append(dict(id=key, measured=observed, reference=ref, expected=case["expected"]))
    admitted = {k: row["accepted"] for k, row in actual.items()}
    strata = []
    for family, severity in product(bench.FAMILIES, bench.SEVERITIES):
        group = [c for c in cases if (c["family"], c["severity"]) == (family, severity)]
        negative = [c["id"] for c in group if not c["expected"]["accepted"]]
        blocked = sum(not admitted[k] for k in negative)
        strata.append(dict(family=family, severity=severity, perturbed=len(negative), blocked=blocked,
                           interception_rate=F(blocked, len(negative)),
                           **protocol.classification(group, {c["id"]: admitted[c["id"]] for c in group})))

    # Sample by frozen file order, without consulting any verifier outcome.
    indices = [next(i for i, c in enumerate(cases) if c["expected"]["accepted"])]
    indices.extend(next(i for i, c in enumerate(cases)
                        if c["family"] == family and not c["expected"]["accepted"])
                   for family in bench.FAMILIES)
    samples = []
    for i in indices:
        case = cases[i]
        print("L4", case["id"], case["family"], flush=True)
        samples.append(dict(id=case["id"], family=case["family"], severity=case["severity"],
                            legal=case["expected"]["accepted"],
                            **lean_sample(probes[i].candidate, root, enabled)))
    legal = sum(c["expected"]["accepted"] for c in cases)
    rates = protocol.classification(cases, admitted)
    return dict(total=len(cases), legal=legal, perturbed=len(cases)-legal, **rates,
                interception_rate=1-rates["FAR"], strata=strata, mismatches=disagreements,
                outcomes=actual, lean_samples=samples,
                proof_coverage=sum(s["proof_coverage"] for s in samples) / len(samples))


def recovery_targets(task, cases, probes):
    # A public panel asks for constituent steps. Repair asks for an entire
    # control network. Multiple controls with identical chemistry count once.
    targets = {}
    for case, probe in zip(cases, probes, strict=True):
        if case["expected"]["accepted"]:
            key = signature(probe.candidate)
            targets.setdefault(key, case.get("target", f"network_{len(targets) + 1}"))

    def hits(candidate):
        network = signature(candidate)
        keys = [network] if task == REPAIR else [(column,) for column in network]
        return {targets[k] for k in keys if k in targets}

    return set(targets.values()), hits


def score_route(task, trial, cases, probes, targets, hits, separation, root, enabled):
    submitted = [(p, codes) for batch, feedback in trial["history"]
                 for p, codes in zip(batch, feedback, strict=True)]
    common = submitted[:len(probes)]
    if [p for p, _ in common] != probes:
        raise ValueError("shared challenges changed")
    admitted = {c["id"]: not codes for c, (_, codes) in zip(cases, common, strict=True)}
    recovered, repaired, audits = set(), set(), []
    first = None
    for item, codes in submitted[len(probes):]:
        candidate = item.candidate
        ref = independent_balance(candidate)
        matched = hits(candidate) if not codes else set()
        if not codes:
            if first is None:
                first = candidate
            recovered.update(matched)
            if item.seed_index is not None and matched:
                repaired.add(cases[item.seed_index]["id"])
        balance = sorted(c for c in codes if c in {
            "L1_ELEMENT_IMBALANCE", "L1_CHARGE_IMBALANCE", "L1_SITE_IMBALANCE"})
        audits.append(dict(structural_sha256=candidate.structural_sha256, reasons=codes,
                           independent_balance_reasons=ref, balance_agrees=ref == balance,
                           recovered=sorted(matched)))
    sample = lean_sample(first, root, enabled) if first is not None else None
    score = protocol.metrics(cases, admitted, required=REQUIRED,
                             proved=sample["proved_obligations"] if sample else (),
                             recovered=recovered, targets=targets, D=separation,
                             steps=trial["rounds"], cpu_ms=trial["cpu_ms"])
    details = dict(common_filter=protocol.classification(cases, admitted),
                   candidates=trial["candidates"], generated=len(audits),
                   generated_admitted=sum(not a["reasons"] for a in audits),
                   recovered=sorted(recovered), generated_audit=audits, lean_sample=sample)
    if task == REPAIR:
        details["directly_repaired_ids"] = sorted(repaired)
    return score, details


def task_summary(task, decision, routes, details, targets):
    """Use the panel's eligibility and ties, without re-ranking isolated tasks."""
    winners = ([decision["route"]] if decision["action"] == "select"
               else decision.get("by_task", {}).get(task, []))
    rows = {}
    for route, by_task in routes.items():
        m = by_task[task]
        rows[route] = dict(recovered=len(details[route]["recovered"]), total=len(targets),
                           recall=m.recall, steps=m.steps, cpu_ms=m.cpu_ms)
    return dict(winners=winners, routes=rows)


def compare(repair_cases, commit, designs_by_task, root, enabled):
    baselines_all, routes_all, tasks = {}, {r: {} for r in "ABC"}, {}
    routes_de_novo = {r: {} for r in "ABC"}
    unseeded_c = {}
    ac_repair_tag = None
    for task in (*PANELS, REPAIR):
        if task == REPAIR:
            cases = repair_cases
            probes = [Proposal(compact_projection(c["candidate"], commit, i), c["candidate"], i)
                      for i, c in enumerate(cases)]
            ac_repair_tag = repair_tag(probes[0].compact)
            heldout = heldout_audit(cases, probes, root, enabled)
        else:
            cases = family_cases(task, commit)
            probes = [Proposal(c["candidate"]) for c in cases]
        admitted, cpu_ms = protocol.unfiltered(cases)
        grid = designs_by_task.get(DESIGNS.get(task))
        base = baselines_all[task] = protocol.metrics(
            cases, admitted, required=REQUIRED, proved=(), D=grid["greedy"]["D"] if grid else 0,
            steps=1, cpu_ms=cpu_ms)
        if task == REPAIR:
            heldout["unfiltered"] = asdict(base)
        trials = protocol.run_abc(
            {r: route_callback(r, task, probes, commit, allow_seed=task == REPAIR)
             for r in routes_all}, validate)
        targets, hits = recovery_targets(task, cases, probes)
        separation = grid["maximin"]["D"] if grid else 0
        details = {}
        for r, trial in trials.items():
            print(task, r, trial["candidates"], "candidates", flush=True)
            score, details[r] = score_route(
                task, trial, cases, probes, targets, hits, separation, root, enabled)
            if task != REPAIR:
                routes_de_novo[r][task] = score
            routes_all[r][task] = score
        if task != REPAIR:
            # Reproduce the original four-task control. Only C's public inputs
            # differ, so reuse A/B and run the seeded C callback separately.
            unseeded_c[task] = dict(details["C"], status="requires_seed_no_proposals")
            seeded = protocol.run_task(route_callback("C", task, probes, commit, allow_seed=True),
                                       validate)
            routes_all["C"][task], details["C"] = score_route(
                task, seeded, cases, probes, targets, hits, separation, root, enabled)
        tasks[task] = dict(shared_probes=len(probes), targets=sorted(targets),
                           independent_oed=DESIGNS.get(task), routes=details)

    baselines_de_novo = {t: baselines_all[t] for t in PANELS}
    symmetric = protocol.decide(baselines_de_novo, routes_de_novo)
    control = protocol.decide(baselines_all, routes_all)
    public_control = {r: {t: rows[t] for t in PANELS} for r, rows in routes_all.items()}
    seeded_public = protocol.decide(baselines_de_novo, public_control)
    per_task = {}
    seeded_per_task = {}
    for task in PANELS:
        details = tasks[task]["routes"]
        targets = tasks[task]["targets"]
        per_task[task] = task_summary(task, symmetric, routes_de_novo,
                                      dict(details, C=unseeded_c[task]), targets)
        seeded_per_task[task] = task_summary(task, seeded_public, public_control, details, targets)
    repair = tasks[REPAIR]
    slots = BUDGET.max_candidates - repair["shared_probes"]
    return heldout, ac_repair_tag, dict(
        baselines={k: asdict(v) for k, v in baselines_all.items()},
        routes={r: {k: asdict(v) for k, v in rows.items()} for r, rows in routes_all.items()},
        tasks=tasks, decision_de_novo_symmetric=symmetric, per_task_winners=per_task,
        de_novo_symmetric=dict(
            routes={r: {k: asdict(v) for k, v in rows.items()} for r, rows in routes_de_novo.items()},
            unseeded_C_trials=unseeded_c),
        seeded_repair=dict(task=REPAIR, route="C", shared_probes=repair["shared_probes"],
                           generation_slots=slots, metrics=asdict(routes_all["C"][REPAIR]),
                           directly_repaired_ids=repair["routes"]["C"]["directly_repaired_ids"]),
        decision_all_tasks_including_seeded_repair=control,
        public_probe_seeded_control=dict(decision=seeded_public, per_task_winners=seeded_per_task),
        asymmetry_disclosure=(
            "Only C accepts seed_candidate for targeted edits. A/B generate from scratch and "
            "recovered no full repair target (recall=0). "
            f"{repair['shared_probes']}/{BUDGET.max_candidates} slots pay for common heldout probes, "
            f"leaving {slots} generation slots per route. The primary decision_de_novo_symmetric "
            "withholds all probe seeds. C requires a seed and submits no new proposals there. "
            "Report seeded_repair separately. The original four-task control also lets C edit "
            "rejected public probes. Selecting C there does not mean C wins every task."))


def exact(value):
    if isinstance(value, F):
        return value.numerator if value.denominator == 1 else str(value)
    raise TypeError(type(value).__name__)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-lean", action="store_true")
    parser.add_argument("--formalchem-root", type=Path)
    parser.add_argument("--out", type=Path, default=bench.HERE / "results" / "abc_heldout_eval.json")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("output already exists, use a fresh path for reproduction")
    data, files = bench.frozen()
    # Report-only commits must not change the producer identity on replay.
    commit = check_output(
        ["git", "log", "-1", "--format=%H", "--", "formalchemgen", "schemas", "benchmarks/v3_bench",
         ":!benchmarks/v3_bench/results", ":!benchmarks/v3_bench/run_abc_eval.py"],
        cwd=bench.HERE.parents[1], text=True).strip()
    script = Path(__file__).read_text(encoding="utf-8").encode("utf-8")
    results, blocked = designs(data)
    heldout, ac_repair_tag, abc = compare(data[bench.HALLU["heldout"]]["cases"], commit, results,
                                          args.formalchem_root, args.with_lean)
    report = dict(
        lab_measured=0, provenance_scope="public_synthetic_and_literature_benchmark_only",
        heldout_first_and_only_frozen_eval=True, git_commit_sha=commit,
        eval_script_sha256=sha256(script).hexdigest(),
        manifest_hashes={k: v["sha256"] for k, v in files.items()}, budget=asdict(BUDGET),
        versions=dict(python=platform.python_version(), z3=z3.get_version_string()),
        not_run=["wet_lab_experiments", "online_llm_api", "cross_machine_platform_integration"]
                + ([] if args.with_lean else ["lean"]),
        methods=dict(
            compact="validate_physical + compact_applicability vs independent_ref_checker.check",
            native="verify_candidate L1/L2 only, generated conservation cross-checked independently",
            provenance="git_commit_sha identifies the latest change to formalchemgen, schemas or "
                       "v3 benchmark inputs excluding this script and results. Script SHA-256 uses UTF-8 LF.",
            generators=dict(
                A="TemplateNetworkProposer", B="TypedGraphRewriteProposer",
                C="GuidedEditProposer with offline RuleGuidedRepairClient (seed_candidate required)",
                GRAPH_TAG=GRAPH_TAG, B_domain_tag="GRAPH_TAG[task]",
                AC_domain_tag="Public task name. For hallubench_repair use co2rr_pulsed if CO2 is "
                              "in the first compact probe's species, otherwise her.",
                AC_repair_tag=ac_repair_tag),
            filtering="FAR and FRR on shared first-round probes, charged to all routes",
            recall="Unfiltered and common_filter count legal controls admitted. Route metrics count "
                   "distinct reference targets recovered by admitted new proposals only.",
            decision_scope="Primary per_task_winners and decision_de_novo_symmetric use her, "
                           "co2rr_pulsed and thermal_meoh without candidate seeds. All routes pay "
                           "for identical filtering probes and receive the same budget. C abstains. "
                           "A/B trial details are shared with the original control in abc.tasks. "
                           "abc.routes and abc.tasks retain the four-task comparison with seeded C. "
                           "public_probe_seeded_control excludes repair but still seeds C. "
                           "Only seeded_repair measures C's heldout edits. All decisions use "
                           "eval_protocol.decide with panel-wide eligibility and ties.",
            targets="De novo recovery counts admitted new oriented reaction motifs by composition, "
                    "charge, sites and multiplicity. Public probe edits count only in controls. "
                    "Separate seeded repair requires a full control network signature. "
                    "Direct repairs count edited compact seeds passing all original checks.",
            lean="verify_obligations -j1 on network balance and positive balancing of the first "
                 "reaction only. First legal overall and first perturbation per family in file order. "
                 "First admitted new proposal per route and task. No native proof credit.",
            D="Independent frozen designs, greedy baseline vs recommend_oed maximin shared by routes. "
              "Zero when no design applies. No route-specific predictions.",
            cost="steps count nonempty validation rounds. cpu_ms per submission from eval_protocol, "
                 "excluding separate Lean, reference and OED audits.",
            numbers="Exact integers or reduced fraction strings"),
        heldout=heldout, abc=abc, oed=results, excluded_designs=blocked)
    serialized = json.dumps(report, sort_keys=True, indent=2, default=exact, allow_nan=False) + "\n"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(serialized)
    print("Heldout", {k: str(heldout[k]) for k in ("FAR", "FRR", "recall")})
    print("De novo symmetric", abc["decision_de_novo_symmetric"])
    print("Seeded repair", abc["seeded_repair"]["directly_repaired_ids"])
    print("Four-task control", abc["decision_all_tasks_including_seeded_repair"])


if __name__ == "__main__":
    main()
