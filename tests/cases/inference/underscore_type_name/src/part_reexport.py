# A class re-exported under a new name and imported as `_`: `_` follows the
# import to the defining module's class, as `from reexport import Spot as
# Item` would -- also beside a local alias named as the class itself.
from __future__ import annotations

import part_reexport_enum
from reexport import Spot as _
from tpy import int32

# Shares the short name of the class `_` imports, which `_` does not name.
type Point = int32


def grow(p: _) -> _:
    p.x += 10
    return p


def main() -> None:
    p = _(1)
    q = grow(p)  # `_` is the class `Point` in the parameter and the result
    q.x += 1
    print("reexport class:", p.x, q.x)
    n: Point = 7
    print("reexport beside alias:", n + 1)
    part_reexport_enum.main()
