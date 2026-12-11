from tpy import int32, Own, Ptr, take_ptr


class A:
    def __init__(self) -> None:
        pass


class B:
    def __init__(self) -> None:
        pass


type U = A | B | Ptr[int32]

type PTree[T] = T | list[PTree[T]]


def make() -> Own[PTree[Ptr[int32]]]:
    p: Ptr[int32] = None
    return p


def describe(x: PTree[Ptr[int32]] | None) -> str:
    # A null pointer payload is None.
    return "none" if x is None else "some"


# The non-generic twin of PTree[Ptr[int32]]: the parameter names the alias.
type PT = Ptr[int32] | list[PT]


def mk_pt(p: Ptr[int32]) -> Own[PT]:
    return p


def describe_pt(x: PT | None) -> str:
    # A null pointer held by the non-generic wrapper is None.
    return "none" if x is None else "some"  # tpyc: ok


def dispatch(x: U) -> str:
    # A null pointer member is not taken by another arm's class pattern.
    match x:
        case A() | B():
            return "record"
        case _:
            return "other"


def dispatch_guarded(x: U) -> str:
    match x:
        case A() | B() if True:
            return "record"
        case _:
            return "other"


def ptr_main() -> None:
    print("pointer", describe(make()))
    null: Ptr[int32] = None
    v: int32 = 3
    print("alias pointer", describe_pt(mk_pt(null)), describe_pt(mk_pt(take_ptr(v))))
    p: Ptr[int32] = None
    print("pointer member", dispatch(p), dispatch_guarded(p))
