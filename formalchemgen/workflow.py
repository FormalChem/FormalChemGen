"""High-level Python workflows shared by the command line and library users."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from importlib import import_module
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from . import (backends, catalog as catalogs, compose, diagram, ir, lean_backend,
               lean_kernel, llm_clients, repair, simulation)


def doctor(formalchem_root=None) -> dict[str, Any]:
    """Probe each dependency independently, including when Z3 is absent."""
    checks = []

    def add(name, ok, detail, required=True):
        checks.append(dict(name=name, ok=bool(ok), required=required, detail=str(detail)))

    add("python", sys.version_info >= (3, 11), sys.version.split()[0])
    root = lean_kernel.resolve_formalchem_root(formalchem_root)
    try:
        add("lean", True, lean_kernel.preflight_lean_env(root)["lean_toolchain"])
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        add("lean", False, exc)
    try:
        backend = lean_backend.detect_lean_library_backend(root)
        count = len(backend.discovered_modules)
        add("chemlib", count, f"{backend.root_namespace}, {count} modules")
    except (OSError, ValueError) as exc:
        add("chemlib", False, exc)
    for name in ("z3", "scipy", "cantera"):
        required = name != "cantera"
        try:
            module = import_module(name)
            version = module.get_version_string() if name == "z3" else module.__version__
            add(name, True, version, required)
        except (ImportError, OSError, AttributeError) as exc:
            add(name, False, exc, required)
    for name, command in (("pdftotext", "pdftotext"), ("sandbox_exec", "/usr/bin/sandbox-exec")):
        path = shutil.which(command)
        add(name, path, path or "unavailable", False)
    try:
        llm = llm_clients.llm_env_status()
    except ValueError:
        llm = dict(configured=False, error="invalid LLM environment settings")
    add("llm", llm["configured"], llm.get("provider", llm.get("error")), False)
    return dict(ok=all(c["ok"] for c in checks if c["required"]), checks=checks,
                simulators=simulation.detect_simulators(), llm=llm)


def _catalog(value):
    if value is None:
        return catalogs.load_default_catalog()
    return value if isinstance(value, catalogs.MorphismCatalog) else catalogs.load_yaml(value)


def _client(output_dir, provider, model, base_url, calls_dir):
    return llm_clients.create_llm_client_from_env(provider=provider, model=model, base_url=base_url,
                                                  calls_dir=calls_dir or Path(output_dir) / "calls")


def _load(value):
    if isinstance(value, (str, Path)):
        # Preserve the judge's rejection of duplicate keys and non-finite numbers.
        return simulation._strict_json_loads(Path(value).read_text(encoding="utf-8"))
    return value


def _system(path):
    return ir.system_from_dict(_load(path))


def _plan(plan, rtol, mesh_rtol):
    overrides = {k: v for k, v in dict(rtol=rtol, mesh_rtol=mesh_rtol).items() if v is not None}

    def configure(data):
        return dict(data, readouts=[dict(row, **overrides) for row in data["readouts"]])

    plan = _load(plan)
    if not overrides:
        return plan
    return configure if plan is None else configure(plan)


def _discovery_objectives(objectives, operating_point):
    from .physics_eval import PhysicsEvaluator, parse_objective_spec

    if isinstance(operating_point, str) and operating_point.lstrip().startswith("{"):
        point = simulation._strict_json_loads(operating_point)
    else:
        point = _load(operating_point) if operating_point is not None else {}
    if not isinstance(point, Mapping) or not all(isinstance(k, str) for k in point):
        raise ValueError("--point requires a JSON object of numeric inputs")
    point = {key: simulation._number(value) for key, value in point.items()}

    defaults = {"complexity": "minimize", "coverage": "maximize"}
    structural, physical = {}, []
    for text in objectives:
        spec = parse_objective_spec(f"{text}:{defaults[text]}" if text in defaults else text)
        if spec.quantity not in defaults:
            physical.append(spec)
            continue
        if spec.target is not None or spec.key in structural:
            raise ValueError(f"invalid or repeated structural objective: {text}")
        structural[spec.key] = spec.direction
    if not physical:
        return None, tuple(structural.items())
    evaluator = PhysicsEvaluator(physical, point, include_complexity="complexity" in structural,
                                 include_coverage="coverage" in structural)
    directions = tuple((key, structural.get(key, direction))
                       for key, direction in evaluator.objective_directions())
    return evaluator, directions


def run_discovery_workflow(seed_morphisms, output_dir, *, domain=None, catalog=None, rounds=4,
                           max_candidates=64, max_lean_compiles=32, llm=False, provider=None,
                           model=None, base_url=None, calls_dir=None, skip_certificates=False,
                           registry_root=None, publish_prefix="discovered", formalchem_root=None,
                           overwrite_registry=False, goal: str | None = None, objectives: Sequence[str] = (),
                           operating_point: Mapping[str, float] | str | Path | None = None):
    """Start a frontier of single-node seeds sharing the selected domain tag."""
    from .supervisor import supervise_discovery

    if not seed_morphisms:
        raise ValueError("provide at least one seed morphism")
    if skip_certificates and registry_root is not None:
        raise ValueError("--skip-certificates cannot be used with --registry")
    catalog = _catalog(catalog)
    morphisms = [catalog.get(key) for key in seed_morphisms]
    tag = morphisms[0].domain_tag if domain is None else domain
    seeds = [compose.seed_system(m.morphism_id, tag, {m.morphism_id: m}) for m in morphisms]
    budget = ir.DiscoveryBudget(max_rounds=rounds, max_candidates=max_candidates,
                                max_lean_compiles=max_lean_compiles)
    evaluator, directions = _discovery_objectives(objectives, operating_point)
    proposer = strategy = None
    if llm:
        client = _client(output_dir, provider, model, base_url, calls_dir)
        proposer = backends.LLMProposer(client, catalog, goal=goal or "")
        strategy = repair.LLMProofRepairer(client)
    return supervise_discovery(seeds, catalog, output_dir, proposer=proposer, budget=budget,
                               evaluator=evaluator, objective_directions=directions,
                               proof_strategy=strategy, verify_certificates=not skip_certificates,
                               registry_root=registry_root, publish_prefix=publish_prefix,
                               formalchem_root=formalchem_root, overwrite_registry=overwrite_registry)


def run_compose_workflow(papers, goal, output_dir, *, client=None, catalog=None, simulate=False,
                         plan=None, expected=None, expected_source="user_supplied", rounds=3,
                         provider=None, model=None, base_url=None, calls_dir=None,
                         allow_untrusted_code=False, allow_process_only=False, rtol=None, mesh_rtol=None, timeout_s=120,
                         skip_certificates=False, registry_root=None, registry_name=None,
                         formalchem_root=None, resume=True, overwrite_registry=False,
                         supervisor_client=None, simulation_runner=None, proof_strategy=None):
    """Compose from papers with an injected client or the configured online provider."""
    from . import literature, registry, supervisor

    if skip_certificates and (registry_root is not None or registry_name is not None):
        raise ValueError("--skip-certificates cannot be used with --registry or --name")
    if registry_name is not None:
        if registry_root is None:
            raise ValueError("--name requires --registry")
        registry.validate_registry_name(registry_name)
    if type(rounds) is not int or not 1 <= rounds <= 10:
        raise ValueError("rounds must be an integer from 1 to 10")
    if client is None:
        client = _client(output_dir, provider, model, base_url, calls_dir)
    common = dict(catalog=_catalog(catalog), formalchem_root=formalchem_root,
                  verify_certificates=not skip_certificates, proof_strategy=proof_strategy, resume=resume)
    if simulate:
        return supervisor.simulation_loop(
            papers, goal, output_dir, client=client, rounds=rounds, registry_root=registry_root,
            registry_name=registry_name, overwrite_registry=overwrite_registry,
            simulation_plan=_plan(plan, rtol, mesh_rtol), simulation_expected=_load(expected),
            simulation_expected_source=expected_source, simulation_runner=simulation_runner,
            simulation_client=client if allow_untrusted_code else None, supervisor_client=supervisor_client,
            allow_untrusted_code=allow_untrusted_code, allow_process_only=allow_process_only,
            timeout_s=timeout_s, **common)
    result = literature.compose_from_papers(client, papers, goal, output_dir, max_rounds=rounds, **common)
    if result["accepted"] and registry_root is not None:
        name = registry_name if registry_name is not None else "model-" + result["system_sha256"][:12]
        result["registry_path"] = str(registry.publish_system(
            registry_root, name, _system(result["system_path"]), cert_dir=result["cert_dir"],
            bundle=ir.bundle_from_dict(_load(result["bundle_path"])), formalchem_root=formalchem_root,
            overwrite=overwrite_registry))
    return dict(result, ok=result["accepted"])


def _wire_pair(value):
    match = re.fullmatch(r"([^:\s]+):([^:\s]+)->([^:\s]+):([^:\s]+)", value)
    if not match:
        raise ValueError("expected wire 'SRC:OUT->DST:IN'")
    src, out, dst, inp = match.groups()
    return (src, out), (dst, inp)


def _wire(value, nodes, new_id):
    (src, out), (dst, inp) = _wire_pair(value)
    src = new_id if src == "$new" else src
    dst = new_id if dst == "$new" else dst
    for port in nodes[src].outputs:
        if port.name == out:
            return ir.Wire(src, out, dst, inp, port.carrier)
    raise ValueError(f"unknown output {src}:{out}")


def _mutate(parents, op, catalog, morphism, node, donor_node, wires):
    base = parents[0]
    if op != "addition" and wires:
        raise ValueError("--wire is only valid for addition")
    if op == "crossover":
        if not node or not donor_node:
            raise ValueError("crossover requires --node and --donor-node")
        return compose.crossover(base, parents[1], node, donor_node)
    if not morphism:
        raise ValueError(f"{op} requires --morphism")
    replacement = catalog.get(morphism)
    if op == "substitution":
        if not node:
            raise ValueError("substitution requires --node")
        return compose.substitution(base, node, replacement)
    if op != "addition":
        raise ValueError(f"unknown mutation {op}")
    nodes = dict(base.nodes)
    if node is None:
        node = morphism
        suffix = 2
        while node in nodes:
            node = f"{morphism}_{suffix}"
            suffix += 1
    if not node or node in nodes:
        raise ValueError(f"invalid new node {node!r}")
    nodes[node] = replacement
    return compose.addition(base, node, replacement, [_wire(w, nodes, node) for w in wires])


def _draw(system, output_dir):
    root = Path(output_dir)
    root.mkdir(exist_ok=True, parents=True)
    rendered = diagram.render_diagram(system)
    files = {}
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        for ext in ("svg", "dot", "json"):
            path = root / f"diagram.{ext}"
            staged = Path(tmp) / path.name
            with staged.open("x", encoding="utf-8") as stream:
                stream.write(getattr(rendered, ext + "_text"))
            os.replace(staged, path)
            files[ext] = str(path)
    return files


def run_mutate_workflow(registry_root, parents, op, output_dir, *, catalog=None, morphism=None,
                        node=None, donor_node=None, wires=(), simulate=False, allow_untrusted_code=False,
                        allow_process_only=False, publish_name=None, skip_certificates=False, formalchem_root=None,
                        overwrite_registry=False, plan=None, expected=None, nodes: Sequence[str] = (),
                        donor_nodes: Sequence[str] = (), entry_wires: Sequence[str] = (),
                        exit_wires: Sequence[str] = ()):
    """Screen and optionally certify, simulate and publish a registry descendant."""
    from . import registry, screen, supervisor

    if publish_name is not None:
        if skip_certificates:
            raise ValueError("--publish-name requires certificate verification")
        registry.validate_registry_name(publish_name)
    count = 2 if op in ("crossover", "subgraph_crossover") else 1
    if len(parents) != count:
        raise ValueError(f"{op} requires {count} parent(s)")
    if op == "subgraph_crossover":
        if not nodes or not donor_nodes or isinstance(nodes, str) or isinstance(donor_nodes, str):
            raise ValueError("subgraph_crossover requires --nodes and --donor-nodes")
        if wires:
            raise ValueError("use --entry-wire or --exit-wire for subgraph_crossover")
    elif nodes or donor_nodes or entry_wires or exit_wires:
        raise ValueError("subgraph arguments require --op subgraph_crossover")
    loaded = []
    for name in parents:
        parent, manifest = registry.load_registry_entry(registry_root, name)
        if manifest["cert_status"] != ir.STATUS_CERT_VERIFIED:
            raise ValueError(f"parent has no verified certificate: {name}")
        loaded.append(parent)
    if op == "subgraph_crossover":
        system = compose.subgraph_crossover(
            loaded[0], loaded[1], nodes, donor_nodes,
            entry_wires=[_wire_pair(w) for w in entry_wires] or None,
            exit_wires=[_wire_pair(w) for w in exit_wires] or None)
    else:
        system = _mutate(loaded, op, _catalog(catalog), morphism, node, donor_node, wires)
    root = Path(output_dir)
    digest = system.canonical_sha256()
    report = screen.screen_system(system)
    supervisor._save(root / "system.json", ir.system_to_dict(system))
    result = dict(ok=False, system_sha256=digest, system_path=str(root / "system.json"),
                  screen_status=report.status, cert_status=ir.STATUS_CERT_NOT_RUN,
                  certification_skipped=skip_certificates, diagrams=_draw(system, root))
    if report.status != ir.STATUS_SCREEN_FEASIBLE:
        return dict(result, error=report.failed_check_id)
    directory = root / "certificate"
    if not skip_certificates:
        bundle = lean_kernel.build_proof_bundle(system, "M" + digest[:12])
        supervisor._save(root / "proof_bundle.json", ir.bundle_to_dict(bundle))
        options = dict(formalchem_root=formalchem_root)
        manifest = lean_kernel.generate_certificate(bundle, directory, system_sha256=digest, **options)
        audit = lean_kernel.verify_certificate(directory, manifest, bundle, **options)
        result.update(cert_status=audit.status, cert_dir=str(directory), bundle_path=str(root / "proof_bundle.json"))
        if audit.status != ir.STATUS_CERT_VERIFIED or audit.system_sha256 != digest:
            return dict(result, error=audit.failed_check_id or "certificate digest mismatch")
    sim = provenance = None
    if simulate:
        out = root / "simulation"
        client = _client(root, None, None, None, None) if allow_untrusted_code else None
        sim = supervisor._simulate(system, _load(plan), _load(expected), out, client=client,
                                   allow_untrusted_code=allow_untrusted_code, allow_process_only=allow_process_only)
        result["simulation"] = sim
        if sim["status"] != "passed" or sim["trust_level"] != "verified":
            return dict(result, error=sim["status"] if not sim["passed"] else "untrusted_simulation")
        provenance = _load(out / "judge/expected_provenance.json")
    if publish_name is not None:
        result["registry_path"] = str(registry.publish_system(
            registry_root, publish_name, system, cert_dir=directory, bundle=bundle,
            simulation_report=sim, expected_provenance=provenance, formalchem_root=formalchem_root,
            overwrite=overwrite_registry))
    return dict(result, ok=True)


def run_simulate_workflow(system_path, output_dir, *, plan=None, expected=None, expected_source="user_supplied",
                          llm=False, provider=None, model=None, base_url=None, calls_dir=None,
                          allow_untrusted_code=False, allow_process_only=False,
                          rtol=None, mesh_rtol=None, timeout_s=120, resume=False):
    """Compare two or more resolutions against supplied targets or analytic prototype values."""
    from .supervisor import _simulate

    system = _system(system_path)
    if llm and not allow_untrusted_code:
        raise PermissionError("--llm requires --allow-untrusted-code for simulation")
    client = _client(output_dir, provider, model, base_url, calls_dir) if llm else None
    result = _simulate(system, _plan(plan, rtol, mesh_rtol), _load(expected), output_dir,
                       expected_source=expected_source, evidence_dir=Path(system_path).parent, client=client,
                       allow_untrusted_code=allow_untrusted_code, allow_process_only=allow_process_only,
                       timeout_s=timeout_s, resume=resume)
    return dict(result, ok=result["passed"] and result["trust_level"] == "verified")


def run_registry_workflow(action, registry_root, *, name=None, system_path=None, cert_dir=None,
                          bundle=None, allow_unverified=False, overwrite=False, formalchem_root=None,
                          output_path=None):
    """List, publish, replay or export an entry. Resolve companion files by system digest."""
    from . import registry

    if action == "list":
        return dict(ok=True, entries=registry.list_registry(registry_root))
    if action == "replay":
        audit = registry.replay_registry_certificate(registry_root, name, formalchem_root=formalchem_root)
        return dict(audit.to_canonical_dict(), ok=audit.status == ir.STATUS_CERT_VERIFIED)
    if action == "export-lab":
        path = registry.export_registry_lab_sidecar(registry_root, name, output_path)
        return dict(ok=True, output_path=str(path))
    if action != "publish":
        raise ValueError(f"unknown registry action {action}")
    path = Path(system_path)
    system = _system(path)
    base = path.parent
    if cert_dir is None:
        candidates = [base / "certificate", base / "certificates" / system.canonical_sha256()]
        if base.name == "systems":
            candidates.append(base.parent / "certificates" / system.canonical_sha256())
        cert_dir = next((p for p in candidates if p.is_dir()), None)
    if bundle is None:
        paths = [base / "proof_bundle.json"]
        if cert_dir is not None:
            paths.append(Path(cert_dir) / "proof_bundle.json")
        bundle = next((p for p in paths if p.is_file()), None)
    proof = ir.bundle_from_dict(_load(bundle)) if bundle is not None else None
    entry = registry.publish_system(registry_root, name, system, cert_dir=cert_dir, bundle=proof,
                                    allow_unverified=allow_unverified, overwrite=overwrite,
                                    formalchem_root=formalchem_root)
    return dict(ok=True, registry_path=str(entry), system_sha256=system.canonical_sha256())


def run_draw_workflow(system_path, output_dir):
    system = _system(system_path)
    return dict(ok=True, system_sha256=system.canonical_sha256(), diagrams=_draw(system, output_dir))
