# A function cannot give a variable of the module another object: while a function runs, such a
# variable refers to the object that it got at the top level, and to no parameter's.
from tpy import int32


class P:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


G = P(1)


def keep(p: P) -> None:
    global G
    G = p  # tpyc: error(/Cannot reassign global variable 'G' of non-value type 'P'/)


def main() -> None:
    p = P(2)
    keep(p)
    p.n = 3
    print(G.n)


main()
