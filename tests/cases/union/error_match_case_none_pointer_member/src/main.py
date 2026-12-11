# `case None` on a union whose pointer member can itself be None is refused
# (BUGS.md#nested-recursive-alias-test-refused).
from tpy import int32, Ptr


class A:
    def __init__(self) -> None:
        pass


def kind(x: A | Ptr[int32] | None) -> str:
    match x:
        case None:  # tpyc: error(/'case None:' on '.*' is not supported yet: another of its members can itself be None/)
            return "none"
        case _:
            return "other"


def main() -> None:
    p: Ptr[int32] = None
    print(kind(p), kind(None))


main()
