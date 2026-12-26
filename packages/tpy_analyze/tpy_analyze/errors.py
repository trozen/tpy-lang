"""What the analysis has no answer for."""

from __future__ import annotations

from tpy_mir import Gap


class NotAnalyzed(Gap):
    """The program has something that no pass knows yet."""
