# A module `type` alias named as an imported module rebinds the name: a
# dotted annotation through it names no module member.
from __future__ import annotations

import shapes
from tpy import int32

type shapes = int32


def show(p: shapes.Point) -> None:  # tpyc: error(/Unsupported qualified type: shapes\.Point/)
    print(p)


print(1)
