"""Command-line entry points."""
import argparse
import json
from pathlib import Path
import sys

from .canonical import _canonical
from .cert import preflight_lean_env, resolve_formalchem_root
from .io_spec import _thermal_case, init_project, run_project
from .lab_bridge import STATUS_CERT_VERIFIED, _unique_object, validate_lab_contract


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
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            env = preflight_lean_env(resolve_formalchem_root(args.formalchem_root))
            print(json.dumps(dict(toolchain=env["lean_toolchain"], core=env["core_olean_sha256"],
                                  stoichiometry=env["backend"].module_olean_sha256("Foundations.Stoichiometry"))))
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
