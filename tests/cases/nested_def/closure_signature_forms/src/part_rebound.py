# A parameter the body rebinds: the signature takes its incoming storage
# and the body's owned copy takes its name.
from typing import Iterator
from tpy import int32, ValueType


def function(a: str, b: bytes, c: int) -> None:
    # A nested def copies each: two views and a big integer.
    def each(a: str, b: bytes, c: int) -> int:
        a = a + "!"
        b = b + b"z"
        c = c + 1
        print("rebound nested", a, b, c)
        return c

    n = each(a, b, c)
    print("rebound outer", n, a, b, c)


def optional(s: str | None, b: bytes | None) -> None:
    if s is None:
        s = "none"
    b = b"k"
    print("rebound optional", s, b)


def generic[T: ValueType](x: T, y: T) -> T:
    # An open parameter's copy is its instantiation's storage.
    x = y
    return x


def keyword(new: str, int32_t: str) -> str:
    # A C++ keyword: the incoming name is the escaped one's.
    new = new + "?"
    int32_t = int32_t + new
    return int32_t


def keyword_closure(s: str) -> str:
    # The same, of a closure's and a frame member's parameter.
    def each(new: str) -> str:
        new = new + "?"
        return new

    return each(s)


def keyword_member(s: str) -> Iterator[str]:
    def each(new: str) -> str:
        new = new + "!"
        return new

    yield each(s)


class Holder:
    def __init__(self, n: int32) -> None:
        self.n = n

    def join(self, s: str) -> str:
        s = f"{s}{self.n}"
        return s


def member(a: str) -> Iterator[int]:
    def each(a: str, b: bytes, c: int, d: str | None) -> int:
        a = a + "!"
        b = b + b"z"
        c = c + 1
        d = "x"
        print("rebound member", a, b, c, d)
        return c

    yield each(a, b"q", 4, None)


def frame(s: str) -> Iterator[str]:
    # A frame's own parameter keeps its name: the field is the copy.
    s = s + "!"
    yield s


def main() -> None:
    function("a", b"b", 4)
    optional(None, None)
    optional("s", b"t")
    print("rebound generic", generic("a", "b"), generic(1, 2))
    print("rebound keyword", keyword("a", "b"))
    print("rebound keyword closure", keyword_closure("a"), list(keyword_member("b")))
    print("rebound method", Holder(2).join("j"))
    ns = list(member("w"))
    print("rebound frame", ns, list(frame("f")))
