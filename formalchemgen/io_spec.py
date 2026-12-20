"""Exact declarative models and project interchange for the v2 workflow."""
from __future__ import annotations

import ast
from collections.abc import Callable
import csv
from dataclasses import dataclass, replace
from fractions import Fraction
import io
from itertools import product
import json
import keyword
from math import prod
import operator
from pathlib import Path
import tokenize
import unicodedata

from .audit import ExternalReference
from .canonical import to_fraction
from .intervals import RatInterval
from .inversion import InversionBudget
from .lab_bridge import _unique_object, export_observations_v2, export_system_ref_v2
from .model import (LinearConstraint, MechanisticModel, ObservableSpec, Observation,
                    OperatingVariable, ParameterSpec, Reaction, SafetySpec, Species, exact_point)
from .workflow import run_v2_pipeline


_FUNCTIONS = {"max": max, "min": min, "abs": abs}
_OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub,
              ast.Mult: operator.mul, ast.Div: operator.truediv}


def _validate_names(*groups):
    seen = set()
    for group in groups:
        for name in group:
            if (not isinstance(name, str) or not name.isidentifier() or keyword.iskeyword(name)
                    or unicodedata.normalize("NFKC", name) != name or name.startswith("__c")
                    or name in _FUNCTIONS or name in seen):
                raise ValueError(f"invalid, reserved or duplicate formula name: {name!r}")
            seen.add(name)


def _number(value):
    # A short scientific literal can otherwise request an arbitrarily large power of ten.
    if isinstance(value, str) and "e" in value.lower():
        exponent = value.lower().split("e", 1)[1]
        if abs(int(exponent)) > 4096:
            raise ValueError("decimal exponent too large")
    return to_fraction(value)


def _parse_formula(expr):
    if not isinstance(expr, str) or not 1 <= len(expr) <= 512:
        raise ValueError("formula length must be 1 to 512 characters")
    depth = 0
    for char in expr:
        depth += (char == "(") - (char == ")")
        if not 0 <= depth <= 16:
            raise ValueError("unbalanced or deeply nested parentheses")
    if depth:
        raise ValueError("unbalanced parentheses")

    constants: dict[str, Fraction] = {}
    tokens = []
    try:
        for kind, raw, *_ in tokenize.generate_tokens(io.StringIO(expr).readline):
            if kind == tokenize.NUMBER:
                if raw.lower().startswith(("0x", "0o", "0b")) or raw.lower().endswith("j"):
                    raise ValueError("only decimal literals are allowed")
                decimal = raw.replace("_", "")
                if decimal.isdigit() and decimal.startswith("0") and decimal.strip("0"):
                    raise ValueError("invalid leading zero in integer literal")
                name = f"__c{len(constants)}"
                constants[name] = _number(decimal)
                kind, raw = tokenize.NAME, name
            elif kind == tokenize.NAME:
                if raw.startswith("__c") or unicodedata.normalize("NFKC", raw) != raw:
                    raise ValueError("reserved formula token")
            elif kind not in (tokenize.OP, tokenize.NL, tokenize.NEWLINE,
                              tokenize.ENDMARKER, tokenize.ENCODING):
                raise ValueError(f"invalid formula token: {raw!r}")
            tokens.append((kind, raw))
        tree = ast.parse(tokenize.untokenize(tokens), mode="eval")
    except (SyntaxError, RecursionError, tokenize.TokenError) as exc:
        raise ValueError("invalid formula syntax") from exc

    stack, count = [(tree, 1)], 0
    while stack:
        node, level = stack.pop()
        count += 1
        if level > 16 or count > 128:
            raise ValueError("formula AST too large or too deep")
        stack.extend((child, level + 1) for child in ast.iter_child_nodes(node))
    return tree.body, constants


def _exponent(node, constants):
    sign = 1
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        sign = -1 if isinstance(node.op, ast.USub) else 1
        node = node.operand
    if isinstance(node, ast.Name) and node.id in constants:
        value = constants[node.id]
        if value.denominator == 1 and abs(value.numerator) <= 12:
            return sign * value.numerator
    raise ValueError("power requires a literal integer exponent between -12 and 12")


def _power(base, n):
    # Bound intermediate growth for nested powers outside the inversion budget.
    endpoints = (base.lower, base.upper) if isinstance(base, RatInterval) else (base,)
    if any(max(x.numerator.bit_length(), x.denominator.bit_length()) * abs(n) > 65536
           for x in endpoints):
        raise ValueError("formula power too large")
    return base ** n


def _as_interval(value):
    return value if isinstance(value, RatInterval) else RatInterval.from_point(value)


def _call(func, args):
    if not any(isinstance(x, RatInterval) for x in args):
        return func(*args)
    if func is abs:
        a, = args
        return RatInterval(0 if a.contains(0) else min(abs(a.lower), abs(a.upper)),
                           max(abs(a.lower), abs(a.upper)))
    intervals = tuple(map(_as_interval, args))
    return RatInterval(func(x.lower for x in intervals), func(x.upper for x in intervals))


@dataclass(frozen=True)
class _Formula:
    evaluate: Callable
    dependencies: frozenset[str]

    def evaluate_point(self, p, u, prior=None):
        return self.evaluate(p, u, prior or {}, False)

    def evaluate_interval(self, box, u, prior=None):
        return _as_interval(self.evaluate(box, u, prior or {}, True))


def compile_formula(expr, param_names=(), var_names=(), prior_observable_names=()):
    """Compile a restricted arithmetic expression with exact point and interval evaluators."""
    params, variables, prior = map(tuple, (param_names, var_names, prior_observable_names))
    _validate_names(params, variables, prior)
    root, constants = _parse_formula(expr)
    used = set()

    def build(node):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            name = node.id
            if name in constants:
                return lambda p, u, obs: constants[name]
            used.add(name)
            if name in variables:
                return lambda p, u, obs: u[name]
            if name in params:
                return lambda p, u, obs: p[name]
            if name in prior:
                return lambda p, u, obs: obs[name]
            raise ValueError(f"unknown formula name: {name}")
        if isinstance(node, ast.BinOp):
            left = build(node.left)
            if isinstance(node.op, ast.Pow):
                n = _exponent(node.right, constants)
                return lambda p, u, obs: _power(left(p, u, obs), n)
            if type(node.op) in _OPERATORS:
                op, right = _OPERATORS[type(node.op)], build(node.right)
                return lambda p, u, obs: op(left(p, u, obs), right(p, u, obs))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            operand = build(node.operand)
            return operand if isinstance(node.op, ast.UAdd) else lambda p, u, obs: -operand(p, u, obs)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in _FUNCTIONS and not node.keywords):
            func = _FUNCTIONS[node.func.id]
            if (func is abs and len(node.args) != 1) or (func is not abs and len(node.args) < 2):
                raise ValueError(f"invalid number of arguments to {node.func.id}")
            args = tuple(map(build, node.args))
            return lambda p, u, obs: _call(func, [arg(p, u, obs) for arg in args])
        raise ValueError(f"unsupported formula syntax: {type(node).__name__}")

    compiled = build(root)
    dependencies = frozenset(used.intersection(prior))
    inputs = used.intersection(params)
    coordinates = used.intersection(variables)
    if dependencies and inputs:
        raise ValueError("derived observables cannot reference parameters directly")

    def evaluate(p, u, obs, interval):
        convert = _as_interval if interval else to_fraction
        # Operating coordinates are known exactly. Lift them to singleton
        # intervals when propagating uncertainty between observables.
        coordinate = RatInterval.from_point if interval and dependencies else to_fraction
        try:
            return compiled({k: convert(p[k]) for k in inputs},
                            {k: coordinate(u[k]) for k in coordinates},
                            {k: convert(obs[k]) for k in dependencies})
        except ZeroDivisionError as exc:
            raise ValueError("formula divisor contains zero") from exc

    return _Formula(evaluate, dependencies)


def _observable(name, unit, formula, monotonic_signs, params, variables, previous):
    if not isinstance(unit, str) or not unit.strip():
        raise ValueError(f"missing unit for {name}")
    if monotonic_signs is not None and (
            not isinstance(monotonic_signs, dict) or monotonic_signs.keys() != set(params)
            or any(type(s) is not int or s not in (-1, 0, 1) for s in monotonic_signs.values())):
        raise ValueError(f"invalid monotonic_signs for {name}")
    compiled = compile_formula(formula, params, variables, previous)
    if not compiled.dependencies:
        return ObservableSpec(name, unit, compiled.evaluate_point, compiled.evaluate_interval,
                              monotonic_signs, equation=formula), compiled

    # Evaluate only reachable ancestors, once each, in declaration order.
    needed = set(compiled.dependencies)
    for key in reversed(previous):
        if key in needed:
            needed.update(previous[key][1].dependencies)
    ancestors = tuple(previous[key] for key in previous if key in needed)

    def point(p, u):
        values = {}
        for spec, expr in ancestors:
            values[spec.name] = expr.evaluate_point(p, u, values)
        return compiled.evaluate_point(p, u, values)

    def enclose(box, u):
        values = {}
        for spec, expr in ancestors:
            if spec.monotonic_signs or not expr.dependencies:
                values[spec.name] = spec.enclose(box, u)
            else:
                values[spec.name] = expr.evaluate_interval(box, u, values)
        return compiled.evaluate_interval(box, u, values)

    def predict(raw, delta, u):
        predicted = {}
        for spec, expr in ancestors:
            if not expr.dependencies:
                predicted[spec.name] = spec.predict(raw, delta, u)
            else:
                value = expr.evaluate_interval({}, u, predicted)
                predicted[spec.name] = value + delta[spec.name] if spec.name in delta else value
        value = compiled.evaluate_interval({}, u, predicted)
        return value + delta[name] if name in delta else value

    return ObservableSpec(name, unit, point, enclose, monotonic_signs, equation=formula,
                          discrepancy_propagation=predict), compiled


def compile_observables(declarations, param_names, var_names):
    """Resolve dependencies in order. Forward references and cycles are invalid."""
    declarations = tuple(declarations)
    if not all(isinstance(row, dict) and {"name", "unit", "formula"} <= row.keys() for row in declarations):
        raise ValueError("each observable must declare name, unit and formula")
    params, variables = tuple(param_names), tuple(var_names)
    previous = {}
    _validate_names(params, variables, (row["name"] for row in declarations))
    for row in declarations:
        if row.keys() - {"name", "unit", "formula", "monotonic_signs"}:
            raise ValueError(f"unknown observable fields for {row['name']}")
        if "monotonic_signs" in row and not isinstance(row["monotonic_signs"], dict):
            raise ValueError("monotonic_signs must be an object")
        previous[row["name"]] = _observable(row["name"], row["unit"], row["formula"],
                                            row.get("monotonic_signs"), params, variables, previous)
    return tuple(spec for spec, _ in previous.values())


def _load_exact_json(path):
    def reject_constant(_):
        raise ValueError("non-finite JSON constant forbidden")

    def reject_float(_):
        raise ValueError("use exact string rationals in JSON, not binary floats")

    value = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique_object,
                       parse_constant=reject_constant, parse_float=reject_float)
    if not isinstance(value, dict):
        raise ValueError(f"expected an object in {path}")
    return value


def _interval(value):
    if isinstance(value, dict) and value.keys() == {"lower", "upper"}:
        value = [value["lower"], value["upper"]]
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("expected [lower, upper]")
    return RatInterval(*map(_number, value))


def _record(cls, row, **converters):
    if not isinstance(row, dict):
        raise ValueError(f"expected an object for {cls.__name__}")
    return cls(**{k: converters[k](v) if k in converters else v for k, v in row.items()})


def _pairs(value):
    return tuple(value.items()) if isinstance(value, dict) else value


def _model(data):
    delta = {k: _interval(v) for k, v in data.pop("discrepancy_delta").items()}
    parameters = tuple(_record(ParameterSpec, p, prior=_interval) for p in data.pop("parameters"))
    variables = tuple(_record(OperatingVariable, v, bounds=_interval) for v in data.pop("operating_vars"))
    if any(not item.unit.strip() for item in parameters + variables):
        raise ValueError("missing parameter or operating variable unit")
    var_names = {v.name for v in variables}
    observables = compile_observables(data.pop("observables"), [p.name for p in parameters],
                                      [v.name for v in variables])
    if delta.keys() - {o.name for o in observables}:
        raise ValueError("unknown observable in discrepancy_delta")
    model = MechanisticModel(
        parameters=parameters, operating_vars=variables, observables=observables,
        species=tuple(_record(Species, row, composition=_pairs) for row in data.pop("species")),
        reactions=tuple(_record(Reaction, row, reactants=_pairs, products=_pairs)
                        for row in data.pop("reactions")),
        linear_constraints=tuple(_record(LinearConstraint, row, terms=_pairs, rhs=_number)
                                 for row in data.pop("linear_constraints", [])),
        safety_specs=tuple(_record(SafetySpec, row) for row in data.pop("safety_specs", [])), **data)
    if not model.species or not model.reactions:
        raise ValueError("stoichiometry requires species and reactions")
    for c in model.linear_constraints:
        if any(k not in var_names for k, _ in c.terms):
            raise ValueError(f"unknown operating variable in {c.constraint_id}")
    for spec in model.safety_specs:
        if spec.lower_bound is None and spec.upper_bound is None:
            raise ValueError(f"missing safety bound for {spec.constraint_id}")
        if spec.lower_bound is not None and spec.upper_bound is not None:
            RatInterval(spec.lower_bound, spec.upper_bound)
    export_system_ref_v2(model, cert_result=None)
    return model, delta


def _point(model, values):
    if not isinstance(values, dict) or values.keys() != {v.name for v in model.operating_vars}:
        raise ValueError("incomplete or unknown operating coordinates")
    point = exact_point({k: _number(x) for k, x in values.items()})
    for var in model.operating_vars:
        if not var.bounds.contains(point[var.name]):
            raise ValueError(f"{var.name} outside operating bounds")
    return point


_COLUMNS = ("observation_id", "split", "observable", "unit", "uncertainty_type",
            "bound_interpretation", "coverage_factor", "batch_id", "evidence_tier",
            "evidence_strength", "blank_verified", "duration_s", "dataset_doi",
            "dataset_license", "source")
_BOUNDS = ("value_low", "value_high")
_SPREAD = ("value", "plus_minus")


def _measurement(row):
    bounds = [row.get(k, "") for k in _BOUNDS]
    spread = [row.get(k, "") for k in _SPREAD]
    if all(bounds) and not any(spread):
        return _interval(bounds)
    if all(spread) and not any(bounds):
        value, radius = map(_number, spread)
        if radius < 0:
            raise ValueError("negative plus_minus")
        return RatInterval(value - radius, value + radius)
    raise ValueError("provide exactly one complete value_low/value_high or value/plus_minus pair")


def _observation(row, model, delta):
    if row["blank_verified"] not in ("true", "false"):
        raise ValueError("blank_verified must be true or false")
    name = row["observable"]
    if name not in {o.name for o in model.observables}:
        raise ValueError(f"unknown observable: {name}")
    if name not in delta:
        raise ValueError(f"missing discrepancy_delta for {name}")
    if row["unit"] != model.observable(name).unit:
        raise ValueError(f"incorrect unit for {name}")
    point = _point(model, {v.name: row[v.name] for v in model.operating_vars})
    obs = Observation(
        row["observation_id"], name, point, _measurement(row), row["unit"], row["uncertainty_type"],
        row["bound_interpretation"], _number(row["coverage_factor"]) if row["coverage_factor"] else None,
        row["dataset_doi"], row["dataset_license"], row["source"], row["batch_id"],
        row["evidence_tier"], row["evidence_strength"], row["blank_verified"] == "true",
        _number(row["duration_s"]) if row["duration_s"] else None,
        {k[5:]: v for k, v in row.items() if k.startswith("meta:")})
    # Validate the uncertainty vocabulary and coverage rule against the actual Lab contract.
    export_observations_v2((obs,), model)
    return obs


def _observations(path, model, delta):
    groups = {"train": [], "holdout": []}
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        number = 1
        try:
            header = next(reader, [])
            fields = set(header)
            required = (*_COLUMNS, *(v.name for v in model.operating_vars))
            if (len(header) != len(fields) or len(required) != len(set(required))
                    or set(required).intersection(_BOUNDS + _SPREAD)):
                raise ValueError("duplicate CSV column")
            if missing := set(required) - fields:
                raise ValueError(f"missing columns: {sorted(missing)}")
            if not (fields.issuperset(_BOUNDS) or fields.issuperset(_SPREAD)):
                raise ValueError("missing measurement columns")
            for key in fields.difference(required, _BOUNDS, _SPREAD):
                if not key.startswith("meta:") or not key[5:].strip():
                    raise ValueError(f"invalid column: {key!r}")
            while True:
                number = reader.line_num + 1
                cells = next(reader, None)
                if cells is None:
                    break
                row = dict(zip(header, cells, strict=True))
                if row["split"] not in groups:
                    raise ValueError("split must be train or holdout")
                if row["observation_id"] in seen:
                    raise ValueError("duplicate observation_id")
                seen.add(row["observation_id"])
                groups[row["split"]].append(_observation(row, model, delta))
            if not groups["train"]:
                raise ValueError("at least one training observation required")
        except (csv.Error, KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
            raise ValueError(f"row {number}: {exc}") from exc
    return tuple(groups["train"]), tuple(groups["holdout"])


def _candidates(model, config):
    points = config.pop("candidate_points", [])
    extra = config.pop("extra_candidates", [])
    if not isinstance(points, list) or not isinstance(extra, list):
        raise ValueError("candidate_points and extra_candidates must be arrays")
    if "candidate_grid" in config:
        grid = config.pop("candidate_grid")
        if not isinstance(grid, dict):
            raise ValueError("expected a candidate_grid object")
        if "fixed" in grid and "fixed" in config:
            raise ValueError("duplicate fixed grid coordinates")
        fixed = grid.pop("fixed", config.pop("fixed", {}))
        if not isinstance(fixed, dict) or fixed.keys() & grid.keys():
            raise ValueError("fixed and grid variables must be disjoint")
        if any(not isinstance(axis, list) or not axis or not all(isinstance(v, str) for v in axis)
               for axis in grid.values()):
            raise ValueError("grid axes must be nonempty arrays of exact rational strings")
        if prod(map(len, grid.values())) + len(points) + len(extra) > 2000:
            raise ValueError("candidate grid exceeds 2000 points")
        points.extend(fixed | dict(zip(grid, coordinates)) for coordinates in product(*grid.values()))
    if not points or len(points) + len(extra) > 2000:
        raise ValueError("expected 1 to 2000 candidates")
    return tuple(_point(model, row) for row in points + extra)


def _reference(row, model):
    if not isinstance(row, dict) or not isinstance(row.get("changed_factors"), list):
        raise ValueError("external reference requires an array of changed_factors")
    ref = _record(ExternalReference, row, measured_interval=_interval, changed_factors=tuple,
                  duration_s=lambda x: None if x is None else _number(x))
    if (ref.unit != model.observable(ref.observable_name).unit or type(ref.blank_verified) is not bool
            or (ref.replicates is not None and (type(ref.replicates) is not int or ref.replicates < 1))
            or not all(isinstance(x, str) for x in (ref.reference_id, ref.label, ref.regime_kind,
                                                    ref.source, *ref.changed_factors))):
        raise ValueError(f"invalid external reference: {ref.reference_id}")
    return ref


def _hypothesis(model, overrides):
    if not isinstance(overrides, dict) or overrides.keys() - {p.name for p in model.parameters}:
        raise ValueError("invalid OED parameter overrides")
    return replace(model, parameters=tuple(
        replace(p, prior=_interval(overrides[p.name])) if p.name in overrides else p
        for p in model.parameters))


def _run_config(data, model):
    candidates = _candidates(model, data)
    baseline = _point(model, data.pop("baseline_point"))
    mode = data.pop("dominance_mode", "uncoupled")
    refinements = data.pop("paired_refinement_budget", 512)
    if mode not in ("uncoupled", "paired") or type(refinements) is not int or refinements < 0:
        raise ValueError("invalid dominance_mode or paired_refinement_budget")
    objective, failure = data.pop("objective_name"), data.pop("failure_observable")
    threshold = _number(data.pop("failure_threshold"))
    bounds = {k: _number(v) for k, v in data.pop("extra_min_bounds", {}).items()}
    for name in (objective, failure, *bounds):
        model.observable(name)
    budget = _record(InversionBudget, data.pop("budget", {}), max_sec=_number, min_width_ratio=_number)
    refs = tuple(_reference(row, model) for row in data.pop("external_references", []))
    oed_models = oed_name = None
    if "oed_hypotheses" in data or "oed_observable" in data:
        hypotheses = data.pop("oed_hypotheses")
        if not isinstance(hypotheses, list) or len(hypotheses) != 2:
            raise ValueError("expected two OED hypotheses")
        oed_name = model.observable(data.pop("oed_observable")).name
        oed_models = tuple(_hypothesis(model, row) for row in hypotheses)
    if data:
        raise ValueError(f"unknown run_config fields: {sorted(data)}")
    return dict(candidate_points=candidates, baseline_point=baseline, objective_name=objective,
                failure_observable=failure, failure_threshold=threshold, extra_min_bounds=bounds,
                budget=budget, external_references=refs, dominance_mode=mode,
                paired_refinement_budget=refinements, oed_models=oed_models, oed_observable=oed_name)


def load_project(project_dir) -> dict:
    """Load exact model declarations, split observations and workflow arguments."""
    root = Path(project_dir)
    try:
        model, delta = _model(_load_exact_json(root / "model.json"))
        training, holdout = _observations(root / "observations.csv", model, delta)
        config = _run_config(_load_exact_json(root / "run_config.json"), model)
    except (TypeError, KeyError, AttributeError, ZeroDivisionError) as exc:
        raise ValueError(f"invalid project declaration: {exc}") from exc
    return dict(model=model, training=training, holdout=holdout, discrepancy_delta=delta, **config)


def run_project(project_dir, *, out_dir, skip_lean=False, formalchem_root=None, timeout=180) -> dict:
    """Run a project and retain the original inputs for downstream reports."""
    project = load_project(project_dir)
    training, holdout = project.pop("training"), project.pop("holdout")
    result = run_v2_pipeline(observations=training, holdout_observations=holdout, **project,
                             out_dir=out_dir, skip_lean=skip_lean, formalchem_root=formalchem_root,
                             timeout=timeout)
    result.update(model=project["model"], training=training, holdout_observations=holdout)
    return result


def _minimal():
    model = dict(
        name="Catalytic isomerization A to B", domain_tag="isomerization",
        material_ids=["A", "B", "catalyst"], compartments=["reactor"],
        species=[dict(name=k, composition={"C": 4, "H": 8}) for k in ("A", "B")],
        reactions=[dict(name="isomerization", reactants={"A": 1}, products={"B": 1})],
        parameters=[dict(name="k", prior=["0.18", "0.22"], unit="1/s", provenance="simulated prior"),
                    dict(name="activity", prior=["0.8", "1"], unit="1", provenance="simulated prior")],
        operating_vars=[dict(name="time_s", bounds=["1", "12"], unit="s")],
        linear_constraints=[], safety_specs=[dict(constraint_id="conversion_limit",
                                                   observable_name="conversion", upper_bound="0.70")],
        observables=[dict(name="conversion", unit="1", formula="1 - 1 / (1 + k * activity * time_s)")],
        discrepancy_delta={"conversion": ["-0.005", "0.005"]}, literature_conditions=[],
        unmodeled_gaps=[], default_fallbacks=[], dropped_declarations=[])
    config = dict(baseline_point={"time_s": "2"}, objective_name="conversion",
                  failure_observable="conversion", failure_threshold="0.2",
                  candidate_grid={"time_s": [str(i) for i in range(1, 13)]},
                  budget={"min_width_ratio": "1/8"})
    rows = [dict(observation_id=f"sim_{t}", split=split, observable="conversion", unit="1",
                 value=value, plus_minus="0.03", time_s=str(t), uncertainty_type="simulated_benchmark",
                 bound_interpretation="hard_bound", batch_id=f"batch_{t}", evidence_tier="simulated_benchmark",
                 evidence_strength="single_trace", blank_verified="false", dataset_doi="unpublished simulation",
                 dataset_license="generated", source="Simulated isomerization")
            for t, split, value in ((2, "train", "0.265"), (6, "train", "0.519"), (4, "holdout", "0.419"))]
    return model, config, rows


def _electrochem():
    # Net full-cell reactions pair CO production and competing HER with OER.
    # Simulated at theta_fe=0.9, theta_V0=2.4 V. The rate uses 2 F per mol CO
    # with F approximated by 96485 C/mol and mA converted to umol/s.
    fe_signs = {"theta_fe": 1, "theta_V0": 0}
    model = dict(
        name="Continuous-flow CO2 reduction to CO", domain_tag="electrochem",
        material_ids=["CO2", "H2O", "Ag", "IrO2"], compartments=["cathode", "anode"],
        species=[dict(name="CO2", composition={"C": 1, "O": 2}), dict(name="CO", composition={"C": 1, "O": 1}),
                 dict(name="H2O", composition={"H": 2, "O": 1}), dict(name="H2", composition={"H": 2}),
                 dict(name="O2", composition={"O": 2})],
        reactions=[dict(name="CO2_reduction", reactants={"CO2": 2}, products={"CO": 2, "O2": 1}),
                   dict(name="water_electrolysis", reactants={"H2O": 2}, products={"H2": 2, "O2": 1})],
        parameters=[dict(name="theta_fe", prior=["0.5", "0.98"], unit="1", provenance="simulated prior"),
                    dict(name="theta_V0", prior=["2", "3"], unit="V", provenance="simulated prior")],
        operating_vars=[dict(name="j_mA_cm2", bounds=["10", "90"], unit="mA/cm2"),
                        dict(name="gap_mm", bounds=["1", "4"], unit="mm"),
                        dict(name="c_feed_mM", bounds=["20", "30"], unit="mM")],
        linear_constraints=[dict(constraint_id="feed_limit", terms={"j_mA_cm2": 1, "c_feed_mM": -4}, rhs="0")],
        safety_specs=[dict(constraint_id="voltage_limit", observable_name="V_cell", upper_bound="4.5")],
        observables=[dict(name="FE", unit="1", formula="theta_fe / (1 + j_mA_cm2 / (4 * c_feed_mM))",
                          monotonic_signs=fe_signs),
                     dict(name="V_cell", unit="V", formula="theta_V0 + j_mA_cm2 * (5 + 5 * gap_mm) / 1000",
                          monotonic_signs={"theta_fe": 0, "theta_V0": 1}),
                     dict(name="r_prod", unit="umol/(s*cm2)", formula="1000 * j_mA_cm2 * FE / (2 * 96485)",
                          monotonic_signs=fe_signs)],
        discrepancy_delta={"FE": ["-0.01", "0.01"], "V_cell": ["-0.05", "0.05"],
                           "r_prod": ["-0.001", "0.001"]},
        literature_conditions=[], unmodeled_gaps=[], default_fallbacks=[], dropped_declarations=[])
    config = dict(
        baseline_point=dict(j_mA_cm2="30", gap_mm="1", c_feed_mM="30"), objective_name="r_prod",
        failure_observable="FE", failure_threshold="0.55", extra_min_bounds={"FE": "0.55"},
        candidate_grid=dict(j_mA_cm2=["10", "30", "60", "90"], gap_mm=["1", "4"], c_feed_mM=["20", "30"]),
        budget={"min_width_ratio": "1/32"},
        external_references=[dict(reference_id="sim_mea", label="Simulated zero-gap cell", observable_name="r_prod",
                                  measured_interval=["0.4", "0.5"], unit="umol/(s*cm2)",
                                  regime_kind="cross_structure_ceiling", changed_factors=["gas-fed zero-gap MEA"],
                                  duration_s=None, replicates=None, blank_verified=False, source="Simulation")])
    rows = [dict(observation_id=f"sim_{j}_{obs}", split=split, observable=obs, unit=unit,
                 value=value, plus_minus=spread, j_mA_cm2=j, gap_mm=gap, c_feed_mM="30",
                 uncertainty_type="simulated_benchmark", bound_interpretation="hard_bound",
                 batch_id=f"batch_{j}", evidence_tier="simulated_benchmark", evidence_strength="single_trace",
                 blank_verified="false", dataset_doi="unpublished simulation", dataset_license="generated",
                 source="Simulated CO2 flow cell")
            for split, j, gap, fe, voltage in (("train", "30", "1", "0.72", "2.7"),
                                              ("holdout", "60", "2", "0.60", "3.3"))
            for obs, unit, value, spread in (("FE", "1", fe, "0.01"), ("V_cell", "V", voltage, "0.03"))]
    return model, config, rows


def _thermal_case():
    # Older editable installations may expose only the first two examples.
    import examples
    source = Path(__file__).resolve().parents[1] / "examples"
    if str(source) not in examples.__path__ and (source / "cma2025_thermal_meoh_v2").is_dir():
        examples.__path__.append(str(source))
    from examples.cma2025_thermal_meoh_v2 import run_case
    return run_case


def _thermal_meoh():
    # Reuse the packaged Table 3 declarations and data, without executing the demo.
    case = _thermal_case()
    model = case.build_model().to_canonical_dict()
    omega = "((P_bar / 85) * (28000 / GHSV))"

    def arrh(slope):
        return f"((1 + {slope} * max(0, (T_K-548)/25)) / (1 + {slope} * max(0, (548-T_K)/25)))"

    # 1 - 1/(1+r) avoids the interval dependency between r and 1+r.
    formulas = {
        case.X_CO2: f"1 - 1 / (1 + theta_X0 * {arrh(case.DX)} * (2 * {omega} / (1 + {omega})))",
        case.S_MEOH: f"1 / (1 + theta_S0 * {arrh(case.DS)} * (3 / (2 + {omega})))",
        case.STY: "GHSV * 32.04 / ((1 + 3.43) * 24465) * X_CO2 * S_MeOH",
        case.T_PEAK: "T_K + 35 * STY_MeOH",
    }
    model["observables"] = [dict(name=o["name"], unit=o["unit"], formula=formulas[o["name"]])
                            for o in model["observables"]]
    model["discrepancy_delta"] = {k: [str(v.lower), str(v.upper)] for k, v in case.DELTA.items()}

    def coordinates(point):
        return {k: str(v) for k, v in point.items()}

    # Use a compact subset of the demo grid for the general interval evaluator.
    points = [p for p in case.grid() if (p["P_bar"] == 90 and p["T_K"] in (543, 573))
              or p["P_bar"] > 90 or p["dP_bed_bar"] > 2 or p["T_K"] - p["T_cool_K"] > 20]
    config = dict(baseline_point=coordinates(case.BASE), objective_name=case.STY,
                  failure_observable=case.S_MEOH, failure_threshold=str(case.MIN_SELECTIVITY),
                  extra_min_bounds={case.S_MEOH: str(case.MIN_SELECTIVITY)},
                  budget=dict(min_width_ratio="1/64", max_depth=24, max_leaves=16384),
                  candidate_points=[coordinates(p) for p in points],
                  external_references=[r.to_canonical_dict() for r in case.external_references()])
    rows = []
    for split, observations in zip(("train", "holdout"), case.observations(), strict=True):
        for obs in observations:
            row = {key: getattr(obs, key) for key in _COLUMNS if key not in ("split", "observable")}
            row.update(split=split, observable=obs.observable_name, blank_verified=str(obs.blank_verified).lower(),
                       value_low=str(obs.measured_interval.lower), value_high=str(obs.measured_interval.upper))
            row.update(coordinates(obs.operating_point))
            row.update({"meta:" + k: v for k, v in obs.conditions_meta.items()})
            rows.append(row)
    return model, config, rows


def init_project(target_dir, *, template="minimal") -> Path:
    """Create an editable three-file project without overwriting existing content."""
    templates = {"minimal": _minimal, "electrochem": _electrochem, "thermal_meoh": _thermal_meoh}
    if template not in templates:
        raise ValueError(f"unknown template: {template}")
    root = Path(target_dir)
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ValueError("target directory must be empty or not exist")
    model, config, rows = templates[template]()
    root.mkdir(parents=True, exist_ok=True)
    for name, data in (("model.json", model), ("run_config.json", config)):
        with (root / name).open("x", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
    fields = dict.fromkeys((*_COLUMNS, *_BOUNDS, *_SPREAD, *rows[0]))
    with (root / "observations.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(fields), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return root
