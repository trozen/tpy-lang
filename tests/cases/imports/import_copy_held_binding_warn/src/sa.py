# `sa` holds seed's C when it starts `sb`, then declares its own C.
from seed import C
import sb


class C:  # noqa: F811
    def __init__(self) -> None:
        pass

    def v(self) -> int:
        return 1
