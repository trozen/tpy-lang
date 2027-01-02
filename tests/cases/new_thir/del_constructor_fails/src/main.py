# A constructor that is left by an exception ends the objects that are in its fields by then, so what
# their `__del__` reads is copied from them, not moved. Only native code can raise here yet.
from tpy import *
from tpy.extern import native


@native(cpp_template="(throw ::tpy::SystemExit(0))")
def leave() -> None: ...


class Part:
    first: str
    second: str
    n: int

    def __init__(self) -> None:
        self.first = "the first text, long enough for the heap"
        self.second = "the second text, long enough for the heap"
        self.n = 1

    def __del__(self) -> None:
        print("end", self.first)
        print("end", self.second)
        print("end", self.n)


class Whole:
    part: Part
    first: str
    second: str

    def __init__(self) -> None:
        self.part = Part()
        # Copied in the initializer list of C++.
        self.first = self.part.first
        print("body")
        # And in the body.
        self.second = self.part.second
        # And for the loop.
        for i in range(self.part.n):
            leave()
        self.part.first = "new"
        self.part.second = "new"
        self.part.n = 2


Whole()
