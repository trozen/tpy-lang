# A module-qualified class constructor default (`shapes.Point(1)`) is
# refused as the bare `Point(1)` is: it constructs per instance, so it is no
# field default, whatever the field's type.
from __future__ import annotations

import shapes


class F:
    p: _ = shapes.Point(1)  # tpyc: error(/Default field value must be a constant expression.*; compute it in '__init__'/)

    def __init__(self) -> None:
        pass


print(F().p.x)
