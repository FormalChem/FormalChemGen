"""Command-line entry points."""
import argparse
import json
from pathlib import Path

from .cert import preflight_lean_env, resolve_formalchem_root
from .lab_bridge import _unique_object, validate_lab_contract


def main(argv=None):
    parser = argparse.ArgumentParser(prog="formalchemgen")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor").add_argument("--formalchem-root")
    for name in ("nature2024", "co2rr2021", "meoh2025"):
        demo = commands.add_parser("demo-" + name)
        demo.add_argument("--out", type=Path, default=Path("outputs") / name)
        demo.add_argument("--live-openalex", action="store_true")
        demo.add_argument("--formalchem-root")
    commands.add_parser("validate-lab-contract").add_argument("path", type=Path)
    args = parser.parse_args(argv)
    if args.command == "doctor":
        env = preflight_lean_env(resolve_formalchem_root(args.formalchem_root))
        print(json.dumps(dict(toolchain=env["lean_toolchain"], core=env["core_olean_sha256"],
                              stoichiometry=env["backend"].module_olean_sha256("Foundations.Stoichiometry"))))
    elif args.command == "validate-lab-contract":
        record = json.loads(args.path.read_text(), object_pairs_hook=_unique_object)
        validate_lab_contract(record)
        print(record["schema"], "valid")
    else:
        if args.command == "demo-co2rr2021":
            from examples.xu2021_co2rr_v2.run_case import run, summary
        elif args.command == "demo-meoh2025":
            # Editable installs can expose only the explicitly packaged examples.
            import examples
            source = Path(__file__).resolve().parents[1] / "examples"
            if str(source) not in examples.__path__ and (source / "cma2025_thermal_meoh_v2").is_dir():
                examples.__path__.append(str(source))
            from examples.cma2025_thermal_meoh_v2.run_case import run, summary
        else:
            from examples.nature2024_li_nrr_v2.run_case import run, summary
        result = run(args.out, live_openalex=args.live_openalex, formalchem_root=args.formalchem_root)
        print(json.dumps(summary(result), indent=2))
        return int("certificate" not in result)
    return 0
