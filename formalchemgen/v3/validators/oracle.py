"""Advisory simulation adapters. No adapter writes an observation ledger."""

from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from subprocess import check_output
from typing import Protocol

from ...intervals import RatInterval, outward_round
from ...io_spec import compile_formula
from ..contracts import (canonical_json, decode_rat, encode_rat, round_solver_value, seal,
                         strict_loads, validate_contract)
from .domain import _evaluate, _value, convert, validate_card
from .physical import interval


class SimulationOracleProtocol(Protocol):
    def load_card(self) -> dict: ...
    def evaluate(self, request: dict) -> dict: ...


def producer_commit():
    root = Path(__file__).resolve().parents[3]
    if not (root / ".git").exists():
        raise ValueError("a source checkout is required to identify the verifier commit")
    return check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()


def _bounds(iv):
    return dict(lower=encode_rat(iv.lower), upper=encode_rat(iv.upper))


def build_request(record, card, inputs, commit):
    outputs = {o["name"]: o for o in record["observables"]}
    requested, envelopes = [], {}
    for port in card["ports"]["outputs"]:
        name = port["name"]
        if name not in outputs or port["value_type"] != "number":
            continue
        requested.append(name)
        if name in record.get("formal_envelopes", {}):
            bounds = interval(record["formal_envelopes"][name])
            envelopes[name] = _bounds(convert(bounds, outputs[name]["unit_binding"], port["unit_binding"]))
    if not requested:
        raise ValueError("no matching observable")
    policy = dict(require_applicability_check=True, outward_round_max_den=10**12,
                  budget_s_per_point=encode_rat(1), total_budget_s=encode_rat(1),
                  advisory_only=True, ledger_write=False)
    point = dict(point_id="linear_probe", inputs=inputs, formal_envelopes=envelopes)
    request = seal(dict(schema="simulation_oracle_request@1", producer_commit_sha=commit,
                        request_id=record["candidate_sha256"] + ":" + card["card_sha256"],
                        hypothesis_id=record["hypothesis_id"], candidate_sha256=record["candidate_sha256"],
                        target_card_ref=card["card_ref"], target_card_sha256=card["card_sha256"],
                        purpose="envelope_cross_check", points=[point], requested_outputs=requested,
                        field_mapping={k: k for k in inputs}, evaluation_policy=policy))
    return validate_contract(request, card=card, candidate=record)


def validate_response(response, request, card, candidate=None):
    result = validate_contract(response, request=request, card=card, candidate=candidate)
    if result["schema"] != "simulation_oracle_response@1":
        raise ValueError("expected a simulation response")
    points = {p["point_id"]: p for p in request["points"]}
    boundary = request["evaluation_policy"].get("allow_boundary_prediction", True)
    for row in result["results"]:
        app = _evaluate(card, points[row["point_id"]]["inputs"], boundary)
        if row["applicability"]["allow_prediction"] and not app["allow_prediction"]:
            raise ValueError("response bypassed local applicability")
        if row["applicability"]["ood_status"] == "in_domain" and app["ood_status"] != "in_domain":
            raise ValueError("response underestimated domain risk")
    return result


class FileSidecarOracle:
    """Offline exchange in a caller-supplied directory, keyed by request digest."""

    def __init__(self, card, directory):
        self._card = deepcopy(validate_card(card))
        self.directory = Path(directory)

    def load_card(self):
        return deepcopy(self._card)

    def write_request(self, request):
        request = validate_contract(request, card=self._card)
        if request["schema"] != "simulation_oracle_request@1":
            raise ValueError("expected a simulation request")
        path = self.directory / (request["request_sha256"] + ".request.json")
        data = canonical_json(request).encode()
        try:
            with path.open("xb") as stream:
                stream.write(data)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != data:
                raise ValueError("refusing to replace an existing request")
        return path

    def read_response(self, request):
        request = validate_contract(request, card=self._card)
        if request["schema"] != "simulation_oracle_request@1":
            raise ValueError("expected a simulation request")
        path = self.directory / (request["request_sha256"] + ".response.json")
        if path.is_symlink():
            raise ValueError("expected a regular sidecar file")
        return validate_response(strict_loads(path.read_bytes()), request, self._card)

    def evaluate(self, request):
        self.write_request(request)
        return self.read_response(request)


def _prediction(value, binding, max_den):
    if isinstance(value, Fraction):
        # Preserve nonterminating rationals from the exact formula evaluator.
        point = value
        iv = outward_round(RatInterval.from_point(point), max_den)
        radius = max(point - iv.lower, iv.upper - point)
    else:
        point, iv, radius = round_solver_value(value, max_den)
    return dict(point_value=encode_rat(point), uncertainty_interval=_bounds(iv),
                uncertainty_method="rounding_only", rounding_radius=encode_rat(radius),
                unit_binding=binding)


class MockDeterministicOracle:
    """Return configured solver decimals (zero by default) only at admissible points."""

    mode = "mock_deterministic"

    def __init__(self, card, values=None, *, producer_commit_sha=None):
        self._card = deepcopy(validate_card(card))
        self._values = dict(values or {})
        self._commit = producer_commit_sha or producer_commit()

    def load_card(self):
        return deepcopy(self._card)

    def _solve(self, name, inputs):
        return self._values.get(name, 0)

    def evaluate(self, request):
        request = validate_contract(request, card=self._card)
        if request["schema"] != "simulation_oracle_request@1":
            raise ValueError("expected a simulation request")
        bindings = {p["name"]: p["unit_binding"] for p in self._card["ports"]["outputs"]}
        policy = request["evaluation_policy"]
        rows = []
        for p in request["points"]:
            app = _evaluate(self._card, p["inputs"], policy.get("allow_boundary_prediction", True))
            predictions = {}
            status = "ood_rejected"
            if app["allow_prediction"]:
                if policy.get("require_verified_trajectory"):
                    status = "unavailable"
                else:
                    inputs = {k: _value(v["value"]) for k, v in p["inputs"].items()}
                    predictions = {k: _prediction(self._solve(k, inputs), bindings[k],
                                                  policy["outward_round_max_den"])
                                   for k in request["requested_outputs"]}
                    status = "ok"
            checks = {}
            for k, bounds in (p.get("formal_envelopes") or {}).items():
                if k in predictions:
                    iv = interval(predictions[k]["uncertainty_interval"])
                    checks[k] = "inconsistent" if iv.disjoint(interval(bounds)) else "consistent"
            rows.append(dict(point_id=p["point_id"], status_code=status, applicability=app,
                             predictions=predictions, envelope_consistency=checks,
                             reason_code=None if status == "ok" else status, elapsed_ms=0))
        statuses = {row["status_code"] for row in rows}
        overall = ("ok" if statuses == {"ok"} else "all_ood_rejected" if statuses == {"ood_rejected"}
                   else "partial")
        backend = dict(engine="python", adapter_id=type(self).__name__, paradigm="static_map",
                       cost_tier="instant_cpu", evidence_level="mock" if self.mode == "mock_deterministic" else "draft")
        response = seal(dict(schema="simulation_oracle_response@1", producer_commit_sha=self._commit,
                             request_id=request["request_id"], request_sha256=request["request_sha256"],
                             target_card_ref=self._card["card_ref"], target_card_sha256=self._card["card_sha256"],
                             advisory_only=True, ledger_write=False, provenance_tier="simulated_benchmark",
                             oracle_mode=self.mode, oracle_backend=backend, overall_status=overall,
                             results=rows, rate_limit_meta=None))
        return validate_response(response, request, self._card)


class LocalFormulaOracle(MockDeterministicOracle):
    """Evaluate restricted algebra or trusted local callables taking decoded inputs."""

    mode = "physics_solver_forward"

    def __init__(self, card, formulas, *, producer_commit_sha=None):
        super().__init__(card, producer_commit_sha=producer_commit_sha)
        names = [p["name"] for p in card["ports"]["inputs"] if p["value_type"] == "number"]
        self._formulas = {k: f if callable(f) else compile_formula(f, var_names=names)
                          for k, f in formulas.items()}

    def _solve(self, name, inputs):
        formula = self._formulas[name]
        return formula(dict(inputs)) if callable(formula) else formula.evaluate_point({}, inputs)
