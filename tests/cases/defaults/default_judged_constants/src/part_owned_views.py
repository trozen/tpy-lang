# Owned and stored forms of a default, a module-qualified constructor read
# where the caller shadows its argument, and static strings at view fields.
from typing import Any, Final
import tpy
from tpy import BytesView, Own, StrView, int32, int64, float32, char
import part_parent

K: Final[int32] = 4
S: Final[str] = "a\0b"
FS: Final[str] = "fs"
FV: Final[StrView] = "fv"


# An owned str parameter takes the owned form of a Final read and a literal.
def own_ref(x: Own[str] = S) -> int:  # tpyc: ok
    return len(x)


def own_lit(x: Own[str] = "c\0de") -> int:  # tpyc: ok
    return len(x)


# A module-qualified constructor's argument is the module's K, not the
# caller's local of that name.
def qualified(x: int64 = tpy.int64(K), y: int32 = 0) -> int64:  # tpyc: ok
    return x


# A float32 member of a union takes the float32 value once.
def f32u(x: float32 | float = float32(1.5)) -> str:  # tpyc: ok
    return "f32" if isinstance(x, float32) else "f64"


# A one-character str at a type parameter bound to char is a char.
def pick[T](a: T, x: T = "q") -> T:  # tpyc: ok
    return x


class Stored:
    # A union holding None stores None (the generated C++ pins `{}`).
    n: int32 | str | None = None  # tpyc: ok

    def __init__(self) -> None:
        pass


class Later:
    K: Final[int32] = 6


# A free function's prototype reading a class constant through a
# constructor is declared after the class.
def later(x: int64 = int64(Later.K)) -> int64:  # tpyc: ok
    return x


class Chain:
    K: Final[int32] = 3
    # The class body's K, not the module's.
    L: Final[int32] = K
    x: int32 = L  # tpyc: ok

    def __init__(self) -> None:
        pass


# An `Any` slot keeps the class the default names, as the argument does.
def any_kind(x: Any = int64(4)) -> bool:  # tpyc: ok
    return isinstance(x, int64)


class Views:
    # A view field of a bytes literal views its static storage; a NUL-bearing
    # str field holds every byte. The twin `self.b = b"xy"` is refused by the
    # field write (BUGS.md#field-write-static-view-literal), so the local
    # spells it.
    b: BytesView = b"xy"  # tpyc: ok
    nul: str = "a\0b"  # tpyc: ok
    nul2: str

    def __init__(self) -> None:
        self.nul2 = "a\0b"


class KV:
    V: Final[StrView] = "kv"


class Views3:
    # A str literal at an optional view field views its static storage.
    o: StrView | None = "abc"  # tpyc: ok
    # Final reads of static strings at view fields, beside a class constant.
    s1: StrView = FS  # tpyc: ok
    s2: StrView = FV  # tpyc: ok
    o1: StrView | None = FS  # tpyc: ok
    o2: StrView | None = FV  # tpyc: ok
    q: StrView = part_parent.MS  # tpyc: ok
    k: StrView = KV.V  # tpyc: ok
    # A class constant at an optional view field views its static storage.
    ok: StrView | None = KV.V  # tpyc: ok

    def __init__(self) -> None:
        pass


def main() -> None:
    v3 = Views3()
    lv: StrView = FS
    print("views3", v3.o, v3.s1, v3.s2, v3.o1, v3.o2, v3.q, v3.k, v3.ok, lv)
    print("any", any_kind(), any_kind(int64(4)))
    v = Views()
    lb: BytesView = b"xy"
    print("views", bytes(v.b), bytes(lb), len(v.nul), len(v.nul2))
    # An owned str parameter's NUL default and a local passed to it.
    s: str = "c\0de"
    print("own-nul", own_lit(), own_lit(s))
    K = 99
    Stored()
    print("review", own_ref(), own_lit(), qualified(y=K), f32u(),
          pick(char("a")), later(), Chain().x)
