# An optional view field defaulted by a bytes literal is refused: the
# member initializer would build the view over a temporary (its
# `self.obv = b"xy"` twin is refused alike;
# BUGS.md#bytes-literal-optional-view-owned).
from tpy import BytesView


class O:
    obv: BytesView | None = b"xy"  # tpyc: error(/not yet supported by C\+\+ code generation/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(O().obv)


main()
