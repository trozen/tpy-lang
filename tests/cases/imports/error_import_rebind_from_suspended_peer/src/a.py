from tpy import int32


class C:
    def __init__(self) -> None:
        pass

    def v(self) -> int32:
        return 1


# `b` is suspended at its `import a` and has no C yet.
from b import C  # tpyc: error(/'from b import C' \(line 13\) rebinds 'C', which line 4 binds to its definition/)
