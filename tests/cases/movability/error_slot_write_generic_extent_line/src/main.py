# Two instantiations at different integer arguments on one line: only the
# one whose `Array[P, N]` holds an element is refused ("Movability").
from tpy import int32, Array, nomove


@nomove
class P:
    def __init__(self, n: int32 = 0) -> None:
        self.n = n


class Runner[T, N: int]:
    def pick(self, c: bool) -> int32:
        if c:
            a = Array[P, N]()
        else:
            a = Array[P, N]()  # tpyc: error(/cannot move a Array.P, 1. into 'a' here: at .Runner.pick.int32, 1../)
        return len(a)


def main() -> None:
    print(Runner[int32, 0]().pick(True), Runner[int32, 1]().pick(True))


main()
