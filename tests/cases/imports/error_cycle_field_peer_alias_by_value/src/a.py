from __future__ import annotations
import b


class R:
    t: b.Tree  # tpyc: error(/Cyclic import: field 'R\.t' stores 'Tree' from 'b' by value/)

    def __init__(self, t: b.Tree) -> None:
        self.t = t
