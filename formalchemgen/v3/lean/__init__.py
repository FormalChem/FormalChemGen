"""Read-only Lean discovery and candidate-bound L4 verification."""

from .catalog import CATALOG, Constraint
from .obligations import verify_obligations

__all__ = ["CATALOG", "Constraint", "verify_obligations"]
