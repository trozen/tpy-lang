# `sa` holds seed's C (by its star import) when it starts `sb`, then declares
# its own C.
from seed import *
import sb


class C:  # noqa: F811
    def __init__(self) -> None:
        pass

    def v(self) -> int:
        return 1
