# `na` holds seed's C (by its star import) when it starts `nb`, then declares
# its own C.
from seed import *
import nb


class C:  # noqa: F811
    def __init__(self) -> None:
        pass

    def v(self) -> int:
        return 1
