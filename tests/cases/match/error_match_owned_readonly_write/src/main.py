# The object an `Own[readonly[A]] | None` local owns is readonly in the class
# arm too, so a direct write through the local is refused.
from tpy import Own, int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def find(n: int32) -> Own[readonly[A]] | None:
    if n > 0:
        return A(n)
    return None


def main() -> None:
    m = find(2)
    match m:
        case A():
            m.n = 5  # tpyc: error(/Cannot mutate readonly reference/)
        case _:
            print("other")


main()
