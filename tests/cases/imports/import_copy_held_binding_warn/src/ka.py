# `ka` holds seed's names (by its star import) when it starts `kb`, then
# declares some again.
from seed import *
import kb


def f() -> int:  # noqa: F811
    return 1


type T = int  # noqa: F811


# The same declaration again is no redeclaration.
from seed import S  # noqa: E402
