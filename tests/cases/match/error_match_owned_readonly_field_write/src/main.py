# A field captured from the readonly object an Optional local owns is
# readonly too, so a write through the capture is refused.
from tpy import Own, int32, readonly


class Inner:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class A:
    inn: Inner

    def __init__(self, v: int32) -> None:
        self.inn = Inner(v)


def find(v: int32) -> Own[readonly[A]] | None:
    if v > 0:
        return A(v)
    return None


def main() -> None:
    m = find(2)
    match m:
        case A(inn=i):
            i.v = 5  # tpyc: error(/Cannot mutate readonly reference/)
        case _:
            print("other")


main()
