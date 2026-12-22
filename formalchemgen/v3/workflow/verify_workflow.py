"""Replay public workflow fixtures through the CLI, without dispatching any work."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from fractions import Fraction
from io import StringIO
from pathlib import Path
import tempfile

from ... import cli
from ...cert import resolve_formalchem_root
from ..contracts import MechanismCandidate, canonical_json, decode_rat, strict_loads, validate_contract
from ..contracts.verdict import L1, L2, L3, L4
from ..generators.guided import apply_edit_plan
from ..validators import MockDeterministicOracle
from ..validators.domain import screen_domain
from ..validators.oracle import build_request, producer_commit
from . import verify_candidate_workflow


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def invoke(*args, out=None, error=None):
    argv = list(map(str, args))
    if out is not None:
        argv.extend(["--out", str(out)])
    stdout, stderr = StringIO(), StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = cli.main(argv)
    text, diagnostic = stdout.getvalue(), stderr.getvalue()
    if error is not None:
        require(code != 0 and not text and error in diagnostic, (args[0], code, diagnostic))
        return
    require(code == 0 and not diagnostic, (args[0], code, diagnostic))
    if out is not None:
        require(not text, "unexpected stdout with --out")
        text = out.read_text(encoding="utf-8")
    result = strict_loads(text)
    if args[0] != "doctor":
        require(text == canonical_json(result) + "\n", "noncanonical CLI output")
    return result


def write(path, data):
    path.write_text(canonical_json(data), encoding="utf-8")
    return path


def check_doctor(root):
    info = invoke("doctor", "--formalchem-root", root)
    require(all(info[k] for k in ("toolchain", "core", "stoichiometry")), "missing v2 anchors")
    dual = info["dual_library"]
    require(dual["chemlib_modules"] > 0 and dual["formalchem_modules"] > 0
            and dual["orphan_oleans_excluded"] >= 0 and dual["collisions"] == 0
            and "alpha_olean_sha256" in dual, dual)
    print("doctor", canonical_json(dual), flush=True)


def check_verdict(verdict, candidate):
    validate_contract(verdict, candidate=candidate)
    require(verdict["schema"] == "verification_verdict@1", "unexpected verdict schema")
    require(verdict["input_digests"]["candidate_sha256"] == candidate["candidate_sha256"],
            "unbound verdict")
    evidence = verdict["layers"][L3]
    require(not evidence["has_lab_measured_evidence"] and evidence["status"] != "verified_wet_lab"
            and verdict["recommendation_status"] != "certified_recommendation", "offline evidence promoted")


def check_verify(directory, root, with_lean):
    vectors = Path(__file__).resolve().parents[1] / "contracts" / "golden_vectors.json"
    data = strict_loads(vectors.read_bytes())["positive"]
    candidate, card = data["candidate"], data["card"]
    source = write(directory / "candidate.json", candidate)
    card_args = ("--model-card", write(directory / "card.json", card))
    args = ("v3-verify", source, *card_args)
    lean = ("--with-lean", "--formalchem-root", root) if with_lean else ()
    verdict = invoke(*args, *lean, out=directory / "verdict.json")
    check_verdict(verdict, candidate)
    layers = verdict["layers"]
    require(layers[L1]["status"] == layers[L2]["status"] == "pass"
            and layers[L3]["status"] == "provisional_sim_or_lit_only"
            and verdict["input_digests"]["oracle_response_sha256s"], "local formula verification failed")
    if with_lean:
        require(layers[L4]["status"] == "verified" and layers[L4]["proved_obligations"]
                and verdict["formal_status"] == "certified_formal"
                and verdict["recommendation_status"] == "blocked_pending_local_validation", layers)
    else:
        require(layers[L4]["status"] == "not_run" and verdict["formal_status"] == "provisional_pending_lean",
                "unexpected Lean claim")

    edit = dict(op="update_stoichiometry", name="convert", reactants={"A": 2}, products={"B": 1})
    broken = apply_edit_plan(MechanismCandidate.from_dict(candidate), dict(steps=[edit])).to_dict()
    rejected = invoke("v3-verify", write(directory / "perturbed.json", broken), *card_args)
    check_verdict(rejected, broken)
    require(rejected["formal_status"] == "rejected_hallucination"
            and "L1_ELEMENT_IMBALANCE" in rejected["layers"][L1]["reason_codes"], "perturbation accepted")
    print("v3-verify", verdict["formal_status"], verdict["recommendation_status"], rejected["formal_status"])

    # Sidecar requests include the current source revision. Build one in memory
    # so the response remains valid after a commit without rewriting fixtures.
    _, ((_, inputs),) = screen_domain(candidate, [card])
    request = build_request(candidate, card, inputs, producer_commit())
    response = MockDeterministicOracle(card).evaluate(request)
    sidecar = directory / "sidecar"
    sidecar.mkdir()
    path = write(sidecar / (request["request_sha256"] + ".response.json"), response)
    mock = invoke(*args, "--oracle-mode", "mock_deterministic")
    explicit = invoke(*args, "--oracle-mode", "file_sidecar", "--oracle-response", path)
    replay = verify_candidate_workflow(candidate, model_cards=[card], oracle_mode="file_sidecar",
                                       sidecar_dir=sidecar)
    check_verdict(mock, candidate)
    require(mock == explicit == replay and mock["input_digests"]["oracle_response_sha256s"]
            == [response["response_sha256"]], "sidecar replay mismatch")
    require(list(sidecar.iterdir()) == [path] and path.read_bytes() == canonical_json(response).encode(),
            "sidecar was modified")
    print("v3-verify mock and read-only sidecar replay passed")


def check_discovery(root, with_lean):
    options = ("--domain", "her", "--seed", 7, "--max-candidates", 2, "--max-rounds", 2)
    combined = invoke("v3-discover", "--route", "all", *options)
    candidates, verdicts = [], []
    for route, proposer in zip("ABC", ("template_enum", "typed_graph_rewrite", "guided_edit_plan")):
        result = invoke("v3-discover", "--route", route, *options)
        require(result["provenance_scope"] == "public_offline_workflow" and result["lab_measured"] == 0,
                "offline provenance")
        rows = result["candidates"]
        require(0 < len(rows) <= 2 and len(rows) == result["summary"]["candidate_count"], route)
        for record, verdict in zip(rows, result["verdicts"], strict=True):
            validate_contract(record)
            check_verdict(verdict, record)
            require(record["proposer"] == proposer and verdict["layers"][L1]["status"] == "pass"
                    and verdict["tool_versions"]["random_seed"] == 7, route)
        candidates.extend(rows)
        verdicts.extend(result["verdicts"])
    require(combined["candidates"] == candidates and combined["verdicts"] == verdicts
            and combined["summary"]["candidate_count"] == len(candidates)
            and combined["lab_measured"] == 0, "combined route replay mismatch")
    print("v3-discover", canonical_json(combined["summary"]), flush=True)
    if with_lean:
        result = invoke("v3-discover", "--route", "A", "--domain", "her", "--seed", 7,
                        "--max-candidates", 1, "--max-rounds", 1, "--with-lean", "--formalchem-root", root)
        candidate, = result["candidates"]
        verdict, = result["verdicts"]
        check_verdict(verdict, candidate)
        proof = verdict["layers"][L4]
        require(candidate == candidates[0] and proof["status"] == "verified"
                and "elements" in proof["proved_obligations"], proof)
        print("v3-discover A whole-network balance verified on the same offline candidate")


def check_oed(directory):
    fixture = Path(__file__).resolve().parents[3] / "benchmarks/v3_bench/volmer_heyrovsky_tafel.json"
    points = write(directory / "points.json", strict_loads(fixture.read_bytes())["synthetic_three_model_control"])
    best = invoke("v3-oed", points)
    greedy = invoke("v3-oed", points, "--greedy")
    for result in (best, greedy):
        for flags in (result, result["oed_ref"]):
            require(flags["advisory_only"] is True and flags["can_auto_dispatch"] is False
                    and flags["requires_human_approval"] is True, "unsafe OED policy")
    require(decode_rat(best["D"]) == Fraction(3, 2) and decode_rat(greedy["D"]) == 0
            and best["point_id"] != greedy["point_id"], "OED objective mismatch")
    print("v3-oed maximin D=3/2 greedy D=0 advisory only")


def check_invalid(directory):
    bad = directory / "bad.json"
    for value, message in (("{", "invalid JSON"), ("[0.5]", "forbidden numeric token"),
                           ('{"k":0,"k":1}', "duplicate key")):
        bad.write_text(value, encoding="utf-8")
        for command in ("v3-verify", "v3-oed"):
            invoke(command, bad, error=message)
        for flag in ("--model-card", "--oracle-response"):
            invoke("v3-verify", directory / "candidate.json", flag, bad, error=message)
    invoke("v3-discover", "--max-candidates", 0, error="proposal budget")
    print("Malformed JSON, floating numbers, duplicate keys and invalid budget rejected")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-lean", action="store_true")
    parser.add_argument("--formalchem-root", type=Path)
    args = parser.parse_args()
    root = resolve_formalchem_root(args.formalchem_root, prefer_dual=True)
    if args.with_lean or args.formalchem_root or (root / "lean-toolchain").is_file():
        check_doctor(root)
    else:
        print("doctor not_run (no local Lean project)")
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        check_verify(directory, root, args.with_lean)
        check_discovery(root, args.with_lean)
        check_oed(directory)
        check_invalid(directory)
    print("v3 workflows passed (lab_measured=0)")


if __name__ == "__main__":
    main()
