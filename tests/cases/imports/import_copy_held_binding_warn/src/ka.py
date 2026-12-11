# `ka` holds seed's names when it starts `kb`, then declares some again.
from seed import S, f, T
import seed as M
import kb


def f() -> int:  # noqa: F811
    return 1


type T = int  # noqa: F811


class M:  # noqa: F811
    @staticmethod
    def v() -> int:
        return 1


# The same declaration again is no redeclaration.
from seed import S  # noqa: E402
