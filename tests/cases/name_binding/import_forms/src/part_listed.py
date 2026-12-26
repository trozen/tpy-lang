# Modules, one of them a package reached by a dotted import, that `listed`
# imports and names in `__all__`, and a submodule another module takes from its
# package. `pkg.twin` is the submodule from its import on, which attaches it over
# the module `pkg` bound to that name.
from listed import *
from relay import leaf
import pkg.twin
from pkg import twin as loaded


def main() -> None:
    box = other.Box(1)
    box.n += store.count
    print("modules through `__all__`:", box.n, pkg.leaf.first)
    print("a submodule through a relay:", leaf.first)
    print("submodule loaded over the attribute:", loaded.count, pkg.twin.count)
