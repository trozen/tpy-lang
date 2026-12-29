# A nested def may not bind a new object to a name that owns an Optional
# object: it would overwrite the one a match capture still refers to.
from tpy import Own, int32, readonly


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def find(n: int32) -> Own[A] | None:
    if n > 0:
        return A(n)
    return None


def find_ro(n: int32) -> Own[readonly[A]] | None:
    if n > 0:
        return A(n)
    return None


def pair(n: int32) -> Own[tuple[Own[A] | None, int32]]:
    return (find(n), n)


def main() -> None:
    m = find(2)
    ro = find_ro(3)

    def renew() -> None:
        nonlocal m, ro
        m = find(7)  # tpyc: error(/rebinding nonlocal 'm' is not supported yet: .*; for a new object, return it and assign it to that local in the function that binds it/)
        # An unpack target.
        m, k = pair(8)  # tpyc: error(/rebinding nonlocal 'm' is not supported yet/)
        print(k)
        # A readonly object.
        ro = find_ro(9)  # tpyc: error(/rebinding nonlocal 'ro' is not supported yet: .* annotated `readonly\[A\] \| None`/)

    match m:
        case A() as x:
            renew()
            print(x.n)
        case _:
            print("other")
    print(ro is None)


main()
