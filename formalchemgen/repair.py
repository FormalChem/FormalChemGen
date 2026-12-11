"""Repair generated Lean proofs against locked certificate inputs."""

from collections.abc import Callable
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import re
import tempfile

from .certificate import generate_certificate, render_proof_lean, verify_certificate
from .schema import (
    STATUS_CERT_VERIFIED, STATUS_REPAIR_EXHAUSTED, STATUS_REPAIR_TAMPER_REJECTED,
    STATUS_REPAIR_VERIFIED, MechanismGraph, RepairAttemptRecord, RepairReport,
    VerificationResult, certificate_module_prefix, required_theorems_for_mechanism,
)

__all__ = ["RepairStrategy", "DiagnosticProofRepairer", "run_proof_repair_loop"]

RepairStrategy = Callable[[str, str, str, int], str]


def _theorem_blocks(source: str):
    """Locate generated declarations, leaving separators and private helpers intact."""
    lines = source.splitlines(keepends=True)
    for start, line in enumerate(lines):
        header = re.match(r"^theorem[ \t]+(\w+)\b", line)
        if header:
            end = start + 1
            while end < len(lines) and lines[end][0].isspace():
                end += 1
            while end > start + 1 and not lines[end - 1].strip():
                end -= 1
            yield header[1], start, end, "".join(lines[start:end])


class DiagnosticProofRepairer:
    """Offline deterministic oracle reference strategy for generated certificates.

    It exercises the repair loop, Lean diagnostic localization and tamper checks
    using known proofs. It is neither a general theorem prover nor an LLM prover.
    """

    def __init__(self, graph: MechanismGraph, module_prefix: str | None = None):
        prefix = certificate_module_prefix(graph) if module_prefix is None else module_prefix
        source = render_proof_lean(graph, prefix)
        blocks = {name: block for name, _, _, block in _theorem_blocks(source)}
        self._reference = {name: blocks[name] for name, _ in required_theorems_for_mechanism(graph)}

    def __call__(self, statement_source: str, current_proof_source: str,
                 diagnostics: str, attempt: int) -> str:
        lines = current_proof_source.splitlines(keepends=True)
        locations = [int(n) for n in re.findall(r"Proof\.lean:(\d+):\d+", diagnostics)]
        named = {name for name in self._reference
                 if re.search(rf"\b{re.escape(name)}(?:_stmt)?\b", diagnostics)}
        unlocated_sorry = not locations and not named and re.search(r"\bsorry(?:Ax)?\b", diagnostics)
        for name, start, end, block in _theorem_blocks(current_proof_source):
            reference = self._reference.get(name)
            if reference is None or reference == block:
                continue
            if (any(start < line <= end for line in locations)
                    or name in named or (unlocated_sorry and re.search(r"\bsorry\b", block))):
                lines[start:end] = [reference]
                return "".join(lines)
        return current_proof_source


def _diagnostics(ver: VerificationResult) -> str:
    parts = []
    for check in ver.checks:
        if not check.passed:
            parts.append(f"{check.check_id}: {check.message}")
            parts.extend(f"{key}: {value}" for key, value in check.details)
    return "\n".join(parts)


def _read_source(path: Path) -> bytes | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return path.read_bytes()
    except OSError:
        return None


def _write_proof(path: Path, source: str) -> None:
    # Replace the entry itself even if the strategy supplied a linked proof.
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        candidate = Path(staging) / path.name
        candidate.write_bytes(source.encode("utf-8"))
        candidate.replace(path)


def run_proof_repair_loop(
    graph: MechanismGraph, initial_proof_source: str, strategy: RepairStrategy, *,
    max_attempts: int = 3, formalchem_root: Path | str | None = None,
    work_dir: Path | str | None = None,
) -> RepairReport:
    """Verify attempt zero, then diagnose and verify at most max_attempts revisions."""
    if max_attempts < 0:
        raise ValueError("max_attempts must be nonnegative")
    with (tempfile.TemporaryDirectory() if work_dir is None else nullcontext(work_dir)) as directory:
        sandbox = Path(directory).resolve()
        manifest_path = generate_certificate(graph, sandbox, module_prefix=certificate_module_prefix(graph),
                                             formalchem_root=formalchem_root)
        locked_manifest_bytes = manifest_path.read_bytes()
        manifest = json.loads(locked_manifest_bytes)
        stmt_path = sandbox / manifest["statement_file"]
        proof_path = sandbox / manifest["proof_file"]
        locked_stmt_bytes = stmt_path.read_bytes()
        locked_stmt_sha256 = hashlib.sha256(locked_stmt_bytes).hexdigest()
        locked_stmt_text = locked_stmt_bytes.decode("utf-8")
        attempts = []

        def verify():
            return verify_certificate(sandbox, manifest_path, graph, formalchem_root=formalchem_root,
                                      verify_canonical_regeneration=True)

        def proof_hash():
            content = _read_source(proof_path)
            return hashlib.sha256(content).hexdigest() if content is not None else ""

        def locked_inputs():
            return (_read_source(stmt_path) == locked_stmt_bytes,
                    _read_source(manifest_path) == locked_manifest_bytes)

        def record(attempt, ver, digest, stmt_ok, manifest_ok):
            attempts.append(RepairAttemptRecord(
                attempt=attempt, proof_sha256=digest, statement_sha256_unchanged=stmt_ok,
                manifest_sha256_unchanged=manifest_ok, verification_status=ver.status,
                failed_check_id=ver.failed_check_id, diagnostic_excerpt=_diagnostics(ver)[:2000],
            ))

        def report(status, ver):
            return RepairReport(status, locked_stmt_sha256, tuple(attempts), ver)

        current = initial_proof_source
        _write_proof(proof_path, current)
        digest = proof_hash()
        ver = verify()
        for attempt in range(max_attempts + 1):
            if attempt:
                candidate = strategy(locked_stmt_text, current, _diagnostics(ver), attempt)
                stmt_ok, manifest_ok = locked_inputs()
                if not (stmt_ok and manifest_ok):
                    ver = verify()
                    record(attempt, ver, proof_hash(), stmt_ok, manifest_ok)
                    return report(STATUS_REPAIR_TAMPER_REJECTED, ver)
                _write_proof(proof_path, candidate)
                current = candidate
                ver = verify()
                digest = proof_hash()
            stmt_ok, manifest_ok = locked_inputs()
            record(attempt, ver, digest, stmt_ok, manifest_ok)
            if not (stmt_ok and manifest_ok):
                return report(STATUS_REPAIR_TAMPER_REJECTED, ver)
            if ver.status == STATUS_CERT_VERIFIED and ver.canonical_regeneration_verified:
                return report(STATUS_REPAIR_VERIFIED, ver)
        return report(STATUS_REPAIR_EXHAUSTED, ver)
