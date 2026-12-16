"""Persistent compositions and replayable Lean certificates.

The unsigned manifest detects accidental corruption only. Its cert_status
records the publication outcome, including in Lab exports. For formal trust,
use replay_registry_certificate and require STATUS_CERT_VERIFIED.
"""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
from typing import Any

from . import __version__, diagram, ir, lab_bridge, lean_kernel, screen
from .canonical import check_lean_ident


_INDEX = "formalchemgen.registry@1"
_MANIFEST = "formalchemgen.registry_entry_manifest@1"
_CERT = "certificate_manifest.json"
_REQUIRED = {"system.json", "diagram.json", "diagram.dot", "diagram.svg"}
_OPTIONAL = {"proof_bundle.json", "simulation_report.json", "expected_provenance.json"}
_PRIVATE = {"excerpt", "excerpts", "pages", "sources", "quote", "quotes", "text",
            "full_text", "raw_text", "paper_text", "source_text", "calls", "sources.json"}
_METADATA = {"status", "trust_level", "anti_hardcode_level", "passed", "expected_source",
             "source", "source_type", "source_id", "basis", "page", "quote_hash",
             "sandbox_mode", "runner_kind", "attempts", "resumed", "fingerprint",
             "max_relative_error", "max_mesh_change", "summary"}
_screen_lock = threading.Lock()


def validate_registry_name(name: str) -> str:
    if type(name) is not str or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", name) or ".." in name:
        raise ValueError(f"invalid registry name: {name!r}")
    return name


def _entry_path(root: Path, name: str) -> Path:
    base = root / "compositions"
    entry = base / validate_registry_name(name)
    if base.is_symlink() or entry.is_symlink() or entry.resolve().parent != base.resolve():
        raise ValueError("unsafe registry entry path")
    return entry


def _screen(system: ir.ComposedSystem) -> None:
    # screen_system uses Z3's shared default context, even across registries.
    with _screen_lock:
        result = screen.screen_system(system)
    if result.status != ir.STATUS_SCREEN_FEASIBLE:
        raise ValueError(f"system failed screening: {result.failed_check_id}")


@contextmanager
def _registry_lock(root: Path, *, write: bool):
    if write:
        root.mkdir(parents=True, exist_ok=True)
    flags = os.O_NOFOLLOW | os.O_NONBLOCK | (os.O_RDWR | os.O_CREAT if write else os.O_RDONLY)
    try:
        fd = os.open(root / "registry.json.lock", flags, 0o600)
    except FileNotFoundError:
        if write:
            raise
        # Read-only copies of entries may have no lock file.
        yield
        return
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("invalid registry lock")
        fcntl.flock(fd, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
        yield
    finally:
        os.close(fd)


def _read(path: Path) -> bytes:
    if path.is_symlink():
        raise ValueError(f"symbolic link disallowed: {path}")
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"invalid registry file: {path}")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            return stream.read()
    finally:
        os.close(fd)


def _json(data: Any) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def _reject_constant(value: str):
    raise ValueError(f"non-finite JSON value: {value}")


def _object(data: bytes) -> dict[str, Any]:
    value = json.loads(data, parse_constant=_reject_constant)
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


def _atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / "payload.json"
        staged.write_bytes(_json(value))
        os.replace(staged, path)


def list_registry(registry_root: Path | str) -> list[dict[str, Any]]:
    """Read the atomically published index without asserting certificate trust."""
    try:
        index = _object(_read(Path(registry_root) / "registry.json"))
    except FileNotFoundError:
        return []
    entries = index.get("entries")
    if (index.get("schema") != _INDEX or not isinstance(entries, list)
            or not all(isinstance(row, dict) and isinstance(row.get("name"), str) for row in entries)):
        raise ValueError("invalid registry index")
    return entries


def _check_private(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if type(key) is not str or key.strip().casefold() in _PRIVATE:
                raise ValueError(f"private or invalid metadata field: {key!r}")
            _check_private(item)
    elif isinstance(value, (tuple, list)):
        for item in value:
            _check_private(item)


def _metadata(data: Mapping[str, Any], digest: str) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise ValueError("expected a metadata object")
    # Snapshot before validating. Keep the summary and digests, omit raw results,
    # prompts, judge points and arbitrary extra fields from the public copy.
    record = _object(_json(dict(data)))
    _check_private(record)
    if record.get("system_sha256") not in (None, digest):
        raise ValueError("metadata belongs to another system")
    return {k: v for k, v in record.items() if k in _METADATA or k.endswith("_sha256")}


def _certificate_names(bundle: ir.ProofBundle) -> tuple[str, ...]:
    prefix = check_lean_ident(bundle.module_prefix)
    return prefix + "Statement.lean", prefix + "Proof.lean", _CERT


def _certificate_files(directory: Path, bundle: ir.ProofBundle) -> dict[str, bytes]:
    if directory.is_symlink():
        raise ValueError("certificate directory is a symbolic link")
    return {"certificate/" + name: _read(directory / name) for name in _certificate_names(bundle)}


def _verify(directory: Path, bundle: ir.ProofBundle, system: ir.ComposedSystem,
            formalchem_root: Path | str | None) -> ir.VerificationResult:
    # The kernel checks canonical regeneration against the supplied bundle.
    # A digest in its manifest alone cannot bind that bundle to this system.
    required = lean_kernel.build_proof_bundle(system, bundle.module_prefix)
    statements = {o.theorem_name: o.lean_statement for o in bundle.obligations}
    if any(statements.get(o.theorem_name) != o.lean_statement for o in required.obligations):
        raise ValueError("proof bundle omits or changes a system obligation")
    result = lean_kernel.verify_certificate(directory, directory / _CERT, bundle,
                                            formalchem_root=formalchem_root)
    if result.system_sha256 != system.canonical_sha256():
        raise ValueError(f"certificate system digest mismatch ({result.status})")
    return result


def _proof_files(system, cert_dir, bundle, formalchem_root, allow_unverified):
    if allow_unverified is not True and (cert_dir is None or bundle is None):
        raise ValueError("publication requires cert_dir and bundle")
    if bundle is None:
        return {}, ir.STATUS_CERT_NOT_RUN
    files = {"proof_bundle.json": _json(ir.bundle_to_dict(bundle))}
    if cert_dir is None:
        return files, ir.STATUS_CERT_NOT_RUN
    directory = Path(cert_dir)
    try:
        certificate = _certificate_files(directory, bundle)
    except FileNotFoundError as exc:
        raise ValueError("incomplete certificate") from exc
    files.update(certificate)
    if allow_unverified is True:
        return files, ir.STATUS_CERT_NOT_RUN
    result = _verify(directory, bundle, system, formalchem_root)
    if result.status != ir.STATUS_CERT_VERIFIED:
        raise ValueError(f"certificate verification failed: {result.status}")
    if certificate != _certificate_files(directory, bundle):
        raise ValueError("certificate changed during verification")
    return files, result.status


def _prepare_files(system, cert_dir, bundle, simulation_report, expected_provenance,
                   formalchem_root, allow_unverified):
    digest = system.canonical_sha256()
    report = _metadata(simulation_report, digest) if simulation_report is not None else {}
    if simulation_report is not None and (report.get("trust_level") != "verified"
                                          or report.get("status") == "verifier_tamper"):
        raise ValueError("untrusted simulation report")
    provenance = _metadata(expected_provenance, digest) if expected_provenance is not None else None
    files, status = _proof_files(system, cert_dir, bundle, formalchem_root, allow_unverified)
    if simulation_report is not None:
        files["simulation_report.json"] = _json(report)
    if provenance is not None:
        files["expected_provenance.json"] = _json(provenance)

    rendered = diagram.render_diagram(system)
    files["system.json"] = _json(ir.system_to_dict(system))
    files["diagram.svg"] = rendered.svg_text.encode()
    files["diagram.dot"] = rendered.dot_text.encode()
    files["diagram.json"] = rendered.json_text.encode()
    summary = dict(system_sha256=digest, structural_sha256=system.structural_sha256(),
                   cert_status=status, sim_status=report.get("status"),
                   sim_trust_level=report.get("trust_level"),
                   anti_hardcode_level=report.get("anti_hardcode_level"))
    return files, summary


def publish_system(
    registry_root: Path | str, name: str, system: ir.ComposedSystem, *,
    cert_dir: Path | str | None = None, bundle: ir.ProofBundle | None = None,
    simulation_report: Mapping[str, Any] | None = None,
    expected_provenance: Mapping[str, Any] | None = None,
    formalchem_root: Path | str | None = None, title: str | None = None,
    allow_unverified: bool = False, overwrite: bool = False, default_fallbacks=(),
) -> Path:
    """Publish a screened composition. Explicitly skipped verification records not_run."""
    root = Path(registry_root)
    validate_registry_name(name)
    _screen(system)
    with _registry_lock(root, write=True):
        entry = _entry_path(root, name)
        entries = list_registry(root)
        entry.parent.mkdir(exist_ok=True)
        matches = [e["name"] for e in entries if e["name"].casefold() == name.casefold()]
        matches.extend(p.name for p in entry.parent.iterdir() if p.name.casefold() == name.casefold())
        if matches and (overwrite is not True or any(alias != name for alias in matches)):
            raise FileExistsError(entry)
        replacing = entry.exists()
        if replacing and (overwrite is not True or not entry.is_dir()):
            raise FileExistsError(entry)

        files, summary = _prepare_files(system, cert_dir, bundle, simulation_report,
                                        expected_provenance, formalchem_root, allow_unverified)
        if default_fallbacks:
            summary["default_fallbacks"] = lab_bridge._fallback_strings(default_fallbacks)
        manifest = dict(schema=_MANIFEST, name=name, **summary,
                        files={key: sha256(data).hexdigest() for key, data in files.items()})
        rows = [e for e in entries if e["name"] != name]
        rows.append(dict(name=name, title=title if title is not None else system.name,
                         path=f"compositions/{name}", **summary))
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            staged, previous = Path(tmp) / "new", Path(tmp) / "previous"
            staged.mkdir()
            for key, data in files.items():
                path = staged / key
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data)
            (staged / "manifest.json").write_bytes(_json(manifest))
            # Lean may have run for some time since the initial path check.
            entry = _entry_path(root, name)
            if replacing:
                # Never discard unrelated files under an existing directory.
                _load(entry)
                os.replace(entry, previous)
            try:
                entry.mkdir()
                try:
                    os.replace(staged, entry)
                except OSError:
                    entry.rmdir()  # Release our empty reservation.
                    raise
                _atomic_json(root / "registry.json", dict(schema=_INDEX, entries=rows))
            except BaseException:
                if not staged.exists():
                    os.replace(entry, staged)
                if previous.exists():
                    os.replace(previous, entry)
                raise
    return entry


def _load(entry: Path) -> tuple[ir.ComposedSystem, dict[str, Any], ir.ProofBundle | None]:
    manifest = _object(_read(entry / "manifest.json"))
    if manifest.get("schema") != _MANIFEST or manifest.get("name") != entry.name:
        raise ValueError("invalid registry entry manifest")
    files = manifest.get("files")
    if not isinstance(files, dict) or not _REQUIRED.issubset(files):
        raise ValueError("incomplete registry entry manifest")

    # Only open known local paths, never paths supplied by the manifest.
    names = {p.name for p in entry.iterdir()}
    if not _REQUIRED <= names or names - _REQUIRED - _OPTIONAL - {"manifest.json", "certificate"}:
        raise ValueError("unexpected registry entry contents")
    payloads = {key: _read(entry / key) for key in names - {"manifest.json", "certificate"}}
    if any(files.get(key) != sha256(data).hexdigest() for key, data in payloads.items()):
        raise ValueError("registry SHA-256 mismatch")
    bundle = None
    if "proof_bundle.json" in payloads:
        bundle = ir.bundle_from_dict(_object(payloads["proof_bundle.json"]))
    if "certificate" in names:
        directory = entry / "certificate"
        if (bundle is None or directory.is_symlink() or not directory.is_dir()
                or {p.name for p in directory.iterdir()} != set(_certificate_names(bundle))):
            raise ValueError("unexpected certificate contents")
        for key, data in _certificate_files(directory, bundle).items():
            if files.get(key) != sha256(data).hexdigest():
                raise ValueError("certificate SHA-256 mismatch")
            payloads[key] = data
    if files.keys() != payloads.keys():
        raise ValueError("registry file inventory mismatch")
    if (manifest.get("cert_status") not in (ir.STATUS_CERT_NOT_RUN, ir.STATUS_CERT_VERIFIED)
            or (manifest["cert_status"] == ir.STATUS_CERT_VERIFIED and "certificate" not in names)):
        raise ValueError("inconsistent registry certificate status")

    system = ir.system_from_dict(_object(payloads["system.json"]))
    if (system.canonical_sha256() != manifest.get("system_sha256")
            or system.structural_sha256() != manifest.get("structural_sha256")):
        raise ValueError("registry system digest mismatch")
    _screen(system)
    return system, manifest, bundle


def load_registry_entry(registry_root: Path | str, name: str) -> tuple[ir.ComposedSystem, dict[str, Any]]:
    root = Path(registry_root)
    with _registry_lock(root, write=False):
        system, manifest, _ = _load(_entry_path(root, name))
    return system, manifest


def replay_registry_certificate(registry_root: Path | str, name: str, *,
                                formalchem_root: Path | str | None = None) -> ir.VerificationResult:
    """Recompile the stored certificate and return the kernel's audit result."""
    root = Path(registry_root)
    with _registry_lock(root, write=False):
        entry = _entry_path(root, name)
        system, manifest, bundle = _load(entry)
        if bundle is None or "certificate/" + _CERT not in manifest["files"]:
            raise FileNotFoundError("replay requires a proof bundle and certificate")
        return _verify(entry / "certificate", bundle, system, formalchem_root)


def export_registry_lab_sidecar(registry_root: Path | str, name: str, output_path: Path | str, *,
                                default_fallbacks=(), unmodeled_gaps=(), material_ids=None,
                                domain_validator=None) -> Path:
    root, output = Path(registry_root), Path(output_path)
    with _registry_lock(root, write=False):
        system, manifest, bundle = _load(_entry_path(root, name))
        digest = system.canonical_sha256()
        ref = ir.SystemRef(system_sha256=digest, spec_sha256=system.structural_sha256(),
                           domain_tag=system.domain_tag, name=system.name,
                           module_prefix=bundle.module_prefix if bundle else "M" + digest[:12],
                           obligations=bundle.obligations if bundle else (),
                           screen_status=ir.STATUS_SCREEN_FEASIBLE, cert_status=manifest["cert_status"],
                           producer_version=__version__)
        fallbacks = [*manifest.get("default_fallbacks", ()), *lab_bridge._fallback_strings(default_fallbacks)]
        record = lab_bridge.export_system_ref(ref, system=system, default_fallbacks=fallbacks,
                                              unmodeled_gaps=unmodeled_gaps, material_ids=material_ids,
                                              domain_validator=domain_validator)
        target = output.parent.resolve() / output.name
        # APFS may preserve different spellings of the same registry root.
        for parent in target.parents:
            if parent.exists() and parent.samefile(root):
                first = target.relative_to(parent).parts[0].casefold()
                if first in {"compositions", "registry.json", "registry.json.lock"}:
                    raise ValueError("sidecar would modify registry contents")
                break
        _atomic_json(target, record)
    return output
