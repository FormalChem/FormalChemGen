"""Frozen numerical criteria, trusted local solvers and opt-in script execution.

Generated Python is arbitrary code. Seatbelt restricts filesystem access and
networking on macOS. Process-only execution has the caller's privileges and
is never trusted for publication. Snapshots detect persistent package changes,
not transient edits. Keep the parent process and its output directory trusted.
"""
from __future__ import annotations

import ast
from collections.abc import Callable, Mapping, Sequence
from fractions import Fraction
from hashlib import sha256
import importlib.util
import json
import math
from numbers import Integral, Real
import operator
import os
from pathlib import Path
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import time
from typing import Any

if os.name == "posix":
    import resource

from . import ir
from .backends import SimulationBackend
from .ir import QuoteVerifier
from .repair import LLMClient


DEFAULT_RTOL = 0.02
DEFAULT_MESH_RTOL = 0.01
MAX_RTOL = MAX_MESH_RTOL = 0.05
MAX_ATTEMPTS_LIMIT = 5
DEFAULT_TIMEOUT_S = 120
MAX_SCRIPT_BYTES = MAX_LOG_BYTES = 256 * 1024
MAX_RESULTS_BYTES = 1024 * 1024

_PACKAGE = Path(__file__).resolve().parent
_SEATBELT = Path("/usr/bin/sandbox-exec")


def detect_simulators() -> list[str]:
    return [name for name in ("scipy", "cantera", "jax", "numpy")
            if importlib.util.find_spec(name) is not None]


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError("expected a real number")
    try:
        value = float(value)
        if math.isfinite(value):
            return value
    except OverflowError:
        pass
    raise ValueError("expected a finite number")


def _power(base: float, exponent: float) -> float:
    if abs(exponent) > 100:
        raise ValueError("exponent exceeds limit")
    return math.pow(base, exponent)


_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.Pow: _power}
_FUNCTIONS = dict(exp=math.exp, log=math.log, log10=math.log10, sqrt=math.sqrt,
                  abs=abs, min=min, max=max, sin=math.sin, cos=math.cos, pow=_power)


def safe_eval_formula(expression: str, variables: Mapping[str, float]) -> float:
    """Interpret a bounded scalar expression without compiling or executing code."""
    def visit(node):
        if isinstance(node, ast.Constant):
            value = node.value
        elif isinstance(node, ast.Name) and node.id in variables:
            value = variables[node.id]
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand)
            if isinstance(node.op, ast.USub):
                value = -value
        elif isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            value = _BINARY[type(node.op)](visit(node.left), visit(node.right))
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id in _FUNCTIONS and not node.keywords):
            value = _FUNCTIONS[node.func.id](*(visit(arg) for arg in node.args))
        else:
            raise ValueError("unsupported expression or undeclared variable")
        value = _number(value)
        if abs(value) > 1e100:
            raise ValueError("formula magnitude exceeds limit")
        return value

    if not isinstance(expression, str) or len(expression) > MAX_SCRIPT_BYTES:
        raise ValueError("invalid formula source")
    try:
        tree = ast.parse(expression, mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 200:
            raise ValueError("formula exceeds 200 AST nodes")
        return visit(tree.body)
    except (ArithmeticError, SyntaxError, TypeError, RecursionError) as exc:
        raise ValueError("invalid formula") from exc


def _reject_non_finite(token):
    raise ValueError(f"non-finite JSON number: {token}")


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _strict_json_loads(text):
    try:
        return json.loads(text, parse_constant=_reject_non_finite,
                          parse_float=lambda x: _number(float(x)), object_pairs_hook=_unique_object)
    except RecursionError as exc:
        raise ValueError("JSON nesting too deep") from exc


def _json(data):
    # Plan freezing precedes numerical validation. Keep integral mesh sizes exact.
    def scalar(value):
        return int(value) if isinstance(value, Integral) else _number(value)

    return json.dumps(data, allow_nan=False, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), default=scalar)


def _digest(data):
    return sha256(_json(data).encode()).hexdigest()


def _write(path, data):
    # Replace the directory entry without following a pre-existing file link.
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        staged.write_text(_json(data), encoding="utf-8")
        os.replace(staged, path)


def _read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_RESULTS_BYTES:
            raise ValueError("invalid or oversized result file")
        data = stream.read(MAX_RESULTS_BYTES + 1)
        if len(data) > MAX_RESULTS_BYTES:
            raise ValueError("oversized results")
        return _strict_json_loads(data.decode("utf-8"))


def _sequence(value):
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise ValueError("expected an array")
    return value


def _mapping(value):
    if not isinstance(value, Mapping):
        raise ValueError("expected an object")
    return value


def _criteria(plan, max_rtol, max_mesh_rtol):
    meshes = _sequence(_mapping(plan).get("meshes"))
    if not 2 <= len(meshes) <= 6:
        raise ValueError("expected 2 to 6 meshes")
    resolutions = [_mapping(mesh).get("resolution") for mesh in meshes]
    if any(isinstance(n, bool) or not isinstance(n, Integral) or not 1 <= n <= 100_000 for n in resolutions):
        raise ValueError("invalid mesh resolution")
    resolutions = [int(n) for n in resolutions]
    if resolutions[-1] < 2 * resolutions[-2]:
        raise ValueError("final mesh must at least double the preceding resolution")
    if not (0 < _number(max_rtol) <= MAX_RTOL and 0 < _number(max_mesh_rtol) <= MAX_MESH_RTOL):
        raise ValueError("invalid tolerance ceiling")
    limits = {}
    for spec in _sequence(plan.get("readouts")):
        name = _mapping(spec).get("name")
        if not isinstance(name, str) or not name.strip() or name in limits:
            raise ValueError("invalid or duplicate readout name")
        rtol = _number(spec.get("rtol", DEFAULT_RTOL))
        mesh_rtol = _number(spec.get("mesh_rtol", DEFAULT_MESH_RTOL))
        if not (0 < rtol <= max_rtol and 0 < mesh_rtol <= max_mesh_rtol):
            raise ValueError("readout tolerance outside allowed range")
        limits[name] = rtol, mesh_rtol
    if not limits:
        raise ValueError("empty readout plan")
    return resolutions, limits


def _targets(expected, limits):
    if set(_mapping(expected)) != set(limits):
        raise ValueError("expected keys must match the planned readouts")
    return {key: _number(expected[key]) for key in limits}


def _error(value, baseline):
    if baseline == 0:
        return abs(value)
    # Saturate an overflowing ratio so a finite but wildly wrong result still
    # terminates the run as a mismatch and can be written to strict JSON.
    return min(abs(value / baseline - 1), sys.float_info.max)


def _checked_rows(readouts, resolutions, limits):
    if len(_sequence(readouts)) != len(resolutions):
        raise ValueError("mesh count mismatch")
    rows = []
    for row, resolution in zip(readouts, resolutions):
        actual = _mapping(row).get("resolution")
        if isinstance(actual, bool) or not isinstance(actual, Integral) or actual != resolution:
            raise ValueError("returned mesh resolution mismatch")
        values = _mapping(row["values"]) if "values" in row else {
            key: value for key, value in row.items() if key != "resolution"}
        rows.append(dict(resolution=resolution, values={k: _number(values.get(k)) for k in limits}))
    return rows


def judge_simulation(plan: Mapping[str, Any], expected: Mapping[str, float],
                     readouts: Sequence[Mapping[str, Any]], *,
                     max_rtol: float = MAX_RTOL,
                     max_mesh_rtol: float = MAX_MESH_RTOL) -> dict[str, Any]:
    """Compare the last two meshes after checking every resolution and value."""
    resolutions, limits = _criteria(plan, max_rtol, max_mesh_rtol)
    targets = _targets(expected, limits)
    rows = _checked_rows(readouts, resolutions, limits)
    comparisons = {}
    for key, (rtol, mesh_rtol) in limits.items():
        coarse, fine = rows[-2]["values"][key], rows[-1]["values"][key]
        error, change = _error(fine, targets[key]), _error(fine, coarse)
        comparisons[key] = dict(fine=fine, coarse=coarse, expected=targets[key],
                                relative_error=error, mesh_change=change, rtol=rtol,
                                mesh_rtol=mesh_rtol, passed=error <= rtol and change <= mesh_rtol)
    return dict(passed=all(c["passed"] for c in comparisons.values()), comparisons=comparisons,
                max_relative_error=max(c["relative_error"] for c in comparisons.values()),
                max_mesh_change=max(c["mesh_change"] for c in comparisons.values()))


def _decay(initial, exponent, steps):
    # Classical RK4 for dy/ds = -exponent * y, s in [0, 1].
    h = -exponent / steps
    factor = 1 + h * (1 + h * (0.5 + h * (1/6 + h/24)))
    return initial * math.pow(factor, steps)


def _solve(model, p, n):
    if model == "first_order_decay":
        if p["initial_activity"] <= 0 or p["rate"] <= 0:
            raise ValueError("positive activity and rate required")
        return {"activity": _decay(p["initial_activity"], p["rate"] * p["time"], n)}
    if model == "series_uptake":
        if min(p["feed"], p["film"], p["particle"]) <= 0:
            raise ValueError("positive feed and conductances required")
        # Bisect the interface concentration until the two fluxes balance.
        low, high = 0.0, p["feed"]
        for _ in range(n):
            mid = (low + high) / 2
            if p["film"] * (p["feed"] - mid) > p["particle"] * mid:
                low = mid
            else:
                high = mid
            if (low + high) / 2 in (low, high):
                break
        interface = (low + high) / 2
        return dict(interface=interface, uptake=p["particle"] * interface)
    if model == "nernst_tafel_eyring":
        if (any(p[k] <= 0 for k in ("R", "T", "Q", "n", "F", "alpha", "intrinsic", "kB", "planck"))
                or not 0 < p["trans"] <= 1):
            raise ValueError("invalid electrochemical parameters")
        rt = p["R"] * p["T"]
        potential = p["E0"] - rt * math.log(p["Q"]) / (p["n"] * p["F"])
        slope = math.log(10) * rt / (p["alpha"] * p["F"])
        barrier = p["intrinsic"] - math.log(10) * rt * (p["applied"] - potential) / slope
        if barrier <= 0:
            raise ValueError("positive activation barrier required")
        prefactor = p["trans"] * p["kB"] * p["T"] / p["planck"]
        return dict(potential=potential, slope=slope, barrier=barrier,
                    rate=_decay(prefactor, barrier / rt, n))
    raise ValueError("unknown built-in simulation model")


def run_builtin_simulation(plan: Mapping[str, Any], design_point: Mapping[str, float]
                           ) -> list[dict[str, Any]]:
    """Run first_order_decay, series_uptake, nernst_tafel_eyring or formula.

    Use catalog port/parameter names (T for temperature). The formula model
    takes a numerical expression per readout in 'formula', with 'resolution'
    available as the current refinement parameter.
    """
    resolutions, limits = _criteria(plan, MAX_RTOL, MAX_MESH_RTOL)
    point = {k: _number(v) for k, v in design_point.items()}
    model = plan.get("model", "formula")
    rows = []
    for n in resolutions:
        if model == "formula":
            variables = dict(point, resolution=n)
            values = {r["name"]: safe_eval_formula(r["formula"], variables)
                      for r in plan["readouts"]}
        else:
            values = _solve(model, point, n)
        rows.append(dict(resolution=n, values={k: _number(values[k]) for k in limits}))
    return rows


def _bounds(system, key):
    if system is None:
        return
    for name, bound in system.parameter_bounds:
        if name == key:
            yield bound
    for node, morphism in system.nodes:
        for port in morphism.inputs:
            if key in (port.name, f"{node}.{port.name}", f"{node}.in.{port.name}"):
                yield port.bounds
        for spec in morphism.parameters:
            if key == spec.parameter:
                yield ir.LinearBound(spec.lower, spec.upper)


def _point(system, data):
    result = {}
    for key, value in _mapping(data).items():
        if not isinstance(key, str) or not key:
            raise ValueError("invalid design point key")
        result[key] = _number(value)
        if not all(bound.contains(Fraction(str(value))) for bound in _bounds(system, key)):
            raise ValueError(f"out of bounds: {key}")
    return result


class _FormulaError(ValueError):
    pass


def _formula_values(formulas, point):
    try:
        return {k: safe_eval_formula(expr, point) for k, expr in formulas.items()}
    except ValueError as exc:
        raise _FormulaError("invalid expected formula") from exc


def _held_out(system, point, formulas, expected, limits):
    # Change one coordinate at a time so ratios are not preserved by scaling.
    # Prefer a perturbation that distinguishes a constant answer at this rtol.
    best, score = None, -1.0
    for key in sorted(point):
        value = point[key]
        candidates = [value * (1 + step) if value else step
                      for step in (0.15, -0.15, 0.01, -0.01)]
        for bound in _bounds(system, key):
            for endpoint in (bound.lower, bound.upper):
                if endpoint is not None:
                    candidates.append(float((Fraction(str(value)) + endpoint) / 2))
        for changed in candidates:
            if changed == value:
                continue
            try:
                candidate = {**point, **_point(system, {key: changed})}
                targets = _formula_values(formulas, candidate)
            except ValueError:
                continue
            separation = max(_error(expected[k], targets[k]) / limits[k][0] for k in targets)
            if separation > score:
                best, score = (candidate, targets), separation
            if score > 1:
                return best
    if best is None:
        raise ValueError("no distinct in-bounds held-out design point")
    return best


def _prepare_points(system, plan, point, expected, source, formulas, extra_points,
                    quote_verifier, reference, sources, limits):
    provenance = {"expected_source": source}
    if source == "reference_quote":
        verify = getattr(quote_verifier, "verify", None)
        if not callable(verify) or reference is None or sources is None:
            raise ValueError("reference_quote requires quote_verifier, reference and sources")
        errors = verify(_mapping(reference), _mapping(sources))
        if not isinstance(errors, list) or errors:
            raise ValueError("reference quote verification failed")
        provenance["reference_sha256"] = _digest(reference)
        provenance["sources_sha256"] = _digest(sources)
    elif source not in ("user_supplied", "model_formula"):
        raise ValueError("invalid expected_source")

    if source == "model_formula":
        if formulas is None:
            formulas = expected if expected is not None else {
                r["name"]: r.get("formula") for r in plan["readouts"]}
        if set(_mapping(formulas)) != set(limits):
            raise ValueError("formula names must match readouts")
        targets = _formula_values(formulas, point)
        provenance["formulas_sha256"] = _digest(formulas)
        points = [(point, targets), _held_out(system, point, formulas, targets, limits)]
    else:
        points = [(point, _targets(expected, limits))]
    for entry in _sequence(extra_points):
        p = _point(system, _mapping(entry).get("design_point"))
        if p.keys() != point.keys() or any(p == existing for existing, _ in points):
            raise ValueError("extra design points must be distinct with the same variables")
        targets = (_formula_values(formulas, p) if source == "model_formula"
                   else _targets(entry.get("expected"), limits))
        points.append((p, targets))
    return points, provenance


def _snapshot():
    return {str(path.relative_to(_PACKAGE)): sha256(path.read_bytes()).hexdigest()
            for path in _PACKAGE.rglob("*") if path.suffix in (".py", ".yaml")}


_PROFILE = """(version 1)
(allow default)
(deny network*)
(deny process-fork)
(deny signal)
(deny file-write*)
(deny file-read-data (subpath (param "USER_HOME")) (subpath (param "REPO")))
(allow file-read-data (subpath (param "PY_PREFIX")) (subpath (param "PY_BASE")))
(deny file-read* (subpath (param "OUTPUT")) (subpath (param "JUDGE"))
                 (subpath (param "SSH")) (subpath (param "AWS")))
(allow file-read* file-write* (subpath (param "ATTEMPT")))
"""


def _command(directory, output, sandbox):
    command = [sys.executable, "-IB", "test.py"]
    if sandbox != "seatbelt":
        return command
    home = Path.home()
    paths = dict(USER_HOME=home, REPO=_PACKAGE.parent, PY_PREFIX=Path(sys.prefix),
                 PY_BASE=Path(sys.base_prefix), OUTPUT=output, JUDGE=output / "judge",
                 SSH=home / ".ssh", AWS=home / ".aws", ATTEMPT=directory)
    return [str(_SEATBELT), *(f"-D{k}={v.resolve()}" for k, v in paths.items()),
            "-p", _PROFILE, *command]


def _resource_limits(timeout):
    if os.name != "posix":
        return {}
    caps = dict(RLIMIT_FSIZE=max(MAX_RESULTS_BYTES * 4, 4 * 1024 * 1024),
                RLIMIT_CPU=max(1, math.ceil(timeout) + 5), RLIMIT_NOFILE=256)
    # Darwin can reject address-space limits or prevent dyld from loading Python.
    if sys.platform.startswith("linux"):
        caps["RLIMIT_AS"] = 8 * 1024**3
    for name, cap in caps.items():
        soft, hard = resource.getrlimit(getattr(resource, name))
        caps[name] = min(v for v in (cap, soft, hard) if v != resource.RLIM_INFINITY)
    return caps


def _execute(command, directory, timeout, rlimits=None):
    caps = _resource_limits(timeout)

    def configure_child():
        os.setsid()
        for name, cap in caps.items():
            key = getattr(resource, name)
            resource.setrlimit(key, (cap, cap))
            if resource.getrlimit(key) != (cap, cap):
                raise OSError(f"failed to enforce {name}")

    env = dict(PATH=os.defpath, HOME=str(directory), TMPDIR=str(directory),
               PYTHONDONTWRITEBYTECODE="1", MPLBACKEND="Agg")
    with (
        subprocess.Popen(command, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         preexec_fn=configure_child if os.name == "posix" else None) as proc,
        selectors.DefaultSelector() as selector,
    ):
        # Popen only succeeds after the child verified every limit and exec'd.
        if rlimits is not None:
            rlimits.update(caps)
        deadline = time.monotonic() + timeout
        remaining = MAX_LOG_BYTES
        try:
            selector.register(proc.stdout, selectors.EVENT_READ)
            while True:
                wait = deadline - time.monotonic()
                if wait <= 0 or not selector.select(wait):
                    raise TimeoutError("simulation timeout")
                chunk = os.read(proc.stdout.fileno(), min(65536, remaining + 1))
                if not chunk:
                    break
                remaining -= len(chunk)
                if remaining < 0:
                    raise ValueError("simulation log exceeds limit")
            return proc.wait(timeout=max(0, deadline - time.monotonic()))
        finally:
            # Also terminate descendants that retained stdout or survived the leader.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def _sandbox_mode(output):
    if sys.platform == "darwin" and os.access(_SEATBELT, os.X_OK):
        # Check the profile and interpreter before accepting a cached trust level.
        # A failure of the generated program itself must never weaken isolation.
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            command = _command(directory, output, "seatbelt")[:-1] + ["-c", "pass"]
            try:
                if _execute(command, directory, DEFAULT_TIMEOUT_S) == 0:
                    return "seatbelt"
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
    return "darwin_no_sandbox" if sys.platform == "darwin" else "non_darwin_process_only"


class _Tampered(Exception):
    pass


def _script_point(script, point, resolutions, output, attempt, sandbox, timeout, rlimits):
    with tempfile.TemporaryDirectory(prefix=f"attempt_{attempt:02d}_") as tmp:
        directory = Path(tmp).resolve()
        for root in (_PACKAGE.parent, output):
            if root.is_relative_to(directory) or directory.is_relative_to(root):
                raise ValueError("attempt directory overlaps repository or output")
        (directory / "test.py").write_bytes(script)
        meshes = [dict(resolution=n) for n in resolutions]
        _write(directory / "inputs.json", dict(design_point=point, meshes=meshes))
        before = _snapshot()
        error = None
        rc = -1
        try:
            rc = _execute(_command(directory, output, sandbox), directory, timeout, rlimits)
        except Exception as exc:
            # Defer propagation until the verifier snapshot has been checked.
            error = exc
        try:
            tampered = before != _snapshot()
        except OSError as exc:
            tampered = True
            error = error or exc
        if error is not None and not isinstance(error, (TimeoutError, subprocess.TimeoutExpired, ValueError)):
            return None, rc, tampered, error
        # A valid mismatch remains terminal even after a log limit or timeout.
        try:
            payload = _read(directory / "results.json")
        except (OSError, ValueError) as exc:
            return None, rc, tampered, error or exc
        rows = payload.get("readouts") if isinstance(payload, dict) else payload
        return rows, rc, tampered, error


_INSTRUCTION = """Return only the Python source for test.py. Read inputs.json in the
current directory. It contains design_point (numeric variables) and meshes
(a list of objects with resolution). Compute the specified readouts from the
inputs at each resolution in order. Write results.json as a JSON object
{"readouts":[{"resolution":integer,"values":{"name":number}}]}.
Use finite numbers, no network and no files outside this directory."""


def _generate(client, system, plan, point, resolutions, names, attempt, previous, failure):
    # Allowlist metadata. Never interpolate arbitrary plan fields, evidence,
    # numerical targets, solver logs or held-out inputs into model requests.
    model = plan.get("model", "formula")
    if not isinstance(model, str) or not model.isidentifier():
        raise ValueError("expected a model identifier")
    prompt = dict(model=model, variables=sorted(point),
                  readouts=list(names), resolutions=resolutions, attempt=attempt)
    if system is not None:
        prompt["nodes"] = {name: node.morphism_id for name, node in system.nodes}
        prompt["wires"] = [wire.to_canonical_dict() for wire in system.wires]
    if previous:
        prompt["failed_script"] = previous.decode()
    if failure:
        prompt["failure_type"] = failure
    response = client.complete(_INSTRUCTION, _json(prompt))
    if (not isinstance(response, str) or len(response) > MAX_SCRIPT_BYTES
            or len(response.encode()) > MAX_SCRIPT_BYTES):
        raise ValueError("invalid or oversized script")
    source = response.strip()
    if source.startswith("```") and source.endswith("```"):
        source = source.partition("\n")[2][:-3].strip()
    if not source:
        raise ValueError("empty script")
    return source.encode()


def _judge_points(plan, points, get_rows, ceilings):
    """Stop at the first valid numerical mismatch, even on a nonzero exit."""
    judgments, rows = [], []
    for index, (point, expected) in enumerate(points):
        readouts, rc = get_rows(index, point)
        comparison = judge_simulation(plan, expected, readouts, **ceilings)
        rows.append(readouts)
        judgments.append(comparison)
        if not comparison["passed"]:
            break
        if rc:
            raise ValueError("script failed after producing results")
    passed = judgments[-1]["passed"]
    summary = dict(status="passed" if passed else "numerical_mismatch", passed=passed,
                   comparisons=judgments[0]["comparisons"], point_results=judgments,
                   max_relative_error=max(j["max_relative_error"] for j in judgments),
                   max_mesh_change=max(j["max_mesh_change"] for j in judgments))
    return summary, dict(readouts=rows[0], extra_points=rows[1:])


def _resume(path, fingerprint, script_sha256, plan, points, ceilings):
    try:
        saved = _mapping(_read(path))
        if saved.get("fingerprint") != fingerprint or saved.get("script_sha256") != script_sha256:
            return None
        rows = [saved["readouts"], *_sequence(saved.get("extra_points", []))]
        if len(rows) > len(points):
            raise ValueError("unexpected result point")
        summary, _ = _judge_points(plan, points, lambda i, p: (rows[i], 0), ceilings)
        return summary
    except (OSError, KeyError, IndexError, ValueError):
        return None


def run_simulation_test(
    system: ir.ComposedSystem | None = None, plan: Mapping[str, Any] | None = None,
    expected: Mapping[str, float | str] | None = None, *,
    output_dir: str | Path, design_point: Mapping[str, float] | None = None,
    expected_source: str = "user_supplied", formulas: Mapping[str, str] | None = None,
    extra_points: Sequence[Mapping[str, Any]] = (),
    quote_verifier: QuoteVerifier | None = None, reference: Mapping[str, Any] | None = None,
    sources: Mapping[str, Mapping[str, Any]] | None = None,
    built_in_runner: Callable[[Mapping, Mapping], Sequence[Mapping]] | None = None,
    client: LLMClient | None = None, allow_untrusted_code: bool = False,
    allow_process_only: bool = False, max_attempts: int = 3,
    timeout_s: float = DEFAULT_TIMEOUT_S, resume: bool = False,
    max_rtol: float = MAX_RTOL, max_mesh_rtol: float = MAX_MESH_RTOL,
) -> dict[str, Any]:
    """Freeze a plan and judge a simulation against independently held targets.

    The trusted callback receives (plan, design_point) and returns one row
    per mesh, each with resolution and values. Otherwise a client requests
    script execution, and omitting both selects run_builtin_simulation.
    Scripted resume requests the current source from the client to check its
    digest. Rejudged results and process-only runs cannot authorize publication.

    For model_formula, pass a mapping of readout names to expressions via
    formulas or expected. Extra points have design_point and, for non-formula
    sources, expected. The same generated script runs at every point.
    """
    scripted = built_in_runner is None and client is not None
    if scripted and allow_untrusted_code is not True:
        raise PermissionError("generated scripts require explicit --allow-untrusted-code")
    if type(max_attempts) is not int or not 1 <= max_attempts <= MAX_ATTEMPTS_LIMIT:
        raise ValueError("max_attempts must be an integer from 1 to 5")
    timeout = _number(timeout_s)
    if timeout <= 0:
        raise ValueError("timeout_s must be positive")
    plan = _strict_json_loads(_json(dict(_mapping(plan))))
    ceilings = dict(max_rtol=max_rtol, max_mesh_rtol=max_mesh_rtol)
    resolutions, limits = _criteria(plan, **ceilings)
    point = _point(system, plan.get("design_point", {}) if design_point is None else design_point)
    output = Path(output_dir).resolve()
    try:
        points, provenance = _prepare_points(system, plan, point, expected, expected_source,
                                             formulas, extra_points, quote_verifier, reference,
                                             sources, limits)
    except _FormulaError as exc:
        report = dict(status="test_failed", passed=False, attempts=0, resumed=False,
                      expected_source=expected_source, error=str(exc),
                      sandbox_mode="not_run", trust_level="not_run", rlimits={})
        output.mkdir(parents=True, exist_ok=True)
        _write(output / "report.json", report)
        return report
    if scripted:
        sandbox = _sandbox_mode(output)
        if sandbox != "seatbelt" and allow_process_only is not True:
            raise PermissionError("No OS sandbox available. Running generated Python without isolation "
                                  "requires allow_process_only=True or --allow-process-only")
        kind = f"script:{sandbox}"
    else:
        sandbox = "builtin"
        kind = "built_in_runner" if built_in_runner is not None else "builtin"
    judge_dir = output / "judge"
    if judge_dir.is_symlink():
        raise ValueError("judge must be a private directory")
    judge_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    identity = dict(plan_sha256=_digest(plan), expected_sha256=_digest([points, provenance]),
                    system_sha256=system.canonical_sha256() if system is not None else None,
                    runner_kind=kind)
    _write(judge_dir / "plan.json", plan)
    _write(judge_dir / "expected.json", points[0][1])
    provenance.update(identity, points=[dict(design_point=p, expected=v) for p, v in points])
    _write(judge_dir / "expected_provenance.json", provenance)
    result_path = output / "results.json"
    process_only = scripted and sandbox != "seatbelt"
    report = dict(**identity, expected_source=expected_source, rlimits={},
                  sandbox_mode=sandbox, attempts=0, resumed=False, passed=False,
                  trust_level="untrusted_process_only" if process_only else "verified")
    if process_only:
        report["warning"] = "No OS sandbox. Untrusted process results cannot authorize publication."

    script = failure = None
    runner = built_in_runner if built_in_runner is not None else run_builtin_simulation

    def get_rows(_index, p):
        if scripted:
            raw, rc, tampered, error = _script_point(
                script, p, resolutions, output, attempt, sandbox, timeout, report["rlimits"])
            if tampered:
                if error is not None:
                    report.update(error=type(error).__name__, diagnostic=str(error))
                report["returncode"] = rc
                raise _Tampered from error
            if error is not None and raw is None:
                raise error
        else:
            raw, rc = runner(_strict_json_loads(_json(plan)), dict(p)), 0
        # Discard unrelated output and detach rows from mutable callbacks.
        return _checked_rows(raw, resolutions, limits), rc

    for attempt in range(1, (max_attempts if scripted else 1) + 1):
        report["attempts"] = attempt
        try:
            if scripted:
                script = _generate(client, system, plan, point, resolutions, limits,
                                   attempt, script, failure)
            script_sha256 = sha256(script).hexdigest() if scripted else "builtin"
            fingerprint = _digest(dict(identity, script_sha256=script_sha256))
            report.update(fingerprint=fingerprint, script_sha256=script_sha256)
            if resume and attempt == 1:
                cached = _resume(result_path, fingerprint, script_sha256, plan, points, ceilings)
                if cached is not None:
                    report.update(cached, attempts=0, resumed=True, trust_level="resumed_rejudged")
                    break
            # Invalidate stale results before running code, including on tamper or timeout.
            _write(result_path, {})
            summary, results = _judge_points(plan, points, get_rows, ceilings)
            results.update(fingerprint=fingerprint, script_sha256=script_sha256)
        except _Tampered:
            report.update(status="verifier_tamper", trust_level="tampered")
            break
        except (ValueError, TypeError, KeyError, ArithmeticError, OSError,
                subprocess.SubprocessError) as exc:
            failure = type(exc).__name__
            if attempt == max_attempts or not scripted:
                report.update(status="test_failed", error=failure)
            continue
        if len(_json(results).encode()) <= MAX_RESULTS_BYTES:
            _write(result_path, results)
        elif summary["passed"]:
            report.update(status="test_failed", error="combined results exceed size limit")
            break
        report.update(summary)
        break
    report["anti_hardcode_level"] = ("single_point_only" if len(points) == 1 else
                                     "multi_point_verified" if report["passed"] else "multi_point_failed")
    _write(output / "report.json", report)
    return report


class SimulationEvaluatorAdapter(SimulationBackend):
    """Adapt a fresh simulation report or a per-system report function."""
    def __init__(self, report: Mapping[str, Any] | Callable[[ir.ComposedSystem], Mapping[str, Any]]):
        self.report = report

    def evaluate(self, system: ir.ComposedSystem) -> ir.EvaluationResult:
        report = self.report(system) if callable(self.report) else self.report
        if (report.get("status") != "passed" or report.get("trust_level") != "verified"
                or report.get("passed", True) is not True
                or report.get("system_sha256") not in (None, system.canonical_sha256())):
            return ir.EvaluationResult(ir.STATUS_EVAL_FAILED)
        try:
            error = _number(report.get("max_relative_error"))
            if error < 0:
                raise ValueError("negative error")
        except ValueError:
            return ir.EvaluationResult(ir.STATUS_EVAL_FAILED)
        return ir.EvaluationResult(ir.STATUS_EVAL_PASSED, objectives={
            "sim_passed": Fraction(1), "max_relative_error": Fraction(str(error))})
