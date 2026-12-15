# A generic `@native` class's `T | None` parameter at `T := readonly[U]`,
# called with None from a generic body at `U = P`: the None is built at the
# parameter's declared slot, as the TPy twin's is (the binding's C++ takes
# `opt_val_or_ptr_t<T>`). Left out on purpose: `U = readonly[P]`, which
# fails the C++ build (BUGS.md#native-generic-readonly-arg-none-slot), and the
# monomorphic `G[readonly[P]]`, refused at code generation
# (BUGS.md#native-generic-concrete-optional-param-arg-shape).
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import readonly
from tpy.extern import native
from fixtures import P


@native
class G[T]:
    def __init__(self) -> None: ...

    def empty(self, o: T | None) -> bool: ...


class TwinG[T]:
    def __init__(self) -> None:
        pass

    def empty(self, o: T | None) -> bool:
        return o is None


def at[U](p: U) -> None:
    g = G[readonly[U]]()
    h = TwinG[readonly[U]]()
    # The subject: the None takes the binding's declared `T | None` slot.
    print("generic none:", g.empty(None), h.empty(None))  # tpyc: ok


def main() -> None:
    p = P(3)
    at(p)
