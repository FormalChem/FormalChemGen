"""Four-layer verification and simulation interfaces."""

from .domain import compact_applicability, evaluate_applicability, validate_card, validate_domain
from .evidence import EvidenceBatch, evaluate_evidence
from .oracle import (FileSidecarOracle, LocalFormulaOracle, MockDeterministicOracle,
                     SimulationOracleProtocol)
from .physical import conservation_residuals, validate_physical
from .pipeline import verify_candidate

__all__ = [
    "EvidenceBatch", "FileSidecarOracle", "LocalFormulaOracle", "MockDeterministicOracle",
    "SimulationOracleProtocol", "compact_applicability", "conservation_residuals",
    "evaluate_applicability", "evaluate_evidence", "validate_card", "validate_domain",
    "validate_physical", "verify_candidate",
]
