# A method, a constructor and a generator body printing a container: each is
# analyzed as a free function is.
from typing import Iterator

from tpy import int32
from fixtures import grow


class Bag:
    items: list[int32]

    # ctor: a constructor printing its list parameter
    def __init__(self, items: list[int32]) -> None:  # tpyc: mir(covered)
        self.items = [0]
        print("ctor:", items)  # tpyc: ok

    # method: a method printing its field list and a nested literal
    def show(self) -> None:  # tpyc: mir(covered)
        print("method:", self.items, [[1, 2], [3]])  # tpyc: ok


class Grower:
    xs: list[int32]
    big: bool

    # ctor_grown: a constructor printing a comprehension that grows its source
    # behind a guard (false here)
    def __init__(self, xs: list[int32], big: bool) -> None:  # tpyc: mir(conflict /replacement/)
        self.xs = [0]
        self.big = big
        print("ctor_grown:", [v for v in xs if big and grow(xs)])  # tpyc: warning(/Passing borrowed container 'xs'/) warning(/may move the elements/)

    # method_grown: the same over a field
    def grown(self) -> None:  # tpyc: mir(conflict /replacement/)
        print("method_grown:", [v for v in self.xs if self.big and grow(self.xs)])  # tpyc: warning(/may move the elements/)


# generator_grown: the same in a generator body
def gen_grown(xs: list[int32], big: bool) -> Iterator[int32]:  # tpyc: mir(conflict /replacement/)
    yield 1
    print("generator_grown:", [v for v in xs if big and grow(xs)])  # tpyc: warning(/Passing borrowed container 'xs'/) warning(/may move the elements/)


# generator: a generator printing its list parameter between yields
def gen(xs: list[int32]) -> Iterator[int32]:  # tpyc: mir(covered)
    yield len(xs)
    print("generator:", xs)  # tpyc: ok
    yield 0


def main() -> None:
    b = Bag([4, 5])
    b.show()
    for v in gen([6, 7]):
        print("generator item:", v)
    g = Grower([8], False)
    g.grown()
    for v in gen_grown([9], False):
        print("generator_grown item:", v)
