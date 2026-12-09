from typing import Final
from tpy import int32, uint32

CASELESS: Final[uint32] = uint32(8)
DEFAULT_GREETING: Final[str] = "hello"

# Recursive aliases a constant or a scalar read builds (imported, so the
# wrapper is complete where a default names it).
type S = str | list[S]
type N = int32 | list[N]
