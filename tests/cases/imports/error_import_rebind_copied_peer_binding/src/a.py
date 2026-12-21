# `a` holds seed's C (by its star import) when it starts `b`, then declares
# its own C.
from seed import *
import b


class C:  # noqa: F811
    def __init__(self) -> None:
        pass

    def v(self) -> int:
        return 2
