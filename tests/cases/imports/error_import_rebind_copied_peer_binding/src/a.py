# `a` holds seed's C when it starts `b`, then declares its own C.
from seed import C
import b


class C:  # noqa: F811
    def __init__(self) -> None:
        pass

    def v(self) -> int:
        return 2
