# A module-qualified class constructor default (`shapes.Point(1)`) leaves a
# field's `_` undeduced as the bare `Point(1)` does: it names a class, not a
# helper, so the refusal is the same one.
from __future__ import annotations

import shapes


class F:
    p: _ = shapes.Point(1)  # tpyc: error(/takes its type from its default, which for now must be an int, float, bool or str literal/)

    def __init__(self) -> None:
        pass


print(F().p.x)
