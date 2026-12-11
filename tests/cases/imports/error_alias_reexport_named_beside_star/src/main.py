# A named import through a relay is refused beside a star import of the
# same relay too, whichever comes first (BUGS.md#alias-reexport-not-found).
from relay import *
from relay import Shape  # tpyc: error(/'Shape' not found in module 'relay'/)


def f(x: Shape) -> int:
    return 1


print(f("a"))
