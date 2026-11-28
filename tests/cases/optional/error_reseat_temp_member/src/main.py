# An Optional local reassigned from a plain record FIELD of a dying temporary
# stays refused (BUGS.md#reseat-from-temporary-member-rejects): no local form
# takes that member as storage of its own.
from tpy import int32, Own


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    a: A

    def __init__(self, n: int32) -> None:
        self.a = A(n)


def make_holder(n: int32) -> Own[Holder]:
    return Holder(n)


def check() -> None:
    x: A | None = A(1)
    # the subject: the member of a temporary as a reassignment source
    x = make_holder(2).a  # tpyc: error(/not yet supported/)
    print(x.n)


check()
