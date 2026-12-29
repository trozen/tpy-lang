# Where a package may take the name from: another module, a star, a
# relative import under another name.
import far
from far import sub, near  # tpyc: ok
from far import *
from lists import *


def constants() -> str:
    # Class constants read through the module the package holds.
    return f"{far.sub.C.K} {far.sub.C.D.J} {far.near.C.K} {far.near.C.D.J}"


def main() -> None:
    # `far/sub.py` and `far/near.py` are never loaded.
    print("module", sub.who(), far.sub.who(), near.who(), starred())
    print("constants", constants())
    c = far.sub.C(1)  # tpyc: type(C)
    grow(c)
    print("param", c.n)
    # `__all__` lists two submodules, loaded in its order.
    print("listed", z.who(), a.who())


def grow(c: far.sub.C) -> None:
    c.n += 1
