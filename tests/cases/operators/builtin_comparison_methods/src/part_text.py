# The comparison and membership methods of the str and bytes families.
from tpy import BytesView, String, StrView, readonly


def of_str(a: str, b: str) -> None:
    print("str", a.__ne__(b), a.__le__(b), a.__gt__(b), a.__ge__(b))
    print("in", a.__contains__("a"), a.__contains__("z"), a.__contains__(""))
    print("char in", a.__contains__(a[0]), b.__contains__(a[0]))


def literals() -> None:
    # Two literals are compared by value, not by address.
    print("literal", "b".__ge__("a"), "a".__gt__("b"), "a".__ne__("a"),
          "a".__le__("a"))
    print("literal in", "cat".__contains__("a"), "cat".__contains__("tac"))


def of_string(s: String, v: StrView) -> None:
    print("String", s.__ne__(String("b")), s.__gt__(String("b")),
          s.__contains__("a"))
    print("StrView", v.__ne__(v), v.__le__(v), v.__gt__(v), v.__ge__(v),
          v.__contains__("a"))


def of_bytes(a: bytes, b: bytearray, v: BytesView) -> None:
    print("bytes", a.__ne__(b"b"), a.__le__(b"b"), a.__gt__(b"b"),
          a.__ge__(b"b"))
    print("bytearray", b.__le__(b), b.__gt__(b), b.__ge__(b))
    print("BytesView", v.__ne__(v), v.__le__(v), v.__gt__(v), v.__ge__(v))


def of_char(s: str) -> None:
    c = s[0]
    d = s[1]
    print("char", c < d, c <= d, c > d, c >= d, c != d)


class Plain(str):
    pass


def of_subclass(a: str, k: Plain) -> None:
    # A subclass of str compares by the methods it inherits.
    print("subclass", k.__le__(a), k.__gt__(a), k.__le__(k),
          k.__contains__(a))
    print("subclass literal", k.__le__("b"), k.__ne__("abc"),
          k.__contains__("b"))


class SameBytes(bytes):  # tpyc: warning(/hides 'bytes.__eq__'/)
    def __eq__(self, o: bytes) -> bool:
        return True


def of_bytes_subclass(k: SameBytes) -> None:
    # `bytes`' own method runs, which never asks `SameBytes.__eq__`.
    print("bytes subclass", k.__ne__(b"b"), k.__le__(b"b"), k.__ge__(b"b"))


def as_builtin(k: readonly[Plain]) -> str:
    # Named like a helper of the runtime, which must not pick it up.
    return ""


def main() -> None:
    of_str("cat", "dog")
    literals()
    of_string(String("cat"), "dog")
    of_bytes(b"a", bytearray(b"a"), b"ab")
    of_char("ab")
    of_subclass("b", Plain("abc"))
    of_bytes_subclass(SameBytes(b"a"))
    print("helper name", as_builtin(Plain("a")), Plain("b").__gt__("a"))
