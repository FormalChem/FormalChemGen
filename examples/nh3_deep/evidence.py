"""Materialize the twelve §6 literature groups and read them for joint scoring.

Each components[key]["record"] is an exact FormalChemLab @1 sidecar. Its
closed interval describes the named datum. For a lower_bound it describes
the threshold itself, and for point_only the quoted nominal value alone.
Only interval components supply two-sided constraints on the observable.
"""

from fractions import Fraction as Q
import json
from pathlib import Path
import re

from formalchemgen import lab_canonical_sha256, validate_lab_contract

__all__ = ["materialize", "load_observations"]

_HERE = Path(__file__).resolve().parent
_LAB = "lab_measured_literature"
_MD = "in_silico_mlip_md"
_SIMULATION = "in_silico_simulation"
_PROVENANCE = (_LAB, _MD, _SIMULATION)

_SIMPSON = "obs_simpson1984_nitrogenase_h2_flux"
_ATP = "obs_yang2023_nitrogenase_atp_per_e"
_DG = "obs_lukoyanov2016_reoa_delta_g"
_HD = "obs_lukoyanov2016_d2_to_2hd"
_WANG = "obs_wang2017_felih_ea_and_orders"
_GAO = "obs_gao2018_nibah2_looping_onset"
_BONATI = "obs_bonati2023_fe111_barrier_shift"
_HUNTER = "obs_hunter2013_co6mo6n_renitridation"
_STEINBERG = "obs_steinberg2023_cryoem_sei_thickness"
_WESTHEAD = "obs_westhead2025_sei_lif_ratio"
_WALUYO = "obs_waluyo2013_ru0001_nh_nd_delta_ea"
_KIE = "obs_lukoyanov2016_multiT_tunneling_kie"

_HOFFMAN_GROUP = "hoffman2014_seefeldt2020_yang2023_atp_reoa"
_LUKOYANOV_GROUP = "lukoyanov2016_2020_nitrogenase_reoa_kie"
# Source group, §6 quantity and tier. The two Westhead strata differ in tier.
_GROUPS = {
    _SIMPSON: ("simpson1984_nitrogenase_50atm", "h2_electron_flux_fraction", 1),
    _ATP: (_HOFFMAN_GROUP, "atp_per_electron", 1),
    _DG: (_LUKOYANOV_GROUP, "re_oa_delta_g", 2),
    _HD: (_LUKOYANOV_GROUP, "hd_per_d2_stoichiometry", 1),
    _WANG: ("wang2017_tm_lih_dual_site", "apparent_ea", 2),
    _GAO: ("gao2018_metal_imide_chemical_looping", "looping_onset_T", 2),
    _BONATI: ("bonati2023_fe111_dynamic_premelting", "delta_barrier_high_vs_low_T", 2),
    _HUNTER: ("hunter2013_co3mo3n_co6mo6n_lattice_n", "lattice_n_refill_and_exchange", 2),
    _STEINBERG: ("steinberg2023_cryoem_linrr_sei", "sei_thickness", 2),
    _WESTHEAD: ("westhead2023_2025_sei_solvation_ethanol", "sei_lif_fraction", "1/2"),
    _WALUYO: ("waluyo2013_ru0001_nh_nd_tunneling_kie", "delta_ea_kie_D_minus_H", 1),
    _KIE: (_LUKOYANOV_GROUP, "kie_H_D_multi_T", 2),
}


def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    if "provenance" in obj:
        if obj["provenance"] not in _PROVENANCE:
            raise ValueError("unknown provenance")
        if obj["provenance"] == _SIMULATION:
            raise ValueError("simulation is ineligible for literature scoring")
    return obj


def _extract(audit):
    """Preserve the original rows cited by each §6 observation and the access caveats."""
    text = audit.read_text(encoding="utf-8")
    blocks = {}
    for raw in re.findall(r"^```json\n(.*?)^```$", text, re.M | re.S):
        obj = json.loads(raw, object_pairs_hook=_object)
        name = obj["source_group"]
        if name in blocks:
            raise ValueError(f"duplicate source group {name}")
        blocks[name] = obj
    table = text.split("## 6. ", 1)[-1].splitlines()
    # Several blocks also cover unrelated experiments or QM/MM calculations.
    # Scope the file-level provenance to the verbatim rows used by this datum.
    selected = {
        _ATP: ("atp_per_electron_transferred",),
        _DG: ("re_oa_equilibrium_free_energy_wt",),
        _HD: ("d2_to_hd_stoichiometry_under_n2",),
        _KIE: ("photoinduced_re_kie_cryogenic_4_to_12K", "thermal_oa_kie_193K"),
        _BONATI: ("free_energy_barrier_increase_alpha_to_2n",),
        _WESTHEAD: ("sei_lif_to_organic_f_ratio_and_thickness_vs_ethanol",),
        _WALUYO: ("nh_vs_nd_formation_apparent_ea_ru0001",),
    }

    def excerpt(group, quantities):
        block = blocks[group]
        rows = {r["quantity"]: r for r in block["observations"]}
        return dict(block, observations=[rows[k] for k in (quantities or rows)])

    sources = {}
    for ident, (group, _, _) in _GROUPS.items():
        row, = (line for line in table if line.startswith("|") and f"`{ident}`" in line)
        if group not in blocks:
            raise ValueError(f"missing audit block for {ident}")
        src = dict(observation_id=ident, provenance=_MD if ident == _BONATI else _LAB,
                   audit_row=row, audit=excerpt(group, selected.get(ident)))
        if ident == _HD:
            src["supporting_audit"] = excerpt(_HOFFMAN_GROUP, ("t2_solvent_exchange_leakage_fraction",))
        sources[ident] = src
    return sources


def _range(lower, upper, unit):
    # A few audit conditions are decimal JSON numbers, e.g. 873.15 K.
    return dict(lower=str(Q(str(lower))), upper=str(Q(str(upper))), unit=unit)


def _fixed(value, unit="1"):
    return _range(value, value, unit)


def _observation(src):
    ident = src["observation_id"]
    group, quantity, tier = _GROUPS[ident]
    audit = src["audit"]
    if audit["source_group"] != group or f"`{ident}`" not in src["audit_row"]:
        raise ValueError(f"wrong audit reference for {ident}")
    rows = {r["quantity"]: r for r in audit["observations"]}
    doi = {_ATP: "10.1021/jacs.2c09576", _KIE: "10.1021/jacs.5b11650"}.get(ident, audit["doi"])
    # The D2/HD row cites Lukoyanov by PMCID alongside the Yang 2013 DOI.
    cited_by_pmc = doi == audit["doi"] and audit.get("pmcid") and audit["pmcid"] in src["audit_row"]
    if doi not in (audit["doi"], *audit.get("related_dois", [])) or not (doi in src["audit_row"] or cited_by_pmc):
        raise ValueError(f"wrong DOI for {ident}")
    digest = lab_canonical_sha256(src)
    components = {}
    doc = dict(observation_id=ident, provenance=src["provenance"], evidence_tier=tier,
               quantity=quantity, components=components)

    def add(key, row, bounds, *, name=quantity, unit=None, conditions=None, kind="interval",
            evidence_tier=tier, coverage=None, note=None, replicates=None):
        # The lab enum has no entries for a stoichiometric threshold or a
        # cross-cited nominal value. Preserve the audit type alongside @1.
        lower, upper = bounds
        datum = {"lower_bound": f"{name}_lower_bound", "point_only": f"{name}_reported_point"}.get(kind, name)
        interpretation = {None: "hard_bound", 1: "standard_uncertainty", 2: "expanded_uncertainty"}[coverage]
        record = dict(schema="observable_observation@1", observation_id=ident if not components else f"{ident}.{key}",
                      quantity=datum, unit=unit or row["unit"], operating_conditions=conditions or {},
                      value_lower=str(Q(lower)), value_upper=str(Q(upper)),
                      uncertainty_type="reported_error_bar" if coverage == 2 else "assumed",
                      bound_interpretation=interpretation, coverage_factor=str(coverage) if coverage else None,
                      dataset_doi=doi, dataset_license="not specified in audit", data_sha256=digest,
                      source=f"sources/{ident}.excerpt.json")
        validate_lab_contract(record)
        components[key] = dict(record=record, bound_kind=kind, evidence_tier=evidence_tier,
                               audit_quantity=row["quantity"], audit_uncertainty_type=row["uncertainty_type"],
                               replicates=replicates, note=note)

    def point(key, row, value, **kwargs):
        add(key, row, (value, value), kind="point_only", **kwargs)

    def expanded(key, row, value, spread, *, note="", **kwargs):
        radius = 2 * Q(spread)
        convention = ("The §6 convention uses twice the quoted ± as the half-width. "
                      "The excerpt leaves the statistical meaning of ± unspecified.")
        add(key, row, (Q(value) - radius, Q(value) + radius), coverage=2,
            note=(note+" "+convention).strip(), **kwargs)

    if ident == _SIMPSON:
        row = rows[quantity]
        expanded(quantity, row, row["raw_values"][0], row["reported_plus_minus"],
                 conditions={"P_N2": _range(*row["conditions_si"]["P_N2"])}, replicates=row["replicates"],
                 note="The audit gives 5065 kPa for 50 atm. Assay temperature unavailable.")
    elif ident == _ATP:
        row = rows["atp_per_electron_transferred"]
        threshold = Q(row["raw_values"][0])
        add(quantity, row, (threshold, threshold), kind="lower_bound",
            note="Minimum ATP per electron. No upper bound is specified.")
        add("atp_per_n2", row, (8 * threshold, 8 * threshold), name="atp_per_n2", kind="lower_bound",
            note="Derived for the limiting eight-electron stoichiometry in the audit.")
    elif ident == _DG:
        row = rows["re_oa_equilibrium_free_energy_wt"]
        c = row["conditions_si"]
        center = round(Q(row["raw_values"][0]) * Q("4.184"), 1)
        margin = Q("8.4")  # Conservative scenario in §6.
        add(quantity, row, (center - margin, center + margin), unit="kJ*mol^-1",
            conditions=dict(MoFe=_fixed(c["MoFe_uM"], "uM"), Fe_protein=_fixed(c["Fe_protein_uM"], "uM"),
                            turnover_time=_range(*c["turnover_time_s"], "s")),
            note="§6 rounds approximately -2 kcal/mol to -8.4 kJ/mol and assumes ±8.4 kJ/mol.")
    elif ident == _HD:
        row = rows["d2_to_hd_stoichiometry_under_n2"]
        value = row["raw_values"][0]
        add(quantity, row, (value, value), kind="mechanistic_constraint",
            note="N2-dependent mechanistic prediction in H2O from PMC5024552 and PMC4012840. "
                 "The audit gives no independent HD/D2 measurement or separate Yang 2013 excerpt.")
        leak, = (r for r in src["supporting_audit"]["observations"]
                 if r["quantity"] == "t2_solvent_exchange_leakage_fraction")
        doc["solvent_leakage"] = dict(quantity=leak["quantity"], value=str(Q(leak["raw_values"][0])),
                                      unit=leak["unit"], bound_kind="point_only",
                                      uncertainty_type=leak["uncertainty_type"],
                                      dataset_doi=src["supporting_audit"]["doi"],
                                      note="Separate T2 solvent leakage experiment. No HD error bar.")
    elif ident == _WANG:
        row = rows["apparent_activation_energy_and_orders_tm_lih"]
        c = row["conditions_si"]
        conditions = dict(P_total=_range(*c["P_total"]),
                          H2_N2_ratio=_fixed(c["H2_N2_ratio"]), WHSV=_fixed(c["WHSV_mL_g_h"], "mL*g^-1*h^-1"))
        for key in ("Ea_kJ_mol", "alpha_N2", "beta_H2", "gamma_NH3"):
            name, unit = (quantity, row["unit"]) if key == "Ea_kJ_mol" else (key, "1")
            point(name, row, row["raw_values"]["Fe_LiH"][key], name=name, unit=unit, conditions=conditions,
                  note="Fe–LiH kinetics from secondary citations. No primary error bar or §6 margin. "
                       "Kinetic temperature unresolved. The audit lists 498–598 K and quotes "
                       "300 °C and 147–227 °C without assigning a temperature to this value.")
    elif ident == _GAO:
        row = rows["chemical_looping_min_operating_temperature"]
        point(quantity, row, row["raw_values"][0],
              conditions={"P_total": _range(*row["conditions_si"]["P_total"])},
              note="Ni–BaH2/BaNH operating onset from secondary summaries. No error bar.")
    elif ident == _BONATI:
        row = rows["free_energy_barrier_increase_alpha_to_2n"]
        value, spread = Q(row["raw_values"][0]), Q(row["reported_plus_minus"])
        add(quantity, row, (value - spread, value + spread), coverage=1,
            conditions={k: _range(*row["conditions_si"][k]) for k in ("T_low_regime", "T_high_regime", "P_N2_effective")},
            note="Unit coverage retains the §6 OPES profile allowance. No separate error on the difference.")
    elif ident == _HUNTER:
        row = rows["co6mo6n_re_nitridation_and_lattice_exchange"]
        temp = _fixed(row["conditions_si"]["T_exchange_K"], "K")
        for key, raw_key, minutes in (("refill_661", "N2_consumed_pct_331", 20),
                                      ("exchange_661", "N15_exchanged_pct_331", 40)):
            point(key, row, Q(row["raw_values"][raw_key]) / 100, name=key,
                  conditions=dict(T_temp=temp, duration=_fixed(minutes * 60, "s")),
                  note="Reduced 661 phase, normalized to 331 nitrogen content. No uncertainty bound.")
        row = rows["co3mo3n_lattice_n15_exchange_fraction_40min"]
        c = row["conditions_si"]
        values = []
        for purge in ("Ar_purge_600C", "N2_purge_600C", "Ar_then_N2_purge_600C"):
            value = Q(row["raw_values"][purge]["N15_exchanged_pct_331"]) / 100
            values.append(value)
            point(purge, row, value, name="lattice_n15_fraction",
                  conditions=dict(T_temp=_range(*c["T_temp"]), duration=_fixed(c["duration_s"], "s")),
                  note="331 exchange under the indicated purge. No uncertainty bound.")
        doc["exchange_331_across_purges"] = dict(_range(min(values), max(values), "1"),
                                                  bound_kind="descriptive_range_across_conditions")
    elif ident == _STEINBERG:
        row = rows["sei_thickness_cryo_em_no_ethanol_vs_ethanol"]
        for key in ("no_ethanol", "with_ethanol_Ar"):
            nm = row["raw_values"][key + "_nm"]
            add(key, row, [Q(x) / 10**9 for x in nm],
                conditions={"ethanol_present": _fixed(int(key == "with_ethanol_Ar"))},
                note="Approximate cryo-EM range from public excerpts. §6 assumes these endpoints.")
    elif ident == _WESTHEAD:
        row = rows["sei_lif_to_organic_f_ratio_and_thickness_vs_ethanol"]
        c = row["conditions_si"]
        common = dict(P_N2=_range(*c["P_N2"]), j_applied=_range(*c["j_applied"]), charge=_fixed(c["Q_C"], "C"))
        raw = row["raw_values"]
        expanded("0mM_EtOH", row, Q(raw["0mM_EtOH_LiF_pct"]) / 100,
                 Q(row["reported_plus_minus"]["0mM_EtOH_LiF_pct"]) / 100,
                 evidence_tier=1, conditions=dict(common, EtOH=_fixed(0, "mM")), replicates=row["replicates"])
        point("17mM_EtOH", row, Q(raw["17mM_EtOH_LiF_pct"]) / 100,
              evidence_tier=2, conditions=dict(common, EtOH=_fixed(17, "mM")),
              note="No error bar or replicate count given for 17 mM.")
    elif ident == _WALUYO:
        row = rows["nh_vs_nd_formation_apparent_ea_ru0001"]
        raw, spreads = row["raw_values"], row["reported_plus_minus"]
        temps = {k: _range(*row["conditions_si"][k]) for k in ("T_range_NH_form", "T_range_ND_form")}
        expanded("delta_Ea_D_minus_H", row, Q(raw["Ea_ND_form"]) - Q(raw["Ea_NH_form"]),
                 spreads["delta_Ea_propagated"], conditions=temps,
                 note="Derived from the two formation slopes. The audit JSON gives 2.62, rounded to 2.6 in §6.")
        for key, temp in (("Ea_NH_form", "T_range_NH_form"), ("Ea_ND_form", "T_range_ND_form")):
            expanded(key, row, raw[key], spreads[key], name=key, conditions={"T_temp": temps[temp]})
    elif ident == _KIE:
        for key in ("photoinduced_re_kie_cryogenic_4_to_12K", "thermal_oa_kie_193K"):
            row = rows[key]
            point(key, row, row["raw_values"][0], conditions={"T_temp": _range(*row["conditions_si"]["T_temp"])},
                  note="Approximate KIE. Distinct reaction directions and no numerical uncertainty bounds.")
    return doc


def _read_group(directory, suffix, *, complete=True):
    expected = {ident + suffix: ident for ident in _GROUPS}
    if not directory.exists() and not complete:
        return {}
    if not directory.is_dir():
        raise ValueError(f"missing evidence directory {directory.name}")
    actual = {p.name for p in directory.iterdir()}
    extra, missing = actual - expected.keys(), expected.keys() - actual
    if extra or (complete and missing):
        raise ValueError(f"{directory.name}: unexpected {sorted(extra)}, missing {sorted(missing)}")
    result = {}
    for filename, ident in expected.items():
        if filename not in actual:
            continue
        path = directory / filename
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"expected a regular file: {filename}")
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_object)
        if not isinstance(data, dict) or data.get("observation_id") != ident:
            raise ValueError(f"invalid observation_id in {filename}")
        if data.get("provenance") != (_MD if ident == _BONATI else _LAB):
            raise ValueError(f"missing or mismatched provenance in {filename}")
        result[ident] = data
    return result


def _convert(sources):
    result = {}
    for ident, src in sources.items():
        try:
            result[ident] = _observation(src)
        except (KeyError, IndexError, TypeError, AttributeError, ArithmeticError) as exc:
            raise ValueError(f"invalid source for {ident}") from exc
    return result


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False,
                               allow_nan=False) + "\n", encoding="utf-8")


def materialize(root: Path, *, audit: Path | None = None) -> None:
    """Build a self-contained tree from bundled sources or an explicit audit Markdown file."""
    sources = (_extract(audit) if audit is not None
               else _read_group(_HERE / "sources", ".excerpt.json"))
    observations = _convert(sources)
    copy_sources = audit is not None or root.resolve() != _HERE
    if copy_sources:
        _read_group(root / "sources", ".excerpt.json", complete=False)
    _read_group(root / "observations", ".json", complete=False)
    for ident, doc in observations.items():
        if copy_sources:
            _write(root / "sources" / f"{ident}.excerpt.json", sources[ident])
        _write(root / "observations" / f"{ident}.json", doc)


def load_observations(root: Path) -> dict[str, dict]:
    """Reject missing, additional, simulated, misattributed or stale evidence."""
    sources = _read_group(root / "sources", ".excerpt.json")
    observations = _read_group(root / "observations", ".json")
    for ident, expected in _convert(sources).items():
        if observations[ident] != expected:
            raise ValueError(f"observation does not match its source: {ident}")
    return observations
