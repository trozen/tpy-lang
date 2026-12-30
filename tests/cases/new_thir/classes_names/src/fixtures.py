# The class that the other files of this case work with, and what gives a reference on.
from tpy import *


class P:
    n: int32
    name: str

    def __init__(self, n: int32, name: str) -> None:
        self.n = n
        self.name = name

    def bump(self, by: int32) -> int32:
        self.n += by
        return self.n

    @readonly
    def twice(self) -> int32:
        return self.n * 2

    def label(self) -> str:
        return self.name

    def me(self) -> "P":
        return self

    def down(self, k: int32) -> int32:
        # The method calls itself on the same object.
        self.n += 1
        if k > 0:
            return self.down(k - 1) + self.n
        return self.n

    def rename(self, name: str) -> "P":
        self.name = name
        return self


def same(p: P) -> P:
    return p


def noisy(p: P) -> P:
    print("noisy", p.n)
    return p


def show(p: P) -> None:
    print("show", p.n)
    print("show", p.name)


def say(k: int32) -> int32:
    print("say", k)
    return k
