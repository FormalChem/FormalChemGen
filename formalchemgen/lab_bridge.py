"""FormalChemLab @1 sidecars and read-only empirical discovery feedback."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from collections.abc import Mapping, Sequence
from fractions import Fraction
from pathlib import Path

from .intervals import RatInterval, format_rat, parse_rat
from .schema import (
    STATUS_CERT_VERIFIED, STATUS_SCREEN_FEASIBLE, STATUS_SCREEN_REJECTED,
    DiscoveryReport, EmpiricalCandidateStatus, EmpiricalDiscoveryOverlay,
    MechanismGraph, certificate_module_prefix, collect_multiscale_assumptions,
    required_theorems_for_mechanism, structural_sha256,
)
from .uncertainty import (
    NH3_OBSERVABLE_UNITS, IntervalPrediction, ModelDiscrepancySpec, ParameterIntervalSpec, predict_interval,
)


RAT = re.compile(r"^-?[0-9]+(/[1-9][0-9]*)?$")
NNRAT = re.compile(r"^[0-9]+(/[1-9][0-9]*)?$")
PRAT = re.compile(r"^[1-9][0-9]*(/[1-9][0-9]*)?$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
MODULE_PREFIX = re.compile(r"^M[0-9a-f]{12}$")
_VECTOR_FIELDS = ("initial_bound_d0", "trajectory_bound_dX", "input_bound_dU",
                  "lipschitz_Lx", "lipschitz_Lu")
_VERDICTS = ("consistent", "inconsistent_at_coverage", "falsified_hard_bound", "not_evaluated")


def lab_canonical_sha256(obj) -> str:
    encoded = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _exact_keys(record, keys):
    if not isinstance(record, dict) or record.keys() != set(keys):
        raise ValueError(f"expected an object with exactly these fields: {', '.join(keys)}")


def _text(value):
    return isinstance(value, str) and bool(value)


def _strings(value):
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _ids(value):
    return isinstance(value, list) and all(_text(item) for item in value)


def _matches(pattern):
    return lambda value: isinstance(value, str) and pattern.fullmatch(value) is not None


def _nullable(check):
    return lambda value: value is None or check(value)


def _interval(record, lower="lower", upper="upper"):
    return RatInterval(parse_rat(record[lower]), parse_rat(record[upper]))


def _domain(value):
    if not isinstance(value, dict):
        return False
    for name, bounds in value.items():
        _exact_keys(bounds, ("lower", "upper", "unit"))
        if not isinstance(name, str) or not _text(bounds["unit"]):
            return False
        _interval(bounds)
    return True


def _inside(witness, domain):
    for key, bounds in witness.items():
        if key not in domain or bounds["unit"] != domain[key]["unit"]:
            raise ValueError(f"unknown condition or mismatched unit: {key}")
        outer, inner = _interval(domain[key]), _interval(bounds)
        if not (outer.lower <= inner.lower and inner.upper <= outer.upper):
            raise ValueError(f"condition outside domain: {key}")


def _digests(value):
    _exact_keys(value, ("mechanism_ref_sha256", "parameter_intervals_sha256", "observations_sha256"))
    return all(_matches(HEX64)(digest) for digest in value.values())


_DIGEST_OR_NULL = _nullable(_matches(HEX64))
_RATIONAL = _matches(RAT)
_DISCRIMINATION = dict(
    candidate_ref_ids=_ids, condition_domain=_domain,
    criterion=("set_disjointness", "max_interval_separation", "cost_weighted_separation"),
)
# Field predicates and string enums mirror the four M1 schemas and the two
# discrimination records reserved in M0. Every listed field is required.
_FIELDS = {
    "mechanism_ref@1": dict(
        mechanism_ref_id=_text, source_type=("formalchemgen", "standalone_literature"),
        graph_sha256=_DIGEST_OR_NULL, spec_sha256=_DIGEST_OR_NULL, equation_sha256=_DIGEST_OR_NULL,
        family=("her_surface", "oer_surface", "catalytic_reactor", "elementary_kinetics",
                "electrolysis_polarization", "nh3_thermal", "nh3_electro"),
        name=_text, module_prefix=_nullable(_matches(MODULE_PREFIX)),
        required_theorems=_strings, sibling_repo_ref=_text,
        screen_status=("pass", "fail", "unknown", "not_applicable"), cert_status=("verified", "failed", "not_run"),
    ),
    "parameter_interval@1": dict(
        mechanism_ref_id=_text, graph_sha256=_DIGEST_OR_NULL, parameter=_text, lower=_RATIONAL,
        upper=_RATIONAL, unit=_text, basis=("literature", "fitted", "assumed"), provenance=_text,
    ),
    "observable_observation@1": dict(
        observation_id=_text, quantity=_text, operating_conditions=_domain, value_lower=_RATIONAL,
        value_upper=_RATIONAL, unit=_text,
        uncertainty_type=("reported_error_bar", "replicate_spread", "instrument_spec", "bot_eot_drift",
                          "digitized_assumed", "assumed", "simulated_benchmark"),
        bound_interpretation=("hard_bound", "expanded_uncertainty", "standard_uncertainty"),
        coverage_factor=_nullable(_matches(PRAT)), dataset_doi=_text, dataset_license=_text,
        data_sha256=_matches(HEX64), source=_text,
    ),
    "model_discrepancy_cert@1": dict(
        cert_id=_text, mechanism_ref_id=_text, input_digests=_digests, observation_ids=_ids,
        domain=_domain, delta_bound=_matches(NNRAT), delta_space=("linear", "log"),
        delta_semantics=("observable_residual", "vector_field_bound"), envelope_L=_RATIONAL,
        envelope_H=_RATIONAL, **dict.fromkeys(_VECTOR_FIELDS, _nullable(_matches(NNRAT))),
        checker_backend=("python_interval", "lean4_rat", "lean4_floatlib"),
        lean_certificate_path=_nullable(_text), proof_status=("verified", "failed", "not_run"),
        empirical_verdict=_VERDICTS,
    ),
    "discrimination_task@1": _DISCRIMINATION,
    "discrimination_result@1": dict(_DISCRIMINATION, witness_conditions=_domain, falsified_ref_ids=_ids),
}


def validate_lab_contract(record: dict) -> None:
    """Validate a single @1 record without re-encoding any supplied values."""
    if not isinstance(record, dict) or not isinstance(record.get("schema"), str):
        raise ValueError("expected a sidecar with a schema discriminator")
    schema = record["schema"]
    if schema not in _FIELDS:
        raise ValueError(f"unknown schema: {schema}")
    fields = _FIELDS[schema]
    _exact_keys(record, ("schema", *fields))
    for name, check in fields.items():
        value = record[name]
        valid = value in check if isinstance(check, tuple) else check(value)
        if not valid:
            raise ValueError(f"{schema}: invalid {name}")
    if schema == "mechanism_ref@1":
        graph, spec, prefix = (record[k] for k in ("graph_sha256", "spec_sha256", "module_prefix"))
        if record["source_type"] == "formalchemgen":
            if graph is None or spec is None or prefix != "M" + graph[:12]:
                raise ValueError("missing graph/spec digest or mismatched module prefix")
        elif record["equation_sha256"] is None or any(v is not None for v in (graph, spec, prefix)):
            raise ValueError("standalone mechanisms require only an equation digest")
    elif schema == "parameter_interval@1":
        _interval(record)
    elif schema == "observable_observation@1":
        _interval(record, "value_lower", "value_upper")
        if (record["bound_interpretation"] == "hard_bound") != (record["coverage_factor"] is None):
            raise ValueError("coverage factor does not match bound interpretation")
    elif schema == "model_discrepancy_cert@1":
        _interval(record, "envelope_L", "envelope_H")
        vector = record["delta_semantics"] == "vector_field_bound"
        if any((record[k] is not None) != vector for k in _VECTOR_FIELDS):
            raise ValueError("vector field bounds require exactly five nonnegative vector terms")
        if (not record["observation_ids"]) != (record["empirical_verdict"] == "not_evaluated"):
            raise ValueError("observation IDs and evaluation status disagree")
    else:
        ids = record["candidate_ref_ids"]
        if len(ids) < 2 or len(set(ids)) != len(ids):
            raise ValueError("expected at least two distinct candidate references")
        if schema == "discrimination_result@1":
            if not set(record["falsified_ref_ids"]).issubset(ids):
                raise ValueError("unknown falsified reference")
            _inside(record["witness_conditions"], record["condition_domain"])


def _expect(record, schema):
    validate_lab_contract(record)
    if record["schema"] != schema:
        raise ValueError(f"expected {schema}")


def evaluate_empirical_verdict(envelope: RatInterval, observations: Sequence[dict]) -> str:
    verdict = "consistent" if observations else "not_evaluated"
    for obs in observations:
        bracket = _interval(obs, "value_lower", "value_upper")
        kind = obs["bound_interpretation"]
        if kind not in ("hard_bound", "standard_uncertainty", "expanded_uncertainty"):
            raise ValueError("unknown bound interpretation")
        if envelope.is_disjoint(bracket):
            if kind == "hard_bound":
                return "falsified_hard_bound"
            verdict = "inconsistent_at_coverage"
    return verdict


def _input_digests(mechanism, parameters, observations):
    return dict(mechanism_ref_sha256=lab_canonical_sha256(mechanism),
                parameter_intervals_sha256=_sequence_digest(parameters),
                observations_sha256=_sequence_digest(observations))


def _sequence_digest(records):
    return lab_canonical_sha256(records if isinstance(records, (tuple, list)) else list(records))


def _check_observations(certificate, observations):
    ids = [o["observation_id"] for o in observations]
    if len(set(ids)) != len(ids) or sorted(ids) != sorted(certificate["observation_ids"]):
        raise ValueError("observation IDs must identify exactly the supplied observations")
    envelope = _interval(certificate, "envelope_L", "envelope_H")
    if certificate["empirical_verdict"] != evaluate_empirical_verdict(envelope, observations):
        raise ValueError("empirical verdict does not match observations")


_NH3_UNITS = {
    "nh3_thermal": dict(T_temp="K", p_N2="Pa", p_H2="Pa", p_NH3="Pa", exchange_time="s", n15_feed="1"),
    "nh3_electro": dict(T_temp="K", U="V", a_N2="1", c_H="1", c_SEI="1", duration="s",
                        area="m^2", solution_mass="kg"),
}
# Protocol predicates are independently checked by the experiment adapter.
# They cannot be silently passed to the solver as continuous kinetic axes.
_NH3_PROTOCOL = {
    "nh3_thermal": {"nanoparticle": "1", "P_total": "Pa"},
    "nh3_electro": dict(charge_min="C", above_bulk_equilibrium="1", preexisting_bulk_li="1",
                        HOR_anode="1", diglyme="1"),
}


def _nh3_domain(family, domain, *, allow_protocol=False):
    for key, bounds in domain.items():
        if allow_protocol and key in _NH3_PROTOCOL[family]:
            unit = _NH3_PROTOCOL[family][key]
            iv = _interval(bounds)
            if (bounds["unit"] != unit or iv.width or iv.lower < 0
                    or (unit == "1" and iv.lower not in (0, 1))):
                raise ValueError(f"invalid NH3 protocol condition: {key}")
            continue
        if _NH3_UNITS[family].get(key) != bounds["unit"]:
            raise ValueError(f"unknown NH3 condition or mismatched unit: {key}")


def _nh3_evidence(family, certificate, observations):
    if (certificate["checker_backend"], certificate["proof_status"]) != ("python_interval", "not_run"):
        raise ValueError("NH3 discrepancy requires Tier A python_interval")
    domain = certificate["domain"]
    _nh3_domain(family, domain, allow_protocol=True)
    for obs in observations:
        if (NH3_OBSERVABLE_UNITS[family].get(obs["quantity"]) != obs["unit"]
                or obs["quantity"] != observations[0]["quantity"]):
            raise ValueError("incompatible NH3 observations")
        _inside(obs["operating_conditions"], domain)


def validate_lab_bundle(mechanism: dict, parameters: Sequence[dict], observations: Sequence[dict],
                        certificate: dict) -> None:
    for schema, records in (("mechanism_ref@1", [mechanism]), ("parameter_interval@1", parameters),
                            ("observable_observation@1", observations),
                            ("model_discrepancy_cert@1", [certificate])):
        for record in records:
            _expect(record, schema)
    if any(r["mechanism_ref_id"] != mechanism["mechanism_ref_id"] for r in (*parameters, certificate)):
        raise ValueError("mechanism reference mismatch")
    if any(p["graph_sha256"] != mechanism["graph_sha256"] for p in parameters):
        raise ValueError("parameter graph digest mismatch")
    if len({p["parameter"] for p in parameters}) != len(parameters):
        raise ValueError("duplicate parameter")
    if certificate["input_digests"] != _input_digests(mechanism, parameters, observations):
        raise ValueError("certificate input digest mismatch")
    if mechanism["family"] in NH3_OBSERVABLE_UNITS:
        _nh3_evidence(mechanism["family"], certificate, observations)
    _check_observations(certificate, observations)


def export_mechanism_ref(graph: MechanismGraph, *, screen_report=None, verification_result=None,
                         sibling_repo_ref=None) -> dict:
    if sibling_repo_ref is None:
        sibling_repo_ref = ("FormalChemGen@0.4.1" if graph.kinetic_spec.family in NH3_OBSERVABLE_UNITS
                            else "FormalChemGen@0.3.0")
    digest = graph.canonical_sha256()
    screen_statuses = {None: "unknown", STATUS_SCREEN_FEASIBLE: "pass", STATUS_SCREEN_REJECTED: "fail"}
    status = screen_report.status if screen_report is not None else None
    if status not in screen_statuses:
        raise ValueError(f"unknown screen status: {status}")
    cert_status = "not_run"
    if verification_result is not None:
        if verification_result.graph_sha256 != digest:
            raise ValueError("verification result belongs to another graph")
        cert_status = "verified" if verification_result.status == STATUS_CERT_VERIFIED else "failed"
    record = dict(schema="mechanism_ref@1", mechanism_ref_id=f"fcg:{digest}", source_type="formalchemgen",
                  graph_sha256=digest, spec_sha256=graph.kinetic_spec.canonical_sha256(), equation_sha256=None,
                  module_prefix=certificate_module_prefix(graph), family=graph.kinetic_spec.family,
                  name=graph.name, required_theorems=[name for name, _ in required_theorems_for_mechanism(graph)],
                  screen_status=screen_statuses[status], cert_status=cert_status, sibling_repo_ref=sibling_repo_ref)
    validate_lab_contract(record)
    return record


def export_parameter_intervals(graph: MechanismGraph, intervals: Sequence[ParameterIntervalSpec], *,
                               mechanism_ref_id=None) -> list[dict]:
    digest = graph.canonical_sha256()
    ref = f"fcg:{digest}" if mechanism_ref_id is None else mechanism_ref_id
    seen = set()
    records = []
    for spec in intervals:
        if spec.parameter in seen or spec.parameter not in graph.param_map():
            raise ValueError(f"unknown or duplicate parameter: {spec.parameter}")
        seen.add(spec.parameter)
        record = dict(schema="parameter_interval@1", mechanism_ref_id=ref, graph_sha256=digest,
                      parameter=spec.parameter, lower=format_rat(spec.lower), upper=format_rat(spec.upper),
                      unit=spec.unit, basis=spec.basis, provenance=spec.provenance)
        validate_lab_contract(record)
        records.append(record)
    return records


def _encode_domain(domain):
    """Accept Lab interval objects or Gen (lower, upper, unit) triples."""
    result = {}
    for key, bounds in domain.items():
        if isinstance(bounds, Mapping):
            _exact_keys(bounds, ("lower", "upper", "unit"))
            lower, upper, unit = bounds["lower"], bounds["upper"], bounds["unit"]
        else:
            lower, upper, unit = bounds
        result[key] = dict(lower=format_rat(parse_rat(lower) if isinstance(lower, str) else lower),
                           upper=format_rat(parse_rat(upper) if isinstance(upper, str) else upper), unit=unit)
    if not _domain(result):
        raise ValueError("invalid condition domain")
    return result


def export_model_discrepancy_cert(mechanism_ref, parameter_intervals, observations,
                                  prediction: IntervalPrediction, *, cert_id, operating_domain,
                                  discrepancy: ModelDiscrepancySpec | None = None,
                                  checker_backend="python_interval", lean_certificate_path=None,
                                  proof_status=None, protocol_conditions=None) -> dict:
    """Package an interval prediction. A Python prediction carries no Lean proof."""
    if proof_status == "verified" and (checker_backend == "python_interval" or not lean_certificate_path
                                       or Path(lean_certificate_path).suffix != ".lean"
                                       or not Path(lean_certificate_path).is_file()):
        raise ValueError("verified requires a Lean checker and an existing .lean certificate file")
    if discrepancy is not None:
        for field in ("delta_bound", "delta_semantics", "delta_space", "observable_quantity", "observable_unit"):
            if getattr(prediction, field) != getattr(discrepancy, field):
                raise ValueError(f"discrepancy differs from prediction: {field}")
    for obs in observations:
        _expect(obs, "observable_observation@1")
        if (obs["quantity"], obs["unit"]) != (prediction.observable_quantity, prediction.observable_unit):
            raise ValueError("observation quantity or unit differs from the prediction")
    domain = _encode_domain(operating_domain)
    family = mechanism_ref["family"]
    if family in NH3_OBSERVABLE_UNITS:
        _nh3_domain(family, domain, allow_protocol=True)
        if NH3_OBSERVABLE_UNITS[family].get(prediction.observable_quantity) != prediction.observable_unit:
            raise ValueError("unknown NH3 observable or unit")
        conditions = dict(prediction.operating_condition)
        if conditions.keys() != _NH3_UNITS[family].keys():
            raise ValueError("prediction operating conditions do not match the NH3 family")
        protocol = _encode_domain(protocol_conditions or {})
        if protocol.keys() != domain.keys() & _NH3_PROTOCOL[family].keys():
            raise ValueError("missing or unexpected NH3 protocol conditions")
        _nh3_domain(family, protocol, allow_protocol=True)
        if family == "nh3_thermal" and "P_total" in protocol:
            total = conditions["p_N2"]+conditions["p_H2"]+conditions["p_NH3"]
            if total != _interval(protocol["P_total"]):
                raise ValueError("partial pressures do not sum to the specified total pressure")
        covered = _encode_domain({k: (iv.lower, iv.upper, _NH3_UNITS[family][k])
                                  for k, iv in conditions.items()})
        _inside(domain, covered | protocol)
    envelope = RatInterval(prediction.total_lower, prediction.total_upper)
    record = dict(schema="model_discrepancy_cert@1", cert_id=cert_id,
                  mechanism_ref_id=mechanism_ref["mechanism_ref_id"],
                  input_digests=_input_digests(mechanism_ref, parameter_intervals, observations),
                  observation_ids=[o["observation_id"] for o in observations], domain=domain,
                  delta_bound=format_rat(prediction.delta_bound), delta_semantics=prediction.delta_semantics,
                  delta_space=prediction.delta_space, envelope_L=format_rat(envelope.lower),
                  envelope_H=format_rat(envelope.upper), checker_backend=checker_backend,
                  lean_certificate_path=str(lean_certificate_path) if lean_certificate_path is not None else None,
                  proof_status="not_run" if proof_status is None else proof_status,
                  empirical_verdict=evaluate_empirical_verdict(envelope, observations))
    for key in _VECTOR_FIELDS:
        value = getattr(discrepancy, key, None)
        record[key] = None if value is None else format_rat(value)
    validate_lab_bundle(mechanism_ref, parameter_intervals, observations, record)
    return record


def _grid_conditions(point, domain):
    if point.keys() != domain.keys():
        raise ValueError("grid coordinates must match the condition domain")
    witness = {}
    for name, value in point.items():
        iv = value if isinstance(value, RatInterval) else RatInterval.from_point(value)
        witness[name] = dict(lower=format_rat(iv.lower), upper=format_rat(iv.upper), unit=domain[name]["unit"])
    _inside(witness, domain)
    return witness


def export_competing_ensemble(candidates: Sequence[MechanismGraph], *,
                              condition_domain: Mapping[str, tuple[Fraction, Fraction, str]],
                              condition_grid: Sequence[Mapping[str, RatInterval | Fraction]],
                              observable: str | None = None, criterion: str = "max_interval_separation",
                              param_intervals_by_graph=None, discrepancy_by_graph=None,
                              screen_reports=None, verifications=None, output_dir: Path | str | None = None,
                              sibling_repo_ref=None) -> dict:
    """Build a Lab task and Gen predictions. Per-graph mappings use graph SHA-256 keys."""
    if len(candidates) < 2 or not condition_grid:
        raise ValueError("expected at least two candidates and a nonempty condition grid")
    family = candidates[0].kinetic_spec.family
    if any(graph.kinetic_spec.family != family for graph in candidates):
        raise ValueError("competing mechanisms must share a kinetic family")
    digests = [graph.canonical_sha256() for graph in candidates]
    for mapping in (param_intervals_by_graph, discrepancy_by_graph, screen_reports, verifications):
        if mapping is not None and set(mapping).difference(digests):
            raise ValueError("per-graph inputs must reference a competing graph digest")
    refs = [f"fcg:{digest}" for digest in digests]
    domain = _encode_domain(condition_domain)
    if family in NH3_OBSERVABLE_UNITS:
        _nh3_domain(family, domain)
    task = dict(schema="discrimination_task@1", candidate_ref_ids=refs, condition_domain=domain,
                criterion=criterion)
    validate_lab_contract(task)
    witnesses = [_grid_conditions(point, domain) for point in condition_grid]
    members = []
    envelopes = [[] for _ in condition_grid]
    for graph, digest in zip(candidates, digests, strict=True):
        intervals = (param_intervals_by_graph or {}).get(digest, ())
        discrepancy = (discrepancy_by_graph or {}).get(digest)
        ref = export_mechanism_ref(graph, screen_report=(screen_reports or {}).get(digest),
                                   verification_result=(verifications or {}).get(digest),
                                   sibling_repo_ref=sibling_repo_ref)
        params = export_parameter_intervals(graph, intervals)
        predictions = []
        for point, row in zip(condition_grid, envelopes, strict=True):
            prediction = predict_interval(graph, param_intervals=intervals, operating_conditions=point,
                                          discrepancy=discrepancy, observable=observable)
            predictions.append(json.loads(prediction.to_canonical_json()))
            row.append(RatInterval(prediction.total_lower, prediction.total_upper))
        members.append(dict(mechanism_ref=ref, structural_sha256=structural_sha256(graph),
                            multiscale_assumptions=collect_multiscale_assumptions(graph),
                            parameter_intervals=params, predictions=predictions,
                            discrepancy_spec=json.loads(discrepancy.to_canonical_json()) if discrepancy else None))

    scores, separations = [], []
    for row in envelopes:
        matrix = [[left.separation(right) for right in row] for left in row]
        pairs = [sep for i, distances in enumerate(matrix) for sep in distances[i + 1:]]
        minimum = min((sep for sep in pairs if sep), default=Fraction(0))
        total = sum(pairs, Fraction(0))
        scores.append((minimum, total))
        separations.append(dict(pairwise_separation=[[format_rat(s) for s in distances] for distances in matrix],
                                min_nonzero_separation=format_rat(minimum), total_separation=format_rat(total)))
    # max returns the first index on ties. Matrix rows/columns follow candidate_ref_ids.
    best = max(range(len(scores)), key=scores.__getitem__)
    ensemble = dict(schema="formalchemgen.competing_mechanism_ensemble@1", producer="FormalChemGen",
                    note="FormalChemGen-produced sidecar for FormalChemLab Module 2 OED; not a FormalChemLab @1 core schema",
                    family=family, observable=members[0]["predictions"][0]["observable_quantity"],
                    candidate_ref_ids=refs, candidates=members, condition_grid=witnesses,
                    separations=separations, recommendation_metric=["min_nonzero_separation", "total_separation"],
                    recommended_grid_index=best, recommended_witness_condition=witnesses[best],
                    degenerate_separation=scores[best] == (Fraction(0), Fraction(0)))
    if output_dir is not None:
        directory = Path(output_dir)
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as staging:
            stage = Path(staging)
            for graph, digest in zip(candidates, digests, strict=True):
                data = graph.to_canonical_json().encode("utf-8")
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError("canonical graph serialization differs from graph digest")
                (stage / f"{digest}.graph.json").write_bytes(data)
            for name, record in (("discrimination_task.json", task), ("competing_ensemble.json", ensemble)):
                (stage / name).write_text(json.dumps(record, sort_keys=True, indent=2, allow_nan=False) + "\n",
                                          encoding="utf-8")
            for path in sorted(stage.iterdir()):
                path.replace(directory / path.name)
    return dict(discrimination_task=task, ensemble=ensemble)


def _feedback_status(claimed, verdicts):
    if "falsified_hard_bound" in verdicts:
        return "falsified_hard_bound"
    if "inconsistent_at_coverage" in verdicts:
        return "inconsistent_at_coverage"
    if claimed:
        return "claimed_falsified_unverified"
    if "consistent" in verdicts:
        return "consistent"
    return "not_evaluated"


def apply_falsification_feedback(report: DiscoveryReport, *, discrimination_result: dict,
                                 observations: Sequence[dict] = (), discrepancy_certs: Sequence[dict] = (),
                                 mechanism_refs: Sequence[dict] = (),
                                 parameter_intervals_by_ref: Mapping[str, Sequence[dict]] | None = None,
                                 ) -> EmpiricalDiscoveryOverlay:
    """Recheck each certificate's observation subset, preserving supplied digest order."""
    _expect(discrimination_result, "discrimination_result@1")
    by_graph = {c.graph_sha256: f"fcg:{c.graph_sha256}" for c in report.candidates}
    by_ref = {ref: digest for digest, ref in by_graph.items()}
    mechanisms = {}
    referenced_graphs = set()
    for mechanism in mechanism_refs:
        _expect(mechanism, "mechanism_ref@1")
        digest, ref = mechanism["graph_sha256"], mechanism["mechanism_ref_id"]
        if digest not in by_graph or mechanism["family"] != report.family:
            raise ValueError("mechanism does not belong to this discovery report")
        if by_ref.get(ref, digest) != digest:
            raise ValueError("mechanism reference and graph digest disagree")
        if ref in mechanisms or digest in referenced_graphs:
            raise ValueError("ambiguous mechanism reference")
        referenced_graphs.add(digest)
        mechanisms[ref] = mechanism
        by_graph[digest] = ref
        by_ref[ref] = digest
    task_ids = discrimination_result["candidate_ref_ids"]
    if not set(task_ids).issubset(by_ref) or len({by_ref[ref] for ref in task_ids}) != len(task_ids):
        raise ValueError("candidate references do not uniquely identify report graphs")
    for ref in task_ids:
        by_graph[by_ref[ref]] = ref

    obs_ids = set()
    for obs in observations:
        _expect(obs, "observable_observation@1")
        if obs["observation_id"] in obs_ids:
            raise ValueError("duplicate observation ID")
        obs_ids.add(obs["observation_id"])
    parameters = parameter_intervals_by_ref or {}
    verdicts = {digest: set() for digest in by_graph}
    for cert in discrepancy_certs:
        _expect(cert, "model_discrepancy_cert@1")
        ref = cert["mechanism_ref_id"]
        if ref not in by_ref:
            raise ValueError("certificate is for a mechanism outside the discovery report")
        selected = set(cert["observation_ids"])
        evidence = [o for o in observations if o["observation_id"] in selected]
        if report.family in NH3_OBSERVABLE_UNITS:
            if ref not in task_ids:
                raise ValueError("NH3 certificate is outside the discrimination task")
            for obs in evidence:
                _inside(obs["operating_conditions"], discrimination_result["condition_domain"])
        if ref in mechanisms and ref in parameters:
            validate_lab_bundle(mechanisms[ref], parameters[ref], evidence, cert)
        else:
            digests = cert["input_digests"]
            if report.family in NH3_OBSERVABLE_UNITS:
                _nh3_evidence(report.family, cert, evidence)
            if lab_canonical_sha256(evidence) != digests["observations_sha256"]:
                raise ValueError("observation digest mismatch")
            if ref in mechanisms and lab_canonical_sha256(mechanisms[ref]) != digests["mechanism_ref_sha256"]:
                raise ValueError("mechanism reference digest mismatch")
            if ref in parameters:
                for param in parameters[ref]:
                    _expect(param, "parameter_interval@1")
                    if (param["mechanism_ref_id"], param["graph_sha256"]) != (ref, by_ref[ref]):
                        raise ValueError("parameter interval reference mismatch")
                if _sequence_digest(parameters[ref]) != digests["parameter_intervals_sha256"]:
                    raise ValueError("parameter interval digest mismatch")
            _check_observations(cert, evidence)
        verdicts[by_ref[ref]].add(cert["empirical_verdict"])

    claims = set(discrimination_result["falsified_ref_ids"])
    statuses = []
    for candidate in report.candidates:
        ref = by_graph[candidate.graph_sha256]
        status = _feedback_status(ref in claims, verdicts[candidate.graph_sha256])
        statuses.append(EmpiricalCandidateStatus(ref, status, candidate.cert_status))

    def ids_for(*values):
        return tuple(item.mechanism_ref_id for item in statuses if item.status in values)

    return EmpiricalDiscoveryOverlay(
        family=report.family, source_schema=discrimination_result["schema"],
        witness_conditions=discrimination_result["witness_conditions"], candidate_statuses=tuple(statuses),
        falsified_hard_bound_ids=ids_for("falsified_hard_bound"),
        inconsistent_at_coverage_ids=ids_for("inconsistent_at_coverage"),
        claimed_unverified_ids=ids_for("claimed_falsified_unverified"),
        surviving_ids=ids_for("consistent", "not_evaluated"), certificates_untouched=True,
    )
