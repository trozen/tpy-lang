"""The printer's input for one module (`AnalyzedModule`): its lowered
bodies and the MIR verdicts over them."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..identity_map import IdentityMap

if TYPE_CHECKING:
    from ..mir.collect import MIRBodyVerdict
    from ..thir.module import LoweredModule


@dataclass(frozen=True)
class AnalyzedModule:
    """A module lowered ahead of printing (`lowered`) with MIR's verdicts
    over its bodies, in `--dump-mir` order (`verdicts`; rows a refused body,
    an overload stub or the module init gets included), and each verdict of
    a lowered body by its THIR body's identity (`by_source`). A library
    module, or a run without MIR, has none. Only the test harness asks MIR
    for the storage certificate: a build's verdicts carry none
    (`MIRBodyVerdict.storage` is None), so a reader of the certificate must
    not run on them."""
    lowered: 'LoweredModule'
    verdicts: 'tuple[MIRBodyVerdict, ...]' = ()
    by_source: IdentityMap = field(default_factory=IdentityMap)

    def verdict_of(self, source: object) -> 'MIRBodyVerdict | None':
        """The verdict MIR gave lowered body `source`, if any."""
        return self.by_source.get(source)
