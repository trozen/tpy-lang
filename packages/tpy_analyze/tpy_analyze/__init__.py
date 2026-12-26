"""From THIR to MIR, and what it answers about each function."""

from .errors import NotAnalyzed
from .program import Analysis, analyze

__all__ = ["Analysis", "NotAnalyzed", "analyze"]
