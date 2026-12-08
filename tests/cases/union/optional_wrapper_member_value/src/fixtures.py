from tpy import int32

type Expr = int32 | list[Expr]


def grow(e: Expr) -> int32:
    if isinstance(e, list):
        e.append(0)
        return 10 + len(e)
    return 11


def check(x: Expr | None) -> int32:
    if x is None:
        return 8
    return grow(x)


def peek(x: Expr | None) -> int32:
    if x is None:
        return 8
    return 11
