# A generic class's `Array[P, N]` of a @nomove P moves into hoisted storage:
# refused only at N = 1, naming the instantiation in declared order (N first).
from tpy import int32, Array, nomove


@nomove
class P:
    def __init__(self, n: int32 = 0) -> None:
        self.n = n


class Runner[N: int, T]:
    def pick(self, c: bool) -> int32:
        if c:
            a = Array[P, N]()
        else:
            a = Array[P, N]()  # tpyc: error(/cannot move a Array.P, 1. into 'a' here: at .Runner.pick.1, bool../)
        return len(a)


def main() -> None:
    print(Runner[0, bool]().pick(True))
    print(Runner[1, bool]().pick(True))


main()
