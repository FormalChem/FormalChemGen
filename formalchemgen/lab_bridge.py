"""FormalChemLab contract validation, interval discrimination and empirical feedback."""
from __future__ import annotations

import hashlib
import json
import math
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from .canonical import check_lean_ident
from .intervals import RatInterval, format_rat, parse_rat
from .ir import (STATUS_CERT_VERIFIED, ComposedSystem, DiscoveryRun, EmpiricalCandidateStatus,
                 EmpiricalDiscoveryOverlay, IntervalPrediction, SystemRef)

def _matches(pattern):
    return lambda value: isinstance(value, str) and re.fullmatch(pattern, value) is not None

_RATIONAL = _matches(r"-?[0-9]+(/[1-9][0-9]*)?")
_NONNEGATIVE = _matches(r"[0-9]+(/[1-9][0-9]*)?")
_DIGEST = _matches(r"[0-9a-f]{64}")
_TAG = _matches(r"[a-z][a-z0-9_.-]*")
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

def _ids(value):
    return isinstance(value, list) and all(_text(item) for item in value)

def _nullable(check):
    return lambda value: value is None or check(value)

def _interval(record, lower="lower", upper="upper"):
    return RatInterval(parse_rat(record[lower]), parse_rat(record[upper]))

def _domain(value):
    if not isinstance(value, dict):
        return False
    for name, bounds in value.items():
        _exact_keys(bounds, ("lower", "upper", "unit"))
        if not (_text(name) and _text(bounds["unit"])):
            return False
        _interval(bounds)
    return True

def _inside(witness, domain):
    for key, bounds in witness.items():
        if key not in domain or bounds["unit"] != domain[key]["unit"]:
            raise ValueError(f"unknown condition or mismatched unit: {key}")
        if not _interval(domain[key]).contains(_interval(bounds)):
            raise ValueError(f"condition outside domain: {key}")

def _digests(value):
    _exact_keys(value, ("mechanism_ref_sha256", "parameter_intervals_sha256", "observations_sha256"))
    return all(_DIGEST(digest) for digest in value.values())

_DIGEST_OR_NULL = _nullable(_DIGEST)
_DISCRIMINATION = dict(
    candidate_ref_ids=_ids, condition_domain=_domain,
    criterion=("set_disjointness", "max_interval_separation", "cost_weighted_separation"))
_FIELDS = {
    "system_ref@2": dict(system_ref_id=_text, system_sha256=_DIGEST, spec_sha256=_DIGEST,
        domain_tag=_TAG, name=_text, module_prefix=_text,
        required_theorems=_ids, screen_status=_text, cert_status=_text, producer_version=_text),
    "mechanism_ref@1": dict(mechanism_ref_id=_text, source_type=("formalchemgen", "standalone_literature"),
        graph_sha256=_DIGEST_OR_NULL, spec_sha256=_DIGEST_OR_NULL, equation_sha256=_DIGEST_OR_NULL,
        family=_TAG, name=_text, module_prefix=_nullable(_matches(r"M[0-9a-f]{12}")),
        required_theorems=_ids, sibling_repo_ref=_text,
        screen_status=("pass", "fail", "unknown", "not_applicable"), cert_status=("verified", "failed", "not_run")),
    "parameter_interval@1": dict(mechanism_ref_id=_text, graph_sha256=_DIGEST_OR_NULL, parameter=_text, lower=_RATIONAL,
        upper=_RATIONAL, unit=_text, basis=("literature", "fitted", "assumed"), provenance=_text),
    "observable_observation@1": dict(observation_id=_text, quantity=_text, operating_conditions=_domain, value_lower=_RATIONAL,
        value_upper=_RATIONAL, unit=_text,
        uncertainty_type=("reported_error_bar", "replicate_spread", "instrument_spec", "bot_eot_drift",
                          "digitized_assumed", "assumed", "simulated_benchmark"),
        bound_interpretation=("hard_bound", "expanded_uncertainty", "standard_uncertainty"),
        coverage_factor=_nullable(_matches(r"[1-9][0-9]*(/[1-9][0-9]*)?")), dataset_doi=_text, dataset_license=_text,
        data_sha256=_DIGEST, source=_text),
    "model_discrepancy_cert@1": dict(cert_id=_text, mechanism_ref_id=_text, input_digests=_digests, observation_ids=_ids,
        domain=_domain, delta_bound=_NONNEGATIVE, delta_space=("linear", "log"),
        delta_semantics=("observable_residual", "vector_field_bound"), envelope_L=_RATIONAL,
        envelope_H=_RATIONAL, **dict.fromkeys(_VECTOR_FIELDS, _nullable(_NONNEGATIVE)),
        checker_backend=("python_interval", "lean4_rat", "lean4_floatlib"),
        lean_certificate_path=_nullable(_text), proof_status=("verified", "failed", "not_run"),
        empirical_verdict=_VERDICTS),
    "discrimination_task@1": _DISCRIMINATION,
    "discrimination_result@1": dict(_DISCRIMINATION, witness_conditions=_domain, falsified_ref_ids=_ids),
}

_MATERIAL = _matches(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
_UNRESOLVED = ("default_fallbacks", "dropped_declarations", "unmodeled_gaps")
_EXTENSION = ("material_ids", "compartments", "barrier_requirements", "assumption_discharge", "claim_scope")


def _claim(cert_status, discharge):
    if cert_status != STATUS_CERT_VERIFIED or any(discharge[k] for k in _UNRESOLVED):
        return "partial_model_only"
    return "candidate_for_lab_protocol_review"


def _strings(items):
    return _ids(items) and all(s.strip() for s in items)


def _validate_extension(record):
    if not _strings([record[k] for k in ("name", "screen_status", "cert_status", "producer_version")]):
        raise ValueError("invalid system reference metadata")
    for key in ("material_ids", "compartments"):
        items = record[key]
        if not _strings(items) or items != sorted(set(items)):
            raise ValueError(f"expected sorted distinct {key}")
    if not all(map(_MATERIAL, record["material_ids"])):
        raise ValueError("invalid material ID")
    discharge = record["assumption_discharge"]
    _exact_keys(discharge, ("lean_assumptions", "literature_conditions", *_UNRESOLVED))
    if not all(map(_strings, discharge.values())) or record["claim_scope"] != _claim(record["cert_status"], discharge):
        raise ValueError("invalid discharge or inconsistent claim scope")
    if not isinstance(record["barrier_requirements"], list):
        raise ValueError("expected a list of barriers")
    for row in record["barrier_requirements"]:
        _exact_keys(row, ("constraint_id", "terms", "rhs"))
        if not _strings([row["constraint_id"]]) or not _RATIONAL(row["rhs"]) or not isinstance(row["terms"], list):
            raise ValueError("invalid barrier")
        seen = set()
        for term in row["terms"]:
            if (not isinstance(term, list) or len(term) != 2 or not _strings([term[0]])
                    or term[0] in seen or not _RATIONAL(term[1])):
                raise ValueError("invalid barrier term")
            seen.add(term[0])


def validate_lab_contract(record: dict, *, domain_validator=None) -> None:
    """Validate without normalizing external rational strings. An optional validator(record) may raise or return False."""
    schema = record.get("schema") if isinstance(record, dict) else None
    if schema == "discovery_feedback@2":
        _feedback_rows(record)
        if domain_validator is not None and domain_validator(record) is False:
            raise ValueError("domain validator rejected the record")
        return
    if not isinstance(schema, str) or schema not in _FIELDS:
        raise ValueError(f"unknown schema: {schema}")
    fields = _FIELDS[schema]
    if schema == "system_ref@2" and record.keys() & set(_EXTENSION):
        _exact_keys(record, ("schema", *fields, *_EXTENSION))
        _validate_extension(record)
    else:
        _exact_keys(record, ("schema", *fields))
    for name, check in fields.items():
        value = record[name]
        if not (value in check if isinstance(check, tuple) else check(value)):
            raise ValueError(f"{schema}: invalid {name}")
    if schema == "system_ref@2":
        check_lean_ident(record["module_prefix"])
        for name in record["required_theorems"]:
            check_lean_ident(name)
        if record["system_ref_id"] != "fcg:" + record["system_sha256"]:
            raise ValueError("system reference digest mismatch")
    elif schema == "mechanism_ref@1":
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
        if record["proof_status"] == "verified" and (record["checker_backend"] == "python_interval"
                                                     or not record["lean_certificate_path"]):
            raise ValueError("verified requires a Lean checker and a certificate")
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
    if domain_validator is not None and domain_validator(record) is False:
        raise ValueError("domain validator rejected the record")

def _expect(record, schema, domain_validator=None):
    validate_lab_contract(record, domain_validator=domain_validator)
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

def _fallback_strings(rows):
    if isinstance(rows, (str, bytes, Mapping)):
        raise ValueError("expected a sequence of fallbacks")
    result = []
    for row in rows:
        if isinstance(row, str):
            result.append(row)
        elif (isinstance(row, (list, tuple)) and len(row) == 3 and _strings(list(row[:2]))
              and type(row[2]) in (int, float, str) and math.isfinite(float(row[2]))):
            result.append(f"{row[0]} ({row[1]}) = {row[2]}")
        else:
            raise ValueError("invalid default fallback")
    return result


def _extension(system, cert_status, default_fallbacks, unmodeled_gaps, material_ids):
    if isinstance(material_ids, (str, bytes, Mapping)) or isinstance(unmodeled_gaps, (str, bytes, Mapping)):
        raise ValueError("expected sequences of materials and gaps")
    ids = list(material_ids) if material_ids is not None else [s.name for s in system.species]
    if not all(map(_MATERIAL, ids)):
        raise ValueError("invalid material ID")
    compartments = {p.carrier.partition("@")[2] for _, m in system.nodes
                    for p in (*m.inputs, *m.outputs) if "@" in p.carrier}
    barriers, assumptions = [], []

    def rational(value):
        return f"{value.numerator}/{value.denominator}"

    def collect(node, constraints, *, is_barrier_node=False):
        for c in constraints:
            label = c.constraint_id if node is None else f"{node}:{c.constraint_id}"
            if c.kind == "theorem_assumption":
                assumptions.append(f"{label}: {c.description}" if c.description else label)
            elif c.kind == "affine_le" and len(c.terms) >= 2 and (is_barrier_node or node is None):
                barriers.append(dict(constraint_id=label, terms=[[k, rational(w)] for k, w in c.terms],
                                     rhs=rational(c.rhs)))
    collect(None, system.system_constraints)
    for node, morphism in system.nodes:
        node_comps = {p.carrier.partition("@")[2] for p in (*morphism.inputs, *morphism.outputs) if "@" in p.carrier}
        collect(node, morphism.constraints, is_barrier_node=len(node_comps) >= 2)
    discharge = dict(lean_assumptions=assumptions,
                     literature_conditions=[f"{k}: {v}" for k, v in system.literature_conditions],
                     default_fallbacks=_fallback_strings(default_fallbacks),
                     dropped_declarations=[f"{k}: {v} ({why})" for k, v, why in system.dropped_declarations],
                     unmodeled_gaps=list(unmodeled_gaps))
    return dict(material_ids=sorted(set(ids)), compartments=sorted(compartments),
                barrier_requirements=barriers, assumption_discharge=discharge,
                claim_scope=_claim(cert_status, discharge))


def export_system_ref(ref: SystemRef, *, system: ComposedSystem | None = None, default_fallbacks=(),
                      unmodeled_gaps=(), material_ids=None, domain_validator=None) -> dict:
    from . import __version__
    record = {k: getattr(ref, k) for k in ("system_sha256", "spec_sha256", "name", "domain_tag",
                                            "module_prefix", "screen_status", "cert_status")}
    record.update(schema="system_ref@2", system_ref_id="fcg:" + ref.system_sha256,
                  producer_version=ref.producer_version or __version__,
                  required_theorems=[name for name, _ in ref.required_theorems])
    if system is not None:
        if system.canonical_sha256() != ref.system_sha256:
            raise ValueError("system does not match reference")
        record.update(_extension(system, ref.cert_status, default_fallbacks, unmodeled_gaps, material_ids))
    elif default_fallbacks or unmodeled_gaps or material_ids is not None:
        raise ValueError("assumption discharge requires the referenced system")
    validate_lab_contract(record, domain_validator=domain_validator)
    return record

def _ref_fields(ref):
    if ref["schema"] == "mechanism_ref@1":
        return ref["mechanism_ref_id"], ref["graph_sha256"], ref["family"]
    return ref["system_ref_id"], ref["system_sha256"], ref["domain_tag"]

def _input_digests(ref, parameters, observations):
    return dict(mechanism_ref_sha256=lab_canonical_sha256(ref), parameter_intervals_sha256=lab_canonical_sha256(parameters),
                observations_sha256=lab_canonical_sha256(observations))

def validate_lab_bundle(ref, parameters, observations, certificate, *, domain_validator=None):
    validate_lab_contract(ref, domain_validator=domain_validator)
    ref_id, digest, _ = _ref_fields(ref)
    _expect(certificate, "model_discrepancy_cert@1", domain_validator)
    if certificate["mechanism_ref_id"] != ref_id or certificate["input_digests"] != _input_digests(ref, parameters, observations):
        raise ValueError("certificate reference or input digest mismatch")
    for p in parameters:
        _expect(p, "parameter_interval@1")
        if (p["mechanism_ref_id"], p["graph_sha256"]) != (ref_id, digest):
            raise ValueError("parameter reference mismatch")
    for obs in observations:
        _expect(obs, "observable_observation@1", domain_validator)
        _inside(obs["operating_conditions"], certificate["domain"])
    ids = [o["observation_id"] for o in observations]
    if sorted(ids) != sorted(certificate["observation_ids"]) or len(set(ids)) != len(ids):
        raise ValueError("observations must identify exactly the supplied evidence")
    if len({p["parameter"] for p in parameters}) != len(parameters) or len({(o["quantity"], o["unit"]) for o in observations}) > 1:
        raise ValueError("duplicate parameter or incompatible observables")
    envelope = _interval(certificate, "envelope_L", "envelope_H")
    if evaluate_empirical_verdict(envelope, observations) != certificate["empirical_verdict"]:
        raise ValueError("empirical verdict differs from supplied observations")

def _encode_domain(domain):
    return {k: dict(v) if isinstance(v, Mapping) else dict(lower=format_rat(v[0]), upper=format_rat(v[1]), unit=v[2])
            for k, v in domain.items()}

def export_model_discrepancy_cert(system_ref, parameter_intervals, observations, prediction: IntervalPrediction, *,
                                  cert_id, operating_domain, discrepancy=None, checker_backend="python_interval",
                                  lean_certificate_path=None, proof_status="not_run", domain_validator=None):
    ref = export_system_ref(system_ref) if isinstance(system_ref, SystemRef) else system_ref
    if proof_status == "verified" and (not lean_certificate_path or Path(lean_certificate_path).suffix != ".lean"
                                       or not Path(lean_certificate_path).is_file()):
        raise ValueError("verified requires a Lean certificate file")
    for obs in observations:
        if (obs["quantity"], obs["unit"]) != (prediction.observable_quantity, prediction.observable_unit):
            raise ValueError("observation quantity or unit mismatch")
    if discrepancy and any(getattr(discrepancy, k) != getattr(prediction, k) for k in
                           ("delta_space", "delta_semantics", "delta_bound", "observable_unit", "observable_quantity")):
        raise ValueError("discrepancy differs from prediction")
    domain = _encode_domain(operating_domain)
    for key, bounds in prediction.operating_condition:
        if key not in domain or not bounds.contains(_interval(domain[key])):
            raise ValueError("certificate domain exceeds prediction")
    envelope = RatInterval(prediction.total_lower, prediction.total_upper)
    cert = dict(schema="model_discrepancy_cert@1", cert_id=cert_id, mechanism_ref_id=_ref_fields(ref)[0],
                input_digests=_input_digests(ref, parameter_intervals, observations), domain=domain,
                observation_ids=[o["observation_id"] for o in observations], delta_bound=format_rat(prediction.delta_bound),
                delta_space=prediction.delta_space, delta_semantics=prediction.delta_semantics,
                envelope_L=format_rat(envelope.lower), envelope_H=format_rat(envelope.upper), checker_backend=checker_backend,
                lean_certificate_path=str(lean_certificate_path) if lean_certificate_path else None, proof_status=proof_status or "not_run",
                empirical_verdict=evaluate_empirical_verdict(envelope, observations))
    cert.update({k: format_rat(v) if (v := getattr(discrepancy, k, None)) is not None else None for k in _VECTOR_FIELDS})
    validate_lab_bundle(ref, parameter_intervals, observations, cert, domain_validator=domain_validator)
    return cert

def export_competing_ensemble(candidates: Sequence[SystemRef], *, condition_domain, condition_grid,
                              predictions_by_system, criterion="max_interval_separation", domain_validator=None):
    refs = [export_system_ref(c, domain_validator=domain_validator) for c in candidates]
    ids = [r["system_ref_id"] for r in refs]
    domain = _encode_domain(condition_domain)
    task = dict(schema="discrimination_task@1", candidate_ref_ids=ids, condition_domain=domain, criterion=criterion)
    validate_lab_contract(task)
    series = [predictions_by_system[c.system_sha256] for c in candidates]
    if not condition_grid or any(len(row) != len(condition_grid) for row in series):
        raise ValueError("expected one prediction for each candidate and grid condition")
    separations, scores, witnesses = [], [], []
    observable = series[0][0]
    for point, row in zip(condition_grid, zip(*series, strict=True), strict=True):
        coords = {k: v if isinstance(v, RatInterval) else RatInterval.from_point(v) for k, v in point.items()}
        if coords.keys() != domain.keys():
            raise ValueError("grid coordinates differ from domain")
        witness = _encode_domain({k: (v.lower, v.upper, domain[k]["unit"]) for k, v in coords.items()})
        _inside(witness, domain)
        if any((p.observable_quantity, p.observable_unit) != (observable.observable_quantity, observable.observable_unit)
               or dict(p.operating_condition) != coords for p in row):
            raise ValueError("predictions refer to different observables or conditions")
        intervals = [RatInterval(p.total_lower, p.total_upper) for p in row]
        matrix = [[a.gap(b) for b in intervals] for a in intervals]
        pairs = [gap for i, values in enumerate(matrix) for gap in values[i + 1:]]
        scores.append((min((g for g in pairs if g), default=0), sum(pairs)))
        separations.append(dict(pairwise_separation=[list(map(format_rat, values)) for values in matrix],
                                min_nonzero_separation=format_rat(scores[-1][0]), total_separation=format_rat(scores[-1][1])))
        witnesses.append(witness)
    best = max(range(len(scores)), key=scores.__getitem__)
    return dict(discrimination_task=task, ensemble=dict(candidates=refs, candidate_ref_ids=ids, condition_grid=witnesses,
                predictions=[[p.to_canonical_dict() for p in row] for row in series], separations=separations,
                recommended_grid_index=best, recommended_witness_condition=witnesses[best], degenerate_separation=not any(scores[best])))

def apply_falsification_feedback(report: DiscoveryRun, *, discrimination_result, observations=(), discrepancy_certs=(),
                                 system_refs=(), parameter_intervals_by_ref=None, domain_tag=None, domain_validator=None):
    _expect(discrimination_result, "discrimination_result@1")
    by_digest = {c.system_sha256: "fcg:" + c.system_sha256 for c in report.candidates}
    refs, tags = {}, set()
    for ref in system_refs:
        ref = export_system_ref(ref) if isinstance(ref, SystemRef) else ref
        validate_lab_contract(ref, domain_validator=domain_validator)
        key, digest, tag = _ref_fields(ref)
        if digest not in by_digest or key in refs or digest in {v[1] for v in refs.values()}:
            raise ValueError("unknown or ambiguous system reference")
        refs[key], by_digest[digest] = (ref, digest), key
        tags.add(tag)
    tags.update([domain_tag] if domain_tag else [])
    if len(tags) != 1:
        raise ValueError("feedback requires one common domain tag")
    task = set(discrimination_result["candidate_ref_ids"])
    if not task.issubset(by_digest.values()) or len(set(by_digest.values())) != len(by_digest):
        raise ValueError("unknown or ambiguous candidate reference")
    verdicts = {key: set() for key in by_digest.values()}
    for obs in observations:
        _expect(obs, "observable_observation@1", domain_validator)
    if len({o["observation_id"] for o in observations}) != len(observations):
        raise ValueError("duplicate observation")
    for cert in discrepancy_certs:
        _expect(cert, "model_discrepancy_cert@1")
        key = cert["mechanism_ref_id"]
        if key not in refs or key not in task:
            raise ValueError("discrepancy certificate requires a matching task reference")
        evidence = [o for o in observations if o["observation_id"] in cert["observation_ids"]]
        validate_lab_bundle(refs[key][0], (parameter_intervals_by_ref or {}).get(key, ()), evidence, cert, domain_validator=domain_validator)
        for obs in evidence:
            _inside(obs["operating_conditions"], discrimination_result["condition_domain"])
        verdicts[key].add(cert["empirical_verdict"])
    priority = ("falsified_hard_bound", "inconsistent_at_coverage", "claimed_falsified_unverified", "consistent")
    statuses = []
    for c in report.candidates:
        key = by_digest[c.system_sha256]
        if key in discrimination_result["falsified_ref_ids"]:
            verdicts[key].add("claimed_falsified_unverified")
        status = next((v for v in priority if v in verdicts[key]), "not_evaluated")
        statuses.append(EmpiricalCandidateStatus(key, status, c.cert_status))
    groups = [tuple(s.system_ref_id for s in statuses if s.status in group) for group in
              [(priority[0],), (priority[1],), (priority[2],), ("consistent", "not_evaluated")]]
    return EmpiricalDiscoveryOverlay(tags.pop(), discrimination_result["schema"], discrimination_result["witness_conditions"],
                                     statuses, *groups, certificates_untouched=True)


_PROVENANCE = (
    "wet_lab", "real_experimental_time_series", "real_dft_benchmark", "real_curated_mechanism",
    "real_ab_initio_md", "real_xdl_protocol", "clean_room_rulebase_benchmark", "simulated_benchmark",
    "synthetic_perturbation_over_real_data", "synthetic_fault_over_real_data",
    "synthetic_fault_over_real_protocol", "synthetic_fault_over_simulated_benchmark",
)
_LEGACY = tuple(f"{name}@1" for name in (
    "discrimination_result", "discrimination_task", "fallback_event", "guardrail_cert", "guardrail_spec",
    "mechanism_ref", "model_discrepancy_cert", "observable_observation", "parameter_interval",
    "protocol_ag_contract", "protocol_cert", "protocol_spec", "runtime_monitor_cert", "safety_filter_spec"))
_PAIR_STATUS = ("not_checked", "evidence_gap", "falsified_at_conditions")


def _fields(obj, *, optional=None, **required):
    if not isinstance(obj, dict) or not required.keys() <= obj.keys():
        raise ValueError(f"expected object with fields {tuple(required)}")
    checks = required | (optional or {})
    for key, value in obj.items():
        check = checks.get(key)
        if check is None or not (value in check if isinstance(check, tuple) else check(value)):
            raise ValueError(f"invalid feedback field {key!r}")
    return True


def _exact_rational(obj):
    _exact_keys(obj, ("num", "den"))
    n, d = obj["num"], obj["den"]
    return type(n) is int and type(d) is int and d > 0 and math.gcd(n, d) == 1


def _pair_rows(rows):
    if not isinstance(rows, list):
        raise ValueError("expected incompatibility evidence list")
    result = {}
    for row in rows:
        _fields(row, pair_id=_text, materials=_ids, status=_PAIR_STATUS,
                conditions=lambda x: isinstance(x, dict), evidence_ref=lambda x: x is None or isinstance(x, dict))
        key, ids, status, ref = (row[k] for k in ("pair_id", "materials", "status", "evidence_ref"))
        if (key in result or len(ids) < 2 or len(set(ids)) != len(ids) or not all(map(_MATERIAL, ids))
                or key != "::".join(sorted(ids))):
            raise ValueError(f"duplicate or inconsistent material pair {key!r}")
        _fields(row["conditions"], optional=dict(temperature_K=_exact_rational, pressure_bar=_exact_rational,
                **dict.fromkeys(("solvent", "anode_regime", "notes"), lambda x: isinstance(x, str))))
        if ref is not None:
            _fields(ref, doi=_text, manifest_sha256=_DIGEST, optional={"quote_excerpt": lambda x: isinstance(x, str)})
        if status == "falsified_at_conditions" and ref is None or status == "not_checked" and ref is not None:
            raise ValueError(f"inconsistent evidence reference for {key}")
        result[key] = dict(row, materials=sorted(ids))
    return result


def _feedback_rows(packet):
    def array(value):
        return isinstance(value, list)

    def obj(value):
        return isinstance(value, dict)

    _fields(packet, schema=("discovery_feedback@2",), feedback_id=_text, target_consumer=("FormalChemGen",),
            candidate_id=_text, candidate_revision=_text, system_id=_text, provenance_tier=_PROVENANCE,
            assumption_ledger_ref=obj, evidence_ref=obj, delta_bound=obj, falsified_mechanisms=array,
            non_identifiability_witnesses=array, runtime_breach_events=array,
            optional=dict(migration_metadata=obj, incompatibility_evidence=array))
    _fields(packet["assumption_ledger_ref"], id=_text, sha256=_DIGEST)
    _fields(packet["evidence_ref"], doi=_text, manifest_sha256=_DIGEST)
    _fields(packet["delta_bound"], value=_exact_rational, unit=_text, delta_space=_text, delta_semantics=_text)
    if "migration_metadata" in packet:
        meta = packet["migration_metadata"]
        _fields(meta, migrated_from_v1_schema=_LEGACY, migrated_from_v1_sha256=_DIGEST,
                source_benchmark_id=_nullable(_text), original_status=_nullable(_text),
                original_provenance_tier=(None, packet["provenance_tier"]), optional=dict(raw_rational_tokens=array))
        for token in meta.get("raw_rational_tokens", []):
            _fields(token, path=_text, token=_text)
    for row in packet["falsified_mechanisms"]:
        _fields(row, mechanism_class=_text, upstream_theorem=_text, proof_instance_ref=obj,
                evidence_strength=("replicate_measured", "descriptive_spread", "single_trace"),
                lean_status=("verified", "failed", "not_run"))
        verified = row["lean_status"] == "verified"
        _fields(row["proof_instance_ref"], proof_decl_ref=_text if verified else _nullable(_text),
                lean_file_sha256=_DIGEST if verified else _DIGEST_OR_NULL)
    for row in packet["non_identifiability_witnesses"]:
        _fields(row, collision_regime=_text, upstream_theorem=_text, recommended_oed_observable=_text)
    for event in packet["runtime_breach_events"]:
        _fields(event, system_id=(packet["system_id"],), event_id=_text, sha256=_DIGEST)
    return _pair_rows(packet.get("incompatibility_evidence", []))


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON field in feedback or evidence")
    return obj


def _merge_evidence(path, rows):
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    except FileNotFoundError:
        data = {}
    if not isinstance(data, dict) or any(not isinstance(v, dict) or k != v.get("pair_id") for k, v in data.items()):
        raise ValueError("expected an evidence cache keyed by pair_id")
    merged = _pair_rows(list(data.values()))
    # A weaker report must not erase a falsification. Prefer fresh evidence on ties.
    for key, row in rows.items():
        if key not in merged or _PAIR_STATUS.index(row["status"]) >= _PAIR_STATUS.index(merged[key]["status"]):
            merged[key] = row
    if rows and merged != data:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            staged = Path(directory) / "evidence.json"
            staged.write_text(json.dumps(merged, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
            staged.replace(path)
    return merged


def ingest_discovery_feedback_v2(feedback, *, system_ref=None, evidence_cache_path=None):
    """Validate Lab feedback and replay a static pair cache without changing any proof status.

    With a Gen reference, candidate_id names the reference and candidate_revision
    names the exact system digest. Lab's system_id identifies the experimental system.
    """
    if isinstance(feedback, (str, bytes, bytearray)):
        feedback = json.loads(feedback, object_pairs_hook=_unique_object)
    rows = _feedback_rows(feedback)
    if system_ref is not None:
        ref = export_system_ref(system_ref) if isinstance(system_ref, SystemRef) else system_ref
        _expect(ref, "system_ref@2")
        if (feedback["candidate_id"], feedback["candidate_revision"]) != (ref["system_ref_id"], ref["system_sha256"]):
            raise ValueError("feedback candidate or revision differs from system reference")
    if evidence_cache_path is not None:
        cache = _merge_evidence(Path(evidence_cache_path), rows)
        # Lab may additionally report electrode or feed IDs from the protocol.
        # Do not import unrelated cached pairs into a material-scoped replay.
        if system_ref is not None and "material_ids" in ref:
            materials = set(ref["material_ids"])
            rows = {key: row for key, row in cache.items()
                    if key in rows or materials.issuperset(row["materials"])}
        else:
            rows = cache
    groups = {status: [] for status in _PAIR_STATUS}
    for key in sorted(rows):
        groups[rows[key]["status"]].append(key)
    falsified = groups["falsified_at_conditions"]
    return dict(falsified_pairs=falsified, evidence_gap_pairs=groups["evidence_gap"],
                not_checked_pairs=groups["not_checked"], certificates_untouched=True,
                has_blocking_falsification=bool(falsified or feedback["falsified_mechanisms"]),
                incompatibility_evidence=[rows[key] for key in sorted(rows)],
                falsified_mechanisms=feedback["falsified_mechanisms"],
                non_identifiability_witnesses=feedback["non_identifiability_witnesses"],
                runtime_breach_events=feedback["runtime_breach_events"])
