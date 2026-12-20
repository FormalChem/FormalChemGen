"""Exact project and CLI acceptance checks, with optional Lean certification."""
import argparse
import csv
from dataclasses import replace
from fractions import Fraction as F
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from examples.cma2025_thermal_meoh_v2 import run_case as thermal
from examples.nature2024_li_nrr_v2 import run_case as lithium
from formalchemgen import compile_formula, init_project, load_project, run_project
from formalchemgen.cert import resolve_formalchem_root
from formalchemgen.intervals import RatInterval as I
from formalchemgen.io_spec import compile_observables
from formalchemgen.workflow import run_v2_pipeline


def rejects(call, message=""):
    try:
        call()
    except ValueError as exc:
        assert message in str(exc), (message, str(exc))
    else:
        raise AssertionError(f"expected a rejection containing {message!r}")


def check_formulas():
    for expr, value in (("3.8", F(19, 5)), ("1.5e-3", F(3, 2000)), ("28_000", F(28000)),
                        ("2**-3", F(1, 8)), ("abs(-2) + min(1, 2)", F(3))):
        actual = compile_formula(expr).evaluate_point({}, {})
        assert type(actual) is F and actual == value
    for expr, result in (("max(x, y, 1)", I(1, 4)), ("min(x, y, 0)", I(-3, 0)),
                         ("abs(x)", I(0, 3)), ("x ** 2", I(0, 9)), ("x**0", I(1, 1)),
                         ("y**-2", I("1/16", 1))):
        formula = compile_formula(expr, ("x", "y"))
        assert formula.evaluate_interval({"x": I(-3, 2), "y": I(1, 4)}, {}) == result
    for expr in ("1/x", "x**-1"):
        formula = compile_formula(expr, ("x",))
        rejects(lambda: formula.evaluate_interval({"x": I(-1, 1)}, {}), "zero")
        rejects(lambda: formula.evaluate_point({"x": 0}, {}), "zero")
    for expr in ("__import__('os')", "import sys", "x.real", "lambda: 1", "[a for a in x]",
                 "x[0]", "unknown", "2**x", "2**(1/2)", "2**1.5", "2**13", "2**-13",
                 "True", "None", "'x'", "0x10", "0b1", "0o7", "2j", "__c0+1", "x # comment",
                 "min(x)", "max(*x)", "abs(x, x)", "abs(x=x)", "x//2", "x%2", "x^2",
                 "1" * 513, "(" * 17 + "1" + ")" * 17, "-" * 20 + "1", "max(" + "x," * 70 + "x)"):
        rejects(lambda: compile_formula(expr, ("x",)))
    for row in (dict(name="max", formula="1"), dict(name="x", formula="1"),
                dict(name="z", formula="z"), dict(name="z", formula="x", monotonic_signs={"x": True})):
        rejects(lambda: compile_observables([dict(unit="1", **row)], ["x"], []))
    base = dict(name="base", formula="x", unit="1")
    rejects(lambda: compile_observables([base, dict(name="z", formula="x + base", unit="1")], ["x"], []))
    chain = compile_observables([base, dict(name="a", formula="base*2", unit="1"),
                                 dict(name="b", formula="a*3", unit="1")], ["x"], [])
    assert chain[-1].predict({"base": I(1, 2)}, {"base": I(1, 1), "a": I(2, 2), "b": I(3, 3)}, {}) == I(21, 27)
    print("Exact formulas, interval arithmetic and syntax restrictions passed", flush=True)


def compare_observables(original, compiled, point, delta, names):
    box = {p.name: p.prior for p in original.parameters}
    midpoint = {k: v.mid for k, v in box.items()}
    raw = {o.name: o.enclose(box, point) for o in original.observables}
    for spec in compiled:
        old = original.observable(spec.name)
        assert spec.evaluate_point(midpoint, point) == old.evaluate_point(midpoint, point)
        assert spec.enclose(box, point) == raw[spec.name]
        if spec.name in names:
            assert spec.predict(raw, delta, point) == old.predict(raw, delta, point)


def check_propagation(root):
    project = load_project(init_project(root / "thermal", template="thermal_meoh"))
    assert (project["training"], project["holdout"]) == thermal.observations()
    for temperature in (523, 548, 573):
        compare_observables(thermal.build_model(), project["model"].observables,
                            thermal.point(T_K=temperature), thermal.DELTA, ("STY_MeOH", "T_bed_peak"))
    model = lithium.build_model()
    rows = [dict(name=o.name, unit=o.unit, formula=o.equation.replace("^", "**"))
            for o in model.observables]
    specs = compile_observables(rows, [p.name for p in model.parameters], [v.name for v in model.operating_vars])
    compare_observables(model, specs, lithium.point(), lithium.DELTA, ("r_NH3", "EE"))
    print("CMA 400 and Li-NRR recursive discrepancy propagation passed", flush=True)


def check_loader(root):
    project = init_project(root / "invalid")
    rejects(lambda: init_project(project), "must be empty")
    path = project / "model.json"
    original = path.read_text()
    for value, message in (('{"x":0.1}', "exact string"), ('{"x":1,"x":2}', "duplicate"),
                           ('{"x":NaN}', "non-finite")):
        path.write_text(value)
        rejects(lambda: load_project(project), message)
    path.write_text(original)
    path = project / "observations.csv"
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    for changes in (dict(value_low="0"), dict(plus_minus="-1"), dict(uncertainty_type="unknown"),
                    dict(coverage_factor="2"), dict(bound_interpretation="standard_uncertainty"),
                    dict(blank_verified="False"), dict(split="test"), dict(observable="unknown"),
                    dict(unit="wrong"), dict(observation_id=rows[0]["observation_id"]),
                    dict(value="", plus_minus="", value_low="2", value_high="1")):
        with path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows([rows[0], rows[1] | changes, rows[2]])
        rejects(lambda: load_project(project), "row 3:")
    print("Strict JSON and row-specific CSV rejections passed", flush=True)


def check_release(root):
    project = load_project(init_project(root / "release"))
    training, holdout = project.pop("training"), project.pop("holdout")

    def local(obs):
        return replace(obs, evidence_tier="wet_lab_local", evidence_strength="replicate_measured",
                       blank_verified=True, source="Synthetic release eligibility fixture")

    def run(name):
        return run_v2_pipeline(observations=tuple(map(local, training)), holdout_observations=tuple(map(local, holdout)),
                               **project, skip_lean=True, out_dir=root / name)

    result = run("pending")
    assert result["recommendation_status"] == "blocked_pending_lean_certification"
    assert result["recommended_operating_point"] is None and result["diagnostic_candidates"]
    assert result["next_calibration_experiments"] == () and result["certificate"] is None
    ref = result["lab"]["system_ref"]
    assert ref["cert_status"] == "not_run" and ref["claim_scope"] == "partial_model_only"
    assert not (root / "pending" / "lean").exists()
    project["candidate_points"] = [project["baseline_point"]]
    assert run("no_winner")["recommendation_status"] == "blocked_no_dominating_candidate"
    print("Skip-Lean release restrictions and decision precedence passed", flush=True)


def cli(*args):
    command = [sys.executable, "-m", "formalchemgen", *map(str, args)]
    env = dict(os.environ, FORMALCHEMLAB_PYTHON=os.devnull, PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True)
    assert result.returncode == 0, (command, result.stderr, result.stdout[:500])
    return result.stdout


def check_cli(root, template):
    project = root / ("cli_" + template)
    cli("init-project", project, "--template", template)
    model = project / "model.json"
    payload = "<script>alert(1)</script>"
    data = json.loads(model.read_text())
    data["name"] += " " + payload
    model.write_text(json.dumps(data))
    reports = []
    for index in range(2):
        out = project / str(index)
        flags = ["--json"] if index == 1 else ["--summary"]
        stdout = cli("run", project, "--skip-lean", "--out", out, *flags)
        if "--json" in flags:
            result = json.loads(stdout)
            assert result["feasible_set"]["status"] == "feasible" and result["certificate"] is None
        else:
            assert stdout.strip()
        html, markdown = ((out / name).read_text() for name in ("report.html", "report.md"))
        assert "Content-Security-Policy" in html and "&lt;script&gt;" in html
        # The offline report has its own scripts. No input may become a script.
        assert markdown.strip() and payload not in html and payload not in markdown
        reports.append((html, markdown))
    assert reports[0] == reports[1]
    print(f"{template} CLI and deterministic escaped reports passed", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-lean", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        check_formulas()
        check_propagation(root)
        check_loader(root)
        check_release(root)
        templates = ("minimal", "electrochem", "thermal_meoh")
        for template in templates:
            check_cli(root, template)
        out = root / "demo"
        assert cli("demo-meoh2025", "--skip-lean", "--summary", "--out", out).strip()
        assert all((out / name).is_file() for name in ("report.html", "report.md"))
        print("demo-meoh2025 --skip-lean --summary passed", flush=True)
        if args.with_lean or os.environ.get("CHEMLIB_ROOT") or (resolve_formalchem_root() / "lean-toolchain").is_file():
            for template in templates:
                project = init_project(root / ("lean_" + template), template=template)
                result = run_project(project, out_dir=project / "out")
                assert result["certificate"].cert_status == "certificate_verified"
                print(f"{template} Lean certification passed", flush=True)
        else:
            print("Lean certification: not_run")
    print("v2 usability benchmark passed")


if __name__ == "__main__":
    main()
