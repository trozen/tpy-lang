# `abs` is listed and held (by the star import of seed) when `wb` star-imports
# `wa`; the final `__all__` drops it and `wa` declares it again.
__all__ = ["abs"]
from seed import *  # noqa: E402
import wb  # noqa: E402
__all__ = []


def abs(x: int) -> int:  # noqa: F811
    return 77
