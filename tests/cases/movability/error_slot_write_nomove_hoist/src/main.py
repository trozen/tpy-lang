# A @nomove value bound in both arms of an if moves into hoisted storage:
# refused, offering the conditional expression ("Movability").
from tpy import int32, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def pick(c: bool) -> int32:
    if c:
        z = P(1)
    else:
        z = P(2)  # tpyc: error(/cannot move a P into 'z' here: P is not movable .marked @nomove./)
    return z.n


def main() -> None:
    print(pick(True))


main()
