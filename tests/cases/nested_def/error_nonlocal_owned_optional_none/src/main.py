# A nested def may not set to None a name that owns an Optional object: the
# object would be destroyed while a match capture still refers to it.
from tpy import Own, int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def find(n: int32) -> Own[A] | None:
    if n > 0:
        return A(n)
    return None


# A parameter takes the local's rule.
def param(p: Own[A] | None) -> None:
    def reset() -> None:
        nonlocal p
        p = None  # tpyc: error(/rebinding nonlocal 'p' is not supported yet: the write would destroy or replace the object/)

    reset()
    print(p is None)


def main() -> None:
    m = find(2)

    def reset() -> None:
        nonlocal m
        m = None  # tpyc: error(/rebinding nonlocal 'm' is not supported yet: the write would destroy or replace the object other names may still refer to; to set it to None here, hold it in a local annotated `A \| None`/)
        # The walrus twin.
        print((m := None) is None)  # tpyc: error(/rebinding nonlocal 'm' is not supported yet/)

    match m:
        case A() as x:
            reset()
            print(x.n)
        case _:
            print("other")
    param(find(3))


main()
