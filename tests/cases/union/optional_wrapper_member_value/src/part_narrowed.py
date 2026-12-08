# Narrowed sources at the pointer form `Expr | None`: an Optional payload
# member, a narrowed whole wrapper as an operator operand, and an Optional
# narrowed twice -- each passed as the storage it names.
from tpy import int32, readonly
from fixtures import Expr, grow


def push(x: Expr | None) -> int32:
    if x is None:
        return 8
    return grow(x)


class K:
    # An operand is read only (a dunder does not write it); the render pins
    # that the narrowed operand passes `&(m)`, not a copy.
    def __add__(self, o: Expr | None) -> int32:
        if o is None:
            return 8
        return 11


def rlen(e: readonly[Expr]) -> int32:
    if isinstance(e, list):
        return len(e)
    return -1


def size(x: readonly[Expr] | None) -> int32:
    if x is None:
        return -1
    return rlen(x)


def size2(x: readonly[Expr | None]) -> int32:
    return 8 if x is None else 11


def ro_narrowed(e: readonly[Expr]) -> None:
    if isinstance(e, list):
        # A readonly narrowed name passes its own storage at a readonly
        # pointer: the callee reads the caller's list, no copy.
        print("readonly narrowed", size(e), size2(e))  # tpyc: ok


def opt_payload() -> None:
    o: int32 | None = 4
    if o is not None:
        # The payload is the member value the temporary is built from.
        print("opt payload", push(o))  # tpyc: ok


def operand() -> None:
    k = K()
    m: Expr = [1]
    if isinstance(m, list):
        # The narrowed operand passes its own storage.
        print("operand", k + m, len(m))  # tpyc: ok


def twice(x: Expr | None) -> int32:
    if x is not None:
        if isinstance(x, list):
            # Narrowed twice, the parameter still passes its own pointer.
            return push(x)  # tpyc: ok
    return 0


def opt_then_isinstance() -> None:
    e: Expr = [1]
    print("twice param", twice(e))
    x: Expr | None = None
    x = e
    if x is not None:
        if isinstance(x, list):
            # The local narrowed twice passes its own pointer too.
            print("twice local", push(x))  # tpyc: ok
    if isinstance(e, list):
        print("twice after", len(e))


def main() -> None:
    m: Expr = [1]
    if isinstance(m, list):
        m.append(2)
    ro_narrowed(m)
    opt_payload()
    operand()
    opt_then_isinstance()
