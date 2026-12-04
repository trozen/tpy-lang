# Nested scopes in a constant initializer's macro argument: a comprehension
# or a lambda resolves its free names past the class body, as CPython does;
# clause 0's iterable is read in the class body.
from typing import Callable, ClassVar, Final

from tpy import int32

from read_macros import is_binop

K: Final[int32] = 11
# A Final computed at program start (a BigInt has no constexpr form).
R: Final[int] = 7


def apply(f: Callable[[int32], int32]) -> int32:
    return f(1)


class Nested:
    K: ClassVar[int32] = 2
    N: Final = 3
    # The comprehension's K is the module Final, not the class's ClassVar.
    COMP: Final[int32] = is_binop([K for i in range(2)])  # tpyc: ok
    # (A generator expression reads the same way; its discarded frame fails
    # the strict build, BUGS.md#discarded-macro-arg-genexpr-emitted.)
    # Clause 0's iterable reads the class body's earlier N.
    FIRST: Final[int32] = is_binop([i for i in range(N)])  # tpyc: ok
    # The lambda's own parameter K shadows both.
    LAM: Final[int32] = is_binop(apply(lambda K: K + 1))  # tpyc: ok


# A lambda parameter named like the runtime Final R is the lambda's own: the
# constant stays a C++ constant expression, as one reading R in the
# discarded argument does.
SHADOWED: Final[int32] = is_binop(apply(lambda R: R + 1))  # tpyc: ok
DISCARDED: Final[int32] = is_binop(R + 1)  # tpyc: ok


def main() -> None:
    print("nested:", Nested.COMP, Nested.FIRST, Nested.LAM)
    print("runtime shadow:", SHADOWED, DISCARDED)
