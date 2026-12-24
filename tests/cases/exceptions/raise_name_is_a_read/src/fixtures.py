# The exception the sections raise and the store that takes one.
from tpy import Own, int32


class E1(Exception):
    n: list[int32]

    def __init__(self, n: Own[list[int32]]):
        super().__init__("x")
        self.n = n


class Store:
    n: list[int32]

    def __init__(self):
        self.n = []

    # Takes the list out of the exception it is given.
    def keep(self, e: Own[E1]) -> None:
        self.n = e.n

    def fail(self) -> None:
        e = E1([1, 2])
        self.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
        raise e
