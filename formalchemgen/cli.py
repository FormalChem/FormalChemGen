"""Command-line entry points."""
import argparse
import json
from pathlib import Path
import sys

from .canonical import _canonical
from .cert import preflight_lean_env, resolve_formalchem_root
from .io_spec import _thermal_case, init_project, run_project
from .lab_bridge import STATUS_CERT_VERIFIED, _unique_object, validate_lab_contract
from .lean_backend import detect_lean_library_backend


def _demo(command):
    if command == "demo-meoh2025":
        return _thermal_case()
    if command == "demo-co2rr2021":
        from examples.xu2021_co2rr_v2 import run_case
    else:
        from examples.nature2024_li_nrr_v2 import run_case
    return run_case


def _run(args):
    from .report import format_terminal_summary, write_reports

    if args.command == "run":
        out = args.out or args.project_dir / "outputs"
        result = run_project(args.project_dir, out_dir=out, skip_lean=args.skip_lean,
                             formalchem_root=args.formalchem_root)
        model, training, holdout = result["model"], result["training"], result["holdout_observations"]
    else:
        out = args.out
        case = _demo(args.command)
        result = case.run(out, live_openalex=args.live_openalex, formalchem_root=args.formalchem_root,
                          skip_lean=args.skip_lean)
        model = case.build_model()
        training, holdout = case.observations()

    paths = write_reports(result, model=model, training=training, holdout=holdout, out_dir=out)
    if args.command == "run" and args.json:
        print(json.dumps(_canonical(result), sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False))
    elif args.command != "run" and not args.summary:
        print(json.dumps(case.summary(result), indent=2))
    else:
        print(format_terminal_summary(result, model=model, report_paths=paths))
    cert = result.get("certificate")
    verified = cert is not None and cert.cert_status == STATUS_CERT_VERIFIED
    return int(result["feasible_set"].status != "feasible" or not (args.skip_lean or verified))


def _doctor(root):
    project = resolve_formalchem_root(root)
    env = preflight_lean_env(project)
    backend = env["backend"]
    # Keep the original v2 anchors even when a separate dual project is installed.
    dual_root = resolve_formalchem_root(root, prefer_dual=True)
    dual_backend = backend
    if dual_root != project:
        try:
            dual_backend = detect_lean_library_backend(dual_root)
        except (OSError, ValueError):
            # An unavailable optional project must not break a valid v2 installation.
            print("formalchemgen: dual project unavailable, reporting the v2 project", file=sys.stderr)
    modules = dual_backend.qualified_modules
    chemlib = {name.partition(".")[2] for name in modules if name.startswith("Chemlib.")}
    formalchem = {name.partition(".")[2] for name in modules if name.startswith("FormalChem.")}
    dual = dict(chemlib_modules=len(chemlib), formalchem_modules=len(formalchem),
                orphan_oleans_excluded=dual_backend.orphan_oleans_excluded,
                collisions=len(chemlib & formalchem), alpha_olean_sha256=dual_backend.alpha_olean_sha256)
    return dict(toolchain=env["lean_toolchain"], core=env["core_olean_sha256"],
                stoichiometry=backend.module_olean_sha256("Foundations.Stoichiometry"), dual_library=dual)


def _v3_commands(commands):
    verify = commands.add_parser("v3-verify", help="Verify an exact v3 mechanism candidate")
    verify.add_argument("candidate_json", type=Path, metavar="CANDIDATE_JSON")
    verify.add_argument("--model-card", action="append", type=Path, default=[], metavar="PATH")
    verify.add_argument("--oracle-mode", choices=("local_formula", "mock_deterministic", "file_sidecar"),
                        default="local_formula")
    verify.add_argument("--oracle-response", type=Path, metavar="PATH", help="Read a file_sidecar response")
    discover = commands.add_parser("v3-discover", help="Propose and verify mechanisms offline")
    discover.add_argument("--route", choices=("A", "B", "C", "all"), default="A")
    discover.add_argument("--domain", choices=("her", "co2rr_pulsed", "thermal_meoh", "isomerization"),
                          default="her")
    discover.add_argument("--seed", type=int, default=0)
    discover.add_argument("--max-candidates", type=int, default=64, help="Candidate limit per route")
    discover.add_argument("--max-rounds", type=int, default=3)
    oed = commands.add_parser("v3-oed", help="Select an advisory experimental design")
    oed.add_argument("points_json", type=Path, metavar="POINTS_JSON")
    oed.add_argument("--greedy", action="store_true")
    for command in (verify, discover):
        command.add_argument("--with-lean", action="store_true")
        command.add_argument("--formalchem-root", type=Path)
    for command in (verify, discover, oed):
        command.add_argument("--out", type=Path, help="Write canonical JSON to this file instead of stdout")


def _v3(args):
    from formalchemgen.v3.contracts import canonical_json, strict_loads
    from formalchemgen.v3.generators import ProposerBudget
    from formalchemgen.v3.workflow import discover_mechanisms_workflow, oed_design_workflow, verify_candidate_workflow

    def read(path):
        if args.out and args.out.exists() and args.out.samefile(path):
            raise ValueError("--out must be distinct from input files")
        try:
            return strict_loads(path.read_bytes())
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"invalid JSON in {path.name}: {exc}") from exc

    if args.command == "v3-verify":
        response = read(args.oracle_response) if args.oracle_response else None
        if args.oracle_response and not isinstance(response, dict):
            raise ValueError("expected a simulation response object")
        result = verify_candidate_workflow(
            read(args.candidate_json), model_cards=[read(path) for path in args.model_card],
            oracle_mode=args.oracle_mode, oracle_response=response,
            with_lean=args.with_lean, formalchem_root=args.formalchem_root)
    elif args.command == "v3-discover":
        budget = ProposerBudget(random_seed=args.seed, max_candidates=args.max_candidates, max_rounds=args.max_rounds)
        result = discover_mechanisms_workflow(route=args.route, domain=args.domain, budget=budget,
                                              with_lean=args.with_lean, formalchem_root=args.formalchem_root)
    else:
        result = oed_design_workflow(read(args.points_json), greedy=args.greedy)
    data = canonical_json(result)
    if args.out is None:
        print(data)
    else:
        args.out.write_text(data + "\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="formalchemgen")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor").add_argument("--formalchem-root")
    commands.add_parser("validate-lab-contract").add_argument("path", type=Path)
    init = commands.add_parser("init-project", help="Create an editable JSON and CSV project")
    init.add_argument("dir", type=Path)
    init.add_argument("--template", choices=("minimal", "electrochem", "thermal_meoh"), default="minimal")
    run = commands.add_parser("run", help="Run a project and write HTML and Markdown reports")
    run.add_argument("project_dir", type=Path)
    run.add_argument("--out", type=Path, help="Output directory (default: PROJECT_DIR/outputs)")
    output = run.add_mutually_exclusive_group()
    output.add_argument("--summary", action="store_true", help="Print the terminal summary (default)")
    output.add_argument("--json", action="store_true", help="Print the canonical result instead of a summary")
    runners = [run]
    for name in ("nature2024", "co2rr2021", "meoh2025"):
        demo = commands.add_parser("demo-" + name)
        demo.add_argument("--out", type=Path, default=Path("outputs") / name)
        demo.add_argument("--live-openalex", action="store_true")
        demo.add_argument("--summary", action="store_true")
        runners.append(demo)
    for runner in runners:
        runner.add_argument("--formalchem-root")
        runner.add_argument("--skip-lean", action="store_true",
                            help="Skip certification and withhold recommendations")
    _v3_commands(commands)
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            print(json.dumps(_doctor(args.formalchem_root)))
        elif args.command.startswith("v3-"):
            _v3(args)
        elif args.command == "validate-lab-contract":
            record = json.loads(args.path.read_text(), object_pairs_hook=_unique_object)
            validate_lab_contract(record)
            print(record["schema"], "valid")
        elif args.command == "init-project":
            print(init_project(args.dir, template=args.template))
        else:
            return _run(args)
    except (ValueError, OSError) as exc:
        print(f"formalchemgen: {exc}", file=sys.stderr)
        return 1
    return 0
