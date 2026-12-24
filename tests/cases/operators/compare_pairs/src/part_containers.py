# `==`, `!=` and `in` over containers, the locals built from a literal nothing
# mutates (stored as an Array) included.
from tpy import int32


class P:
    x: int32

    def __init__(self, x: int32):
        self.x = x

    def __eq__(self, o: "P") -> bool:
        return self.x == o.x


class Evens:
    def __contains__(self, x: int32) -> bool:
        return x % 2 == 0


def lists(ys: list[int32], ws: list[int32]) -> None:
    xs = [1, 2]
    print("list", ys == ws, ys != ws)
    print("list in", 1 in xs, 3 not in xs, 2 in ys, 3 in [1, 2])


def dicts(e: dict[str, int32]) -> None:
    d = {"a": 1}
    print("dict", d == e, d != e, "a" in d, "b" not in e)


def sets(t: set[int32]) -> None:
    s = {1, 2}
    print("set", s == t, s != t, s < t, s <= t, s > t, s >= t, 1 in s)


def others(b: bytes, word: str) -> None:
    print("tuple in", 1 in (1, 2), word not in ("a", "b"))
    print("range in", 3 in range(5), 7 in range(5))
    print("str in", "a" in word, "at" in word, word[0] in "cd", "z" not in word)
    print("bytes in", 97 in b, b"at" in b)


def records(ps: list[P], e: Evens) -> None:
    print("record in", P(2) in ps, P(5) not in ps)
    print("class in", 2 in e, not (3 in e))


def main() -> None:
    lists([1, 2], [1, 3])
    dicts({"a": 1})
    sets({1, 2, 3})
    others(b"cat", "cat")
    records([P(1), P(2)], Evens())
