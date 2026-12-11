# `na` holds seed's C when it starts `nb`, then declares its own C.
from seed import C
import nb


class C:  # noqa: F811
    def __init__(self) -> None:
        pass

    def v(self) -> int:
        return 1
