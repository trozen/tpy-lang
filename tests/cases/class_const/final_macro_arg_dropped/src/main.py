# A call macro's argument it drops is never analyzed (the macro sees only
# its syntax): a constant initializer whose macro discards a non-constant
# argument compiles. CPython would evaluate the argument; a macro that drops
# a runtime argument breaks its CPython-fallback contract (TODO.md "call-macro
# argument paste lint").
from typing import ClassVar, Final

from tpy import int32

from counter_source import counter
from shape_macro import is_binop

x = 7
y = 3
K: int32 = 11


class F:
    v: int32 = 1

    def __init__(self) -> None:
        pass


class M:
    K: Final = 1


class Prop:
    def __init__(self) -> None:
        pass

    @property
    def v(self) -> int32:
        return 5


# imported variable
IMPORTED: Final[int32] = is_binop(counter + 1)  # tpyc: ok
# plain module variable
NONFINAL: Final[int32] = is_binop(x + 1)  # tpyc: ok
# instance field read
FIELD: Final[int32] = is_binop(F().v + 1)  # tpyc: ok
# member read
MEMBER: Final = is_binop(M.K + 1)  # tpyc: ok
# property read
PROPERTY: Final[int32] = is_binop(Prop().v + 1)  # tpyc: ok
# generator expression reading a plain variable
GENEXPR: Final[int32] = is_binop(sum(z + y for z in range(2)) + 1)  # tpyc: ok


class C:
    V: ClassVar = 3
    # mutable ClassVar
    X: Final = is_binop(V + 1)  # tpyc: ok
    W: Final[int32] = 2
    # comprehension reading the module's plain K past the class body
    COMP: Final[int32] = is_binop([K for i in range(2)])  # tpyc: ok


# a block Final reading a Final the module binds only later compiles too;
# its value is not printed: BUGS.md#block-final-value-dropped
if True:
    BLOCK: Final[int32] = is_binop(X2 + 1)  # tpyc: ok
X2: Final[int32] = 2

print("imported", IMPORTED)
print("nonfinal", NONFINAL)
print("field", FIELD)
print("member", MEMBER)
print("property", PROPERTY)
print("genexpr", GENEXPR)
print("classvar", C.X)
print("comp", C.COMP)
