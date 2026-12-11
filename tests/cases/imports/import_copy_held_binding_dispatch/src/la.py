# `__all__` is no literal when `lb` star-imports `la`: every public name is
# taken as copied, and `v` is declared again later.
from za import one as v

__all__ = list(["v"])
import lb  # noqa: E402


def v() -> int:  # noqa: F811
    return 1


__all__ = ["v"]
