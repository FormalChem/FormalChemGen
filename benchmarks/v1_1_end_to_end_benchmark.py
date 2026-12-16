"""Exercise the public workflows with real Lean compilation and offline LLM transports."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from urllib.error import HTTPError

import numpy as np

import formalchemgen as f
from benchmarks.v1_kernel_security_benchmark import benchmark_cli, check
from examples.v1_1_worked_example.run_worked_example import EXPECTED, GOAL, PAPER, TransportReplay


def rejects(call, exception=ValueError):
    try:
        call()
    except exception:
        return
    raise AssertionError(f"expected {exception.__name__}")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, data):
    Path(path).write_text(json.dumps(data, allow_nan=False), encoding="utf-8")


def serialization():
    node = f.load_default_catalog().get("stokes_einstein")
    system = f.seed_system("diffusion", node.domain_tag, {"fluid": node}, parameter_values={"k": "2/3"})
    bundle = f.build_proof_bundle(system, "Example")
    payload = f.system_to_dict(system)
    check(f.system_from_dict(payload).canonical_sha256() == system.canonical_sha256(), "system round-trip")
    check(f.bundle_from_dict(f.bundle_to_dict(bundle)) == bundle, "bundle round-trip")
    yield "exact system and proof bundle round-trips"
    bad = deepcopy(payload)
    bad["system"]["nodes"][0][1]["extra"] = True
    rejects(lambda: f.system_from_dict(bad))
    for value in ("1.5", 1.5):
        bad = deepcopy(payload)
        bad["system"]["parameter_values"][0][1] = value
        rejects(lambda: f.system_from_dict(bad))
    bad = f.bundle_to_dict(bundle)
    bad["bundle"]["obligations"][0]["lean_statement"]["node"] = "unknown"
    rejects(lambda: f.bundle_from_dict(bad))
    bad = deepcopy(payload)
    nested = []
    for _ in range(70):
        nested = [nested]
    bad["system"]["name"] = nested
    rejects(lambda: f.system_from_dict(bad))
    yield "unknown keys, decimal strings, floats, unknown Lean terms and excessive nesting rejected"
    bad["system"]["name"] = "é" * 32_768
    check(f.system_from_dict(bad).name == bad["system"]["name"], "64 KiB string")
    bad["system"]["name"] += "a"
    rejects(lambda: f.system_from_dict(bad))
    yield "IR string limit enforced in UTF-8 bytes"


def clients(work):
    requests = []
    secret = "offline-credential-marker"

    def transport(request, *, timeout):
        headers = {k.lower(): v for k, v in request.header_items()}
        data = json.loads(request.data)
        requests.append(request.full_url)
        check(request.get_method() == "POST" and data["model"] == "demo" and timeout > 0, data)
        user = dict(role="user", content="query")
        if request.full_url.endswith("/v1/messages"):
            check(headers["x-api-key"] == secret and headers["anthropic-version"] == "2023-06-01", "Anthropic")
            check(data["messages"] == [user] and data["system"] == "role", data)
            response = dict(content=[dict(type="text", text="messages")])
        else:
            check(headers["authorization"] == "Bearer " + secret, "OpenAI authorization")
            if request.full_url.endswith("/responses"):
                check(data["instructions"] == "role" and data["input"] == "query", data)
                response = dict(output=[dict(content=[dict(type="output_text", text="responses")])])
            else:
                check(request.full_url.endswith("/chat/completions"), "chat endpoint")
                check(data["messages"] == [dict(role="system", content="role"), user], data)
                response = dict(choices=[dict(message=dict(content="chat"))])
        return BytesIO(json.dumps(response).encode())

    def openai(url, style="chat"):
        return f.OpenAICompatibleClient(secret, "demo", base_url=url, api_style=style, transport=transport)

    cache = work / "calls"
    for host in ("one", "two"):
        client = f.CachedLLMClient(openai(f"https://{host}.invalid/v1"), cache)
        for _ in range(2):
            check(client.complete("role", "query") == "chat", "chat response")
    files = list(cache.glob("*.json"))
    check(len(files) == len(requests) == 2 and requests[0] != requests[1], "cache identity")
    check(all(all(token not in p.read_text().lower() for token in (secret, "authorization", "x-api-key"))
              for p in files), "credential in receipt")
    yield "chat request, endpoint-specific cache hits and credential-free receipts"
    check(openai("https://one.invalid/v1", "responses").complete("role", "query") == "responses", "responses")
    check(f.AnthropicClient(secret, "demo", transport=transport).complete("role", "query") == "messages", "messages")
    yield "OpenAI Responses and Anthropic Messages payloads and headers"
    rejects(lambda: openai("http://external.invalid"))
    def redirect(request, *, timeout):
        response = BytesIO(b"")
        response.status = 307
        return response
    client = f.OpenAICompatibleClient(secret, "demo", transport=redirect)
    rejects(lambda: client.complete("role", "query"), HTTPError)
    yield "external HTTP and redirect responses refused"


def evidence():
    source = f.load_paper_source(PAPER)
    sid = source["paper_id"]
    first, second = source["pages"][0].splitlines()[2:4]
    sources = {sid: dict(source, pages=[first, second], page_count=2)}
    def errors(quote, page):
        entry = dict(basis="printed", quote=quote, page=page, source_id=sid)
        ref = dict(evidence={"e": entry}, relations=[dict(id="law", evidence=["e"])], conditions=[], scales=[])
        return f.verify_evidence_quotes(ref, sources)
    check(not errors(second, 2), "valid page")
    for quote, page in ((first, 2), (first + " invented", 1), (first + " " + second, 1), ("diffusion", 1)):
        check(errors(quote, page), quote)
    yield "page-specific evidence confirmed, wrong-page, forged, cross-page and short quotes rejected"
    line = "Measurements were reported in normalized units"
    sources[sid]["pages"] = [line]
    sources[sid]["page_count"] = 1
    check(not errors(line, 1) and errors(line[:-1], 1) and errors(line[1:], 1), line)
    yield "whole-word quotes accepted and partial words at either end rejected"


def simulations(work):
    for expression in ("9**9**9", "__import__('os').getcwd()"):
        rejects(lambda: f.safe_eval_formula(expression, {}))
    yield "exponent tower and code injection rejected"
    plan = dict(model="series_uptake", meshes=[dict(resolution=24), dict(resolution=48)],
                readouts=[dict(name="uptake")], design_point=dict(feed=np.int64(6), film=2, particle=2))
    expected = dict(uptake=6)
    rows = f.run_builtin_simulation(plan, plan["design_point"])
    judge = f.judge_simulation
    rejects(lambda: judge(dict(plan, readouts=[dict(name="uptake", rtol=0.051)]), expected, rows))
    rejects(lambda: judge(dict(plan, meshes=[dict(resolution=25), dict(resolution=48)]), expected,
                          [dict(rows[0], resolution=25), rows[1]]))
    rejects(lambda: judge(plan, dict(expected, extra=1), rows))
    rejects(lambda: judge(plan, {}, rows))
    rejects(lambda: judge(plan, expected, [rows[0], dict(rows[1], values={"uptake": float("nan")})]))
    yield "tolerance, mesh ratio, target key equality and finite readouts enforced"
    numeric = judge(plan, dict(uptake=np.int64(6)),
                    [dict(row, values=dict(uptake=np.float64(6))) for row in rows])
    check(numeric["passed"] and type(numeric["comparisons"]["uptake"]["fine"]) is float, numeric)
    rejects(lambda: judge(plan, dict(uptake=True), rows))
    yield "NumPy real scalars normalized to finite floats and booleans rejected"
    output = work / "numerics"
    def run(targets, **options):
        return f.run_simulation_test(plan=plan, expected=targets, output_dir=output, **options)
    rejects(lambda: run(expected, client=f.ReplayLLMClient([])), PermissionError)
    yield "script execution requires explicit consent"
    with patch.object(f.simulation, "_SEATBELT", work / "missing-sandbox-exec"):
        rejects(lambda: run(expected, client=f.ReplayLLMClient([]), allow_untrusted_code=True), PermissionError)
    yield "generated Python blocked without an OS sandbox by default"
    script = """import json, resource
with open("inputs.json") as stream:
    data = json.load(stream)
p = data["design_point"]
uptake = p["feed"] / (1 / p["film"] + 1 / p["particle"])
assert resource.getrlimit(resource.RLIMIT_FSIZE)[0] <= 4194304
assert resource.getrlimit(resource.RLIMIT_CPU)[0] <= 16
assert resource.getrlimit(resource.RLIMIT_NOFILE)[0] <= 256
with open("results.json", "w") as stream:
    json.dump([dict(m, values=dict(uptake=uptake)) for m in data["meshes"]], stream)
"""
    def scripted(source, resume=False):
        return run(expected, client=f.ReplayLLMClient([source]), allow_untrusted_code=True,
                   allow_process_only=True, max_attempts=1, timeout_s=10.5, resume=resume)
    with patch.object(f.simulation, "_SEATBELT", work / "missing-sandbox-exec"):
        untrusted = scripted(script)
        check(untrusted["passed"] and untrusted["trust_level"] == "untrusted_process_only", untrusted)
    fresh = scripted(script)
    caps = fresh["rlimits"]
    check(fresh["passed"] and caps["RLIMIT_FSIZE"] == 4 * 1024**2
          and caps["RLIMIT_CPU"] == 16 and 0 < caps["RLIMIT_NOFILE"] <= 256, fresh)
    check(read(output / "report.json")["rlimits"] == caps, fresh)
    check(fresh["trust_level"] == ("verified" if fresh["sandbox_mode"] == "seatbelt"
                                  else "untrusted_process_only"), fresh)
    yield "subprocess file size, CPU and descriptor limits enforced and reported"
    check(read(output / "results.json")["script_sha256"] == fresh["script_sha256"], fresh)
    cached = scripted(script, resume=True)
    check(cached["resumed"] and cached["trust_level"] == "resumed_rejudged", cached)
    changed = scripted(script + "\n# revised", resume=True)
    check(changed["passed"] and not changed["resumed"] and changed["script_sha256"] != fresh["script_sha256"],
          changed)
    yield "script digest binds cached results to the current source"
    formulas = dict(uptake="feed*film*particle/(film+particle)")
    held = run(formulas, expected_source="model_formula", built_in_runner=lambda plan, point: rows)
    check(held["status"] == "numerical_mismatch" and held["point_results"][0]["passed"]
          and not held["point_results"][1]["passed"], held)
    yield "constant response fits the first point and fails the held-out point"
    check(run(expected)["status"] == "passed", "series uptake")
    resumed = run(expected, resume=True)
    check(resumed["passed"] and resumed["resumed"] and resumed["trust_level"] == "resumed_rejudged"
          and read(output / "results.json")["script_sha256"] == "builtin", resumed)
    node = f.load_default_catalog().get("series_uptake")
    system = f.seed_system("uptake", node.domain_tag, {"junction": node})
    rejects(lambda: f.publish_system(work / "registry", "cached", system, allow_unverified=True,
                                     simulation_report=resumed))
    yield "rejudged built-in pass cannot authorize registry publication"
    wrong = dict(uptake=12)
    mismatch = run(wrong)
    check(mismatch["status"] == "numerical_mismatch", mismatch)
    save(output / "report.json", dict(mismatch, status="passed", passed=True))
    resumed = run(wrong, resume=True)
    check(resumed["resumed"] and resumed["status"] == "numerical_mismatch"
          and resumed["trust_level"] == "resumed_rejudged", resumed)
    yield "built-in pass, mismatch and independent rejudgment after report tampering"


def directed_discovery(work, root):
    catalog = f.load_default_catalog()
    law = catalog.get
    # Vary the particle capture law while retaining the series junction.
    capture = f.from_morphisms([law("collins_kimball"), law("smoluchowski")])
    finite = f.seed_system("finite", "cross_domain", {"sink": law("collins_kimball"),
                                                      "junction": law("series_uptake")},
                           [f.Wire("sink", "conductance", "junction", "particle", "scalar")])
    perfect = f.substitution(finite, "sink", law("smoluchowski"))
    physics = f.PhysicsEvaluator([f.parse_objective_spec("junction.uptake:maximize")],
                                 dict(diffusivity=1e-9, radius=1e-8, bulk=1, c=1, g=1e5,
                                      kappa=1e-3, film=1e-12, feed=1))
    run = f.run_discovery([finite], capture, evaluator=physics, objective_directions=physics.objective_directions(),
                          budget=f.DiscoveryBudget(max_rounds=1), verify_certificates=False)
    uptake = {r.system_sha256: dict(r.objectives)["junction.uptake"] for r in run.candidates}
    high, low = uptake[perfect.canonical_sha256()], uptake[finite.canonical_sha256()]
    check(high > low > 0 and run.pareto_front == (perfect.canonical_sha256(),), run)
    yield f"Pareto uptake selects Smoluchowski over Collins-Kimball ({float(high):.6g} > {float(low):.6g} mol/s)"

    exact = expanded = 0
    for m in catalog.all_morphisms():
        single = f.seed_system("single", m.domain_tag, {"law": m})
        exact += bool(catalog.compatible_substitutions(m))
        expanded += bool(catalog.compatible_substitutions_for_system(single, "law"))
    check(expanded >= 20 and expanded > exact, (exact, expanded))
    decay = f.seed_system("decay", "cross_domain", {"decay": law("first_order_decay")},
                          parameter_bounds={"s": f.LinearBound(0, 0)})
    wire = f.Wire("decay", "activity", "occ", "activity", "scalar")
    original = f.addition(decay, "occ", law("langmuir_activity"), [wire])
    replacement = law("adair_binding")
    check(replacement not in catalog.compatible_substitutions(law("langmuir_activity"))
          and replacement in catalog.compatible_substitutions_for_system(original, "occ"), "wired match")
    changed = f.substitution(original, "occ", replacement)
    check(changed.wires == original.wires and len(replacement.inputs) > 1
          and f.screen_system(changed).status == f.STATUS_SCREEN_FEASIBLE, "wired substitution")
    yield f"isolated substitution coverage {exact} -> {expanded} morphisms and feasible wired superset"

    lang = f.seed_system("lang", "cross_domain", {"lang": law("langmuir_activity")})
    fg = "fowler_guggenheim"
    donor = f.addition(lang, fg, law(fg), [f.Wire("lang", "coverage", fg, "coverage", "scalar")])
    base = f.addition(decay, "adair_binding", replacement,
                      [f.Wire("decay", "activity", "adair_binding", "activity", "scalar")])
    graft = f.subgraph_crossover(base, donor, ["adair_binding"], ["lang", fg])
    proposals = f.RuleBasedProposer().propose((base, donor), catalog, frozenset(), f.DiscoveryBudget())
    check(graft in proposals and len(graft.bridges) >= 2
          and f.screen_system(graft).status == f.STATUS_SCREEN_FEASIBLE, "connected rule-based graft")
    directory = work / "graft"
    bundle = f.build_proof_bundle(graft, "Graft")
    manifest = f.generate_certificate(bundle, directory, system_sha256=graft.canonical_sha256(), formalchem_root=root)
    audit = f.verify_certificate(directory, manifest, bundle, formalchem_root=root)
    allowed = {"Classical.choice", "propext", "Quot.sound"}
    check(read(manifest)["lean_toolchain"].endswith(":v4.36.0") and audit.status == f.STATUS_CERT_VERIFIED
          and {b.theorem_name for b in graft.bridges} <= set(audit.verified_theorems)
          and set(dict(audit.axioms_by_theorem)) == set(audit.verified_theorems)
          and all(set(ax) <= allowed for _, ax in audit.axioms_by_theorem), audit)
    ok, messages = f.lint_proof_lean(directory, bundle, formalchem_root=root)
    check(ok and not messages, messages)
    yield f"Lean 4.36.0 verified {len(graft.bridges)} graft bridges with standard axioms and zero lint warnings"

    # s = 0 contradicts the one-site calibration, producing real screening feedback.
    prompts = []
    goal = "Minimize terminal log activity"

    class Planner:
        def complete(self, instruction, prompt):
            prompts.append(json.loads(prompt))
            if len(prompts) == 1:
                add = dict(op="addition", parent=decay.canonical_sha256(),
                           wire=["decay", "activity", "$new", "activity"])
                return json.dumps([dict(add, morphism="adair_1site"), dict(add, morphism="adair_binding"),
                                   dict(op="addition", parent=lang.canonical_sha256(), morphism=fg,
                                        wire=["lang", "coverage", "$new", "coverage"])])
            plan = dict(op="subgraph_crossover", parent=base.canonical_sha256(), donor=donor.canonical_sha256(),
                        nodes=["adair_binding"], donor_nodes=["lang", fg],
                        entry_wires=[["decay", "activity", "lang", "activity"]])
            return json.dumps([dict(plan, nodes="adair_binding"), dict(plan, entry_wires=[False]), plan])

    physics = f.PhysicsEvaluator([f.parse_objective_spec("log_activity:minimize")], allow_default_ports=True)
    run = f.run_discovery([decay, lang], catalog, proposer=f.LLMProposer(Planner(), catalog, goal=goal),
                          evaluator=physics, objective_directions=physics.objective_directions(),
                          budget=f.DiscoveryBudget(max_rounds=2), verify_certificates=False)
    first, second = prompts
    rejected, = [r for r in run.candidates if r.screen_status == f.STATUS_SCREEN_REJECTED]
    feedback, = second["feedback_history"]
    evaluated = physics.evaluate(donor)
    check(evaluated.default_fallbacks_used, "missing physical input provenance")
    score = dict(evaluated.objectives)["log_activity"]
    check(first["goal"] == second["goal"] == goal and "feedback_history" not in first
          and dict(second["objective_directions"])["log_activity"] == "minimize"
          and second["frontier_metrics"][donor.canonical_sha256()]["log_activity"] == str(score)
          and feedback["system_sha256"] == rejected.system_sha256
          and feedback["screen_status"] == f.STATUS_SCREEN_REJECTED
          and any(r.system_sha256 == graft.canonical_sha256() and r.screen_status == f.STATUS_SCREEN_FEASIBLE
                  for r in run.candidates), run)
    yield "second LLM prompt carries first-round physical metrics and screening feedback into a feasible graft"


def study(work, root):
    study_dir = work / "study"
    registry = work / "registry"
    for rounds in (0, 11, True):
        rejects(lambda: f.simulation_loop([PAPER], GOAL, study_dir, client=TransportReplay(), rounds=rounds))
    rejects(lambda: f.simulation_loop([PAPER], GOAL, study_dir, client=TransportReplay(),
                                      verify_certificates=False, registry_root=registry))
    yield "supervisor budget and publication restrictions"
    result = f.simulation_loop([PAPER], GOAL, study_dir, client=TransportReplay(), formalchem_root=root,
                               registry_root=registry, registry_name="finite", simulation_expected=EXPECTED,
                               simulation_expected_source="reference_quote")
    check(result["stop_reason"] == "passed_and_published" and result["rounds_used"] == 2, result)
    actions = read(study_dir / "supervisor/actions.json")
    check(actions == result["actions"] and actions[0]["target_stage"] == "composition"
          and actions[0]["outcome"] == "numerical_mismatch", actions)
    check(all({"round_index", "action", "target_stage", "prompt_sha256", "reason", "outcome"} <= a.keys()
              for a in actions), actions)
    first = study_dir / "rounds/round_01"
    comp = read(first / "result.json")
    check(comp["accepted"] and comp["cert_status"] == f.STATUS_CERT_VERIFIED, comp)
    check(read(Path(comp["cert_dir"]) / "certificate_manifest.json")["lean_toolchain"].endswith(":v4.36.0"),
          "Lean toolchain")
    check(result["composition"]["cert_status"] == f.STATUS_CERT_VERIFIED and
          result["simulation"]["trust_level"] == "verified", result)
    yield "Lean 4.36.0 composition, numerical mismatch, composition feedback, corrected pass and publication"
    save(first / "result.json", dict(comp, accepted=False, audit_passed=False, cert_status="forged"))
    replay = f.compose_from_papers(f.ReplayLLMClient([]), [PAPER], GOAL, first, formalchem_root=root, resume=True)
    check(replay["accepted"] and replay["audit_passed"] and replay["cert_status"] == f.STATUS_CERT_VERIFIED, replay)
    ref = read(first / "reference.json")
    ref["evidence"]["e0"]["quote"] = "An invented quotation absent from this page."
    save(first / "reference.json", ref)
    save(first / "result.json", dict(comp, accepted=True, audit_passed=True))
    rejected = f.compose_from_papers(f.ReplayLLMClient([]), [PAPER], GOAL, first, formalchem_root=root, resume=True)
    check(not rejected["accepted"], rejected)
    yield "resume recomputes both acceptance and rejection despite altered result flags"

    class Alternating(TransportReplay):
        def complete(self, instruction, prompt):
            data = json.loads(prompt)
            if data["round_index"] % 2:
                data.pop("feedback", None)
            return super().complete(instruction, json.dumps(data))

    cycle = f.simulation_loop([PAPER], GOAL, work / "cycle", client=Alternating(), rounds=5,
                              verify_certificates=False, simulation_expected=dict(interface=9, uptake=20))
    check(cycle["stop_reason"] == "no_progress" and cycle["rounds_used"] == 3, cycle)
    check(cycle["composition"]["certification_skipped"]
          and cycle["composition"]["cert_status"] == f.STATUS_CERT_NOT_RUN, cycle)
    yield "explicit certification skip and non-adjacent A-B-A repetition stopped at round three"

    system, manifest = f.load_registry_entry(registry, "finite")
    entry = Path(result["registry_path"])
    check(manifest["cert_status"] == f.STATUS_CERT_VERIFIED and manifest["sim_status"] == "passed", manifest)
    metadata = read(entry / "expected_provenance.json")
    check(metadata["expected_source"] == "reference_quote" and "reference_sha256" in metadata
          and "points" not in metadata and not (entry / "sources.json").exists(), metadata)
    rejects(lambda: f.publish_system(registry, "unsafe", system, allow_unverified=True,
                                      simulation_report=dict(status="passed", trust_level="untrusted_process_only")))
    for name in ("../escape", "MixedCase"):
        rejects(lambda: f.publish_system(registry, name, system, allow_unverified=True))
    yield "verified registry snapshot, quote provenance, private data exclusion and trust/name validation"
    audit = f.replay_registry_certificate(registry, "finite", formalchem_root=root)
    allowed = {"propext", "Classical.choice", "Quot.sound"}
    check(audit.status == f.STATUS_CERT_VERIFIED and audit.verified_theorems
          and set(dict(audit.axioms_by_theorem)) == set(audit.verified_theorems)
          and all(set(axioms) <= allowed for _, axioms in audit.axioms_by_theorem), audit)
    yield f"registry replay recompiled {len(audit.verified_theorems)} theorems with the three-axiom allowlist"
    sidecar = f.export_registry_lab_sidecar(registry, "finite", work / "lab.json")
    f.validate_lab_contract(read(sidecar))
    check(read(sidecar)["schema"] == "system_ref@2", "sidecar schema")
    yield "Lab system_ref@2 contract"
    yield from cli(work, root, registry, result["system_path"])
    manifest["files"]["system.json"] = "invalid"
    save(entry / "manifest.json", manifest)
    rejects(lambda: f.load_registry_entry(registry, "finite"))
    yield "altered manifest rejected"


def cli(work, root, registry, system):
    def run(*args, success=True):
        cmd = [sys.executable, "-m", "formalchemgen", *map(str, args), "--json"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        payload = json.loads(proc.stdout)
        check((proc.returncode == 0) == success and payload["ok"] is success, (cmd, payload, proc.stderr))
        if not success:
            check(payload.get("error"), payload)
        return payload

    lean = ["--formalchem-root", root] if root is not None else []
    check(all(c["ok"] for c in run("doctor", *lean)["checks"] if c["required"]), "doctor")
    check(run("catalog", "list", "--domain", "kinetics")["morphisms"], "catalog list")
    check(run("catalog", "show", "series_uptake")["morphism"]["morphism_id"] == "series_uptake", "catalog show")
    run("compose", "--papers", PAPER, "--goal", GOAL, "--out", work, "--skip-certificates",
        "--registry", registry, success=False)
    run("draw", success=False)
    yield "CLI doctor, catalog list/show and JSON handling of business and parsing errors"
    dest = work / "discovery"
    summary = run("discover", "--seed", "first_order_decay", "--rounds", 0, "--out", dest,
                  "--skip-certificates", "--domain", "kinetics")
    key, = summary["pareto_front"]
    path = dest / "systems" / f"{key}.json"
    check(read(dest / "summary.json")["pareto_front"] == [key] and path.is_file(), summary)
    drawn = run("draw", "--system", path, "--out", work / "draw")
    for ext, filename in drawn["diagrams"].items():
        check(Path(filename).read_bytes() == (dest / key / f"diagram.{ext}").read_bytes(), filename)
    check(run("simulate", "--system", path, "--out", work / "decay")["anti_hardcode_level"]
          == "multi_point_verified", "automatic simulation")
    yield "CLI discover, draw and default two-resolution decay simulation"
    common = ["--registry", registry]
    check(run("registry", "list", *common)["entries"][0]["name"] == "finite", "registry list")
    check(run("registry", "replay", *common, "--name", "finite", *lean)["verified_theorems"], "CLI replay")
    output = work / "cli_lab.json"
    run("registry", "export-lab", *common, "--name", "finite", "--out", output)
    f.validate_lab_contract(read(output))
    yield "CLI registry list, Lean replay and export-lab"
    changed = run("mutate", *common, "--parents", "finite", "--op", "substitution", "--node", "sink",
                  "--morphism", "smoluchowski", "--out", work / "mutated", "--skip-certificates", "--simulate")
    check(changed["certification_skipped"] and changed["simulation"]["passed"], changed)
    plan, expected = work / "plan.json", work / "expected.json"
    save(plan, dict(model="series_uptake", meshes=[dict(resolution=24), dict(resolution=48)],
                    design_point=dict(feed=6, film=2, particle=2), readouts=[dict(name=k) for k in EXPECTED]))
    save(expected, EXPECTED)
    report = run("simulate", "--system", system, "--out", work / "custom", "--plan", plan,
                 "--expected", expected, "--expected-source", "reference_quote", "--rtol", 0.01)
    check(report["comparisons"]["uptake"]["rtol"] == 0.01, report)
    yield "CLI registry substitution and simulation with explicit plan, tolerance and verified quotes"

    point = work / "point.json"
    save(point, dict(film=1e-21, particle=1e-12, feed=2, diffusivity=1e-9,
                     radius=1e-8, bulk=1, c=1, g=1e5, kappa=1e-3))
    search = run("discover", "--seed", "series_uptake", "--objective", "uptake:maximize",
                 "--objective", "complexity:minimize", "--point", point, "--rounds", 1, "--max-candidates", 2,
                 "--out", work / "ranked", *common, *lean)
    check(search["cert_verified_count"] == 2 and len(search["published"]) == 2
          and dict(search["objective_directions"])["uptake"] == "maximize", search)
    entries = {Path(p).name: f.load_registry_entry(registry, Path(p).name)[0] for p in search["published"]}
    donor, = [name for name, parent in entries.items() if len(parent.nodes) == 2]
    donor_nodes = list(dict(entries[donor].nodes))
    graft = run("mutate", *common, "--parents", "finite", donor, "--op", "subgraph_crossover",
                "--nodes", "film,junction", "--donor-nodes", donor_nodes[0], "--donor-nodes", donor_nodes[1],
                "--out", work / "cli-graft", *lean)
    child = f.system_from_dict(read(graft["system_path"]))
    check(graft["cert_status"] == f.STATUS_CERT_VERIFIED and graft["screen_status"] == f.STATUS_SCREEN_FEASIBLE
          and len(child.wires) == 4 and len(child.lineage.parent_hashes) == 2, graft)
    yield "CLI physical discovery and two-parent subgraph crossover both passed Lean"


def end_to_end(root):
    """Run offline v1.1 workflows and recompile certificates against the given Lean library."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        yield from serialization()
        yield from clients(work)
        yield from evidence()
        yield from simulations(work)
        yield from directed_discovery(work, root)
        yield from study(work, root)


if __name__ == "__main__":
    benchmark_cli(end_to_end)
