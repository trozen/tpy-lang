# A nested function or generator expression comparing or searching a container
# of the enclosing function, whose type that function decides at its end.
from tpy import int32


def unmutated() -> None:
    xs = [1, 2, 3]

    def has(n: int32) -> bool:
        return n in xs  # xs is an Array: nothing changes it

    print("array", has(2), has(5))


def grown() -> None:
    xs = [1, 2]

    def has(n: int32) -> bool:
        return n in xs  # xs is a list: it grows below

    def same(ys: list[int32]) -> bool:
        return xs == ys

    print("list", has(3), same([1, 2]))
    xs.append(3)
    print("list", has(3), same([1, 2, 3]))


def by_dict() -> None:
    d = {"a": 1}

    def known(k: str) -> bool:
        return k in d

    d["b"] = 2
    print("dict", known("b"), known("c"))


def by_text(word: str) -> None:
    s = "ab"
    s += word

    def same(t: str) -> bool:
        return s == t

    def before(t: str) -> bool:
        return s < t

    print("text", same("abc"), before("abd"), before("aa"))


def in_genexpr(ns: list[int32]) -> None:
    xs = [1, 2]
    word = "b"
    print("genexpr", sum(1 for n in ns if n in xs),
          sum(1 for w in ["a", "b"] if w == word))
    ys = [7]
    print("genexpr list", sum(1 for n in ns if n not in ys))
    ys.append(8)


class Holder:
    n: int32

    def __init__(self) -> None:
        self.n = 2

    def method(self) -> None:
        xs = [1, 2]

        def has(n: int32) -> bool:
            return n in xs

        print("method", has(self.n))


def main() -> None:
    unmutated()
    grown()
    by_dict()
    by_text("c")
    in_genexpr([1, 2, 7])
    Holder().method()


main()
