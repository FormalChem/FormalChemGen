"""Deterministic, offline, interactive diagnostic reports (Layer 4, stdlib only).

This module renders a human-facing HTML report, a Markdown summary and a
terminal summary from the result dictionary returned by the v2 workflow. It
imports only the Python standard library and embeds no external resources:
the HTML file works fully offline and is deterministic (no wall-clock data).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal, localcontext
from fractions import Fraction
import html
import json
from pathlib import Path

MAX_EXPLORER_ROWS = 2000
PAGE_SIZE = 50
STANDARD_AXIOMS = ("Classical.choice", "Quot.sound", "propext")

_STATUS_META = {
    "certified_recommendation": ("Certified Recommendation", "ok"),
    "blocked_pending_lean_certification": ("Blocked Pending Lean Certification", "warn"),
    "blocked_pending_local_validation": ("Blocked Pending Local Validation", "warn"),
    "blocked_holdout_mismatch": ("Blocked: Holdout Mismatch", "bad"),
    "blocked_no_dominating_candidate": ("Blocked: No Dominating Candidate", "warn"),
}

_TONE_COLORS = {"ok": "#047857", "warn": "#b45309", "bad": "#b91c1c", "neutral": "#475569", "info": "#1d4ed8"}
_VALID_TONES = frozenset(("ok", "warn", "bad", "info", "neutral"))


# ---------------------------------------------------------------------------
# Exact-value helpers
# ---------------------------------------------------------------------------

def _attr(obj, name, default=None):
    """Read a field from either a dataclass-like object or a mapping."""
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _frac(value):
    if isinstance(value, Fraction):
        return value
    if type(value) is int:
        return Fraction(value)
    if isinstance(value, str):
        return Fraction(value)
    raise TypeError(f"unsupported exact value: {type(value).__name__}")


def _bounds(interval):
    if interval is None:
        return None
    if isinstance(interval, Mapping):
        lower, upper = interval.get("lower"), interval.get("upper")
        if lower is None or upper is None:
            return None
    else:
        lower, upper = getattr(interval, "lower", None), getattr(interval, "upper", None)
        if lower is None or upper is None:
            return None
    return _frac(lower), _frac(upper)


def _exact(value):
    value = _frac(value)
    return str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"


_EXTREME_LO = Fraction(1, 10 ** 300)
_EXTREME_HI = Fraction(10 ** 300)


def _sci_dec(value, digits):
    """Format an extreme-scale Fraction without float underflow or overflow."""
    with localcontext() as ctx:
        ctx.prec = digits + 6
        ctx.Emax = 999999999
        ctx.Emin = -999999999
        number = Decimal(value.numerator) / Decimal(value.denominator)
        return format(number, f".{digits}g")


def _dec(value, digits=4):
    value = _frac(value)
    if value == 0:
        return "0"
    if abs(value) < _EXTREME_LO or abs(value) > _EXTREME_HI:
        return _sci_dec(value, digits)
    try:
        number = float(value)
    except OverflowError:
        return _sci_dec(value, digits)
    if number == 0.0 or number != number or number in (float("inf"), float("-inf")):
        return _sci_dec(value, digits)
    return format(number, f".{digits}g")


def _point_display(value):
    """Exact display for an operating-point coordinate.

    A coordinate is a certified exact rational: render the exact terminating
    decimal when the denominator divides 10**k for small k, otherwise render
    the exact rational p/q. Never round an operating-point coordinate.
    """
    value = _frac(value)
    if value.denominator == 1:
        return str(value.numerator)
    denominator = value.denominator
    twos = fives = 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        return f"{value.numerator}/{value.denominator}"
    digits = max(twos, fives)
    if digits > 12:
        return f"{value.numerator}/{value.denominator}"
    scaled = value.numerator * (10 ** digits) // value.denominator
    sign = "-" if scaled < 0 else ""
    text = str(abs(scaled)).rjust(digits + 1, "0")
    if digits == 0:
        return sign + text
    whole, fractional = text[:-digits], text[-digits:].rstrip("0")
    if not fractional or fractional == "0":
        return sign + whole
    return f"{sign}{whole}.{fractional}"


def _num(value):
    try:
        return float(_frac(value))
    except OverflowError:
        return None


def _pct_text(value):
    if value is None:
        return "n/a"
    try:
        return f"{format(float(value) * 100, '.4g')}%"
    except OverflowError:
        return "n/a"


def _ratio_view(value):
    if value is None:
        return None
    value = _frac(value)
    return {"exact": _exact(value), "pct": _pct_text(value)}


def _sign(value):
    value = _frac(value)
    return 1 if value > 0 else (-1 if value < 0 else 0)


def _iv_view(interval):
    bounds = _bounds(interval)
    if bounds is None:
        return None
    lower, upper = bounds
    lo_dec, hi_dec = _dec(lower), _dec(upper)
    return {
        "lo_exact": _exact(lower),
        "hi_exact": _exact(upper),
        "lo_dec": lo_dec,
        "hi_dec": hi_dec,
        "lo_num": _num(lower),
        "hi_num": _num(upper),
        "lo_sign": _sign(lower),
        "hi_sign": _sign(upper),
        "range": f"{lo_dec} – {hi_dec}",
    }


def _point_items(model, point):
    if not isinstance(point, Mapping):
        return []
    names = [str(v.name) for v in (getattr(model, "operating_vars", ()) or ())]
    ordered = [name for name in names if name in point]
    ordered += sorted(str(k) for k in point if str(k) not in set(names))
    items = []
    for key in ordered:
        raw = point[key]
        items.append({"key": key, "exact": _exact(raw), "dec": _point_display(raw)})
    return items


def _point_text(items):
    return ", ".join(f"{item['key']}={item['dec']}" for item in items) or "n/a"


# ---------------------------------------------------------------------------
# View model
# ---------------------------------------------------------------------------

def _ref_view(ref):
    if ref is None:
        return None
    return {
        "reference_id": str(_attr(ref, "reference_id", "")),
        "label": str(_attr(ref, "label", "")),
        "regime_kind": str(_attr(ref, "regime_kind", "")),
        "observable_name": str(_attr(ref, "observable_name", "")),
        "unit": str(_attr(ref, "unit", "")),
        "measured": _iv_view(_attr(ref, "measured_interval")),
        "changed_factors": [str(x) for x in (_attr(ref, "changed_factors", ()) or ())],
        "source": str(_attr(ref, "source", "")),
    }


def _eval_row(model, observable_names, evaluation, index, is_dominating=False,
              is_kinetic_failure=False, is_rejected=False):
    point = _attr(evaluation, "operating_point", {}) or {}
    point_items = _point_items(model, point)
    interval_map = _attr(evaluation, "intervals", {}) or {}
    interval_items = []
    known = set(observable_names)
    for name in observable_names:
        if name in interval_map:
            interval_items.append([name, _iv_view(interval_map[name])])
    for name in sorted(str(k) for k in interval_map if str(k) not in known):
        interval_items.append([name, _iv_view(interval_map.get(name))])
    objective = _iv_view(_attr(evaluation, "objective_interval"))
    gain = _iv_view(_attr(evaluation, "paired_gain_interval"))
    violations = [str(x) for x in (_attr(evaluation, "safety_violations", ()) or ())]
    unsat = [str(x) for x in (_attr(evaluation, "unsat_core", ()) or ())]
    admissible = bool(_attr(evaluation, "admissible", False))
    rejected = bool(is_rejected or unsat or violations)
    badges = []
    if is_dominating:
        badges.append({"text": "Dominating", "tone": "ok"})
    if is_kinetic_failure:
        badges.append({"text": "Kinetic failure control", "tone": "warn"})
    if admissible and not is_dominating and not is_kinetic_failure:
        badges.append({"text": "Admissible", "tone": "info"})
    if rejected:
        if violations:
            badges.append({"text": "Safety rejected", "tone": "bad"})
        elif unsat:
            badges.append({"text": "Hardware rejected (Z3)", "tone": "bad"})
        else:
            badges.append({"text": "Rejected", "tone": "bad"})
    if not badges:
        badges.append({"text": "Admissible" if admissible else "Rejected",
                       "tone": "info" if admissible else "bad"})
    status_label = badges[0]["text"]
    status_tone = badges[0]["tone"]

    search_parts = [" ".join(b["text"] for b in badges), " ".join(violations), " ".join(unsat)]
    for item in point_items:
        search_parts.extend((item["key"], item["exact"], item["dec"]))
    for name, iv in interval_items:
        search_parts.append(name)
        if iv:
            search_parts.extend((iv["lo_exact"], iv["hi_exact"], iv["lo_dec"], iv["hi_dec"]))
    if objective:
        search_parts.extend((objective["lo_exact"], objective["hi_exact"]))
    if gain:
        search_parts.extend((gain["lo_exact"], gain["hi_exact"]))
    return {
        "index": index,
        "category": status_label,
        "admissible": admissible,
        "is_admissible": admissible,
        "is_dominating": bool(is_dominating),
        "is_kinetic_failure": bool(is_kinetic_failure),
        "is_rejected": rejected,
        "badges": badges,
        "status_label": status_label,
        "status_tone": status_tone,
        "point": point_items,
        "objective": objective,
        "intervals": interval_items,
        "paired_gain": gain,
        "safety_violations": violations,
        "unsat_core": unsat,
        "search": " ".join(search_parts).lower(),
    }


def _pair_badge(roundtrip):
    pair = roundtrip.get("pair")
    ingestion = roundtrip.get("ingestion")
    if ingestion and ingestion.get("has_blocking_falsification"):
        pairs = ", ".join(ingestion.get("falsified_pairs") or []) or "yes"
        return {"text": f"Blocking falsification: {pairs}", "tone": "bad"}
    if pair and pair.get("status"):
        status = pair["status"]
        lowered = status.lower()
        if "falsif" in lowered:
            tone = "ok"
        elif lowered in ("not_checked", "unknown", "gap", "evidence_gap"):
            tone = "warn"
        elif lowered in ("ok", "supported", "verified", "consistent"):
            tone = "ok"
        else:
            tone = "info"
        identifier = pair.get("pair_id") or "counterfactual pair"
        return {"text": f"{identifier}: {status}", "tone": tone}
    if ingestion:
        if ingestion.get("falsified_pairs"):
            return {"text": "Counterfactual falsified: " + ", ".join(ingestion["falsified_pairs"]), "tone": "ok"}
        if ingestion.get("evidence_gap_pairs"):
            return {"text": "Evidence gap: " + ", ".join(ingestion["evidence_gap_pairs"]), "tone": "warn"}
    if roundtrip["status"] != "ok":
        return {"text": roundtrip["reason"] or roundtrip["status"], "tone": "warn"}
    return None


def _build_view(result, model, training, holdout, title):
    result = result if isinstance(result, Mapping) else {}
    training = tuple(training or ())
    holdout = tuple(holdout or ())
    model_name = str(getattr(model, "name", "Unnamed model"))
    domain_tag = str(getattr(model, "domain_tag", "") or "")
    title = str(title) if title else f"{model_name} — Diagnostic Report"
    system_sha256 = ""
    sha_fn = getattr(model, "spec_sha256", None)
    if callable(sha_fn):
        try:
            system_sha256 = str(sha_fn())
        except Exception:
            system_sha256 = ""

    parameters = []
    for p in getattr(model, "parameters", ()) or ():
        parameters.append({
            "name": str(p.name),
            "unit": str(getattr(p, "unit", "")),
            "prior": _iv_view(getattr(p, "prior", None)),
            "provenance": str(getattr(p, "provenance", "")),
        })
    operating_vars = []
    for v in getattr(model, "operating_vars", ()) or ():
        operating_vars.append({
            "name": str(v.name),
            "unit": str(getattr(v, "unit", "")),
            "bounds": _iv_view(getattr(v, "bounds", None)),
        })
    observables = []
    for o in getattr(model, "observables", ()) or ():
        signs = getattr(o, "monotonic_signs", None)
        signs_map = {str(k): int(v) for k, v in dict(signs).items()} if signs else {}
        observables.append({
            "name": str(o.name),
            "unit": str(getattr(o, "unit", "")),
            "equation": str(getattr(o, "equation", "") or ""),
            "monotonic_signs": signs_map,
        })
    observable_names = [o["name"] for o in observables]
    observable_units = {o["name"]: o["unit"] for o in observables}

    def _bound_text(value):
        if value is None:
            return None
        return {"exact": _exact(value), "dec": _dec(value)}

    safety_specs = []
    for s in getattr(model, "safety_specs", ()) or ():
        safety_specs.append({
            "constraint_id": str(s.constraint_id),
            "observable_name": str(s.observable_name),
            "upper_bound": _bound_text(getattr(s, "upper_bound", None)),
            "lower_bound": _bound_text(getattr(s, "lower_bound", None)),
            "description": str(getattr(s, "description", "") or ""),
        })
    linear_constraints = []
    for c in getattr(model, "linear_constraints", ()) or ():
        linear_constraints.append({
            "constraint_id": str(c.constraint_id),
            "terms": [[str(k), _exact(w), _dec(w)] for k, w in (c.terms or ())],
            "rhs": _bound_text(c.rhs),
            "description": str(getattr(c, "description", "") or ""),
            "is_barrier": bool(getattr(c, "is_barrier", False)),
        })

    model_view = {
        "name": model_name,
        "domain_tag": domain_tag,
        "system_sha256": system_sha256,
        "parameters": parameters,
        "operating_vars": operating_vars,
        "observables": observables,
        "safety_specs": safety_specs,
        "linear_constraints": linear_constraints,
        "literature_conditions": [str(x) for x in (getattr(model, "literature_conditions", ()) or ())],
        "unmodeled_gaps": [str(x) for x in (getattr(model, "unmodeled_gaps", ()) or ())],
        "default_fallbacks": [str(x) for x in (getattr(model, "default_fallbacks", ()) or ())],
        "dropped_declarations": [str(x) for x in (getattr(model, "dropped_declarations", ()) or ())],
    }

    declared_signs = [o for o in observables if o["monotonic_signs"]]
    if declared_signs:
        detail = "; ".join(
            f"{o['name']}: {{{', '.join(f'{k}: {v}' for k, v in o['monotonic_signs'].items())}}}"
            for o in declared_signs)
        monotonic_note = ("Monotonic signs declared for " + detail
                          + ". Exact monotone enclosure evaluates the two extremal corners, avoiding "
                            "interval-dependency overestimation.")
    else:
        monotonic_note = ("No monotonic_signs are declared for any observable; each observable enclosure "
                          "uses its interval extension.")

    # Feasible parameter set / SIVIA summary
    fs = result.get("feasible_set")
    feasible = None
    if fs is not None:
        inner = tuple(_attr(fs, "inner", ()) or ())
        boundary = tuple(_attr(fs, "boundary", ()) or ())
        outer_hull = {}
        if inner or boundary:
            try:
                hull_raw = fs.outer_hull
            except Exception:
                hull_raw = {}
            if isinstance(hull_raw, Mapping):
                outer_hull = {str(k): _iv_view(v) for k, v in hull_raw.items()}
        fobj = _attr(fs, "falsified_object", None)
        if callable(fobj):
            fobj = fobj()
        inner_ratio = _attr(fs, "inner_volume_ratio")
        outer_ratio = _attr(fs, "outer_volume_ratio")
        pruned_ratio = _attr(fs, "pruned_volume_ratio")
        if pruned_ratio is None and outer_ratio is not None:
            pruned_ratio = Fraction(1) - _frac(outer_ratio)
        feasible = {
            "status": str(_attr(fs, "status", "unknown")),
            "stop_reason": str(_attr(fs, "stop_reason", "")),
            "falsified_object": [str(x) for x in fobj] if fobj else None,
            "inner_count": len(inner),
            "boundary_count": len(boundary),
            "outer_count": len(inner) + len(boundary),
            "pruned_count": int(_attr(fs, "pruned_count", 0) or 0),
            "max_depth_reached": int(_attr(fs, "max_depth_reached", 0) or 0),
            "inner_volume_ratio": _ratio_view(inner_ratio),
            "outer_volume_ratio": _ratio_view(outer_ratio),
            "pruned_volume_ratio": _ratio_view(pruned_ratio),
            "outer_hull": outer_hull,
            "discrepancy_delta": {str(k): _iv_view(v) for k, v in
                                  dict(_attr(fs, "discrepancy_delta", {}) or {}).items()},
        }

    # Condition audit
    audit_raw = result.get("audit_report")
    audit = None
    if audit_raw is not None:
        shared_raw = _attr(audit_raw, "shared_batch_groups", {}) or {}
        shared = [{"batch": str(k), "ids": [str(x) for x in v]} for k, v in dict(shared_raw).items()]
        shared.sort(key=lambda row: row["batch"])
        audit = {
            "summary": str(_attr(audit_raw, "summary", "")),
            "training_meta_keys": [str(x) for x in (_attr(audit_raw, "training_meta_keys", ()) or ())],
            "unmodeled_varying_conditions": [
                str(x) for x in (_attr(audit_raw, "unmodeled_varying_conditions", ()) or ())],
            "unknown_meta_fields": [str(x) for x in (_attr(audit_raw, "unknown_meta_fields", ()) or ())],
            "shared_batch_groups": shared,
            "confounded_references": [
                _ref_view(r) for r in (_attr(audit_raw, "confounded_references", ()) or ())],
            "external_references": [
                _ref_view(r) for r in (_attr(audit_raw, "external_references", ()) or ())],
            "excluded_holdout_ids": [str(x) for x in (_attr(audit_raw, "excluded_holdout_ids", ()) or ())],
        }

    observation_rows = []
    for split, sequence in (("train", training), ("holdout", holdout)):
        for o in sequence:
            observation_rows.append({
                "observation_id": str(getattr(o, "observation_id", "")),
                "split": split,
                "observable_name": str(getattr(o, "observable_name", "")),
                "operating_point": _point_items(model, getattr(o, "operating_point", None)),
                "measured": _iv_view(getattr(o, "measured_interval", None)),
                "unit": str(getattr(o, "unit", "")),
                "evidence_tier": str(getattr(o, "evidence_tier", "")),
                "evidence_strength": str(getattr(o, "evidence_strength", "")),
                "blank_verified": bool(getattr(o, "blank_verified", False)),
                "batch_id": str(getattr(o, "batch_id", "")),
                "source": str(getattr(o, "source", "")),
                "conditions_meta": {str(k): str(v) for k, v in
                                    dict(getattr(o, "conditions_meta", {}) or {}).items()},
            })

    # Operating-window optimization
    opt_raw = result.get("optimization")
    optimization = None
    baseline = None
    comparisons = []
    top_candidate = None
    dominating_count = 0
    explorer = {
        "available": False, "total_rows": 0, "embedded_rows": 0, "truncated": False,
        "max_rows": MAX_EXPLORER_ROWS, "per_page": PAGE_SIZE, "rows": [],
        "categories": {"all": 0, "dominating": 0, "admissible": 0, "kinetic_failure": 0, "rejected": 0},
    }
    screening = {"total": 0, "z3_rejected": 0, "safety_rejected": 0, "unsat_cores": []}
    if opt_raw is not None:
        evaluations = tuple(_attr(opt_raw, "evaluations", ()) or ())
        dominating = tuple(_attr(opt_raw, "dominating_candidates", ()) or ())
        kinetic = tuple(_attr(opt_raw, "kinetic_failure_controls", ()) or ())
        hardware = tuple(_attr(opt_raw, "hardware_infeasible_controls", ()) or ())
        dominating_count = len(dominating)
        dom_ids = {id(e) for e in dominating}
        kin_ids = {id(e) for e in kinetic}
        categories = {"all": 0, "dominating": 0, "admissible": 0, "kinetic_failure": 0, "rejected": 0}
        rows = []
        for index, evaluation in enumerate(evaluations):
            admissible = bool(_attr(evaluation, "admissible", False))
            is_dominating = id(evaluation) in dom_ids
            is_kinetic_failure = id(evaluation) in kin_ids
            violations = tuple(_attr(evaluation, "safety_violations", ()) or ())
            unsat = tuple(_attr(evaluation, "unsat_core", ()) or ())
            is_rejected = bool(unsat or violations or not admissible)
            if is_dominating:
                categories["dominating"] += 1
            if admissible:
                categories["admissible"] += 1
            if is_kinetic_failure:
                categories["kinetic_failure"] += 1
            if is_rejected:
                categories["rejected"] += 1
            rows.append((index, evaluation, is_dominating, is_kinetic_failure, is_rejected))
        total_rows = len(rows)
        categories["dominating"] = len(dominating)
        categories["kinetic_failure"] = len(kinetic)
        categories["rejected"] = len(hardware)
        categories["all"] = total_rows
        if total_rows > MAX_EXPLORER_ROWS:
            priority = [i for i, (_, _, is_dom, is_kin, _) in enumerate(rows) if is_dom or is_kin]
            priority += [i for i, (_, _, is_dom, is_kin, is_rej) in enumerate(rows)
                         if is_rej and not (is_dom or is_kin)]
            chosen = set(priority[:MAX_EXPLORER_ROWS])
            for i in range(total_rows):
                if len(chosen) >= MAX_EXPLORER_ROWS:
                    break
                chosen.add(i)
            selected = [rows[i] for i in sorted(chosen)]
        else:
            selected = rows
        explorer.update(
            available=True,
            total_rows=total_rows,
            embedded_rows=len(selected),
            truncated=len(selected) < total_rows,
            rows=[_eval_row(model, observable_names, e, i, is_dom, is_kin, is_rej)
                  for i, e, is_dom, is_kin, is_rej in selected],
            categories=dict(categories),
            counts=dict(categories),
        )

        baseline_eval = _attr(opt_raw, "baseline_eval")
        if baseline_eval is not None:
            baseline = {
                "admissible": bool(_attr(baseline_eval, "admissible", False)),
                "point": _point_items(model, _attr(baseline_eval, "operating_point", {})),
                "objective": _iv_view(_attr(baseline_eval, "objective_interval")),
                "safety_violations": [
                    str(x) for x in (_attr(baseline_eval, "safety_violations", ()) or ())],
            }
        ext_refs = [r for r in (audit["external_references"] if audit else ()) if r]
        ext_used = [False] * len(ext_refs)
        ext_cursor = 0

        def _interval_key(iv):
            if not isinstance(iv, Mapping):
                return None
            lo, hi = iv.get("lo_exact"), iv.get("hi_exact")
            if lo is None or hi is None:
                return None
            try:
                return (_frac(lo), _frac(hi))
            except (TypeError, ValueError, ZeroDivisionError):
                return None

        top_interval_keys = {}
        if dominating:
            raw_top_intervals = _attr(dominating[0], "intervals", {}) or {}
            if isinstance(raw_top_intervals, Mapping):
                for obs_k, obs_v in raw_top_intervals.items():
                    k_iv = _interval_key(_iv_view(obs_v))
                    if k_iv is not None:
                        top_interval_keys[str(obs_k)] = k_iv

        def _ref_matches(ref_view, reference_id, label, regime_kind, ref_key, cand_key, notes_raw,
                         *, require_label_regime, require_ref_iv, require_notes, require_cand_iv):
            if ref_view.get("reference_id", "") != reference_id:
                return False
            if require_label_regime and (
                    ref_view.get("label", "") != label
                    or ref_view.get("regime_kind", "") != regime_kind):
                return False
            if require_ref_iv:
                matched_key = _interval_key(ref_view.get("measured"))
                if ref_key is None or matched_key is None or matched_key != ref_key:
                    return False
            if require_notes:
                expected_notes = "External comparison only: " + ", ".join(
                    ref_view.get("changed_factors", ()))
                if notes_raw != expected_notes:
                    return False
            if require_cand_iv:
                obs_name = ref_view.get("observable_name", "")
                top_key = top_interval_keys.get(obs_name)
                if cand_key is None or top_key is None or top_key != cand_key:
                    return False
            return True

        def _match_ref_view(reference_id, label, regime_kind, ref_iv, candidate_iv, notes_raw):
            nonlocal ext_cursor
            while ext_cursor < len(ext_refs) and ext_used[ext_cursor]:
                ext_cursor += 1
            ref_key = _interval_key(ref_iv)
            cand_key = _interval_key(candidate_iv)
            has_ext_notes = notes_raw.startswith("External comparison only:")
            has_cand_check = cand_key is not None and bool(top_interval_keys)
            tiers = (
                (True, True, True, True),
                (True, True, False, True),
                (True, True, True, False),
                (True, True, False, False),
                (True, False, False, False),
                (False, False, False, False),
            )
            for req_lr, req_ref, req_notes, req_cand in tiers:
                if req_cand and not has_cand_check:
                    continue
                if req_ref and ref_key is None:
                    continue
                if req_notes and not has_ext_notes:
                    continue
                matches = [
                    index for index, ref_view in enumerate(ext_refs)
                    if not ext_used[index] and _ref_matches(
                        ref_view, reference_id, label, regime_kind, ref_key, cand_key, notes_raw,
                        require_label_regime=req_lr, require_ref_iv=req_ref,
                        require_notes=req_notes, require_cand_iv=req_cand)
                ]
                if not matches:
                    continue
                distinct_units = {
                    (ext_refs[i].get("observable_name", ""), ext_refs[i].get("unit", ""))
                    for i in matches
                }
                if len(distinct_units) == 1:
                    chosen = ext_cursor if ext_cursor in matches else matches[0]
                    ext_used[chosen] = True
                    return ext_refs[chosen], False
                return None, True
            return None, False

        objective_name_view = str(_attr(opt_raw, "objective_name", ""))
        baseline_obj_key = _interval_key(baseline["objective"]) if baseline else None
        internal_baseline_seen = False
        for c in _attr(opt_raw, "external_comparisons", ()) or ():
            regime_kind = str(_attr(c, "regime_kind", ""))
            reference_id = str(_attr(c, "reference_id", ""))
            label = str(_attr(c, "label", ""))
            ref_iv = _iv_view(_attr(c, "reference_interval"))
            candidate_iv = _iv_view(_attr(c, "candidate_interval"))
            notes_raw = str(_attr(c, "notes", ""))
            ref_key = _interval_key(ref_iv)
            is_internal_baseline = (
                not internal_baseline_seen
                and regime_kind == "same_structure_baseline"
                and reference_id == "baseline"
                and label == "Same-structure baseline"
                and not notes_raw.startswith("External comparison only:")
                and (baseline_obj_key is None or ref_key is None or ref_key == baseline_obj_key)
            )
            ambiguous_match = False
            if is_internal_baseline:
                internal_baseline_seen = True
                observable_name = objective_name_view
                unit = observable_units.get(observable_name, "")
            else:
                ref_view, ambiguous_match = _match_ref_view(
                    reference_id, label, regime_kind, ref_iv, candidate_iv, notes_raw)
                if ref_view:
                    observable_name = ref_view["observable_name"]
                    unit = ref_view["unit"]
                else:
                    observable_name = ""
                    unit = ""
            notes = notes_raw
            if candidate_iv is None:
                notes = "No dominating candidate (not compared)"
            if ambiguous_match:
                notes = f"{notes} (ambiguous observable match)" if notes else "Ambiguous observable match"
            comparisons.append({
                "reference_id": reference_id,
                "label": label,
                "regime_kind": regime_kind,
                "is_internal_baseline": is_internal_baseline,
                "ambiguous_match": ambiguous_match,
                "observable_name": observable_name,
                "unit": unit,
                "reference": ref_iv,
                "candidate": candidate_iv,
                "beats_reference": bool(_attr(c, "beats_reference", False)),
                "notes": notes,
            })
        if dominating:
            best = dominating[0]
            top_candidate = {
                "point": _point_items(model, _attr(best, "operating_point", {})),
                "objective": _iv_view(_attr(best, "objective_interval")),
                "paired_gain": _iv_view(_attr(best, "paired_gain_interval")),
                "admissible": bool(_attr(best, "admissible", False)),
            }
        threshold = _attr(opt_raw, "failure_threshold", 0)
        optimization = {
            "objective": {
                "name": str(_attr(opt_raw, "objective_name", "")),
                "failure_observable": str(_attr(opt_raw, "failure_observable", "")),
                "failure_threshold": _bound_text(threshold),
                "dominance_mode": str(_attr(opt_raw, "dominance_mode", "uncoupled")),
            },
            "dominating_count": dominating_count,
            "kinetic_failure_count": len(kinetic),
            "hardware_infeasible_count": len(hardware),
            "evaluation_count": len(evaluations),
        }
        cores = []
        for evaluation in evaluations:
            unsat = tuple(str(x) for x in (_attr(evaluation, "unsat_core", ()) or ()))
            violations = tuple(str(x) for x in (_attr(evaluation, "safety_violations", ()) or ()))
            if unsat:
                screening["z3_rejected"] += 1
                if unsat not in cores:
                    cores.append(unsat)
            if violations:
                screening["safety_rejected"] += 1
        screening["total"] = len(evaluations)
        screening["unsat_cores"] = [list(c) for c in sorted(cores)]

    # Next bench action plan
    plan = []
    for item in result.get("next_calibration_experiments", ()) or ():
        purpose = str(_attr(item, "purpose", "") if not isinstance(item, Mapping)
                      else item.get("purpose", ""))
        point = item.get("operating_point", {}) if isinstance(item, Mapping) else _attr(item, "operating_point", {})
        plan.append({"purpose": purpose, "point": _point_items(model, point)})

    recommended_point = None
    recommended_raw = result.get("recommended_operating_point")
    if isinstance(recommended_raw, Mapping):
        recommended_point = _point_items(model, recommended_raw)

    # Holdout validation
    holdout_lookup = {str(getattr(o, "observation_id", "")): o for o in holdout}
    holdout_rows = []
    holdout_available = "holdout" in result
    for row in result.get("holdout", ()) or ():
        oid = str(_attr(row, "observation_id", ""))
        source = holdout_lookup.get(oid)
        holdout_rows.append({
            "observation_id": oid,
            "observable_name": str(getattr(source, "observable_name", "")) if source else "",
            "unit": str(getattr(source, "unit", "")) if source else "",
            "operating_point": _point_items(model, getattr(source, "operating_point", None)) if source else [],
            "predicted": _iv_view(_attr(row, "predicted_interval")),
            "measured": _iv_view(_attr(row, "measured_interval")),
            "outer_envelope": _iv_view(_attr(row, "outer_envelope")),
            "consistent": bool(_attr(row, "consistent", False)),
        })
    holdout_view = {
        "available": holdout_available,
        "rows": holdout_rows,
        "total": len(holdout_rows),
        "consistent": sum(1 for r in holdout_rows if r["consistent"]),
        "excluded_ids": audit["excluded_holdout_ids"] if audit else [],
    }

    # OED
    oed_raw = result.get("oed")
    oed = None
    if oed_raw is not None:
        gap = _attr(oed_raw, "max_gap", 0)
        recommended_oed = _attr(oed_raw, "recommended_point")
        oed = {
            "observable_name": str(_attr(oed_raw, "observable_name", "")),
            "discriminating": bool(_attr(oed_raw, "discriminating", False)),
            "max_gap": {"exact": _exact(gap), "dec": _dec(gap)},
            "recommended_point": _point_items(model, recommended_oed) if isinstance(recommended_oed, Mapping) else None,
            "interval_a": _iv_view(_attr(oed_raw, "interval_a")),
            "interval_b": _iv_view(_attr(oed_raw, "interval_b")),
            "candidate_ref_ids": [str(x) for x in (_attr(oed_raw, "candidate_ref_ids", ()) or ())],
            "units": [[str(k), str(v)] for k, v in dict(_attr(oed_raw, "units", {}) or {}).items()],
        }

    # Lean certificate
    cert_raw = result.get("certificate")
    if cert_raw is None:
        if feasible is None or feasible["status"] != "feasible":
            lean_reason = "inversion did not produce a feasible set"
            lean_badge = "Lean Certification: Not Run (inversion did not produce a feasible set)"
            lean_detail = ("Inversion did not produce a feasible set, so optimization, holdout validation and "
                           "Lean certification were not run.")
        else:
            lean_reason = "--skip-lean"
            lean_badge = "Lean Certification: Not Run (--skip-lean)"
            lean_detail = ("This run skipped Lean certification. No formal theorem is claimed and no certificate "
                           "file was verified.")
        lean = {
            "run": False, "status": "not_run", "reason": lean_reason,
            "badge": lean_badge, "detail": lean_detail,
            "sub": f"{lean_reason} · no formal certificate",
        }
    else:
        axioms_raw = _attr(cert_raw, "axioms_by_theorem", {}) or {}
        axioms_view = {str(k): sorted(str(a) for a in v) for k, v in dict(axioms_raw).items()}
        required = [str(t) for t in (_attr(cert_raw, "required_theorems", ()) or ())]
        extra = sorted({a for values in axioms_view.values() for a in values} - set(STANDARD_AXIOMS))
        axioms_ok = (set(axioms_view) == set(required)) if required else True
        axioms_ok = axioms_ok and not extra
        lean = {
            "run": True,
            "status": str(_attr(cert_raw, "cert_status", "unknown")),
            "module_prefix": str(_attr(cert_raw, "module_prefix", "")),
            "required_theorems": required,
            "axioms_by_theorem": axioms_view,
            "standard_axioms": list(STANDARD_AXIOMS),
            "extra_axioms": extra,
            "axioms_ok": axioms_ok,
            "lint_warnings": [str(x) for x in (_attr(cert_raw, "lint_warnings", ()) or ())],
            "lean_file_sha256": str(_attr(cert_raw, "lean_file_sha256", "")),
            "system_sha256": str(_attr(cert_raw, "system_sha256", "")),
        }

    # Claim scope and FormalChemLab round-trip
    lab_raw = result.get("lab")
    claim_scope = None
    if isinstance(lab_raw, Mapping):
        system_ref = lab_raw.get("system_ref")
        if isinstance(system_ref, Mapping):
            claim_scope = system_ref.get("claim_scope")
    if not claim_scope:
        claim_scope = "not_emitted"

    roundtrip = None
    rt_raw = result.get("roundtrip")
    if isinstance(rt_raw, Mapping):
        pair_raw = rt_raw.get("pair")
        pair = None
        if isinstance(pair_raw, Mapping):
            evidence_ref = pair_raw.get("evidence_ref")
            pair = {
                "pair_id": str(pair_raw.get("pair_id", "") or ""),
                "status": str(pair_raw.get("status", "") or ""),
                "doi": str(evidence_ref.get("doi", "") or "") if isinstance(evidence_ref, Mapping) else "",
            }
        ing_raw = rt_raw.get("ingestion")
        ingestion = None
        if isinstance(ing_raw, Mapping):
            ingestion = {
                "falsified_pairs": [str(x) for x in (ing_raw.get("falsified_pairs", ()) or ())],
                "evidence_gap_pairs": [str(x) for x in (ing_raw.get("evidence_gap_pairs", ()) or ())],
                "not_checked_pairs": [str(x) for x in (ing_raw.get("not_checked_pairs", ()) or ())],
                "has_blocking_falsification": bool(ing_raw.get("has_blocking_falsification", False)),
                "certificates_untouched": bool(ing_raw.get("certificates_untouched", False)),
            }
        records = rt_raw.get("records")
        roundtrip = {
            "status": str(rt_raw.get("status", "unknown")),
            "reason": str(rt_raw.get("reason", "") or ""),
            "live": bool(rt_raw.get("live")) if "live" in rt_raw else None,
            "pair": pair,
            "ingestion": ingestion,
            "record_count": len(records) if isinstance(records, (list, tuple)) else None,
            "has_protocol": bool(rt_raw.get("protocol")),
            "has_certificate": bool(rt_raw.get("certificate")),
        }
        roundtrip["pair_badge"] = _pair_badge(roundtrip)

    # Verdict
    feasible_status = feasible["status"] if feasible else None
    raw_status = result.get("recommendation_status")
    evidence_stage = str(result.get("evidence_stage", "")) if result.get("evidence_stage") else "not_reached"
    if feasible is None:
        status = "no_inversion_result"
        label, tone = "No Inversion Result", "info"
        headline = "No feasible parameter set or optimization result was produced."
        explanation = "The result mapping contains no feasible_set entry."
    elif feasible_status != "feasible":
        status = feasible_status
        if feasible_status == "falsified":
            label, tone = "Falsified: Empty Parameter Set", "bad"
            headline = "Parameter inversion falsified every rational box in the prior."
            objects = ", ".join(feasible["falsified_object"] or []) or "model_structure, discrepancy_delta, prior_box"
            explanation = (
                f"SIVIA pruned all {feasible['pruned_count']} candidate boxes "
                f"(stop_reason={feasible['stop_reason']}, boundary boxes={feasible['boundary_count']}, "
                f"max depth={feasible['max_depth_reached']}) with zero inner and zero boundary boxes. "
                f"The falsified object is: {objects}. Optimization, holdout validation and certification "
                f"were not run.")
        else:
            label, tone = "Indeterminate: No Fully-Enclosed Inner Box", "warn"
            headline = "Parameter inversion reached its stop condition with boundary boxes only."
            explanation = (
                f"SIVIA produced {feasible['inner_count']} fully-enclosed inner boxes and "
                f"{feasible['boundary_count']} unresolved boundary boxes "
                f"(stop_reason={feasible['stop_reason']}, max depth={feasible['max_depth_reached']}, "
                f"pruned {feasible['pruned_volume_ratio']['pct']} of prior volume). Without an inner box the "
                f"feasible set is indeterminate, so optimization, holdout validation and certification were not run.")
    elif optimization is None:
        status = "inversion_feasible_only"
        label, tone = "Inversion Feasible; Optimization Not Run", "info"
        headline = "A feasible parameter set exists, but no operating-window optimization was reported."
        explanation = "The result mapping contains feasible_set but no optimization entry."
    else:
        status = str(raw_status) if raw_status else "unknown"
        label, tone = _STATUS_META.get(status, (f"Status: {status}", "info"))
        mode = optimization["objective"]["dominance_mode"]
        objective_name = optimization["objective"]["name"]
        if status == "certified_recommendation":
            headline = "Recommendation released for the certified dominating operating window."
            explanation = (
                f"All evidence gates passed (evidence_stage={evidence_stage}), a dominating operating window was "
                f"found for {objective_name}, and the formal Lean v4.36.0 certificate is verified.")
        elif status == "blocked_pending_lean_certification":
            headline = "Wet-lab evidence passed; formal Lean v4.36.0 certification has not been run."
            explanation = (
                f"The evidence stage is {evidence_stage}: local replicate calibration, blank verification, "
                f"an independent local holdout and zero unresolved model assumptions all passed, and a dominating "
                f"operating window exists. This run used --skip-lean, so the formal recommendation is held. "
                f"Re-run without --skip-lean with CHEMLIB_ROOT pointing at Lean v4.36.0 to certify and release it.")
        elif status == "blocked_holdout_mismatch":
            mismatched = [r["observation_id"] for r in holdout_rows if not r["consistent"]]
            headline = "Out-of-sample holdout check failed; recommendation withheld."
            detail = (f" Inconsistent holdout IDs: {', '.join(mismatched)}." if mismatched else "")
            explanation = (
                f"At least one in-regime holdout observation is inconsistent with the outer parameter cover plus "
                f"discrepancy bound (evidence_stage={evidence_stage}).{detail}")
        elif status == "blocked_pending_local_validation":
            headline = "Recommendation withheld until local calibration evidence qualifies."
            if evidence_stage == "literature_only":
                explanation = (
                    "All training observations are literature-only (evidence_tier=literature). Local replicate "
                    "calibration with blank verification and an independent local holdout batch are required "
                    "before a recommendation is released.")
            elif evidence_stage == "needs_local_calibration":
                reasons = []
                if training:
                    qualified = any(
                        getattr(o, "evidence_tier", "") == "wet_lab_local"
                        and getattr(o, "evidence_strength", "") == "replicate_measured"
                        and bool(getattr(o, "blank_verified", False)) for o in training)
                    training_batches = {getattr(o, "batch_id", "") for o in training
                                        if getattr(o, "batch_id", "")}
                    excluded_holdout_ids = set(audit["excluded_holdout_ids"]) if audit else set()
                    in_regime_holdout = [o for o in holdout
                                         if str(getattr(o, "observation_id", "")) not in excluded_holdout_ids]
                    independent = any(
                        getattr(o, "evidence_tier", "") == "wet_lab_local"
                        and bool(getattr(o, "batch_id", ""))
                        and getattr(o, "batch_id", "") not in training_batches for o in in_regime_holdout)
                    if not qualified:
                        reasons.append("no qualified local replicate calibration with blank verification in training")
                    if not independent:
                        reasons.append("no independent local holdout batch")
                else:
                    reasons.append("qualified local calibration or independent holdout evidence is missing")
                if model_view["unmodeled_gaps"]:
                    reasons.append(f"{len(model_view['unmodeled_gaps'])} unmodeled gap(s) remain unresolved")
                if model_view["default_fallbacks"]:
                    reasons.append("default fallback declarations are present")
                if model_view["dropped_declarations"]:
                    reasons.append("dropped declarations are present")
                if not reasons:
                    reasons.append("local calibration qualification or independent holdout evidence is incomplete")
                explanation = (
                    "Evidence gates are not satisfied: " + "; ".join(reasons) + ". "
                    "The next bench action plan lists the calibration experiments that close these gaps.")
            else:
                explanation = f"Recommendation is withheld (evidence_stage={evidence_stage})."
        elif status == "blocked_no_dominating_candidate":
            headline = "No admissible candidate satisfies the dominance criterion within any configured extra_min_bounds."
            if mode == "paired":
                explanation = (
                    "All evidence gates passed, but no admissible operating point satisfied both the paired "
                    "dominance criterion (strictly positive paired gain over the shared parameter cover with "
                    "independent worst-case discrepancy) and any configured extra_min_bounds. Baseline objective "
                    f"interval for {objective_name}: "
                    f"{baseline['objective']['range'] if baseline and baseline['objective'] else 'n/a'}.")
            else:
                explanation = (
                    "All evidence gates passed, but no admissible operating point satisfied both the uncoupled "
                    "dominance criterion (objective lower bound above the baseline upper bound) and any configured "
                    f"extra_min_bounds. Baseline objective interval for {objective_name}: "
                    f"{baseline['objective']['range'] if baseline and baseline['objective'] else 'n/a'}.")
        else:
            headline = "Recommendation status was not reported by the workflow."
            explanation = "No known recommendation_status value is present in the result mapping."

    verdict = {
        "status": status,
        "label": label,
        "tone": tone if tone in _VALID_TONES else "info",
        "headline": headline,
        "explanation": explanation,
        "evidence_stage": evidence_stage,
        "claim_scope": str(claim_scope),
        "dominance_mode": optimization["objective"]["dominance_mode"] if optimization else "not_reached",
    }

    # KPI tiles
    if feasible:
        pruned_value = feasible["pruned_volume_ratio"]["pct"] if feasible["pruned_volume_ratio"] else "n/a"
        inner_pct = feasible["inner_volume_ratio"]["pct"] if feasible["inner_volume_ratio"] else "n/a"
        outer_pct = feasible["outer_volume_ratio"]["pct"] if feasible["outer_volume_ratio"] else "n/a"
        kpi_sivia = {"label": "SIVIA volume pruned", "value": pruned_value,
                     "sub": f"inner {inner_pct} · outer cover {outer_pct}"}
    else:
        kpi_sivia = {"label": "SIVIA volume pruned", "value": "—", "sub": "no inversion result"}
    kpi_dom = {
        "label": "Dominating candidates",
        "value": str(dominating_count) if optimization else "—",
        "sub": (f"{verdict['dominance_mode']} dominance" if optimization else "optimization not run"),
    }
    kpi_holdout = {
        "label": "Holdout consistency",
        "value": (f"{holdout_view['consistent']}/{holdout_view['total']}"
                  if holdout_view["available"] else "—"),
        "sub": "necessary condition only" if holdout_view["available"] else "holdout not evaluated",
    }
    if lean["run"]:
        lean_short = "Verified" if lean["status"] == "certificate_verified" else lean["status"]
        lean_sub = (f"3-axiom audit: {'pass' if lean['axioms_ok'] else 'review'} · "
                    f"lint warnings: {len(lean['lint_warnings'])}")
    else:
        lean_short = "Not Run"
        lean_sub = lean.get("sub") or "--skip-lean · no formal certificate"
    kpi_lean = {"label": "Lean certification", "value": lean_short, "sub": lean_sub}
    kpis = [kpi_sivia, kpi_dom, kpi_holdout, kpi_lean]

    # Parameter prior vs posterior hull bars
    hull_map = feasible["outer_hull"] if feasible else {}
    parameter_hulls = []
    for p in parameters:
        prior = p["prior"]
        posterior = hull_map.get(p["name"]) if isinstance(hull_map, Mapping) else None
        entry = {"name": p["name"], "unit": p["unit"], "prior": prior, "posterior": posterior,
                 "left_pct": 0.0, "width_pct": 0.0, "retained_pct": None}
        if prior and posterior:
            p_lo, p_hi = _frac(prior["lo_exact"]), _frac(prior["hi_exact"])
            q_lo, q_hi = _frac(posterior["lo_exact"]), _frac(posterior["hi_exact"])
            if p_hi > p_lo:
                span = p_hi - p_lo
                left = (max(q_lo, p_lo) - p_lo) / span
                width = (min(q_hi, p_hi) - max(q_lo, p_lo)) / span
                retained = (q_hi - q_lo) / span
                entry["left_pct"] = round(max(0.0, min(100.0, float(left) * 100)), 2)
                entry["width_pct"] = round(max(0.0, min(100.0, float(width) * 100)), 2)
                entry["retained_pct"] = f"{float(retained) * 100:.1f}%"
            else:
                entry["left_pct"], entry["width_pct"] = 0.0, 100.0
                entry["retained_pct"] = "100.0%" if q_hi == q_lo else "n/a"
        parameter_hulls.append(entry)

    # Interval chart rows, grouped by (observable, unit)
    chart_groups = []
    chart_group_map = {}
    chart_notes = []

    def _chart_group(observable_name, unit):
        key = (observable_name, unit)
        group = chart_group_map.get(key)
        if group is None:
            label = f"{observable_name} ({unit})" if observable_name else (unit or "Observable")
            group = {
                "observable_name": observable_name,
                "unit": unit,
                "label": label,
                "candidate_row": None,
                "baseline_row": None,
                "reference_rows": [],
            }
            chart_group_map[key] = group
            chart_groups.append(group)
        return group

    if optimization:
        objective_name_chart = optimization["objective"]["name"]
        objective_unit_chart = observable_units.get(objective_name_chart, "")
        objective_group = _chart_group(objective_name_chart, objective_unit_chart)
        baseline_cmp = next((c for c in comparisons if c["is_internal_baseline"]), None)
        baseline_iv = (baseline_cmp["reference"] if baseline_cmp and baseline_cmp["reference"]
                       else (baseline["objective"] if baseline else None))
        label_c = ("Recommended operating point" if status == "certified_recommendation"
                   else "Top diagnostic candidate")
        if top_candidate and top_candidate["objective"]:
            if optimization["objective"]["dominance_mode"] == "paired":
                gain = top_candidate["paired_gain"]
                if gain:
                    positive = gain["lo_sign"] > 0
                    tag = f"paired gain [{gain['lo_dec']}, {gain['hi_dec']}]"
                    tag_tone = "ok" if positive else "warn"
                else:
                    tag, tag_tone = "paired gain not evaluated", "warn"
            else:
                tag, tag_tone = "uncoupled dominance over baseline", "neutral"
            objective_group["candidate_row"] = {
                "label": label_c, "iv": top_candidate["objective"], "color": "#2563eb",
                "tag": tag, "tag_tone": tag_tone,
            }
        else:
            chart_notes.append("No dominating candidate is available to plot above the baseline.")
        if baseline_iv:
            tag = baseline_cmp["notes"] if baseline_cmp and baseline_cmp["notes"] else "same-structure baseline"
            objective_group["baseline_row"] = {
                "label": "Same-structure baseline", "iv": baseline_iv, "color": "#64748b",
                "tag": tag, "tag_tone": "neutral",
            }
        for cmp_idx, c in enumerate(comparisons):
            if c["is_internal_baseline"]:
                continue
            if c.get("ambiguous_match") or not c["observable_name"]:
                group_label = (f"{c['label']} — ambiguous observable match"
                               if c.get("ambiguous_match")
                               else f"{c['label']} — unmatched observable")
                group = {
                    "observable_name": "",
                    "unit": "",
                    "label": group_label,
                    "candidate_row": None,
                    "baseline_row": None,
                    "reference_rows": [],
                }
                chart_groups.append(group)
                if c.get("ambiguous_match"):
                    chart_notes.append(
                        f"Comparison '{c['label']}' ({c['reference_id']}) matched multiple observables "
                        "(ambiguous observable match); plotted separately.")
            else:
                group = _chart_group(c["observable_name"], c["unit"])
            if c["candidate"] and group["candidate_row"] is None:
                group["candidate_row"] = {
                    "label": label_c, "iv": c["candidate"], "color": "#2563eb",
                    "tag": "Top candidate interval", "tag_tone": "info",
                }
            if c["reference"]:
                ref_tag = (f"{c['regime_kind']} · ambiguous observable match"
                           if c.get("ambiguous_match") else c["regime_kind"])
                group["reference_rows"].append({
                    "label": c["label"] + " (reference)", "iv": c["reference"], "color": "#dc2626",
                    "tag": ref_tag, "tag_tone": "warn" if c.get("ambiguous_match") else "neutral",
                })
            elif c["candidate"] is None:
                chart_notes.append(
                    f"No dominating candidate interval is available to compare against {c['label']}.")
    rendered_groups = []
    for group in chart_groups:
        rows = []
        if group["candidate_row"] is not None:
            rows.append(group["candidate_row"])
        if group["baseline_row"] is not None:
            rows.append(group["baseline_row"])
        rows.extend(group["reference_rows"])
        if rows:
            rendered_groups.append({
                "observable_name": group["observable_name"],
                "unit": group["unit"],
                "label": group["label"],
                "rows": rows,
            })
    chart = {"groups": rendered_groups, "notes": chart_notes, "available": bool(rendered_groups)}

    return {
        "title": title,
        "model": model_view,
        "feasible": feasible,
        "audit": audit,
        "observations": observation_rows,
        "optimization": optimization,
        "baseline": baseline,
        "comparisons": comparisons,
        "top_candidate": top_candidate,
        "dominating_count": dominating_count,
        "plan": plan,
        "recommended_point": recommended_point,
        "holdout": holdout_view,
        "oed": oed,
        "lean": lean,
        "screening": screening,
        "roundtrip": roundtrip,
        "monotonic_note": monotonic_note,
        "parameter_hulls": parameter_hulls,
        "verdict": verdict,
        "kpis": kpis,
        "chart": chart,
        "explorer": explorer,
    }


# ---------------------------------------------------------------------------
# HTML rendering
# ---------------------------------------------------------------------------

def _esc(text):
    return html.escape(str(text), quote=True)


def _tone(tone):
    return tone if tone in _VALID_TONES else "neutral"


def _badge(text, tone):
    return f'<span class="badge {_tone(tone)}">{_esc(text)}</span>'


_STYLE = """
:root {
  --bg: #f8f9fa;
  --card: #ffffff;
  --line: #e2e8f0;
  --ink: #0f172a;
  --muted: #475569;
  --faint: #64748b;
  --ok: #059669;
  --ok-ink: #047857;
  --warn: #d97706;
  --warn-ink: #b45309;
  --bad: #dc2626;
  --bad-ink: #b91c1c;
  --info: #2563eb;
  --info-ink: #1d4ed8;
  --sans: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  --mono: ui-monospace, SFMono-Regular, Menlo, monospace;
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: var(--sans);
  font-size: 14px;
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
}
.page { max-width: 1180px; margin: 0 auto; padding: 28px 22px 56px; }
.masthead { margin-bottom: 20px; }
.eyebrow { font-size: 11px; letter-spacing: 0.12em; text-transform: uppercase; color: var(--faint); font-weight: 600; }
.masthead h1 { margin: 4px 0 6px; font-size: 27px; line-height: 1.2; letter-spacing: -0.01em; }
.masthead .subtitle { color: var(--muted); font-size: 13px; margin: 0; }
.toc { display: flex; flex-wrap: wrap; gap: 6px 14px; margin-top: 12px; font-size: 12.5px; }
.toc a { color: var(--info-ink); text-decoration: none; border-bottom: 1px solid transparent; }
.toc a:hover { border-bottom-color: var(--info-ink); }
.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 20px 24px;
  margin-bottom: 20px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
.card h2 { margin: 0 0 4px; font-size: 17px; letter-spacing: -0.005em; }
.card h3 { margin: 0 0 6px; font-size: 14px; }
.card .lede { margin: 0 0 14px; color: var(--muted); font-size: 13px; }
.verdict { border-left: 6px solid var(--line); }
.verdict.ok { border-left-color: var(--ok); }
.verdict.warn { border-left-color: var(--warn); }
.verdict.bad { border-left-color: var(--bad); }
.verdict.info { border-left-color: var(--info); }
.verdict-head { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 10px; }
.verdict h2 { font-size: 19px; margin: 2px 0 6px; }
.verdict p { margin: 0; color: #1e293b; max-width: 950px; }
.badge {
  display: inline-flex; align-items: center;
  padding: 4px 11px; border-radius: 999px;
  font-size: 12px; font-weight: 600; letter-spacing: 0.01em;
  border: 1px solid transparent; white-space: nowrap;
}
.badge.ok { background: #ecfdf5; color: var(--ok-ink); border-color: #a7f3d0; }
.badge.warn { background: #fffbeb; color: var(--warn-ink); border-color: #fde68a; }
.badge.bad { background: #fef2f2; color: var(--bad-ink); border-color: #fecaca; }
.badge.info { background: #eff6ff; color: var(--info-ink); border-color: #bfdbfe; }
.badge.neutral { background: #f1f5f9; color: var(--muted); border-color: var(--line); }
.chip {
  display: inline-block; padding: 2px 8px; border-radius: 6px;
  background: #f1f5f9; border: 1px solid var(--line); color: #334155;
  font-size: 12px;
}
.chips { display: flex; flex-wrap: wrap; gap: 5px; }
.kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-top: 18px; }
.kpi { border: 1px solid var(--line); border-radius: 8px; padding: 12px 14px; background: #fbfcfd; }
.kpi-label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--faint); font-weight: 600; }
.kpi-value { font-size: 25px; font-weight: 650; line-height: 1.25; margin-top: 2px; font-variant-numeric: tabular-nums; }
.kpi-sub { font-size: 12px; color: var(--faint); }
.mono { font-family: var(--mono); font-variant-numeric: tabular-nums; }
.muted { color: var(--faint); }
.section-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
.step-card {
  display: flex; gap: 14px; align-items: flex-start;
  border: 1px solid var(--line); border-radius: 8px; padding: 14px 16px; margin-bottom: 10px; background: #fbfcfd;
}
.step-num {
  flex: 0 0 auto; width: 28px; height: 28px; border-radius: 999px;
  background: var(--info); color: #fff; font-weight: 700; font-size: 13px;
  display: flex; align-items: center; justify-content: center;
}
.step-body { flex: 1 1 auto; min-width: 0; }
.step-body h3 { margin: 2px 0 8px; font-size: 14px; }
.kv-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 6px 16px; }
.kv-item { display: flex; justify-content: space-between; gap: 8px; border-bottom: 1px dotted var(--line); padding: 3px 0; font-size: 12.5px; }
.kv-key { color: var(--faint); }
.notice { padding: 11px 14px; border-radius: 8px; font-size: 13px; margin: 8px 0; }
.notice.warn { background: #fffbeb; border: 1px solid #fde68a; color: #92400e; }
.notice.info { background: #eff6ff; border: 1px solid #bfdbfe; color: #1e40af; }
.notice.ok { background: #ecfdf5; border: 1px solid #a7f3d0; color: #065f46; }
.notice.bad { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; }
.chart-wrap { overflow-x: auto; }
svg.chart { width: 100%; height: auto; display: block; min-width: 680px; }
.chart-legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: var(--muted); margin-top: 8px; }
.swatch { display: inline-block; width: 11px; height: 11px; border-radius: 3px; margin-right: 5px; vertical-align: -1px; }
.explorer-controls { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between; margin: 10px 0 12px; }
.pills { display: flex; flex-wrap: wrap; gap: 6px; }
.pill {
  border: 1px solid #cbd5e1; background: #fff; color: #334155; border-radius: 999px;
  padding: 4px 12px; font-size: 12.5px; cursor: pointer; font-family: var(--sans);
}
.pill:hover { background: #f1f5f9; }
.pill.active { background: var(--ink); color: #fff; border-color: var(--ink); }
.search {
  border: 1px solid #cbd5e1; border-radius: 8px; padding: 7px 10px; font-size: 13px;
  font-family: var(--sans); width: 320px; max-width: 100%; color: var(--ink); background: #fff;
}
.search:focus { outline: 2px solid #bfdbfe; border-color: var(--info); }
.table-wrap { overflow-x: auto; border: 1px solid var(--line); border-radius: 8px; }
.data-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.data-table th {
  text-align: left; font-size: 11px; letter-spacing: 0.06em; text-transform: uppercase;
  color: #475569; background: #f8fafc; padding: 8px 10px; border-bottom: 1px solid #cbd5e1;
  white-space: nowrap; position: sticky; top: 0; z-index: 1;
}
.data-table td { padding: 7px 10px; border-bottom: 1px solid var(--line); vertical-align: top; }
.data-table tbody tr:last-child td { border-bottom: none; }
.data-table tbody tr:hover { background: #f8fafc; }
.sort-btn {
  border: none; background: none; padding: 0; margin: 0; cursor: pointer;
  font: inherit; color: inherit; text-transform: inherit; letter-spacing: inherit; font-weight: 700;
}
.sort-btn:hover { color: var(--info-ink); }
.obs-line { white-space: nowrap; }
.obs-name { color: var(--muted); }
.obs-val { color: var(--ink); }
.mono.pos { color: var(--ok-ink); font-weight: 600; }
.mono.neg { color: var(--warn-ink); }
.flag-bad { color: var(--bad-ink); font-size: 12px; }
.empty { text-align: center; color: var(--faint); padding: 22px 10px; }
.pager { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 10px; flex-wrap: wrap; }
.btn {
  border: 1px solid #cbd5e1; background: #fff; color: var(--ink); border-radius: 7px;
  padding: 5px 12px; font-size: 12.5px; cursor: pointer; font-family: var(--sans);
}
.btn:hover:not(:disabled) { background: #f1f5f9; }
.btn:disabled { opacity: 0.45; cursor: default; }
.page-info { font-size: 12.5px; color: var(--muted); font-variant-numeric: tabular-nums; }
.split-bar { display: flex; height: 14px; border-radius: 999px; overflow: hidden; background: #e2e8f0; margin: 8px 0 6px; }
.split-bar .seg-inner { background: var(--ok); }
.split-bar .seg-boundary { background: var(--warn); }
.split-bar .seg-pruned { background: #cbd5e1; }
.split-legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: var(--muted); }
.range-row { display: grid; grid-template-columns: 150px minmax(0, 1fr) 230px; gap: 12px; align-items: center; margin: 7px 0; }
.range-name { font-size: 12.5px; font-weight: 600; }
.range-name .unit { font-weight: 400; color: var(--faint); }
.range-track { position: relative; height: 16px; background: #f1f5f9; border-radius: 4px; border: 1px solid var(--line); }
.range-prior { position: absolute; top: 2px; bottom: 2px; left: 0; right: 0; background: #cbd5e1; border-radius: 3px; }
.range-post { position: absolute; top: 2px; bottom: 2px; background: var(--info); border-radius: 3px; min-width: 2px; }
.range-text { font-size: 12px; color: var(--muted); font-family: var(--mono); }
.grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; }
.subhead { font-size: 12px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--faint); font-weight: 700; margin: 16px 0 6px; }
.subhead:first-child { margin-top: 0; }
.plain-list { margin: 4px 0 8px; padding-left: 20px; }
.plain-list li { margin: 2px 0; }
.axiom-list { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0; }
.stat-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 8px 16px; margin: 8px 0; }
.stat { display: flex; flex-direction: column; border-bottom: 1px dotted var(--line); padding: 4px 0; }
.stat-label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--faint); font-weight: 600; }
.stat-value { font-size: 13px; }
.sha { word-break: break-all; font-family: var(--mono); font-size: 12px; }
footer.foot { color: var(--faint); font-size: 12px; text-align: center; margin-top: 26px; }
@media (max-width: 860px) {
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .grid-2 { grid-template-columns: 1fr; }
  .range-row { grid-template-columns: 1fr; gap: 4px; }
}
@media print {
  body { background: #fff; }
  .card { box-shadow: none; break-inside: avoid; }
  .toc, .pager, .explorer-controls { display: none; }
}
""".strip()

_SCRIPT = r"""
(function () {
  "use strict";
  var node = document.getElementById("fcg-report-data");
  if (!node) { return; }
  var data;
  try { data = JSON.parse(node.textContent || ""); } catch (err) { return; }
  var ex = data && data.explorer;
  if (!ex || !ex.available) { return; }
  var rows = Array.isArray(ex.rows) ? ex.rows : [];
  var perPage = ex.per_page || 50;
  var state = { filter: "all", query: "", sort: "none", page: 0 };
  var labels = { all: "All", dominating: "Dominating", admissible: "Admissible",
                 kinetic_failure: "Kinetic Failures", rejected: "Rejected" };
  var order = ["all", "dominating", "admissible", "kinetic_failure", "rejected"];
  var body = document.getElementById("fcg-eval-body");
  var pills = document.getElementById("fcg-filter-pills");
  var search = document.getElementById("fcg-search");
  var sortBtn = document.getElementById("fcg-sort-objective");
  var sortMark = document.getElementById("fcg-sort-mark");
  var prevBtn = document.getElementById("fcg-prev");
  var nextBtn = document.getElementById("fcg-next");
  var pageInfo = document.getElementById("fcg-page-info");
  if (!body || !pills) { return; }
  var sortHeader = sortBtn ? sortBtn.closest("th") : null;

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) { n.className = cls; }
    if (text !== undefined && text !== null) { n.textContent = String(text); }
    return n;
  }

  function counts() {
    var source = ex.counts || ex.categories;
    var c = { all: rows.length, dominating: 0, admissible: 0, kinetic_failure: 0, rejected: 0 };
    if (source) {
      for (var key in c) {
        if (Object.prototype.hasOwnProperty.call(source, key)) { c[key] = source[key]; }
      }
      return c;
    }
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      if (r.is_dominating) { c.dominating += 1; }
      if (r.is_admissible) { c.admissible += 1; }
      if (r.is_kinetic_failure) { c.kinetic_failure += 1; }
      if (r.is_rejected) { c.rejected += 1; }
    }
    return c;
  }

  function renderPills() {
    var c = counts();
    while (pills.firstChild) { pills.removeChild(pills.firstChild); }
    order.forEach(function (key) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pill" + (state.filter === key ? " active" : "");
      btn.setAttribute("aria-pressed", state.filter === key ? "true" : "false");
      btn.textContent = labels[key] + " (" + c[key] + ")";
      btn.addEventListener("click", function () {
        state.filter = key;
        state.page = 0;
        renderPills();
        render();
      });
      pills.appendChild(btn);
    });
  }

  function matchesFilter(r, key) {
    if (key === "all") { return true; }
    if (key === "dominating") { return !!r.is_dominating; }
    if (key === "admissible") { return !!r.is_admissible; }
    if (key === "kinetic_failure") { return !!r.is_kinetic_failure; }
    if (key === "rejected") { return !!r.is_rejected; }
    return r.category === key;
  }

  function filtered() {
    var q = state.query.trim().toLowerCase();
    var out = [];
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      if (!matchesFilter(r, state.filter)) { continue; }
      if (q && r.search.indexOf(q) === -1) { continue; }
      out.push(r);
    }
    if (state.sort === "desc" || state.sort === "asc") {
      out.sort(function (a, b) {
        var av = a.objective ? a.objective.lo_num : null;
        var bv = b.objective ? b.objective.lo_num : null;
        if (av === null && bv === null) { return a.index - b.index; }
        if (av === null) { return 1; }
        if (bv === null) { return -1; }
        if (av === bv) { return a.index - b.index; }
        return state.sort === "desc" ? bv - av : av - bv;
      });
    }
    return out;
  }

  function intervalCell(iv, cls) {
    var span = el("span", "mono" + (cls ? " " + cls : ""), iv.range);
    span.title = "Exact: [" + iv.lo_exact + ", " + iv.hi_exact + "]";
    return span;
  }

  function renderRow(r) {
    var tr = document.createElement("tr");
    tr.appendChild(el("td", "mono muted", "#" + (r.index + 1)));
    var tdStatus = el("td");
    var badges = (r.badges && r.badges.length) ? r.badges
      : [{ text: r.status_label, tone: r.status_tone }];
    badges.forEach(function (b) {
      var badge = el("span", "badge " + b.tone, b.text);
      badge.style.margin = "1px 4px 1px 0";
      tdStatus.appendChild(badge);
    });
    tr.appendChild(tdStatus);
    var tdPoint = el("td");
    var chips = el("div", "chips");
    (r.point || []).forEach(function (p) {
      var chip = el("span", "chip mono", p.key + "=" + p.dec);
      chip.title = p.key + " = " + p.exact;
      chips.appendChild(chip);
    });
    tdPoint.appendChild(chips);
    tr.appendChild(tdPoint);
    var tdObj = el("td");
    if (r.objective) { tdObj.appendChild(intervalCell(r.objective, "")); }
    else { tdObj.appendChild(el("span", "muted", "—")); }
    tr.appendChild(tdObj);
    var tdObs = el("td");
    (r.intervals || []).forEach(function (pair) {
      var name = pair[0];
      var iv = pair[1];
      if (!iv) { return; }
      var line = el("div", "obs-line");
      line.appendChild(el("span", "obs-name mono", name + ": "));
      line.appendChild(intervalCell(iv, "obs-val"));
      tdObs.appendChild(line);
    });
    if (!tdObs.firstChild) { tdObs.appendChild(el("span", "muted", "—")); }
    tr.appendChild(tdObs);
    var tdGain = el("td");
    if (r.paired_gain) {
      var positive = (typeof r.paired_gain.lo_sign === "number"
        ? r.paired_gain.lo_sign > 0
        : (r.paired_gain.lo_num !== null && r.paired_gain.lo_num > 0));
      tdGain.appendChild(intervalCell(r.paired_gain, positive ? "pos" : "neg"));
    } else {
      tdGain.appendChild(el("span", "muted", "—"));
    }
    tr.appendChild(tdGain);
    var tdFlags = el("td");
    if (r.safety_violations && r.safety_violations.length) {
      tdFlags.appendChild(el("div", "flag-bad", "Safety: " + r.safety_violations.join(", ")));
    }
    if (r.unsat_core && r.unsat_core.length) {
      tdFlags.appendChild(el("div", "flag-bad", "Z3 unsat core: " + r.unsat_core.join(", ")));
    }
    if (!tdFlags.firstChild) { tdFlags.appendChild(el("span", "muted", "—")); }
    tr.appendChild(tdFlags);
    return tr;
  }

  function render() {
    var items = filtered();
    var pages = Math.max(1, Math.ceil(items.length / perPage));
    if (state.page >= pages) { state.page = pages - 1; }
    if (state.page < 0) { state.page = 0; }
    while (body.firstChild) { body.removeChild(body.firstChild); }
    var start = state.page * perPage;
    var slice = items.slice(start, start + perPage);
    if (!slice.length) {
      var emptyRow = document.createElement("tr");
      var emptyCell = el("td", "empty", "No rows match the current filter.");
      emptyCell.colSpan = 7;
      emptyRow.appendChild(emptyCell);
      body.appendChild(emptyRow);
    } else {
      slice.forEach(function (r) { body.appendChild(renderRow(r)); });
    }
    if (pageInfo) {
      pageInfo.textContent = items.length
        ? "Showing " + (start + 1) + "–" + (start + slice.length) + " of " + items.length +
          " rows (page " + (state.page + 1) + " of " + pages + ")"
        : "0 rows";
    }
    if (prevBtn) { prevBtn.disabled = state.page <= 0; }
    if (nextBtn) { nextBtn.disabled = state.page >= pages - 1; }
    if (sortMark) {
      sortMark.textContent = state.sort === "desc" ? "▼" : (state.sort === "asc" ? "▲" : "");
    }
    if (sortHeader) {
      sortHeader.setAttribute("aria-sort",
        state.sort === "desc" ? "descending" : (state.sort === "asc" ? "ascending" : "none"));
    }
  }

  if (search) {
    search.addEventListener("input", function () {
      state.query = search.value;
      state.page = 0;
      render();
    });
  }
  if (sortBtn) {
    sortBtn.addEventListener("click", function () {
      state.sort = state.sort === "desc" ? "asc" : "desc";
      state.page = 0;
      render();
    });
  }
  if (prevBtn) {
    prevBtn.addEventListener("click", function () {
      if (state.page > 0) { state.page -= 1; render(); }
    });
  }
  if (nextBtn) {
    nextBtn.addEventListener("click", function () {
      state.page += 1;
      render();
    });
  }
  renderPills();
  render();
})();
""".strip()


def _clip(text, limit):
    text = str(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _svg_interval_chart(view):
    chart = view["chart"]
    if not chart["available"]:
        notes = "".join(f'<p class="notice info">{_esc(note)}</p>' for note in chart["notes"])
        return '<p class="muted">No objective interval chart is available for this run.</p>' + notes
    width = 960
    plot_left, plot_right = 300, 930
    row_height = 46
    top = 16
    bottom = 56
    sections = []
    for group in chart["groups"]:
        rows = []
        for row in group["rows"]:
            iv = row["iv"]
            bounds = _bounds({"lower": iv["lo_exact"], "upper": iv["hi_exact"]})
            if bounds is None:
                continue
            rows.append((row, bounds[0], bounds[1]))
        if not rows:
            continue
        height = top + len(rows) * row_height + bottom
        lo = min(item[1] for item in rows)
        hi = max(item[2] for item in rows)
        if lo == hi:
            pad = abs(lo) / 10 if lo != 0 else Fraction(1)
            lo = lo - pad
            hi = hi + pad
        span = hi - lo
        domain_lo = lo - span / 25
        domain_hi = hi + span / 25
        domain_span = domain_hi - domain_lo

        def x_at(value):
            ratio = (value - domain_lo) / domain_span
            return plot_left + float(ratio) * (plot_right - plot_left)

        parts = [
            f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" '
            f'aria-label="{_esc(group["label"])} interval comparison chart">'
        ]
        axis_top = top - 6
        axis_bottom = height - bottom + 2
        for tick_index in range(5):
            tick_value = lo + span * tick_index / 4
            tx = x_at(tick_value)
            parts.append(
                f'<line x1="{tx:.1f}" y1="{axis_top:.1f}" x2="{tx:.1f}" y2="{axis_bottom:.1f}" '
                f'stroke="#e2e8f0" stroke-width="1"/>')
            anchor = "middle"
            label_x = tx
            if tick_index == 0:
                anchor, label_x = "start", plot_left
            elif tick_index == 4:
                anchor, label_x = "end", plot_right
            parts.append(
                f'<text x="{label_x:.1f}" y="{height - 28}" text-anchor="{anchor}" '
                f'font-size="10.5" fill="#64748b">{_esc(_dec(tick_value))}</text>')
        parts.append(
            f'<text x="{(plot_left + plot_right) / 2:.1f}" y="{height - 8}" text-anchor="middle" '
            f'font-size="10.5" fill="#475569">{_esc(group["label"])}</text>')
        for index, (row, lo_value, hi_value) in enumerate(rows):
            y = top + index * row_height
            cy = y + 15
            iv = row["iv"]
            x1 = x_at(lo_value)
            x2 = x_at(hi_value)
            if x2 - x1 < 3:
                x2 = x1 + 3
            tag_color = _TONE_COLORS.get(row["tag_tone"], _TONE_COLORS["neutral"])
            title = (f"{row['label']} · {iv['range']} · "
                     f"exact [{iv['lo_exact']}, {iv['hi_exact']}] · {row['tag']}")
            parts.append("<g>")
            parts.append(f"<title>{_esc(title)}</title>")
            parts.append(
                f'<text x="0" y="{cy}" font-size="12" font-weight="600" fill="#0f172a">'
                f'{_esc(_clip(row["label"], 42))}</text>')
            parts.append(
                f'<text x="0" y="{cy + 15}" font-size="10.5" fill="{tag_color}">'
                f'{_esc(_clip(row["tag"], 48))}</text>')
            parts.append(
                f'<rect x="{x1:.1f}" y="{cy - 11}" width="{x2 - x1:.1f}" height="16" rx="3" '
                f'fill="{row["color"]}" fill-opacity="0.88"/>')
            parts.append("</g>")
        parts.append("</svg>")
        heading = f'<div class="subhead">{_esc(group["label"])}</div>'
        sections.append(f'{heading}<div class="chart-wrap">{"".join(parts)}</div>')
    legend = (
        '<div class="chart-legend">'
        '<span><span class="swatch" style="background:#64748b"></span>Same-structure baseline</span>'
        '<span><span class="swatch" style="background:#2563eb"></span>Top candidate / recommended point</span>'
        '<span><span class="swatch" style="background:#dc2626"></span>External reference ceiling</span>'
        '<span>Hover any bar for exact rational endpoints.</span>'
        '</div>'
    )
    notes = "".join(f'<p class="notice info">{_esc(note)}</p>' for note in chart["notes"])
    return f'{"".join(sections)}{legend}{notes}'


def _html_banner(view):
    verdict = view["verdict"]
    tone = _tone(verdict["tone"])
    chips = [
        f'<span class="chip">evidence stage: {_esc(verdict["evidence_stage"])}</span>',
        f'<span class="chip">claim scope: {_esc(verdict["claim_scope"])}</span>',
        f'<span class="chip">dominance mode: {_esc(verdict["dominance_mode"])}</span>',
    ]
    kpis = "".join(
        f'<div class="kpi"><div class="kpi-label">{_esc(k["label"])}</div>'
        f'<div class="kpi-value">{_esc(k["value"])}</div>'
        f'<div class="kpi-sub">{_esc(k["sub"])}</div></div>'
        for k in view["kpis"])
    return (
        f'<section id="verdict" class="card verdict {tone}">'
        f'<div class="verdict-head">{_badge(verdict["label"], tone)}{"".join(chips)}</div>'
        f'<h2>{_esc(verdict["headline"])}</h2>'
        f'<p>{_esc(verdict["explanation"])}</p>'
        f'<div class="kpi-grid">{kpis}</div>'
        f'</section>'
    )


def _plan_none_message(view):
    status = view["verdict"]["status"]
    feasible = view["feasible"]
    if feasible is None or feasible["status"] != "feasible":
        return "Inversion stopped before calibration planning could run."
    if status == "blocked_pending_lean_certification":
        return ("No wet-lab step is pending: wet-lab evidence already passed. Re-run without --skip-lean "
                "to complete Lean v4.36.0 certification and release the recommendation.")
    if status == "certified_recommendation":
        return "No wet-lab calibration step is pending; the recommended operating point is released above."
    if status == "blocked_no_dominating_candidate":
        return ("No wet-lab calibration step is proposed: no admissible candidate satisfied both the dominance "
                "criterion and any configured extra_min_bounds. Calibrate parameters locally, tighten the prior, "
                "review extra_min_bounds, or extend the candidate grid.")
    return "No wet-lab calibration step is pending for this run."


def _html_bench(view):
    plan = view["plan"]
    if not plan:
        tone = "ok" if view["verdict"]["status"] == "certified_recommendation" else "info"
        return (
            '<section id="bench" class="card"><h2>Next-Step Bench Action Plan</h2>'
            f'<p class="notice {tone}">{_esc(_plan_none_message(view))}</p></section>')
    cards = []
    for number, step in enumerate(plan, 1):
        items = "".join(
            f'<div class="kv-item" title="{_esc(p["key"] + " = " + p["exact"])}">'
            f'<span class="kv-key mono">{_esc(p["key"])}</span>'
            f'<span class="mono">{_esc(p["dec"])}</span></div>'
            for p in step["point"])
        cards.append(
            f'<article class="step-card">'
            f'<div class="step-num">{number}</div>'
            f'<div class="step-body"><h3>{_esc(step["purpose"])}</h3>'
            f'<div class="kv-grid">{items}</div></div></article>')
    return (
        '<section id="bench" class="card"><h2>Next-Step Bench Action Plan</h2>'
        '<p class="lede">Ordered calibration experiments that close the evidence gaps blocking a formal '
        'recommendation. Hover a value for its exact rational form.</p>'
        f'{"".join(cards)}</section>'
    )


def _html_chart(view):
    optimization = view["optimization"]
    if not optimization:
        return ('<section id="chart" class="card"><h2>Objective &amp; External Ceiling Intervals</h2>'
                '<p class="muted">No operating-window optimization result is available for this run.</p>'
                '</section>')
    objective = optimization["objective"]
    mode = objective["dominance_mode"]
    threshold = objective["failure_threshold"]
    threshold_text = (f"{threshold['dec']} (exact {threshold['exact']})" if threshold else "n/a")
    lede = (
        f"Objective observable: {_esc(objective['name'])}. Dominance mode: {_esc(mode)}. "
        f"Kinetic failure control: {_esc(objective['failure_observable'])} &lt; {_esc(threshold_text)}. "
        f"All intervals propagate the declared discrepancy bound.")
    return (
        '<section id="chart" class="card"><h2>Objective &amp; External Ceiling Intervals</h2>'
        f'<p class="lede">{lede}</p>{_svg_interval_chart(view)}</section>')


def _html_explorer(view):
    explorer = view["explorer"]
    if not explorer["available"]:
        return ('<section id="explorer" class="card"><h2>Interactive Operating-Window Explorer</h2>'
                '<p class="muted">No operating-window evaluations are available for this run.</p></section>')
    truncation = ""
    if explorer["truncated"]:
        truncation = (
            f'<p class="notice warn">This run contains {explorer["total_rows"]} evaluations; '
            f'{explorer["embedded_rows"]} rows are embedded in this report (dominating and kinetic-failure '
            f'rows first, then rejected rows). Remaining rows are available in optimization.json.</p>')
    return (
        '<section id="explorer" class="card"><h2>Interactive Operating-Window Explorer</h2>'
        '<p class="lede">Filter, search, sort by objective, and page through every screened operating point. '
        'Hover an interval for its exact rational endpoints.</p>'
        f'{truncation}'
        '<div class="explorer-controls">'
        '<div id="fcg-filter-pills" class="pills" role="group" aria-label="Filter evaluations"></div>'
        '<input id="fcg-search" class="search" type="search" autocomplete="off" '
        'placeholder="Filter by variable, value, status, or constraint ID" aria-label="Search evaluations">'
        '</div>'
        '<div class="table-wrap"><table id="fcg-eval-table" class="data-table">'
        '<thead><tr>'
        '<th scope="col">#</th><th scope="col">Status</th><th scope="col">Operating point</th>'
        '<th scope="col" aria-sort="none"><button type="button" id="fcg-sort-objective" '
        'class="sort-btn">Objective <span id="fcg-sort-mark" aria-hidden="true"></span></button></th>'
        '<th scope="col">Observables (discrepancy-propagated)</th><th scope="col">Paired gain</th>'
        '<th scope="col">Flags</th>'
        '</tr></thead>'
        '<tbody id="fcg-eval-body"></tbody>'
        '</table></div>'
        '<div class="pager">'
        '<button type="button" id="fcg-prev" class="btn">Previous</button>'
        '<span id="fcg-page-info" class="page-info"></span>'
        '<button type="button" id="fcg-next" class="btn">Next</button>'
        '</div></section>'
    )


def _stat(label, value, extra=""):
    return (f'<div class="stat"><span class="stat-label">{_esc(label)}</span>'
            f'<span class="stat-value">{_esc(value)}{extra}</span></div>')


def _html_inversion(view):
    feasible = view["feasible"]
    parts = ['<section id="inversion" class="card"><h2>Parameter Inversion, Holdout &amp; Condition Audit</h2>']
    if feasible is None:
        parts.append('<p class="muted">No inversion result is available.</p></section>')
        return "".join(parts)

    inner = feasible["inner_volume_ratio"] or {"pct": "0.0%", "exact": "0"}
    outer = feasible["outer_volume_ratio"] or {"pct": "0.0%", "exact": "0"}
    pruned = feasible["pruned_volume_ratio"] or {"pct": "0.0%", "exact": "0"}

    def _pct_float(ratio):
        text = (ratio or {}).get("pct", "0.0%").rstrip("%")
        try:
            return max(0.0, min(100.0, float(text)))
        except ValueError:
            return 0.0

    inner_pct = _pct_float(inner)
    outer_pct = _pct_float(outer)
    boundary_pct = max(0.0, outer_pct - inner_pct)
    pruned_pct = max(0.0, 100.0 - outer_pct)
    parts.append('<div class="subhead">SIVIA coverage</div>')
    parts.append(
        '<div class="split-bar" role="img" aria-label="SIVIA volume partition">'
        f'<div class="seg-inner" style="width:{inner_pct:.2f}%"></div>'
        f'<div class="seg-boundary" style="width:{boundary_pct:.2f}%"></div>'
        f'<div class="seg-pruned" style="width:{pruned_pct:.2f}%"></div></div>'
        '<div class="split-legend">'
        f'<span><span class="swatch" style="background:#059669"></span>Inner {_esc(inner["pct"])}</span>'
        f'<span><span class="swatch" style="background:#d97706"></span>Boundary {boundary_pct:.1f}%</span>'
        f'<span><span class="swatch" style="background:#cbd5e1"></span>Pruned {_esc(pruned["pct"])}</span>'
        '</div>')
    falsified = ", ".join(feasible["falsified_object"] or []) if feasible["falsified_object"] else "none"
    parts.append('<div class="stat-grid">')
    parts.append(_stat("Status", feasible["status"]))
    parts.append(_stat("Stop reason", feasible["stop_reason"] or "n/a"))
    parts.append(_stat("Falsified object", falsified))
    parts.append(_stat("Inner boxes", str(feasible["inner_count"])))
    parts.append(_stat("Boundary boxes", str(feasible["boundary_count"])))
    parts.append(_stat("Pruned boxes", str(feasible["pruned_count"])))
    parts.append(_stat("Max depth reached", str(feasible["max_depth_reached"])))
    parts.append(_stat("Inner volume ratio", f'{inner["pct"]} (exact {inner["exact"]})'))
    parts.append(_stat("Outer volume ratio", f'{outer["pct"]} (exact {outer["exact"]})'))
    parts.append(_stat("Pruned volume ratio", f'{pruned["pct"]} (exact {pruned["exact"]})'))
    parts.append("</div>")

    parts.append('<div class="subhead">Prior vs posterior outer hull</div>')
    parts.append(f'<p class="lede">{_esc(view["monotonic_note"])}</p>')
    for entry in view["parameter_hulls"]:
        prior = entry["prior"]
        posterior = entry["posterior"]
        prior_text = f'[{_esc(prior["range"])}]' if prior else "n/a"
        post_text = f'[{_esc(posterior["range"])}]' if posterior else "no posterior cover"
        prior_exact = (f'{prior["lo_exact"]}, {prior["hi_exact"]}' if prior else "n/a")
        post_exact = (f'{posterior["lo_exact"]}, {posterior["hi_exact"]}' if posterior else "n/a")
        retained = entry["retained_pct"] if entry["retained_pct"] is not None else "n/a"
        parts.append(
            '<div class="range-row">'
            f'<div class="range-name mono">{_esc(entry["name"])} '
            f'<span class="unit">{_esc(entry["unit"])}</span></div>'
            '<div class="range-track" title="Prior (gray) and posterior outer hull (blue)">'
            '<div class="range-prior"></div>'
            f'<div class="range-post" style="left:{entry["left_pct"]:.2f}%;'
            f'width:{entry["width_pct"]:.2f}%"></div></div>'
            f'<div class="range-text" title="Prior {prior_text} (exact [{prior_exact}]); '
            f'posterior {post_text} (exact [{post_exact}])">'
            f'prior {prior_text} → post {post_text} · {_esc(retained)}</div>'
            '</div>')
    if not view["parameter_hulls"]:
        parts.append('<p class="muted">No declared parameters.</p>')

    parts.append('<div class="subhead">Out-of-sample holdout validation</div>')
    holdout = view["holdout"]
    if not holdout["available"]:
        parts.append('<p class="muted">Holdout validation was not run (inversion did not reach validation).</p>')
    elif not holdout["rows"]:
        parts.append('<p class="muted">No in-regime holdout observations were supplied.</p>')
    else:
        rows = []
        for row in holdout["rows"]:
            badge = _badge("Consistent", "ok") if row["consistent"] else _badge("Mismatch", "bad")
            predicted = row["predicted"]
            measured = row["measured"]
            predicted_text = _esc(predicted["range"]) if predicted else "—"
            measured_text = _esc(measured["range"]) if measured else "—"
            predicted_title = (f'Exact: [{predicted["lo_exact"]}, {predicted["hi_exact"]}]'
                               if predicted else "")
            measured_title = (f'Exact: [{measured["lo_exact"]}, {measured["hi_exact"]}]'
                              if measured else "")
            rows.append(
                f'<tr><td class="mono">{_esc(row["observation_id"])}</td>'
                f'<td>{_esc(row["observable_name"])}</td>'
                f'<td class="mono" title="{_esc(predicted_title)}">{predicted_text}</td>'
                f'<td class="mono" title="{_esc(measured_title)}">{measured_text}</td>'
                f'<td>{badge}</td></tr>')
        parts.append(
            '<div class="table-wrap"><table class="data-table"><thead><tr>'
            '<th>Observation</th><th>Observable</th><th>Predicted interval</th>'
            '<th>Measured interval</th><th>Result</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
            '<p class="lede">Consistency is a necessary condition only: an outer cover that overlaps the '
            'measured interval cannot falsify the model structure, and does not prove parameter validity.</p>')
    if holdout["excluded_ids"]:
        parts.append(
            f'<p class="notice warn">Excluded from in-regime holdout checks because unmodeled metadata '
            f'differs from the training regime: {_esc(", ".join(holdout["excluded_ids"]))}.</p>')

    parts.append('<div class="subhead">Condition audit</div>')
    audit = view["audit"]
    if audit is None:
        parts.append('<p class="muted">No condition audit report is available.</p>')
    else:
        parts.append(f'<p>{_esc(audit["summary"])}</p>')
        parts.append('<div class="stat-grid">')
        parts.append(_stat("Training observations", str(sum(1 for r in view["observations"] if r["split"] == "train"))))
        parts.append(_stat("Holdout observations", str(sum(1 for r in view["observations"] if r["split"] == "holdout"))))
        parts.append(_stat("Training metadata keys", ", ".join(audit["training_meta_keys"]) or "none"))
        parts.append(_stat("Unknown metadata fields",
                           ", ".join(audit["unknown_meta_fields"]) or "none"))
        parts.append(_stat("Unmodeled varying conditions",
                           ", ".join(audit["unmodeled_varying_conditions"]) or "none"))
        parts.append(_stat("Shared batches", str(len(audit["shared_batch_groups"]))))
        parts.append(_stat("Excluded holdouts", ", ".join(audit["excluded_holdout_ids"]) or "none"))
        parts.append(_stat("Confounded references",
                           ", ".join(r["reference_id"] for r in audit["confounded_references"]) or "none"))
        parts.append("</div>")
        if audit["shared_batch_groups"]:
            items = "".join(
                f'<li><span class="mono">{_esc(g["batch"])}</span>: '
                f'{_esc(", ".join(g["ids"]))}</li>' for g in audit["shared_batch_groups"])
            parts.append(f'<p class="lede">Shared-batch groups (correlated observations):</p>'
                         f'<ul class="plain-list">{items}</ul>')
        if audit["confounded_references"]:
            items = "".join(
                f'<li><span class="mono">{_esc(r["reference_id"])}</span> — {_esc(r["label"])} '
                f'(changed: {_esc(", ".join(r["changed_factors"]) or "n/a")})</li>'
                for r in audit["confounded_references"])
            parts.append('<p class="lede">Confounded external references (multiple simultaneous changes, '
                         'no isolated contrast):</p>'
                         f'<ul class="plain-list">{items}</ul>')
        model_view = view["model"]
        for title, items in (("Unmodeled gaps", model_view["unmodeled_gaps"]),
                             ("Default fallbacks", model_view["default_fallbacks"]),
                             ("Dropped declarations", model_view["dropped_declarations"])):
            if items:
                lis = "".join(f"<li>{_esc(item)}</li>" for item in items)
                parts.append(f'<p class="lede">{_esc(title)}:</p><ul class="plain-list">{lis}</ul>')
        if model_view["literature_conditions"]:
            lis = "".join(f"<li>{_esc(item)}</li>" for item in model_view["literature_conditions"])
            parts.append(f'<p class="lede">Literature conditions:</p><ul class="plain-list">{lis}</ul>')

    if view["observations"]:
        obs_rows = []
        for row in view["observations"]:
            point_text = _point_text(row["operating_point"])
            measured = row["measured"]["range"] if row["measured"] else "—"
            obs_rows.append(
                f'<tr><td class="mono">{_esc(row["observation_id"])}</td>'
                f'<td>{_esc(row["split"])}</td>'
                f'<td>{_esc(row["observable_name"])}</td>'
                f'<td class="mono">{_esc(measured)} {_esc(row["unit"])}</td>'
                f'<td class="mono">{_esc(point_text)}</td>'
                f'<td>{_esc(row["evidence_tier"])} / {_esc(row["evidence_strength"])}</td>'
                f'<td>{"yes" if row["blank_verified"] else "no"}</td>'
                f'<td class="mono">{_esc(row["batch_id"]) or "—"}</td>'
                f'<td>{_esc(row["source"])}</td></tr>')
        parts.append(
            '<div class="subhead">Observation inventory</div>'
            '<div class="table-wrap"><table class="data-table"><thead><tr>'
            '<th>Observation</th><th>Split</th><th>Observable</th><th>Measured</th>'
            '<th>Operating point</th><th>Evidence</th><th>Blank</th><th>Batch</th><th>Source</th>'
            f'</tr></thead><tbody>{"".join(obs_rows)}</tbody></table></div>')
    parts.append("</section>")
    return "".join(parts)


def _html_provenance(view):
    parts = ['<section id="verification" class="card"><h2>OED &amp; Verification Provenance</h2>']

    parts.append('<div class="subhead">Optimal experimental design (OED)</div>')
    oed = view["oed"]
    if oed is None:
        parts.append('<p class="muted">OED was not requested for this run.</p>')
    else:
        if oed["discriminating"]:
            parts.append('<p>'
                         + _badge("Discriminating design", "ok")
                         + f' Max separation gap on {_esc(oed["observable_name"])}: '
                           f'<span class="mono">{_esc(oed["max_gap"]["dec"])}</span> '
                           f'(exact {_esc(oed["max_gap"]["exact"])}).</p>')
        else:
            parts.append('<p>' + _badge("Not discriminating", "warn")
                         + ' No jointly admissible operating point separates the two hypotheses beyond the '
                           'discrepancy bound; zero-gap designs are rejected.</p>')
        parts.append('<div class="stat-grid">')
        parts.append(_stat("OED observable", oed["observable_name"] or "n/a"))
        parts.append(_stat("Max gap", f'{oed["max_gap"]["dec"]} (exact {oed["max_gap"]["exact"]})'))
        parts.append(_stat("Recommended OED point",
                           _point_text(oed["recommended_point"]) if oed["recommended_point"] else "none"))
        parts.append(_stat("Hypothesis A interval", oed["interval_a"]["range"] if oed["interval_a"] else "n/a"))
        parts.append(_stat("Hypothesis B interval", oed["interval_b"]["range"] if oed["interval_b"] else "n/a"))
        parts.append(_stat("Hypothesis IDs", ", ".join(oed["candidate_ref_ids"]) or "n/a"))
        parts.append("</div>")

    parts.append('<div class="subhead">Lean v4.36.0 formal certification</div>')
    lean = view["lean"]
    if not lean["run"]:
        parts.append(f'<p>{_badge(lean["badge"], "warn")}</p>'
                     f'<p class="muted">{_esc(lean["detail"])}</p>')
    else:
        tone = "ok" if lean["status"] == "certificate_verified" else "warn"
        parts.append(f'<p>{_badge(lean["status"], tone)}</p>')
        parts.append('<div class="stat-grid">')
        parts.append(_stat("Certificate status", lean["status"]))
        parts.append(_stat("Module prefix", lean["module_prefix"] or "n/a"))
        parts.append(_stat("Required theorems", ", ".join(lean["required_theorems"]) or "none"))
        parts.append(_stat("Lint warnings", str(len(lean["lint_warnings"]))))
        parts.append(_stat("Proof file SHA-256", lean["lean_file_sha256"] or "n/a"))
        parts.append("</div>")
        parts.append('<p class="lede">Standard three-axiom checklist (every theorem must use only these '
                     'Lean kernel axioms):</p>')
        used_axioms = {a for values in lean["axioms_by_theorem"].values() for a in values}
        axiom_chips = []
        for axiom in lean["standard_axioms"]:
            if axiom in used_axioms or lean["axioms_ok"]:
                axiom_chips.append(_badge(f"✓ {axiom}", "ok"))
            else:
                axiom_chips.append(_badge(f"– {axiom} (unused)", "neutral"))
        parts.append(f'<div class="axiom-list">{"".join(axiom_chips)}</div>')
        if lean["extra_axioms"]:
            parts.append(f'<p class="notice bad">Non-standard axioms present: '
                         f'{_esc(", ".join(lean["extra_axioms"]))}.</p>')
        if lean["axioms_by_theorem"]:
            theorem_rows = "".join(
                f'<tr><td class="mono">{_esc(t)}</td>'
                f'<td class="mono">{_esc(", ".join(lean["axioms_by_theorem"][t]) or "none")}</td>'
                f'<td>{_badge("Standard only", "ok") if set(lean["axioms_by_theorem"][t]) <= set(STANDARD_AXIOMS) else _badge("Review", "bad")}</td>'
                '</tr>'
                for t in lean["required_theorems"] if t in lean["axioms_by_theorem"])
            extra_theorems = [t for t in lean["axioms_by_theorem"] if t not in lean["required_theorems"]]
            theorem_rows += "".join(
                f'<tr><td class="mono">{_esc(t)}</td>'
                f'<td class="mono">{_esc(", ".join(lean["axioms_by_theorem"][t]) or "none")}</td>'
                f'<td>{_badge("Unexpected theorem", "bad")}</td></tr>'
                for t in extra_theorems)
            parts.append(
                '<div class="table-wrap"><table class="data-table"><thead><tr>'
                '<th>Theorem</th><th>Kernel axioms used</th><th>Audit</th></tr></thead>'
                f'<tbody>{theorem_rows}</tbody></table></div>')
        if lean["lint_warnings"]:
            lis = "".join(f"<li>{_esc(w)}</li>" for w in lean["lint_warnings"])
            parts.append(f'<ul class="plain-list">{lis}</ul>')

    parts.append('<div class="subhead">Z3 linear screening (QF_LRA)</div>')
    screening = view["screening"]
    if view["optimization"] is None:
        parts.append('<p class="muted">No operating-window screening was run.</p>')
    else:
        parts.append(
            f'<p>{screening["total"]} operating points screened: {screening["z3_rejected"]} rejected by Z3 '
            f'linear infeasibility (subset-minimal unsat cores), {screening["safety_rejected"]} rejected by '
            f'nonlinear safety bounds. Z3 sat does not certify nonlinear safety.</p>')
        if screening["unsat_cores"]:
            lis = "".join(f'<li class="mono">{_esc(" , ".join(core))}</li>' for core in screening["unsat_cores"])
            parts.append(f'<p class="lede">Unique Z3 unsat cores:</p><ul class="plain-list">{lis}</ul>')

    parts.append('<div class="subhead">FormalChemLab round-trip</div>')
    roundtrip = view["roundtrip"]
    if roundtrip is None:
        parts.append('<p class="muted">FormalChemLab round-trip status: not_run (not executed for this run).</p>')
    else:
        tone = "ok" if roundtrip["status"] == "ok" else "warn"
        badges = [_badge(f"round-trip: {roundtrip['status']}", tone)]
        if roundtrip["pair_badge"]:
            badges.append(_badge(roundtrip["pair_badge"]["text"], roundtrip["pair_badge"]["tone"]))
        parts.append(f'<p>{" ".join(badges)}</p>')
        parts.append('<div class="stat-grid">')
        parts.append(_stat("Status", roundtrip["status"]))
        if roundtrip["reason"]:
            parts.append(_stat("Reason", roundtrip["reason"]))
        if roundtrip["live"] is not None:
            parts.append(_stat("Live OpenAlex query", "yes" if roundtrip["live"] else "no (synthetic fixture)"))
        if roundtrip["record_count"] is not None:
            parts.append(_stat("Exported records", str(roundtrip["record_count"])))
        parts.append(_stat("Protocol present", "yes" if roundtrip["has_protocol"] else "no"))
        if roundtrip["pair"]:
            parts.append(_stat("Counterfactual pair", roundtrip["pair"]["pair_id"] or "n/a"))
            parts.append(_stat("Pair evidence status", roundtrip["pair"]["status"] or "n/a"))
        if roundtrip["ingestion"]:
            ing = roundtrip["ingestion"]
            parts.append(_stat("Falsified pairs", ", ".join(ing["falsified_pairs"]) or "none"))
            parts.append(_stat("Evidence-gap pairs", ", ".join(ing["evidence_gap_pairs"]) or "none"))
            parts.append(_stat("Not-checked pairs", ", ".join(ing["not_checked_pairs"]) or "none"))
            parts.append(_stat("Certificates untouched", "yes" if ing["certificates_untouched"] else "no"))
        parts.append("</div>")

    parts.append('<div class="subhead">System provenance</div>')
    sha = view["model"]["system_sha256"]
    parts.append(
        '<div class="stat-grid">'
        f'<div class="stat"><span class="stat-label">System SHA-256 (canonical model declaration)</span>'
        f'<span class="sha">{_esc(sha or "unavailable")}</span></div>'
        '</div>')
    if view["model"]["safety_specs"] or view["model"]["linear_constraints"]:
        parts.append('<div class="subhead">Declared hardware and safety constraints</div>')
        rows = []
        for c in view["model"]["linear_constraints"]:
            terms = " + ".join(f"{dec}·{name}" for name, _, dec in c["terms"]) or "0"
            rhs = c["rhs"]["exact"] if c["rhs"] else "0"
            kind = "barrier" if c["is_barrier"] else "hardware"
            rows.append(
                f'<tr><td class="mono">{_esc(c["constraint_id"])}</td><td>{_esc(kind)}</td>'
                f'<td class="mono">{_esc(terms)} ≤ {_esc(rhs)}</td>'
                f'<td>{_esc(c["description"])}</td></tr>')
        for s in view["model"]["safety_specs"]:
            bounds = []
            if s["lower_bound"]:
                bounds.append(f"{s['observable_name']} ≥ {s['lower_bound']['exact']} "
                              f"({s['lower_bound']['dec']})")
            if s["upper_bound"]:
                bounds.append(f"{s['observable_name']} ≤ {s['upper_bound']['exact']} "
                              f"({s['upper_bound']['dec']})")
            rows.append(
                f'<tr><td class="mono">{_esc(s["constraint_id"])}</td><td>safety</td>'
                f'<td class="mono">{_esc("; ".join(bounds))}</td>'
                f'<td>{_esc(s["description"])}</td></tr>')
        parts.append(
            '<div class="table-wrap"><table class="data-table"><thead><tr>'
            '<th>Constraint</th><th>Kind</th><th>Bound</th><th>Description</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')
    parts.append("</section>")
    return "".join(parts)


def _json_for_script(payload):
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return (text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def _render_html(view):
    payload = {
        "schema": "fcg-report@1",
        "title": view["title"],
        "model": {
            "name": view["model"]["name"],
            "domain_tag": view["model"]["domain_tag"],
            "system_sha256": view["model"]["system_sha256"],
        },
        "verdict": view["verdict"],
        "explorer": view["explorer"],
    }
    model_line = f'{_esc(view["model"]["name"])}'
    if view["model"]["domain_tag"]:
        model_line += f' · {_esc(view["model"]["domain_tag"])}'
    toc = (
        '<nav class="toc" aria-label="Report sections">'
        '<a href="#verdict">1 Verdict</a>'
        '<a href="#bench">2 Bench Action Plan</a>'
        '<a href="#chart">3 Interval Chart</a>'
        '<a href="#explorer">4 Operating-Window Explorer</a>'
        '<a href="#inversion">5 Inversion &amp; Audit</a>'
        '<a href="#verification">6 OED &amp; Provenance</a>'
        '</nav>'
    )
    return (
        '<!DOCTYPE html>\n'
        '<html lang="en">\n'
        '<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        'style-src \'unsafe-inline\'; script-src \'unsafe-inline\'; img-src data:;">\n'
        f'<title>{_esc(view["title"])}</title>\n'
        f'<style>\n{_STYLE}\n</style>\n'
        '</head>\n'
        '<body>\n'
        '<div class="page">\n'
        '<header class="masthead">\n'
        '<div class="eyebrow">FormalChemGen · Offline Diagnostic Report</div>\n'
        f'<h1>{_esc(view["title"])}</h1>\n'
        f'<p class="subtitle">{model_line}'
        + (f' · <span class="mono">system_sha256 {_esc(view["model"]["system_sha256"])}</span>'
           if view["model"]["system_sha256"] else "")
        + '</p>\n'
        f'{toc}\n'
        '</header>\n'
        f'{_html_banner(view)}\n'
        f'{_html_bench(view)}\n'
        f'{_html_chart(view)}\n'
        f'{_html_explorer(view)}\n'
        f'{_html_inversion(view)}\n'
        f'{_html_provenance(view)}\n'
        '<footer class="foot">Deterministic offline report generated by FormalChemGen. '
        'No external resources, no timestamps.</footer>\n'
        '</div>\n'
        f'<script id="fcg-report-data" type="application/json">{_json_for_script(payload)}</script>\n'
        f'<script>\n{_SCRIPT}\n</script>\n'
        '</body>\n'
        '</html>\n'
    )


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------

_MD_INLINE_ESCAPES = frozenset("\\`*_[]<>")


def _md_escape(text, *, escape_underscore=True):
    value = str(text).replace("\r", " ").replace("\n", " ").strip()
    value = html.escape(value, quote=False)
    escapes = _MD_INLINE_ESCAPES if escape_underscore else _MD_INLINE_ESCAPES - {"_"}
    out = []
    for ch in value:
        if ch == "|":
            out.append("\\|")
        elif ch in escapes:
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _md(text):
    return _md_escape(text)


def _md_ident(text):
    return _md_escape(text, escape_underscore=False)


def _md_code(text):
    value = str(text).replace("\r", " ").replace("\n", " ").strip()
    value = html.escape(value, quote=False).replace("`", "'")
    return "`" + value.replace("|", "\\|") + "`"


def _md_iv(iv):
    if not iv:
        return "—"
    return f"{iv['lo_dec']} – {iv['hi_dec']}"


def _md_point(items):
    if not items:
        return "—"
    return ", ".join(f"{item['key']}={item['dec']}" for item in items)


def _render_markdown(view):
    model = view["model"]
    verdict = view["verdict"]
    feasible = view["feasible"]
    optimization = view["optimization"]
    lines = [f"# {_md(view['title'])}", ""]
    lines.append(f"- **Model:** {_md(model['name'])}")
    if model["domain_tag"]:
        lines.append(f"- **Domain:** {_md(model['domain_tag'])}")
    if model["system_sha256"]:
        lines.append(f"- **System SHA-256:** {_md_code(model['system_sha256'])}")
    lines.append("")

    lines += ["## 1. Verdict", "", f"**{_md(verdict['label'])}** — {_md(verdict['headline'])}", "",
              _md(verdict["explanation"]), "",
              "| Field | Value |", "| --- | --- |",
              f"| Recommendation status | {_md_code(verdict['status'])} |",
              f"| Evidence stage | {_md_code(verdict['evidence_stage'])} |",
              f"| Claim scope | {_md_code(verdict['claim_scope'])} |",
              f"| Dominance mode | {_md_code(verdict['dominance_mode'])} |"]
    for kpi in view["kpis"]:
        lines.append(f"| {_md(kpi['label'])} | {_md(kpi['value'])} ({_md(kpi['sub'])}) |")
    lines.append("")

    lines += ["## 2. Next Bench Experiments", ""]
    if view["plan"]:
        lines += ["| Step | Purpose | Operating point |", "| ---: | --- | --- |"]
        for number, step in enumerate(view["plan"], 1):
            lines.append(f"| {number} | {_md(step['purpose'])} | {_md(_md_point(step['point']))} |")
    else:
        lines.append(f"_{_md(_plan_none_message(view))}_")
    lines.append("")

    lines += ["## 3. Baseline & External Comparisons", ""]
    if optimization is None:
        lines.append("_No operating-window optimization result is available._")
    else:
        objective = optimization["objective"]
        threshold = objective["failure_threshold"]
        lines.append(f"Objective: {_md_code(objective['name'])} · Dominance mode: "
                     f"{_md_code(objective['dominance_mode'])} · Kinetic failure control: "
                     f"{_md_code(objective['failure_observable'])} < "
                     f"{threshold['dec'] if threshold else 'n/a'}")
        lines.append("")
        lines += ["| Comparison | Observable (unit) | Regime | Reference interval | Candidate interval | "
                  "Beats reference | Notes |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        baseline = view["baseline"]
        baseline_cmp = next((c for c in view["comparisons"]
                             if c["is_internal_baseline"]), None)

        def _obs_unit(cmp_view):
            name = cmp_view.get("observable_name") or "n/a"
            unit = cmp_view.get("unit")
            return _md_ident(f"{name} ({unit})" if unit else name)

        if baseline_cmp:
            lines.append(
                f"| {_md(baseline_cmp['label'])} | {_obs_unit(baseline_cmp)} | "
                f"{_md_code(baseline_cmp['regime_kind'])} | "
                f"{_md_iv(baseline_cmp['reference'])} | {_md_iv(baseline_cmp['candidate'])} | "
                f"{'yes' if baseline_cmp['beats_reference'] else 'no'} | {_md(baseline_cmp['notes'])} |")
        elif baseline:
            objective_name = optimization["objective"]["name"]
            objective_unit = next((o["unit"] for o in model["observables"]
                                   if o["name"] == objective_name), "")
            lines.append(
                f"| Same-structure baseline | {_md(objective_name + (' (' + objective_unit + ')' if objective_unit else ''))} | "
                f"{_md_code('same_structure_baseline')} | "
                f"{_md_iv(baseline['objective'])} | {_md_iv(view['top_candidate']['objective'] if view['top_candidate'] else None)} | "
                f"— | baseline point: {_md(_md_point(baseline['point']))} |")
        for c in view["comparisons"]:
            if c["is_internal_baseline"]:
                continue
            lines.append(
                f"| {_md(c['label'])} | {_obs_unit(c)} | {_md_code(c['regime_kind'])} | "
                f"{_md_iv(c['reference'])} | {_md_iv(c['candidate'])} | "
                f"{'yes' if c['beats_reference'] else 'no'} | {_md(c['notes'])} |")
        if not baseline_cmp and not baseline and not view["comparisons"]:
            lines.append("| — | — | — | — | — | — | — |")
    lines.append("")

    lines += ["## 4. Top Candidates", ""]
    if optimization is None:
        lines.append("_No operating-window optimization result is available._")
    else:
        top = view["top_candidate"]
        mode = optimization["objective"]["dominance_mode"]
        lines.append(f"{view['dominating_count']} dominating candidate(s) under {_md_code(mode)} dominance. "
                     f"Baseline objective: {_md_iv(view['baseline']['objective'] if view['baseline'] else None)}.")
        lines.append("")
        if top:
            gain = _md_iv(top["paired_gain"]) if top["paired_gain"] else "—"
            lines += ["| Rank | Status | Operating point | Objective interval | Paired gain |",
                      "| ---: | --- | --- | --- | --- |",
                      f"| 1 | {'Recommended' if verdict['status'] == 'certified_recommendation' else 'Top diagnostic candidate'} "
                      f"| {_md(_md_point(top['point']))} | {_md_iv(top['objective'])} | {_md(gain)} |"]
        else:
            lines.append("_No dominating candidate is available._")
        lines.append("")
        total = optimization["evaluation_count"]
        explorer = view["explorer"]
        categories = explorer["categories"]
        if explorer["truncated"]:
            table_note = (f"The HTML explorer embeds {explorer['embedded_rows']} of {explorer['total_rows']} "
                          "prioritized rows (dominating and kinetic-failure rows first, then rejected rows); the "
                          "remaining rows are in optimization.json.")
        else:
            table_note = f"The HTML operating-window explorer lists all {total} evaluation rows."
        lines += ["Operating-window screening summary: "
                  f"{total} evaluations; {categories['dominating']} dominating, "
                  f"{categories['admissible']} admissible (overlapping flags), {categories['kinetic_failure']} "
                  f"kinetic failure controls, {categories['rejected']} rejected "
                  f"({view['screening']['safety_rejected']} safety, {view['screening']['z3_rejected']} Z3). "
                  f"{table_note}"]
    lines.append("")

    lines += ["## 5. Holdout, Parameter Hull & Condition Audit", ""]
    if feasible is None:
        lines.append("_No inversion result is available._")
    else:
        inner = feasible["inner_volume_ratio"] or {"pct": "0.0%", "exact": "0"}
        outer = feasible["outer_volume_ratio"] or {"pct": "0.0%", "exact": "0"}
        pruned = feasible["pruned_volume_ratio"] or {"pct": "0.0%", "exact": "0"}
        falsified = ", ".join(feasible["falsified_object"] or []) if feasible["falsified_object"] else "none"
        lines.append(f"**SIVIA:** status {_md_code(feasible['status'])}, stop_reason "
                     f"{_md_code(feasible['stop_reason'] or 'n/a')}, inner boxes {feasible['inner_count']}, "
                     f"boundary boxes {feasible['boundary_count']}, pruned boxes {feasible['pruned_count']}, "
                     f"max depth {feasible['max_depth_reached']}, inner {inner['pct']}, outer {outer['pct']}, "
                     f"pruned {pruned['pct']}, falsified_object {_md_code(falsified)}.")
        lines.append("")
        lines += ["| Parameter | Unit | Prior | Posterior outer hull | Retained width |",
                  "| --- | --- | --- | --- | --- |"]
        for entry in view["parameter_hulls"]:
            lines.append(
                f"| {_md_code(entry['name'])} | {_md(entry['unit'])} | {_md_iv(entry['prior'])} | "
                f"{_md_iv(entry['posterior'])} | {_md(entry['retained_pct'] or 'n/a')} |")
        lines.append("")
        lines.append(f"_{_md(view['monotonic_note'])}_")
        lines.append("")
        holdout = view["holdout"]
        lines += ["### Holdout Validation", ""]
        if not holdout["available"]:
            lines.append("_Holdout validation was not run._")
        elif not holdout["rows"]:
            lines.append("_No in-regime holdout observations were supplied._")
        else:
            lines += ["| Observation | Observable | Predicted interval | Measured interval | Result |",
                      "| --- | --- | --- | --- | --- |"]
            for row in holdout["rows"]:
                lines.append(
                    f"| {_md_code(row['observation_id'])} | {_md(row['observable_name'])} | "
                    f"{_md_iv(row['predicted'])} | {_md_iv(row['measured'])} | "
                    f"{'Consistent' if row['consistent'] else 'Mismatch'} |")
            lines += ["", "_Consistency is a necessary condition only._"]
        if holdout["excluded_ids"]:
            lines += ["", f"Excluded holdouts (regime mismatch): {_md_code(', '.join(holdout['excluded_ids']))}."]
        lines.append("")

        audit = view["audit"]
        lines += ["### Condition Audit", ""]
        if audit is None:
            lines.append("_No condition audit report is available._")
        else:
            lines.append(_md(audit["summary"]) + ".")
            lines.append("")
            lines.append(f"- Training metadata keys: {_md(', '.join(audit['training_meta_keys']) or 'none')}")
            lines.append(f"- Unknown metadata fields: {_md(', '.join(audit['unknown_meta_fields']) or 'none')}")
            lines.append("- Unmodeled varying conditions: "
                         f"{_md(', '.join(audit['unmodeled_varying_conditions']) or 'none')}")
            if audit["shared_batch_groups"]:
                groups = "; ".join(f"{g['batch']}: {', '.join(g['ids'])}"
                                   for g in audit["shared_batch_groups"])
                lines.append(f"- Shared batch groups: {_md(groups)}")
            lines.append("- Excluded holdout IDs: "
                         f"{_md(', '.join(audit['excluded_holdout_ids']) or 'none')}")
            if audit["confounded_references"]:
                confounded = "; ".join(f"{r['reference_id']} ({', '.join(r['changed_factors'])})"
                                       for r in audit["confounded_references"])
                lines.append(f"- Confounded references: {_md(confounded)}")
            if model["unmodeled_gaps"]:
                lines.append("- Unmodeled gaps: " + "; ".join(_md(x) for x in model["unmodeled_gaps"]))
            if model["default_fallbacks"]:
                lines.append("- Default fallbacks: " + "; ".join(_md(x) for x in model["default_fallbacks"]))
            if model["dropped_declarations"]:
                lines.append("- Dropped declarations: "
                             + "; ".join(_md(x) for x in model["dropped_declarations"]))
    lines.append("")

    lines += ["## 6. OED & Verification Provenance", ""]
    oed = view["oed"]
    if oed is None:
        lines.append("- **OED:** not requested for this run.")
    elif oed["discriminating"]:
        lines.append(f"- **OED:** discriminating design on {_md_code(oed['observable_name'])}; max gap "
                     f"{oed['max_gap']['dec']} (exact {_md_code(oed['max_gap']['exact'])}); recommended point "
                     f"{_md(_md_point(oed['recommended_point'])) if oed['recommended_point'] else 'none'}.")
    else:
        lines.append("- **OED:** not discriminating; no operating point separates the two hypotheses beyond "
                     "the discrepancy bound (zero-gap designs rejected).")
    lean = view["lean"]
    if not lean["run"]:
        reason = lean.get("reason", "--skip-lean")
        if reason == "--skip-lean":
            lines.append("- **Lean certification:** Not Run (`--skip-lean`); no formal theorem is claimed.")
        else:
            lines.append("- **Lean certification:** Not Run (inversion did not produce a feasible set); "
                         "no formal theorem is claimed.")
    else:
        lines.append(f"- **Lean certification:** {_md_code(lean['status'])}; module prefix "
                     f"{_md_code(lean['module_prefix'] or 'n/a')}; required theorems "
                     f"{_md(', '.join(lean['required_theorems']) or 'none')}; lint warnings "
                     f"{len(lean['lint_warnings'])}.")
        if lean["axioms_by_theorem"]:
            axioms = "; ".join(f"{t}: {', '.join(lean['axioms_by_theorem'][t]) or 'none'}"
                               for t in lean["required_theorems"] if t in lean["axioms_by_theorem"])
            lines.append(f"- **Kernel axioms:** {_md(axioms)}; standard-only audit "
                         f"{'pass' if lean['axioms_ok'] else 'review'}.")
        if lean["lean_file_sha256"]:
            lines.append(f"- **Proof file SHA-256:** {_md_code(lean['lean_file_sha256'])}")
    if optimization is not None:
        screening = view["screening"]
        lines.append(f"- **Z3 screening (QF_LRA):** {screening['z3_rejected']} of {screening['total']} "
                     f"operating points rejected by linear infeasibility; "
                     f"{screening['safety_rejected']} rejected by nonlinear safety bounds. "
                     "Z3 sat does not certify nonlinear safety.")
    roundtrip = view["roundtrip"]
    if roundtrip is None:
        lines.append("- **FormalChemLab round-trip:** not_run.")
    else:
        badge_text = roundtrip["pair_badge"]["text"] if roundtrip["pair_badge"] else "no pair-evidence payload"
        reason = f" ({_md(roundtrip['reason'])})" if roundtrip["reason"] else ""
        lines.append(f"- **FormalChemLab round-trip:** {_md_code(roundtrip['status'])}{reason}; "
                     f"pair evidence: {_md(badge_text)}.")
    lines.append(f"- **System SHA-256:** {_md_code(model['system_sha256'] or 'unavailable')}")
    lines.append("")
    lines.append("_Exact rational endpoints for every interval are available in report.html (hover tooltips) "
                 "and in the workflow JSON artifacts._")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Terminal summary
# ---------------------------------------------------------------------------

def _render_terminal(view, report_paths):
    lines = ["FormalChemGen v2 diagnostic summary", "=" * 34]
    model = view["model"]
    verdict = view["verdict"]
    model_label = model["name"] + (f" ({model['domain_tag']})" if model["domain_tag"] else "")
    lines.append(f"Model: {model_label}")
    if model["system_sha256"]:
        lines.append(f"System SHA-256: {model['system_sha256']}")
    lines.append(f"Verdict: {verdict['label']} [{verdict['status']}]")
    lines.append(f"Evidence stage: {verdict['evidence_stage']} | Claim scope: {verdict['claim_scope']} | "
                 f"Dominance: {verdict['dominance_mode']}")
    feasible = view["feasible"]
    if feasible:
        pruned_pct = feasible["pruned_volume_ratio"]["pct"] if feasible["pruned_volume_ratio"] else "n/a"
        lines.append(f"SIVIA: {feasible['status']} | stop={feasible['stop_reason']} | "
                     f"inner={feasible['inner_count']} boundary={feasible['boundary_count']} "
                     f"pruned={pruned_pct} | max_depth={feasible['max_depth_reached']}")
    optimization = view["optimization"]
    baseline = view["baseline"]
    top = view["top_candidate"]
    if optimization and baseline and baseline["objective"]:
        parts = [f"Objective ({optimization['objective']['name']}): "
                 f"baseline [{baseline['objective']['range']}]"]
        if top and top["objective"]:
            parts.append(f"top candidate [{top['objective']['range']}]")
            if top["paired_gain"]:
                parts.append(f"paired gain [{top['paired_gain']['range']}]")
        else:
            parts.append("no dominating candidate")
        lines.append(" | ".join(parts))
        if top and top["point"]:
            lines.append("Top candidate point: " + _point_text(top["point"]))
    if view["holdout"]["available"]:
        lines.append(f"Holdout: {view['holdout']['consistent']}/{view['holdout']['total']} consistent "
                     "(necessary condition only)")
    plan = view["plan"]
    if plan:
        lines.append(f"Next bench experiments ({len(plan)}):")
        for number, step in enumerate(plan[:5], 1):
            lines.append(f"  {number}. {step['purpose']} @ {_point_text(step['point'])}")
        if len(plan) > 5:
            lines.append(f"  ... {len(plan) - 5} more in report.html")
    else:
        lines.append("Next bench experiments: none — " + _plan_none_reason(view))
    oed = view["oed"]
    if oed is not None:
        if oed["discriminating"]:
            lines.append(f"OED: discriminating | gap={oed['max_gap']['dec']} | "
                         f"point={_point_text(oed['recommended_point']) if oed['recommended_point'] else 'none'}")
        else:
            lines.append("OED: not discriminating (zero-gap design rejected)")
    lean = view["lean"]
    if lean["run"]:
        lint = f" | lint warnings: {len(lean['lint_warnings'])}" if lean["lint_warnings"] else ""
        lines.append(f"Lean: {lean['status']} | theorems: {', '.join(lean['required_theorems']) or 'none'}{lint}")
    else:
        lean_reason = lean.get("reason", "--skip-lean")
        lines.append(f"Lean: not_run ({lean_reason}; no formal certificate)")
    roundtrip = view["roundtrip"]
    if roundtrip:
        pair_text = f" | pair evidence: {roundtrip['pair_badge']['text']}" if roundtrip["pair_badge"] else ""
        reason = f" ({roundtrip['reason']})" if roundtrip["reason"] else ""
        lines.append(f"FormalChemLab round-trip: {roundtrip['status']}{reason}{pair_text}")
    else:
        lines.append("FormalChemLab round-trip: not_run")
    if report_paths:
        for key, label in (("html", "HTML report"), ("markdown", "Markdown report")):
            value = report_paths.get(key) if isinstance(report_paths, Mapping) else None
            if value is not None:
                lines.append(f"{label}: {Path(value)}")
    return "\n".join(lines)


def _plan_none_reason(view):
    status = view["verdict"]["status"]
    feasible = view["feasible"]
    if feasible is None or feasible["status"] != "feasible":
        return "inversion stopped before calibration planning"
    if status == "blocked_pending_lean_certification":
        return "pending Lean certification (re-run without --skip-lean)"
    if status == "certified_recommendation":
        return "recommendation released"
    if status == "blocked_no_dominating_candidate":
        return "no dominating candidate"
    return "none proposed"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def write_reports(result, *, model, training, holdout=(), out_dir, title=None):
    """Write deterministic report.html and report.md into out_dir."""
    view = _build_view(result, model, training, holdout, title)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    html_path = out / "report.html"
    markdown_path = out / "report.md"
    html_path.write_text(_render_html(view), encoding="utf-8", newline="\n")
    markdown_path.write_text(_render_markdown(view), encoding="utf-8", newline="\n")
    return {"html": html_path, "markdown": markdown_path}


def format_terminal_summary(result, *, model, report_paths=None):
    """Return a concise, human-readable multi-line terminal summary."""
    training = result.get("training", ()) if isinstance(result, Mapping) else ()
    holdout = result.get("holdout_observations", ()) if isinstance(result, Mapping) else ()
    if not isinstance(training, Sequence) or isinstance(training, (str, bytes)):
        training = ()
    if not isinstance(holdout, Sequence) or isinstance(holdout, (str, bytes)):
        holdout = ()
    view = _build_view(result, model, training, holdout, None)
    return _render_terminal(view, report_paths)
