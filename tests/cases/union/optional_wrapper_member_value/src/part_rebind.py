# Rebind and walrus of a pointer-form `Expr | None` local to a member value:
# the local points at an `Expr` the write builds, never at nothing.
from tpy import int32
from fixtures import Expr


def check(x: Expr | None) -> int32:
    return 8 if x is None else 11


def rebind() -> None:
    x: Expr | None = None
    print("rebind none", check(x))
    # The rebind builds the member into the local's own `Expr`.
    x = 0  # tpyc: ok
    print("rebind zero", check(x))
    v = 5
    x = v  # tpyc: ok
    print("rebind var", check(x))


def walrus() -> None:
    x: Expr | None = None
    # The walrus writes the same storage the rebind does.
    print("walrus", check(x := 3))  # tpyc: ok
    print("walrus after", check(x))


def main() -> None:
    rebind()
    walrus()
