# Shared types and callees of fn_callable_borrow_result.
from tpy import Own, int32


class Rec:
    def __init__(self, n: int32) -> None:
        self.n = n


class Other:
    def __init__(self, s: int32) -> None:
        self.s = s


def pick(r: Rec) -> Rec | None:
    return r


def drop(r: Rec) -> Rec | None:
    return None


def pick_other(r: Rec, o: Other) -> Rec | Other:
    if r.n > 0:
        return r
    return o


def pair(a: Rec, b: Rec) -> tuple[Rec, Rec] | None:
    return (b, a)


def tag(r: Rec) -> tuple[Rec, int32]:
    return (r, r.n)


def mk(r: Rec) -> Own[Rec | None]:
    return Rec(r.n + 100)
